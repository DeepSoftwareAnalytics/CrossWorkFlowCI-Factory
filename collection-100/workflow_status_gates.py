"""Identify workflows whose only action reports the status of other jobs."""
from pathlib import Path
import yaml

GATES={'wechuli/allcheckspassed','upsidr/merge-gatekeeper'}
def status_only(path):
    # Avoid parsing large unrelated workflows.
    raw=Path(path).read_bytes()
    if not any(g.encode() in raw.lower() for g in GATES):return False
    try:
        jobs=yaml.safe_load(raw)['jobs']
        groups=[job['steps'] for job in jobs.values()]
        return bool(groups) and all(steps and all(
            'run' not in step and step.get('uses','').lower().partition('@')[0] in GATES
            for step in steps) for steps in groups)
    except (KeyError,AttributeError,TypeError,yaml.YAMLError):
        return False
def status_gates(folder,task):
    return sorted(name for name,path in task['workflows']['fault'].items() if status_only(folder/path))
