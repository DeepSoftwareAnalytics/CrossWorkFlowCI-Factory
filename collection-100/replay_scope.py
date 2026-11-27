"""Read reviewed, commit-bound replay exclusions. Units use historical Actions display names."""
import hashlib
from collect import load


def all_jobs_allow_failure(config):
    jobs = config.get('jobs') if isinstance(config, dict) else None
    return bool(isinstance(jobs, dict) and jobs and all(
        isinstance(job, dict) and str(job.get('continue-on-error', '')).lower() == 'true'
        for job in jobs.values()))


def has_regression_evidence(folder, row):
    evidence = row.get('regression_evidence')
    if not isinstance(evidence, dict) or not isinstance(evidence.get('file'), str):
        return False
    try:
        path = (folder / evidence['file']).resolve()
        if not path.is_relative_to(folder.resolve()) or not path.is_file():
            return False
        data = path.read_bytes()
        return bool(data) and hashlib.sha256(data).hexdigest() == evidence.get('sha256')
    except (OSError, ValueError, RuntimeError):
        return False


def exclusions(folder, commits, *, target_faults=False):
    file = folder / 'full-ci-scope.json'
    if not file.is_file():
        return []
    policy = load(file).get('replay_exclusions', {})
    if any(policy.get(side) != commits.get(side) or not commits.get(side) for side in ('fault', 'repair')):
        return []
    units = policy.get('units', [])
    eligible_platform_siblings = set()
    if any(row.get('kind') == 'cross_platform' for row in units):
        reference = folder / 'ground-truth.json'
        ground = load(reference) if reference.is_file() else {}
        if (all(ground.get(side) == policy[side] for side in ('fault', 'repair'))
                and ground.get('all_runs_inventoried') and ground.get('failing_workflows_with_job_evidence')):
            originally_red = set(ground['failing_workflows_with_job_evidence'])
            observed = {run['path'] for run in ground['all_pr_runs']['fault']}
            originally_red.update(run['path'] for run in ground['all_pr_runs']['fault']
                                  if run['conclusion'] == 'failure')
            eligible_platform_siblings = observed - originally_red
    return [row for row in units
            if (row.get('kind') in ('external_service', 'allowed_failure', 'unrelated')
                or (row.get('kind') == 'cross_platform' and row.get('workflow') in eligible_platform_siblings
                    and not row.get('job') and not row.get('step')))
            and row.get('workflow', '').startswith('.github/workflows/')
            and row.get('reason') and row.get('fault_blob') and row.get('repair_blob')
            and (not row.get('step') or row.get('job'))
            and (row.get('kind') == 'allowed_failure' or (target_faults and row.get('kind') != 'unrelated')
                 or has_regression_evidence(folder, row))]


def excluded(units, workflow, job=None, step=None):
    return any(row['workflow'] == workflow
               and (not row.get('job') or row['job'] == job)
               and (not row.get('step') or row['step'] == step)
               for row in units)


def retained_failures(task, units):
    paths = set()
    for run in task['workflow_runs']:
        if run['phase'] != 'fault' or run['conclusion'] != 'failure':
            continue
        for job in run['jobs']:
            if job['conclusion'] == 'failure' and any(
                step['conclusion'] == 'failure' and not excluded(units, run['workflow'], job['name'], step['name'])
                for step in job.get('steps') or []
            ):
                paths.add(run['workflow'])
    return paths


def uncovered_history(ground, units):
    """A whole-workflow exclusion removes its historical failure from regression triage."""
    fields = ('additional_fault_failures', 'any_failure_at_reference', 'fault_failures_without_later_green')
    return any(not excluded(units, path) for key in fields for path in ground[key])
