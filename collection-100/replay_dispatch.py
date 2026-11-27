"""Dispatch supported local replays and keep an inspectable backlog for unsupported PRs."""
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
import subprocess
import sys
from replay_timing import ReplayExcluded, timed_side, timeout_exclusion
from tempfile import mkdtemp
from uuid import uuid4

from collect import ROOT, load, save
from developer_batch import BENCH, OUT, digest

STATE = OUT / 'replay-dispatch.json'
GOFMT = ROOT.parent / 'harder-prs/probes/goose-1062/bin/gofmt'
GO_HASH = 'b233484fae3a686bd1394f01535477992dbe574b31628b79f58dc272f3c4c597'
GO_FAULT = '4f67e3f48cfc73c73289ba450774c57cc9be7f4d'
GO_REPAIR = '2eae7221635c210ad830110a94fe3e4ccb347c0b'
VERSION = '4'
if str(BENCH) not in sys.path:
    sys.path.insert(0,str(BENCH))


def now():
    return datetime.now(timezone.utc).isoformat()


def scope(ground):
    return {run['path'] for runs in ground.get('repository_runs',ground['all_pr_runs']).values() for run in runs
            if run['conclusion'] in ('failure', 'success')}


def plan(folder, registry, excluded):
    if not (folder/'task.json').is_file() or not (folder/'ground-truth.json').is_file():
        return 'needs_evidence', 'Missing task or complete run inventory'
    task, ground = (load(folder/file) for file in ('task.json', 'ground-truth.json'))
    from repair_difficulty import known_simple, lacks_project_code, simple_patch
    if reason := known_simple(ground['fault'],ground['repair']):
        return 'excluded_simple',reason
    from replay_scope import exclusions, uncovered_history
    units=exclusions(folder,ground)
    if ground.get('track')=='single_candidate':
        return 'paused_single_workflow', 'Current target requires multiple independent workflows'
    if (not ground['verified_passing_reference_for_selected_workflows']
            or not ground['all_runs_inventoried'] or len(ground['failing_workflows_with_job_evidence']) < 2
            or uncovered_history(ground,units)):
        return 'needs_evidence', 'Incomplete cross-workflow fail-to-pass or regression evidence'
    if folder.name in excluded or (ground.get('track')!='commit_pair' and (task['repository'].get('pr') or '').lower() in excluded):
        return 'excluded', 'Recorded fidelity or validation exclusion'
    applicability = folder/'developer-applicability.json'
    if applicability.exists():
        report = load(applicability)
        if (report.get('fault') == ground['fault'] and report.get('patch_sha256') == task['developer_patch'].get('sha256')
                and report['status'] == 'inapplicable'):
            return 'inapplicable', 'Developer patch failed applicability'
    patch = folder/'developer-fix.patch'
    if not patch.is_file() or digest(patch) != task['developer_patch'].get('sha256'):
        return 'needs_evidence', 'Missing or mismatched developer diff'
    if lacks_project_code(task['developer_patch'].get('changed_files', [])):
        return 'excluded_no_code', 'Developer diff only changes recognizable non-code files'
    if reason := simple_patch(patch.read_text(errors='replace')):
        return 'excluded_simple',reason
    binding = (ground['fault'], ground['repair'])
    if binding != (task['commits']['fault'], task['commits']['repair']):
        return 'needs_evidence', 'Commit pair mismatch'
    from replay_inventory import linux_scope
    status,reason=linux_scope(task,ground)
    if status!='linux':
        return status,reason
    from replay_scope import excluded as exempt
    retained={p for p in scope(ground) if not exempt(units,p)}
    on_repair={p for p in task['workflows']['repair'] if not exempt(units,p)}
    review_file=folder/'schema-runner-review.json'
    if task['repository']['repo'].casefold()=='schemastore/schemastore' and review_file.is_file():
        review=load(review_file)
        if (review.get('fault'),review.get('repair'),review.get('patch_sha256'))==(*binding,digest(patch)):
            return 'reviewed_schema','Commit-bound runner review; verify original workflow programs and fault diagnostics'
    reg = registry.get(folder.name)
    if reg and binding == (reg['bad'],reg['fix']) and retained == on_repair and (
            retained == {f'.github/workflows/{name}.yml' for name in reg['workflows']}):
        return 'schema', 'Calibrated workflow runner'
    if task['repository']['repo'].casefold() == 'schemastore/schemastore':
        paths = {p for p in task['workflows']['fault'] if not exempt(units,p)}
        if (paths == {'.github/workflows/validate.yml','.github/workflows/pre-commit-checks.yml'}
                and paths == retained == on_repair
                and all(name.startswith(('src/schemas/','src/api/')) for name in task['developer_patch']['changed_files'])):
            return 'schema_family', 'Check new PR against calibrated workflow and tool inputs'
    if binding == (GO_FAULT, GO_REPAIR) and folder.name == 'pressly__goose-1062' and GOFMT.is_file():
        return 'go_format_step', 'Historical formatting step only'
    if (folder/'workflows/automated-fix-pinned.yml').is_file() and 'autofix.ci' in (
            folder/'workflows/automated-fix-pinned.yml').read_text():
        return 'needs_runner', 'Pinned workflow requires the autofix.ci service'
    from workflow_status_gates import status_gates
    gates = set(status_gates(folder,task))
    if len(set(ground['failing_workflows_with_job_evidence'])-gates) < 2:
        return 'needs_evidence', 'Fewer than two independent failing workflows after removing status-only gates'
    return 'needs_runner', 'No calibrated runner covering the inventoried workflows'


def schema_family(folder, logs):
    # Reuse a calibrated runner only when the actual workflows and every non-data file match.
    task = load(folder/'task.json')
    ground = load(folder/'ground-truth.json')
    source = BENCH/'sources/SchemaStore__schemastore'
    commits = [ground['fault'],ground['repair']]
    import re
    if not all(re.fullmatch(r'[a-f0-9]{40}',sha) for sha in commits):
        return 'needs_evidence', 'Commit IDs must be full SHA-1s'
    def git(*args):
        return subprocess.run(['git','-C',str(source),*args],capture_output=True,timeout=45)
    for sha in commits:
        if git('cat-file','-e',sha+'^{commit}').returncode:
            fetched = git('fetch','--no-tags','--no-write-fetch-head','--no-auto-maintenance','--depth=1',
                          'https://github.com/SchemaStore/schemastore.git',sha)
            if fetched.returncode:
                return 'needs_runner', 'Pinned checkout unavailable'
    def has_same_inputs(template):
        return all(git('diff','--quiet',template['bad'],sha,'--','.',
                       ':(exclude)src/schemas/**',':(exclude)src/api/**').returncode == 0 for sha in commits)
    reg = next((r for r in load(BENCH/'verified.json') if has_same_inputs(r)),None)
    if reg is None:
        return 'needs_runner', 'No calibrated SchemaStore workflow with matching non-data inputs'
    reg = dict(reg,id=folder.name,bad=commits[0],fix=commits[1],changed=task['developer_patch']['changed_files'])
    from replay import NAMES
    for stage,phase in [('before','fault'),('after','repair')]:
        reg[stage]={title:dict(verdict=ground['states'][phase][f'.github/workflows/{wf}.yml']['conclusion'].upper())
                    for wf,title in NAMES.items()}
    # Match the archived failing step, not just the exit code or workflow name.
    step_labels={'pre-commit run --all-files':'Run pre-commit'}
    expected={}
    for wf,commands in reg['workflows'].items():
        jobs=ground['states']['fault'][f'.github/workflows/{wf}.yml']['failed_jobs']
        labels={label for job in jobs for label in job['steps']}
        matches={cmd for cmd in commands if step_labels.get(cmd,'Run '+cmd) in labels}
        if len(matches)!=1 or len(labels)!=1:
            return 'needs_evidence','Cannot bind the historical failure to a single calibrated step'
        expected[wf]=matches.pop()
    regfile=logs/'registry.json'
    save(regfile,[reg])
    return schema_trials(folder,logs,reg,regfile,expected)


def schema(folder, logs):
    reg = next(row for row in load(BENCH/'verified.json') if row['id'] == folder.name)
    expected={wf: load(BENCH/'calibration'/folder.name/f'bad-{wf}-1.json').get('step') for wf in reg['workflows']}
    return schema_trials(folder,logs,reg,None,expected)


def schema_trials(folder, logs, task, regfile, expected):
    from replay import execute
    patch = folder/'developer-fix.patch'
    from audit_patch_scope import developer_check
    check = developer_check(folder,task['repo'],task['bad'])
    if check['status'] != 'applicable':
        return 'needs_applicability', 'Patch applicability not established'
    source = BENCH/'sources'/task['repo'].replace('/','__')
    tree = subprocess.run(['git','-C',str(source),'rev-parse',task['fix']+'^{tree}'],
                          check=True,capture_output=True,text=True,timeout=10).stdout.strip()
    if check.get('patched_tree') != tree:
        return 'replay_mismatch', 'Applied developer patch differs from the recorded repair tree'
    receipts = {}
    signatures = {}
    commits = dict(fault=task['bad'], repair=task['fix'])
    for trial in range(1,4):
        for phase, candidate in [('fault', None), ('patched', patch)]:
            def run_workflow(wf, dest, remaining):
                result = execute(task, 'bad', wf, trial, dest, candidate, registry_file=regfile, timeout=remaining)
                result['log'] = str((dest / f'bad-{wf}-{trial}.log').relative_to(folder))
                return result

            results = timed_side(folder, logs, commits, phase, trial, list(task['workflows']), 1, run_workflow)
            for wf, r in zip(task['workflows'], results):
                if r.get('error'):
                    return 'needs_evidence', f"{phase} {wf}: {r['error']}"
                if phase=='fault' and r.get('step') != expected[wf]:
                    return 'replay_mismatch', f'{wf}: fault step differs from historical evidence'
                if not r['matched']:
                    return 'replay_mismatch', f"{phase} {wf} trial {trial}: {r['outcome']}"
                sig = (r['outcome'],r.get('step'),tuple(r.get('hooks',[])))
                if signatures.setdefault((phase,wf),sig) != sig:
                    return 'replay_mismatch', f'{phase} {wf}: inconsistent diagnostic'
                if candidate:
                    receipts[f'.github/workflows/{wf}.yml'] = dict(outcome='success',
                            log=r['log'],log_sha256=digest(folder/r['log']))
    save(folder/'developer-replay.json', dict(fault=task['bad'],repair=task['fix'],patch_sha256=digest(patch),
         workflows=receipts,trials_per_state=3,all_logs=str(logs.relative_to(folder))))
    return 'full_replay_completed', 'Three matching trials per workflow and state'


def go_format_step(folder, logs):
    source = ROOT.parent/'harder-prs/sources/pressly__goose'
    image = load(BENCH/'environment.json')['docker_image_id']
    if digest(GOFMT) != GO_HASH:
        return 'needs_runner', 'Pinned Go 1.26.8 formatter checksum mismatch'
    from audit_patch_scope import developer_check
    report = developer_check(folder,'pressly/goose',GO_FAULT)
    if report['status'] != 'applicable':
        return 'needs_applicability', report.get('reason') or str(report.get('issues',[]))
    patch = folder/'developer-fix.patch'
    # Only the reviewed formatting check runs. Repository scripts and integration services are not started.
    script = """
set -eu
export PATH=/runtime/bin:$PATH GIT_EXEC_PATH=/runtime/git-core HOME=/tmp
mkdir /tmp/work
cd /tmp/work
git init -q
echo /source/objects > .git/objects/info/alternates
git read-tree --reset -u "$1"
git update-ref HEAD "$1"
if [ "$3" = patched ]; then
    git apply --index /patch
    test "$(git write-tree)" = "$(git rev-parse "$2^{tree}")"
fi
/gofmt -s -l . > /tmp/files
cat /tmp/files
if test -s /tmp/files; then exit 1; fi
"""
    for phase in ('fault','patched'):
        name = 'cwci-format-'+uuid4().hex
        cmd = ['docker','run','--rm','--pull=never','--name',name,'--network','none','--read-only',
               '--user','65534:65534','--cap-drop','ALL','--security-opt','no-new-privileges',
               '--memory','700m','--cpus','1','--pids-limit','96','--tmpfs','/tmp:rw,nosuid,size=300m,mode=1777']
        for src,dest in [(source,'/source'),(BENCH/'runtime','/runtime'),(GOFMT,'/gofmt'),(patch,'/patch')]:
            cmd.extend(['-v',f'{src}:{dest}:ro'])
        try:
            proc = subprocess.run(cmd+[image,'sh','-c',script,'sh',GO_FAULT,GO_REPAIR,phase],
                                  capture_output=True,text=True,timeout=90)
        except subprocess.TimeoutExpired:
            subprocess.run(['docker','rm','-f',name],capture_output=True,timeout=15)
            return 'timeout', phase+' formatting preflight'
        (logs/(phase+'.log')).write_text(proc.stdout+proc.stderr)
        if (phase=='fault' and (proc.returncode!=1 or proc.stdout.splitlines()!=['cmd/goose/driver_ydb.go'])) or (
                phase=='patched' and (proc.returncode!=0 or proc.stdout.strip())):
            return 'replay_mismatch', phase+' formatting preflight; inspect log'
    return 'partial_replay', 'Go 1.26.8 formatting reproduced; lint, test matrices and integration remain'


from reviewed_schema import repeat as reviewed_schema

ADAPTERS = {'reviewed_schema':reviewed_schema,'schema':schema,'schema_family':schema_family,'go_format_step':go_format_step}


def run(folder, adapter):
    parent = folder/'dispatch-runs'
    parent.mkdir(exist_ok=True)
    logs = Path(mkdtemp(dir=parent,prefix=adapter+'-'))
    try:
        status, reason = ADAPTERS[adapter](folder,logs)
    except ReplayExcluded as exc:
        status, reason = exc.status, str(exc)
    return dict(status=status,reason=reason,logs=str(logs.relative_to(ROOT.parent)))


class Queue:
    def __init__(self, pool, retry=False):
        self.pool = pool
        self.retry = retry
        self.seen = set()
        self.rows = load(STATE)['tasks'] if STATE.exists() else {}
        self.registry = {r['id']:r for r in load(BENCH/'verified.json')}
        self.excluded = set(load(BENCH/'quality-exclusions.json')) | set(load(BENCH/'replay-blockers.json'))
        for row in load(BENCH/'candidate-registry.json'):
            if row['id'] in self.excluded:
                self.excluded.add(row['pr'].lower())
        self.excluded.update(row[0].lower() for row in load(BENCH/'screening-exclusions.json'))

    def dispatch(self, ids, accepted):
        jobs = {}
        review_file=OUT/'full-gt-review.json'
        reviews=load(review_file) if review_file.is_file() else {}
        for name,review in reviews.items():
            if name in ids and review['status']!='verified' and not self.retry and not any((ROOT/'tasks'/name/file).is_file() for file in ('replay-time-exclusion.json','replay-environment-exclusion.json')):
                self.rows[name]=dict(status='incomplete_gt_evidence',
                    material_gaps=review['material_gaps'],missing_local_coverage=review.get('missing_local_coverage',[]),
                    unresolved_triggers=review.get('unresolved_triggers',[]),audit='full-gt-review.json')
                self.seen.add(name)
        for name in self.seen & accepted:
            if self.rows[name].get('status') == 'full_replay_completed':
                self.rows[name]['status'] = 'accepted'
        for name in sorted(ids-self.seen):
            self.seen.add(name)
            folder = ROOT/'tasks'/name
            if any((folder/file).is_file() for file in ('replay-time-exclusion.json','replay-environment-exclusion.json')):
                exclusion = timeout_exclusion(folder, load(folder/'task.json')['commits'])
                if exclusion:
                    self.rows[name] = exclusion
                    continue
            if name in accepted:
                self.rows[name] = dict(status='accepted')
                continue
            try:
                adapter, reason = plan(folder,self.registry,self.excluded)
                if adapter not in ADAPTERS:
                    self.rows[name] = dict(status=adapter,reason=reason)
                    continue
                task = load(folder/'task.json')
                key = [VERSION,adapter,task['commits']['fault'],task['commits']['repair'],digest(folder/'developer-fix.patch')]
                from replay_scope import exclusions
                key.append(exclusions(folder, task['commits']))
                old = self.rows.get(name,{})
                if old.get('key') == key and old.get('status') != 'scheduled' and not self.retry:
                    continue
                self.rows[name] = dict(status='scheduled',adapter=adapter,key=key)
                jobs[self.pool.submit(run,folder,adapter)] = name
            except Exception as exc:
                self.rows[name] = dict(status='screen_error',reason=str(exc)[:400])
        self.rows = {name:row for name,row in self.rows.items() if name in ids}
        self.save()
        return jobs

    def finish(self, name, job):
        try:
            result = job.result()
        except Exception as exc:
            result = dict(status='worker_error',reason=str(exc)[:400])
        self.rows[name].update(result,finished=now())
        self.save()
        print('replay',name,result['status'],result.get('reason',''),flush=True)

    def save(self):
        save(STATE,dict(updated_at=now(),counts=Counter(r['status'] for r in self.rows.values()),tasks=self.rows))
