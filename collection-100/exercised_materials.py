"""Attach full, commit-specific failure histories and successful reruns to the published PR rows."""
import hashlib
from pathlib import Path
from collect import ROOT,load,save
from verify_job_execution import recovered_reference

def file_digest(path):
    with path.open('rb') as f:
        h=hashlib.sha256()
        for chunk in iter(lambda:f.read(1024*1024),b''):h.update(chunk)
    return h.hexdigest()

def materialize(task):
    folder=ROOT/'tasks'/task['id']
    if not task['ground_truth'].get('pr_run_identity_verified'):return None
    row=dict(id=task['id'],fault=task['commits']['fault'])
    ref=recovered_reference(row)
    if not ref:return None
    truth_path=ROOT/ref['proof']; dest=truth_path.parent
    truth=load(truth_path);history=load(dest/'failed-job-history.json')
    patch=dest/truth['developer_patch']
    assert file_digest(patch)==truth['sha256'] and truth['pr']==task['repository']['pr']
    info=dict(fault=row['fault'],repair=ref['reference'],workflow_files=ref['workflows'],
              checked_failed_jobs=ref['checked_failed_jobs'],proof=str(truth_path.relative_to(folder)),
              developer_patch=str(patch.relative_to(folder)),patch_sha256=truth['sha256'],
              failed_job_history=str((dest/'failed-job-history.json').relative_to(folder)))
    evidence=dest/'run-archives.json'
    if not evidence.exists():return info
    arcs=load(evidence)
    assert arcs['commit']==truth['repair']
    assert {(a['path'],a['run']) for a in arcs['runs']}=={(p,r['id']) for p,r in truth['runs'].items()}
    assert {(r['commit'],r['path'],r['run']) for r in arcs['failures']}=={(r['commit'],r['workflow'],r['id']) for r in history}
    counts={}
    for group in ('runs','failures'):
        archived=0
        for row in arcs[group]:
            rec=row['logs']
            assert rec['run_id']==row['run']
            if rec['status']=='archived':
                assert file_digest(dest/rec['file'])==rec['sha256']
                archived+=1
        counts[group]=dict(archived=archived,observed=len(arcs[group]))
    info.update(archives=str(evidence.relative_to(folder)),archive_counts=counts)
    return info
