"""Discover CI episodes by repository, failing commit and nearest observed joint repair."""
from collections import defaultdict
from datetime import datetime, timedelta, timezone
import re
from urllib.parse import urlencode

from repair_difficulty import comparison_lacks_project_code, known_simple, simple_comparison
from collect import ROOT, api, enrich, load
from audit import cached
import github_read
import os
import subprocess
from audit_patch_scope import is_workflow_path
from early_screen import executed_job
from finish import finalize
from mine_recent import recent
from pr_scope import MAX_CHANGED_FILES

WORKFLOW = re.compile(r'\.github/workflows/[^/]+\.ya?ml')
UNSUITABLE = re.compile(r'exploit|pentest|malware|red.team|CVE-\d|vulnerab', re.I)


def identity(repo, fault, repair):
    return f'{repo.casefold()}:{fault}:{repair}'


def request(path, field):
    data = api(path)
    if field not in data:
        raise RuntimeError('Missing GitHub response field ' + field + ' for ' + path)
    return data


def context(run):
    return ((run.get('head_repository') or {}).get('id'), run.get('head_branch'))


def groups(runs):
    histories = defaultdict(lambda: defaultdict(lambda: defaultdict(list)))
    for run in runs:
        key = context(run)
        if (all(key) and recent(run.get('created_at'))
                and WORKFLOW.fullmatch(run.get('path') or '') and run.get('head_sha')):
            histories[key][run['head_sha']][run['path']].append(run)
    return histories


def outcome(runs):
    states = {r.get('conclusion') for r in runs}
    return next(iter(states)) if len(states) == 1 else None


def repair_gaps(before, after):
    """Require observed repository workflows to finish green, including baseline controls."""
    required = {path for path, runs in before.items()
                if WORKFLOW.fullmatch(path) and any(r.get('conclusion') in ('success','failure') for r in runs)}
    required.update(path for path in after if WORKFLOW.fullmatch(path))
    return {path: outcome(after[path]) if path in after else 'missing' for path in sorted(required)
            if path not in after or outcome(after[path]) != 'success'}


def regression_controls(before, after):
    """Only an absent repair record for a historically passing control is recoverable."""
    gaps = repair_gaps(before, after)
    pending = {path for path,state in gaps.items() if state == 'missing'
               and outcome(before.get(path, [])) == 'success'}
    return pending, {p:v for p,v in gaps.items() if p not in pending}


def find_pairs(repo, runs):
    rows = []
    for (fork, branch), commits in groups(runs).items():
        ordered = sorted(commits, key=lambda sha: min(r['created_at'] for rs in commits[sha].values() for r in rs))
        for i, fault in enumerate(ordered):
            before = commits[fault]
            red = {p for p, rs in before.items() if outcome(rs) == 'failure'}
            if len(red) < 2:
                continue
            start = max(min(r['created_at'] for r in before[p]) for p in red)
            for repair in ordered[i+1:]:
                after = commits[repair]
                pending_controls, blockers = regression_controls(before, after)
                if blockers:
                    continue
                if not all(p in after and outcome(after[p]) == 'success'
                           and min(r['created_at'] for r in after[p]) >= start for p in red):
                    continue
                runs_of_interest = [r for p in red for rs in (before[p],after[p]) for r in rs]
                if any(UNSUITABLE.search(r.get('display_title') or '') for r in runs_of_interest):
                    break
                pr_numbers = [{p['number'] for p in r.get('pull_requests') or []} for r in runs_of_interest]
                common = set.intersection(*pr_numbers)
                pr = f'https://github.com/{repo}/pull/{next(iter(common))}' if len(common)==1 else None
                def sample(rs):
                    r=max(rs,key=lambda x:x['id'])
                    return dict(id=r['id'],path=r['path'],verdict=r['conclusion'].upper(),url=r['html_url'])
                rows.append(dict(repo=repo,pr=pr,parent=fault,child=repair,head_repository_id=fork,
                    head_branch=branch,type='commit_pair',before=[sample(before[p]) for p in sorted(red)],
                    after=[sample(after[p]) for p in sorted(red)],pending_local_controls=sorted(pending_controls),observed_at=start))
                if not pending_controls:
                    break
    return rows


def local_leads():
    """Combine already downloaded list/detail records before spending a request."""
    from audit import REST
    from developer_batch import BENCH, OUT
    import json
    repos = {r['repo'] for r in load(BENCH/'verified.json') + load(OUT/'developer-patch-accepted.json')}
    for repo in sorted(repos):
        prefix='repos--'+repo.replace('/','--')+'--actions--runs'
        runs={}
        from itertools import chain
        workflow_prefix='repos--'+repo.replace('/','--')+'--actions--workflows--'
        for path in chain(REST.glob(prefix+'*.json'), REST.glob(workflow_prefix+'*--runs__*.json')):
            suffix=path.name[len(prefix):]
            if not (path.name.startswith(workflow_prefix) or suffix.startswith('__')
                    or re.fullmatch(r'--[0-9]+\.json',suffix)): continue
            data=json.loads(path.read_bytes())
            if not isinstance(data,dict): continue
            for run in data.get('workflow_runs',[data]):
                if not run.get('id') or not recent(run.get('created_at')): continue
                previous=runs.get(run['id'])
                if previous is None or (run.get('run_attempt',0),run.get('updated_at','')) > (
                        previous.get('run_attempt',0),previous.get('updated_at','')):
                    runs[run['id']]=run
        yield from find_pairs(repo,runs.values())


def discover(repo, window=None):
    # Use a fixed time window across pages and retries. The result is a discovery sample.
    day = datetime.now(timezone.utc).date()
    query = urlencode({'created':window or f'{day-timedelta(days=90)}..{day}' , 'per_page':100})
    runs = []
    for page in range(1,4):
        batch = request(f'repos/{repo}/actions/runs?{query}&page={page}', 'workflow_runs')['workflow_runs']
        runs.extend(batch)
        if len(batch)<100:
            break
    return find_pairs(repo, runs), ''


def inventory(lead, sha):
    base = 'repos/'+lead['repo']+'/actions/runs?'
    expected = (lead['head_repository_id'],lead['head_branch'])
    rows = []
    for page in range(1,11):
        query = urlencode(dict(head_sha=sha,per_page=100,page=page))
        data = request(base+query,'workflow_runs')
        rows.extend(data['workflow_runs'])
        if len({r['id'] for r in rows}) == data['total_count']:
            return [r for r in rows if context(r)==expected and r['head_sha']==sha]
        if len(data['workflow_runs']) < 100:
            break
    raise RuntimeError('Incomplete commit run inventory: '+sha)


def local_comparison(repo, fault, repair):
    """Prove a short linear ancestry path from existing Git objects, without fetching."""
    if not all(re.fullmatch(r'[0-9a-f]{40}',sha) for sha in (fault,repair)):
        return None
    for base in (ROOT.parent/'benchmark/sources', ROOT.parent/'harder-prs/sources'):
        source=base/repo.replace('/','__')
        if not source.is_dir(): continue
        def git(*args):
            return subprocess.run(['git','--no-replace-objects','-C',str(source),*args],
                capture_output=True,timeout=15,env=dict(os.environ,GIT_NO_LAZY_FETCH='1',GIT_ALLOW_PROTOCOL=''))
        try:
            current=repair
            backwards=[]
            while current!=fault and len(backwards)<20:
                obj=git('cat-file','commit',current)
                if obj.returncode: break
                parents=[line[7:].decode('ascii') for line in obj.stdout.split(b'\n\n',1)[0].splitlines()
                         if line.startswith(b'parent ')]
                if len(parents)!=1: break
                backwards.append(current)
                current=parents[0]
            if not backwards or current!=fault: continue
            diff=git('diff','--no-ext-diff','--no-renames','--name-status','-z',fault,repair,'--')
            if diff.returncode: continue
            raw=diff.stdout.split(b'\0')[:-1]
            # Delegate ambiguous additions/renames and unusual filenames to GitHub.
            if len(raw)%2 or any(v not in (b'M',b'D',b'T') for v in raw[::2]): continue
            files=[{'filename':p.decode('utf-8')} for p in raw[1::2]]
            simple_reason = None
            if 1 <= len(files) <= MAX_CHANGED_FILES:
                full = git('diff','--no-ext-diff','--no-textconv','--no-renames',fault,repair,'--')
                if full.returncode == 0:
                    from repair_difficulty import simple_patch
                    simple_reason = simple_patch(full.stdout.decode('utf-8', errors='replace'))
            github_read.count('local_git_comparisons')
            return dict(status='ahead',merge_base_commit={'sha':fault},files=files,ahead_by=len(backwards),
                        commits=[{'sha':sha} for sha in reversed(backwards)],simple_reason=simple_reason)
        except (UnicodeError,OSError,subprocess.TimeoutExpired):
            continue
    return None


def comparison(repo, fault, repair):
    base=f'repos/{repo}/compare/{fault}...{repair}'
    # Without an explicit page, GitHub returns the comparison and its first files list.
    for suffix in ('?per_page=100','?per_page=1',''):
        value=cached(base+suffix)
        if value is not None and 'status' in value and isinstance(value.get('files'),list):
            return value
    value=local_comparison(repo,fault,repair)
    return value if value is not None else request(base+'?per_page=1','status')


def changed_workflows(files):
    return sorted({path for file in files for path in (file.get("filename"), file.get("previous_filename"))
                   if path and is_workflow_path(path)})

def screen(lead):
    repo,fault,repair = lead['repo'],lead['parent'],lead['child']
    base='repos/'+repo
    if reason := known_simple(fault,repair):
        return 'excluded_simple', [reason]
    metadata=request(base,'stargazers_count')
    if metadata['stargazers_count']<=100 or metadata.get('archived'):
        return 'repository_out_of_scope', []
    compare=comparison(repo,fault,repair)
    if compare['status']!='ahead' or compare['merge_base_commit']['sha']!=fault:
        return 'not_descendant', []
    files=compare.get('files')
    if not isinstance(files,list):
        raise RuntimeError('Missing compare file list')
    if not 0<len(files)<=MAX_CHANGED_FILES:
        return 'patch_size_out_of_scope', []
    workflows = changed_workflows(files)
    if workflows:
        return 'excluded_workflow_change', workflows
    if comparison_lacks_project_code(files):
        return 'excluded_no_code', [f['filename'] for f in files]
    reason = compare.get('simple_reason') or simple_comparison(files)
    if reason:
        return 'excluded_simple', [reason]
    if any(f.get('status')=='added' for f in files):
        return 'patch_adds_new_path', []
    if not lead.get('head_repository_id') or not lead.get('head_branch'):
        origin=request(f"{base}/actions/runs/{lead['source_run']}",'head_sha')
        if origin['head_sha']!=fault or not all(context(origin)):
            return 'unknown_fault_ref', []
        lead['head_repository_id'],lead['head_branch']=context(origin)
    all_runs={side:inventory(lead,sha) for side,sha in [('fault',fault),('repair',repair)]}
    sides={}
    for side,rs in all_runs.items():
        paths=defaultdict(list)
        for r in rs:
            if not recent(r['created_at']):
                return 'outside_window', []
            if r['path'] not in lead.get('reviewed_optional_workflows', []):
                paths[r['path']].append(r)
        if not paths or any(outcome(v) not in ('success','failure','skipped','neutral') for v in paths.values()):
            return 'incomplete_or_inconsistent_history', []
        sides[side]=paths
    targets={p for p,rs in sides['fault'].items() if outcome(rs)=='failure'}
    if len(targets)<2 or any(outcome(rs)=='failure' for rs in sides['repair'].values()):
        return 'incomplete_joint_repair', []
    if any(p not in sides['repair'] or outcome(sides['repair'][p])!='success' for p in targets):
        return 'missing_joint_green', []
    pending_controls, gaps = regression_controls(sides['fault'], sides['repair'])
    if gaps:
        return 'unverified_repository_green', gaps
    # A later green descendant is insufficient if an intermediate commit already
    # passed all targets. Use ancestry and the same head repository and ref for this check.
    ahead=compare.get('ahead_by')
    if not isinstance(ahead,int) or ahead<1:
        raise RuntimeError('Incomplete ancestry comparison')
    if ahead>1:
        if ahead>20:
            return 'deferred_history_cost', []
        chain=compare.get('commits',[])
        if len(chain)!=ahead:
            chain=request(f'{base}/compare/{fault}...{repair}?per_page=100','commits')['commits']
        if len(chain)!=ahead or chain[-1]['sha']!=repair:
            raise RuntimeError('Incomplete ancestry history')
        for previous in chain[:-1]:
            history=groups(inventory(lead,previous['sha']))
            paths=history.get((lead['head_repository_id'],lead['head_branch']),{}).get(previous['sha'],{})
            if not repair_gaps(sides['fault'], paths):
                return 'earlier_joint_success', []
    for path in targets:
        run = max(sides['fault'][path], key=lambda r:r['id'])
        if executed_job(base,run,'failure') != 'executed':
            return 'missing_executed_step', [path]
    for path, runs_at_repair in sides['repair'].items():
        if WORKFLOW.fullmatch(path) and any(executed_job(base,r,'success') != 'executed' for r in runs_at_repair):
            return 'missing_executed_step', [path]
    runs={side:[dict(run_id=r['id'],workflow=p,conclusion=r['conclusion'],url=r['html_url'],event=r['event'])
                for p,v in paths.items() for r in v
                if WORKFLOW.fullmatch(p) and r['conclusion'] in ('failure','success')] for side,paths in sides.items()}
    if any(not WORKFLOW.fullmatch(p) for p in targets):
        return 'missing_workflow_configuration', []
    name=repo.replace('/','__')+'-'+fault+'-'+repair
    # Preserve artifacts produced with the earlier, event-filtered inventory.
    if (ROOT/'tasks'/name/'task.json').exists() and not load(ROOT/'tasks'/name/'task.json')['repository'].get('all_events'):
        name+='-all-events'
    events=sorted({run['event'] for rs in runs.values() for run in rs})
    row=dict(id=name,repo=repo,pr=lead.get('pr'),title=f'{fault[:12]} to {repair[:12]}',merged_at=None,
             language=metadata['language'],stars=metadata['stargazers_count'],fault=fault,repair=repair,
             track='commit_pair',event=events[0] if len(events)==1 else 'mixed',head_branch=lead['head_branch'],head_repository_id=lead['head_repository_id'],
             changed_paths=[f['filename'] for f in files if f.get('filename')],
             run_metadata={str(r['id']):{k:r[k] for k in ('id','status','path','conclusion','run_attempt','head_branch',
                 'head_sha','event','head_repository','head_commit','updated_at') if k in r}
                 for rows in all_runs.values() for r in rows if r.get('status')=='completed'},
             pending_local_controls=sorted(pending_controls),pair_changed_files=len(files),runs=runs,stable=False,difficulty='not_reviewed')
    return 'qualified', row


def archive(row):
    folder=ROOT/'tasks'/row['id']
    if not (folder/'task.json').exists():
        enrich(row)
    if 'material_count' not in load(folder/'task.json'):
        finalize(row)
    return dict(pr=row['pr'],id=row['id'],materialized=row)
