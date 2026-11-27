"""Check cheap Actions job evidence before fetching logs, patches or replay images."""
from collect import api
from audit import bad_step
from mine_recent import recent
from pr_identity import binding, confirmed

def executed_job(base, run, state):
    endpoint = f"{base}/actions/runs/{run['id']}/jobs?per_page=100"
    page = 1
    while True:
        data = api(endpoint if page == 1 else endpoint + f'&page={page}')
        if 'jobs' not in data:
            raise RuntimeError('GitHub jobs unavailable for ' + str(run['id']))
        if data['total_count'] == 0:
            return 'zero_jobs'
        for job in data['jobs']:
            for step in job.get('steps') or []:
                if job['conclusion'] == step['conclusion'] == state:
                    if state == 'success' or not bad_step.search(step['name']):
                        return 'executed'
        if page * 100 >= data['total_count']:
            return 'no_executed_' + state + '_step'
        if not data['jobs']:
            raise RuntimeError('Incomplete jobs page for ' + str(run['id']))
        page += 1

def early_screen(lead):
    if lead.get('type')=='single_candidate':
        return 'paused_single_workflow', []
    base = 'repos/' + lead['repo']
    from pr_scope import changed_files,size_status
    size=changed_files(lead['pr'])
    if size is None:raise RuntimeError('Merged PR file count unavailable')
    if size_status(size)=='over_limit':return 'pr_exceeds_file_limit', [dict(changed_files=size)]
    partial = lead['type'] == 'swap'
    rounds = [('fault', lead['parent'], lead['before'])]
    if partial:
        rounds.append(('partial', lead['child'], lead['after']))
    final_sha = lead.get('later_green') if partial else lead['child']
    final_runs = lead.get('later_runs') if partial else lead['after']
    if not final_sha or not final_runs or final_sha == lead['parent']:
        return 'missing_later_reference', []
    from commit_pairs import comparison
    from repair_difficulty import comparison_lacks_project_code, known_simple, simple_comparison
    if reason := known_simple(lead['parent'], final_sha):
        return 'excluded_simple', [reason]
    compare = comparison(lead['repo'], lead['parent'], final_sha)
    if comparison_lacks_project_code(compare.get('files', [])):
        return 'excluded_no_code', [f['filename'] for f in compare['files']]
    simple = compare.get('simple_reason') or simple_comparison(compare.get('files', []))
    if simple:
        return 'excluded_simple', [simple]
    rejected = []
    failures = {}
    failed_sides = set()
    examined = []
    for phase,sha,runs in rounds:
        for item in runs:
            if item['verdict'] != 'FAILURE':
                continue
            endpoint = f"{base}/actions/runs/{item['id']}"
            run = api(endpoint)
            if 'id' not in run:
                raise RuntimeError('GitHub run unavailable: ' + endpoint)
            if not recent(run['created_at']):
                rejected.append([item['id'],'outside_window'])
                continue
            if (run['head_sha'], run['event'], run['conclusion']) != (sha,'pull_request','failure'):
                rejected.append([item['id'],'run_mismatch'])
                continue
            result = executed_job(base,run,'failure')
            if result != 'executed':
                rejected.append([item['id'],result])
                continue
            failures[run['path']] = max(failures.get(run['path'],''),run['created_at'])
            failed_sides.add(phase)
            examined.append(run)
    if 'fault' not in failed_sides or len(failures) < 2:
        return 'insufficient_executed_failures', rejected
    pr = api(base+'/pulls/'+lead['pr'].rsplit('/',1)[1])
    if 'number' not in pr:
        raise RuntimeError('Missing PR metadata')
    if not pr.get('merged_at') or any(binding(run,pr) not in confirmed for run in examined):
        return 'pr_identity_unconfirmed', rejected
    green = set()
    for item in final_runs:
        if item['verdict'] != 'SUCCESS':
            continue
        run = api(f"{base}/actions/runs/{item['id']}")
        if 'id' not in run:
            raise RuntimeError('Missing later run')
        path = run['path']
        if path not in failures or run['head_sha'] != final_sha or run['conclusion'] != 'success':
            continue
        if recent(run['created_at']) and run['created_at'] >= failures[path] and binding(run,pr) in confirmed:
            if executed_job(base,run,'success') == 'executed':
                green.add(path)
    if green != failures.keys():
        return 'missing_executed_joint_green', rejected
    return 'qualified', rejected

def coverage_with_steps(task):
    coverage = task['coverage'].copy()
    failed = {run['id'] for run in task['workflow_runs'] if run['conclusion']=='failure'}
    documented = {run['id'] for run in task['workflow_runs'] if any(
        step.get('conclusion')=='failure' and step.get('name')
        for job in run['jobs'] if job['conclusion']=='failure' for step in job.get('steps') or [])}
    if failed and failed <= documented:
        coverage['failure_classification'] = 'present'
    return coverage
