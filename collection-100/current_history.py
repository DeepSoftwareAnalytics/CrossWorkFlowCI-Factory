"""Check observed success anchors against the intervening Git history and actual Actions jobs."""
from base64 import b64decode
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import quote
import re
import time
import yaml

from replay_scope import all_jobs_allow_failure
from repair_difficulty import comparison_lacks_project_code, known_simple, simple_comparison
from collect import ROOT, load, save, github_read
from commit_pairs import WORKFLOW, archive, changed_workflows, comparison, inventory, outcome, regression_controls, repair_gaps, request, screen
from current_network import session
from current_review import DECISIONS_BY_PAIR, aggregate_only, NONVALIDATION, OUT, patch_size
from early_screen import executed_job

def retained(lead, sha):
    paths=defaultdict(list)
    ignored={}
    for run in inventory(lead,sha):
        path=run['path']
        if WORKFLOW.fullmatch(path):
            paths[path].append(run)
    all_paths = dict(paths)
    for path in list(paths):
        entry=request('repos/'+lead['repo']+'/contents/'+quote(path)+'?ref='+sha,'content')
        config=yaml.load(b64decode(entry['content']),Loader=yaml.CBaseLoader)
        name=config.get('name') or Path(path).stem
        if all_jobs_allow_failure(config):
            ignored[path] = {'name':name,'reason':'allowed_failure'}
            del all_paths[path]
            del paths[path]
            continue
        if aggregate_only(config):
            ignored[path]={'name':name,'reason':'status aggregation; no project validation steps'}
            del paths[path]
            continue
        if NONVALIDATION.search(re.sub(r'[^a-z0-9]+',' ',name.lower())):
            ignored[path]=name
            del paths[path]
    return paths,ignored,all_paths

def verify(lead):
    repo,f,s=lead['repo'],lead['parent'],lead['child']
    base='repos/'+repo
    result={'repository':repo,'fault':f,'success':s,'branch':lead['head_branch'],'observations':[]}
    def stop(reason):
        result['decision']=reason
        return result
    if reason := known_simple(f,s):
        result['difficulty_reason'] = reason
        return stop('excluded_simple')
    try:
        if request(base,'stargazers_count')['stargazers_count']<=100:return stop('excluded_stars')
        cmp=comparison(repo,f,s)
        if cmp.get('status')!='ahead' or cmp.get('merge_base_commit',{}).get('sha')!=f:return stop('not_ancestor')
        files=cmp['files']
        if not 1<=len(files)<=15:return stop('excluded_file_count')
        workflows = changed_workflows(files)
        if workflows:
            result['changed_workflows'] = workflows
            return stop('excluded_workflow_change')
        if comparison_lacks_project_code(files):
            result['changed_paths'] = [f['filename'] for f in files]
            return stop('excluded_no_code')
        reason = cmp.get('simple_reason') or simple_comparison(files)
        if reason:
            result['difficulty_reason'] = reason
            return stop('excluded_simple')
        if cmp['ahead_by']>20:return stop('deferred_long_history')
        # SHA order follows actual parent links, not timestamps. Ambiguous merges stay pending.
        chain=[s]
        while chain[-1]!=f and len(chain)<=cmp['ahead_by']:
            parents=request(base+'/git/commits/'+chain[-1],'parents')['parents']
            if len(parents)!=1:return stop('ambiguous_merge')
            chain.append(parents[0]['sha'])
        if chain[-1]!=f:return stop('incomplete_ancestry')
        by,excluded,repair_runs=retained(lead,s)
        success={path for path,rs in by.items() if outcome(rs)=='success'}
        result['success_scope']={p:outcome(rs) for p,rs in by.items()}
        result['success_exclusions']=excluded
        if any(outcome(rs) not in ('success','neutral','skipped') for rs in by.values()):return stop('review_success_scope')
        fault_snapshot = retained(lead,f)
        fault_runs = fault_snapshot[2]
        target_paths = {path for path, runs in fault_snapshot[0].items() if outcome(runs) == 'failure'}
        if len(target_paths) < 2:return stop('fewer_than_two_targets')
        pending, gaps = regression_controls(fault_runs, repair_runs)
        result['pending_local_controls'] = sorted(pending)
        result['success_scope'].update({p:'missing' for p in pending})
        if gaps:
            result['repository_workflow_gaps'] = gaps
            return stop('unverified_repository_green')
        for sha in chain[1:]:
            by,excluded,all_runs=fault_snapshot if sha == f else retained(lead,sha)
            states={p:outcome(rs) for p,rs in by.items()}
            failed={p for p,st in states.items() if st=='failure'}
            evidence={}
            for p in failed:
                evidence[p]=[r['id'] for r in by[p] if executed_job(base,r,'failure')=='executed']
            result['observations'].append(dict(sha=sha,states=states,excluded=excluded,failed_run_ids=evidence))
            if any(st not in ('success','failure','neutral','skipped') for st in states.values()):return stop('review_inconsistent_ancestry')
            if any(not ids for ids in evidence.values()):return stop('review_failed_step')
            if sha == f:
                if not failed <= success:return stop('target_still_failing_or_missing')
                break
            if failed == target_paths:return stop('nearer_failure_found')
            if len(failed) >= 2:
                # A missing run cannot establish a change in the failure set.
                if any(states.get(p) != 'success' for p in target_paths - failed):
                    return stop('unconfirmed_workflow_transition')
                if any(outcome(fault_snapshot[0].get(p, [])) != 'success' for p in failed - target_paths):
                    return stop('unconfirmed_workflow_transition')
            if not repair_gaps(fault_runs, all_runs):return stop('earlier_joint_success')
        if any(x.get('status')=='added' for x in files):return stop('review_existing_file_subset')
        known=ARCHIVED.get((repo.lower(),f,s))
        if known:
            result['task_id']=known
            return stop('existing_archive_for_scope_review')
        optional = [path for path, reason in result['success_exclusions'].items()
                    if isinstance(reason,dict) and reason.get('reason')=='allowed_failure'
                    and path not in fault_runs]
        state,row=screen(dict(lead, reviewed_optional_workflows=optional))
        if state!='qualified':return stop('legacy_materializer_'+state)
        result['task_id']=archive(row)['id']
        return stop('new_archive_for_scope_review')
    except github_read.CacheMiss:
        raise
    except Exception as exc:
        return stop('retry: '+type(exc).__name__+' '+str(exc)[:220])

def screened(record):
    if record.get('repository_green_policy') != 2 or record.get('independent_target_policy') != 1:
        return False
    decision = record['decision']
    if decision == 'excluded_simple' and DECISIONS_BY_PAIR.get(
            (record.get('fault'), record.get('success')), {}).get('decision') == 'difficulty_reviewed':
        return False
    if not record.get('offline_controls_policy') and decision in ('unverified_repository_green','legacy_materializer_unverified_repository_green'):
        return False
    if decision == 'excluded_no_code' and not record.get('test_code_eligible'):
        paths = record.get('changed_paths', [])
        if not paths or not comparison_lacks_project_code([{'filename': path} for path in paths]):
            return False
    return not decision.startswith('retry:')


def work(lead):
    dest=OUT/'history'/(lead['repo'].replace('/','__')+'-'+lead['parent']+'-'+lead['child']+'.json')
    cached = load(dest) if dest.exists() else {}
    if reason := known_simple(lead['parent'], lead['child']):
        if cached.get('decision') != 'excluded_simple':
            cached.update(repository=lead['repo'],fault=lead['parent'],success=lead['child'],
                          decision='excluded_simple',difficulty_reason=reason)
            save(dest,cached)
        return
    if cached.get('retry_after',0) > time.time():
        return
    if screened(cached):
        return
    res=verify(lead)
    if res['decision'].startswith('retry:'):
        # Missing contents for generated workflow paths can persist across many discovery rounds.
        # Keep transient network failures retryable without charging every round for the same SHA.
        attempt = cached.get('retry_count',0) + 1
        res.update(retry_count=attempt,retry_after=int(time.time()) + min(21600,300 * 2**min(attempt-1,7)))
    res['offline_controls_policy'] = 1
    res['repository_green_policy'] = 2
    res['independent_target_policy'] = 1
    res['test_code_eligible'] = True
    save(dest,res)
    print(lead['repo'],lead['parent'][:9],res['decision'],flush=True)

if __name__=='__main__':
    ARCHIVED={(x['repository'].lower(),x['fault'],x['success']):x['id'] for x in load(OUT/'archive-review.json') if x['repository']}
    leads={}
    for file in sorted((OUT/'discovery').glob('*.json')):
        for lead in load(file)['leads']:
            leads[lead['repo'],lead['parent'],lead['child']]=lead
    local=OUT/'local-leads.json'
    if local.is_file():
        for lead in load(local):leads.setdefault((lead['repo'],lead['parent'],lead['child']),lead)
    # Completed history is local. Release the account lock between small groups
    # so pending log downloads and other collectors can share the quota.
    pending=[]
    bound_keys={(r['repo'],r['parent'],r['child']) for r in load(local)} if local.is_file() else set()
    for lead in leads.values():
        path=OUT/'history'/(lead['repo'].replace('/','__')+'-'+lead['parent']+'-'+lead['child']+'.json')
        record=load(path) if path.exists() else {}
        if record.get('retry_after',0)>time.time():
            continue
        if screened(record):
            if known_simple(lead['parent'],lead['child']) and record['decision']!='excluded_simple':
                work(lead)
            continue
        pending.append(lead)
    pending.sort(key=lambda r:(r['repo'],r['parent'],r['child']) not in bound_keys)
    # Hand control back to archive refresh and discovery between bounded rounds.
    pending=pending[:24]
    def local_review(lead):
        key=lead['repo'].lower(),lead['parent'],lead['child']
        if key not in ARCHIVED:
            return lead
        try:
            github_read.cached_only(work,lead)
        except github_read.CacheMiss:
            return lead
        return None

    with ThreadPoolExecutor(8,thread_name_prefix='cached_history') as pool:
        pending=[lead for lead in pool.map(local_review,pending) if lead is not None]
    with ThreadPoolExecutor(6,thread_name_prefix='pair_review') as pool:
        for start in range(0,len(pending),6):
            with session():
                list(pool.map(work,pending[start:start+6]))
