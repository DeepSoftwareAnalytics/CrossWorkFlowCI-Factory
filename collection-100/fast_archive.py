"""Archive previously discovered PRs concurrently and index replay evidence independently of difficulty."""
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from datetime import datetime, timezone
from collections import Counter
import csv
import os
import hashlib
import subprocess
import sys
from collect import H, ROOT, api, enrich, load, save
from repair_difficulty import QUALIFYING_DIFFICULTIES, is_test_path, lacks_project_code
from early_screen import early_screen, coverage_with_steps
from finish import finalize
from mine_recent import check as check_multi, recent
from audit import audit
from verify_ground_truth import check as check_reference

OUT = ROOT / 'recent-90d'
FAST = OUT / 'quick-search'

def gt_has_reviewed_code_change(patch, review):
    """Match the reviewer's code classification to text actually changed by this GT."""
    paths = review.get('gt_code_paths')
    if not isinstance(paths, list) or not paths or not all(isinstance(p, str) and p for p in paths):
        return False
    result = subprocess.run(['git','apply','--numstat','-z',patch.resolve()],cwd='/',
                            capture_output=True)
    if result.returncode:
        return False
    changed = set()
    for row in result.stdout.split(b'\0'):
        if row:
            added, removed, path = row.split(b'\t', 2)
            if added.isdigit() and removed.isdigit() and int(added) + int(removed) > 0:
                changed.add(os.fsdecode(path))
    if any(is_test_path(p) and not lacks_project_code([p]) for p in changed):
        if not review.get('test_coverage_evidence'):
            return False
    return set(paths) <= changed and all(not lacks_project_code([p]) for p in paths)


def archive_materials(lead):
    slug = lead['repo']
    pr = lead['pr']
    name = slug.replace('/', '__') + '-' + pr.rsplit('/', 1)[1]
    path = H / 'historical-evidence' / (name + '.json')
    outcome, details = early_screen(lead)
    if outcome != 'qualified':
        return dict(pr=pr,status=outcome,rejected_runs=details)
    if not path.exists():
        if lead['type'] == 'multi_repair':
            check_multi(lead)
        else:
            audit([lead])
    if not path.exists():
        return dict(pr=pr, status='no_verified_pair_in_this_pass')
    hist = load(path)
    runs = {'fault': [], 'repair': []}
    swap = hist['type'] == 'swap'
    if swap:
        if not hist.get('later_green'):
            return dict(pr=pr, status='missing_reference')
        runs['partial'] = []
        later = {r['name']: r for r in hist['later_runs']}
        names = {r['id']: r['name'] for r in hist['before']}
    for a,b in hist['run_evidence']:
        pair = [('fault',a), ('partial' if swap else 'repair', b)]
        if swap:
            z = later[names[a['id']]]
            pair.append(('repair',dict(id=z['id'], path=a['path'], conclusion=z['verdict'].lower(), url=z['url'])))
        for phase,r in pair:
            runs[phase].append(dict(run_id=r['id'],workflow=r['path'],conclusion=r['conclusion'],url=r['url']))
    if any(not recent(api(f"repos/{slug}/actions/runs/{r['run_id']}").get('created_at'))
           for group in runs.values() for r in group):
        return dict(pr=pr,status='outside_window_or_missing_run')
    row = {k:hist[k] for k in ('pr','repo','stars','title','language','merged_at')}
    row.update(track=hist.get('type','multi_repair'),id=name, stable=False, difficulty='not_reviewed', fault=hist['parent'],
               repair=hist['later_green'] if swap else hist['child'], runs=runs, history=path.name)
    if swap:
        row['partial']=hist['child']
    folder=ROOT/'tasks'/name
    taskfile=folder/'task.json'
    if not taskfile.exists():
        enrich(row)
    task=load(taskfile)
    if (task['commits']['fault'],task['commits']['repair']) != (row['fault'],row['repair']):
        return dict(pr=pr,status='existing_episode_has_other_pair')
    if 'material_count' not in task:
        task=finalize(row)
    return dict(pr=pr, id=name, materialized=row)


def prepare_archive(material):
    if 'materialized' not in material:
        return material
    row = material['materialized']
    if row.get('track')=='single_candidate':
        return dict(pr=row['pr'],id=row['id'],status='paused_single_workflow')
    pr, name, slug = row['pr'], row['id'], row['repo']
    folder = ROOT/'tasks'/name
    taskfile = folder/'task.json'
    task = load(taskfile)
    from audit_patch_scope import developer_check
    applicability=developer_check(folder,slug,row['fault'])
    ground=check_reference(row)
    from replay_inventory import linux_scope
    platform_status, platform_reason = linux_scope(task,ground,fetch_missing=True)
    if platform_status!='linux':
        return dict(pr=pr,id=name,status=platform_status,reason=platform_reason)
    logged={x.get('run_id') for x in task['execution_logs'] if x['source'] in ('github_failed_job','github_run_archive') and (folder/x['file']).is_file()}
    failed={x['id'] for x in task['workflow_runs'] if x['conclusion']=='failure'}
    valid=ground['verified_passing_reference_for_selected_workflows'] and len(ground['failing_workflows_with_job_evidence'])>=2
    clean=bool(valid and ground['all_runs_inventoried'] and not any(ground[key] for key in ('additional_fault_failures','any_failure_at_reference','fault_failures_without_later_green')))
    return dict(pr=pr, id=name, track=row.get('track'), pair_changed_files=row.get('pair_changed_files'), status='historically_verified' if valid else 'archived_partial',
                developer_patch_applicability=applicability['status'], materials=sum(v == 'present' for v in coverage_with_steps(task).values()), workflows=len(ground['failing_workflows_with_job_evidence']),
                all_selected_failures_logged=failed<=logged and bool(failed), clean_reference=clean,
                task=str(taskfile.relative_to(ROOT)), reference=str((folder/'ground-truth.json').relative_to(ROOT)),
                local_stability=task['local_stability'])

def archive(lead):
    return prepare_archive(archive_materials(lead))

def publish(results):
    base=load(OUT/'combined-manifest.json')
    rows=list(csv.DictReader((OUT/'catalog.csv').open()))
    known={r['pr'].casefold() for r in rows}|{r['pr'].casefold() for r in base['supplemental_candidates']}
    known_ids={r['id'] for r in rows+base['supplemental_candidates']}
    new=[r for r in results.values() if 'task' in r and r['id'] not in known_ids]
    stable=[dict(id=r['id'],pr=r['pr'],difficulty=r['difficulty'],task='tasks/'+r['id']+'/task.json') for r in rows if r['local_stability']=='verified']
    save(FAST/'archive-results.json',results)
    if not hasattr(publish,'source_index'):
        entries={r['id']:ROOT/'tasks'/r['id']/'task.json' for r in rows}
        entries.update({r['id']:ROOT/r['materials'] for r in base['supplemental_candidates']})
        publish.source_index={key:(8 if file.name=='materials.json' else sum(v=='present' for v in coverage_with_steps(load(file)).values())) for key,file in entries.items()}
    source_counts=publish.source_index.copy()
    for r in new:
        source_counts[r['id']]=sum(v=='present' for v in coverage_with_steps(load(ROOT/r['task'])).values())
    # Historical records also have a fault-to-repair diff. Count its file headers,
    # including binary, deleted and renamed files, independently of PR metadata.
    from pr_scope import MAX_CHANGED_FILES
    if not hasattr(publish,'patch_sizes'):
        publish.patch_sizes={}
    size_eligible=set()
    for row in [*rows,*base['supplemental_candidates'],*new]:
        count=row.get('pair_changed_files')
        if count is None:
            path=(ROOT/row['materials']).parent/'developer-fix.patch' if isinstance(row.get('materials'),str) else ROOT/'tasks'/row['id']/'developer-fix.patch'
            if not path.is_file():continue
            stamp=(path.stat().st_mtime_ns,path.stat().st_size)
            previous=publish.patch_sizes.get(path)
            if previous is None or previous[0]!=stamp:
                with path.open('rb') as patch:
                    count=sum(line.startswith(b'diff --git ') for line in patch)
                publish.patch_sizes[path]=(stamp,count)
            else:count=previous[1]
        if 0<count<=MAX_CHANGED_FILES:size_eligible.add(row['id'])
    stable=[r for r in stable if r['id'] in size_eligible]
    from developer_batch import publish_batch, BATCH, TARGET
    accepted=publish_batch(size_eligible)
    reviews=load(FAST/'full-gt-review.json')
    tracks=Counter(reviews[entry['id']].get('collection_track','cross_workflow')
                   for entry in load(FAST/'developer-patch-accepted.json'))
    certified=[]
    for proof_path in (ROOT/'tasks').glob('*/minimum/proof.json'):
        folder=proof_path.parents[1]
        if folder.name not in size_eligible or source_counts.get(folder.name)!=8:
            continue
        from replay_timing import timeout_exclusion
        if timeout_exclusion(folder,load(folder/'task.json')['commits']):
            continue
        proof=load(proof_path)
        patch=proof_path.parent/'ground-truth.patch'
        review_path=folder/'final-review.json'
        if not review_path.exists():continue
        review=load(review_path)
        if (review.get('difficulty') not in QUALIFYING_DIFFICULTIES or not review.get('difficulty_evidence')
                or review.get('valid_rounds',{}).get('fault') != 3 or review.get('valid_rounds',{}).get('reference') != 3
                or (proof_path.parent/'progress.json').is_file() and (
                    (progress:=load(proof_path.parent/'progress.json')).get('status')=='excluded_simple'
                    or progress.get('test_code_eligible') and progress.get('status') in ('excluded_no_code','pending_code_review'))):
            continue
        kind = proof.get('reference_kind','minimum')
        if kind == 'developer_fallback' and not (
                proof.get('status')=='developer_fallback' and review.get('reference_kind')==kind
                and proof['patch_sha256']==proof['developer_sha256']
                and (proof.get('rejected_subsets') or proof.get('inconclusive_subsets'))):
            continue
        if not (review.get('decision')=='accepted' and review.get('reviewer') and review.get('fork_fidelity')=='confirmed'
                and review.get('patch_sha256')==proof['patch_sha256']
                and review.get('failure_aware_evidence') and review.get('actions_replay_evidence')
                and review.get('consistent') is True and review.get('new_failures')==[]):continue
        if ((kind=='minimum' and proof['status']=='verified' or kind=='developer_fallback') and proof['task']==folder.name and patch.is_file()
                and hashlib.sha256(patch.read_bytes()).hexdigest()==proof['patch_sha256']
                and gt_has_reviewed_code_change(patch,review)
                and hashlib.sha256((folder/'developer-fix.patch').read_bytes()).hexdigest()==proof['developer_sha256']):
            certified.append(dict(id=folder.name,reference_kind=kind,proof=str(proof_path.relative_to(ROOT)),patch=str(patch.relative_to(ROOT))))
    save(FAST/'collection-progress.json',dict(updated_at=datetime.now(timezone.utc).isoformat(),
        accepted_developer_patches=accepted,cross_workflow_accepted=tracks['cross_workflow'],single_workflow_high_accepted=tracks['single_workflow_high'],collection_target=TARGET,remaining_to_target=max(0,TARGET-len(certified)),
        phase='minimum_patch_batch' if BATCH.exists() else 'collect_developer_patches',
        accepted_manifest='developer-patch-accepted.json',unique_archived_prs=len(known | {r['pr'].casefold() for r in new if r.get('pr')}),archived_from_actions_pairs=sum(r.get('track')=='commit_pair' for r in new),eligible_by_pair_size=len(size_eligible),all_source_materials_with_developer_diff=sum(source_counts[k]==8 for k in size_eligible),
        eight_materials_with_verified_minimum=sum(r['reference_kind']=='minimum' for r in certified),verified_reference_total=len(certified),certified_tasks=certified,batch_archived=len(new),
        batch_verified=sum(r['status']=='historically_verified' for r in new),batch_results=dict(Counter(r['status'] for r in results.values())),
        local_stable=len(stable),reviewed_high=sum(r['difficulty']=='high' for r in stable),locally_replayable_tasks=stable))

    return size_eligible


def main(inputs, *, refresh=False, retry=False):
    known={r['pr'].casefold() for r in csv.DictReader((OUT/'catalog.csv').open())}
    known.update(r['pr'].casefold() for r in load(OUT/'combined-manifest.json')['supplemental_candidates'])
    leads={r['pr'].casefold():r for p in inputs for r in load(p) if r['pr'].casefold() not in known and r['stars']>100 and recent(r.get('merged_at'))}
    resultfile=FAST/'archive-results.json'
    results=load(resultfile) if resultfile.exists() else {}
    todo=[v for k,v in leads.items() if k not in results or results[k]['status'] in ('error','no_verified_pair_in_this_pass','platform_unverified')]
    todo.sort(key=lambda r:(r['type']!='swap',-len(r['before'])))
    from developer_batch import BATCH, run_batch
    from replay_dispatch import Queue
    workers=max(1,min(32,int(os.environ.get('CI_ARCHIVE_WORKERS',12))))
    validators=max(1,min(8,int(os.environ.get('CI_REPLAY_WORKERS',2))))
    with ThreadPoolExecutor(workers) as pool, ThreadPoolExecutor(validators) as replay, ThreadPoolExecutor(1) as refinement:
        archives={pool.submit(archive,row):row['pr'] for row in todo}
        queue=Queue(replay,retry)
        replays={}
        batch_job=None
        while True:
            ids=publish(results)
            accepted={row['id'] for row in load(FAST/'developer-patch-accepted.json')}
            if not refresh:
                replays.update(queue.dispatch(ids,accepted))
            if batch_job is None and BATCH.exists():
                batch_job=refinement.submit(run_batch)
            if not archives and not replays:
                break
            done,_=wait([*archives,*replays],return_when=FIRST_COMPLETED)
            for job in done:
                if job in replays:
                    queue.finish(replays.pop(job),job)
                    continue
                pr=archives.pop(job)
                try:
                    result=job.result()
                except Exception as exc:
                    result=dict(pr=pr,status='error',error=str(exc)[:400])
                results[pr.casefold()]=result
                print(result['status'],pr,flush=True)
        if batch_job is not None:
            batch_job.result()


if __name__=='__main__':
    from pathlib import Path
    import argparse
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('inputs',type=Path,nargs='*')
    parser.add_argument('--refresh',action='store_true',help='Recheck existing replay records without discovering or archiving new PRs')
    parser.add_argument('--drain-replays',action='store_true',help='Process the archived replay queue without discovering new PRs')
    parser.add_argument('--retry-replays',action='store_true',help='Reattempt previously dispatched, unresolved runnable cases')
    args=parser.parse_args()
    if args.refresh and args.inputs:parser.error('--refresh accepts no candidate files')
    if args.drain_replays and args.inputs:parser.error('--drain-replays accepts no candidate files')
    if args.refresh and (args.retry_replays or args.drain_replays):parser.error('--refresh only reads replay evidence')
    import fcntl
    with (FAST/'archive-dispatch.lock').open('a') as lock:
        try:
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:
            parser.exit(2,'An archive/replay coordinator is already running. Retry this input after it exits.\n')
        main([] if args.refresh or args.drain_replays else args.inputs or [FAST/'leads.json'],
             refresh=args.refresh,retry=args.retry_replays)
