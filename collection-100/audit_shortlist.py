"""Verify every priority row against its material files, historical JSON, original logs and candidate patch digest."""
import csv
import hashlib
from pathlib import Path
from collect import ROOT,load,save

def audit():
    out=ROOT/'recent-90d';rows=list(csv.DictReader((out/'review-100.csv').open()))
    tested={r["id"]:r for r in load(out/"job-execution-audit.json")}
    checked=[]
    for row in rows:
        f=out/row['materials'];p=f.parent;t=load(f);ref=load(out/row['reference'])
        execution=tested[row['id']]
        assert execution['status']=='observed_jobs_and_steps_passed' and execution['reference']==row['joint_green']
        assert all(j['status']=='executed' for j in execution['job_results'])
        sha=row['joint_green'];alt='runs' in ref and 'states' not in ref
        assert ref['fault']==row['fault'] and ref['repair']==sha and t['repository']['pr']==row['pr'] and int(row['stars'])>100
        assert set(t['coverage'])=={'repository','workflows','commits','developer_patch','execution_logs','jobs_steps','execution_counts','failure_classification'}
        assert int(row['material_count'])==sum(v=='present' for v in t['coverage'].values())
        bad={r['id'] for r in t['workflow_runs'] if r['phase']=='fault' and r['conclusion']=='failure'}
        logged={l.get('run_id') for l in t['execution_logs'] if l['source'] in ('github_failed_job','github_run_archive') and (p/l['file']).is_file() and (p/l['file']).stat().st_size>32}
        assert bad and bad<=logged
        if alt:
            wf=ref['runs'];base=(out/row['reference']).parent
            assert all((base/v['workflow']).is_file() and any(j['conclusion']=='success' and any(s['conclusion']=='success' for s in j['steps']) for j in v['jobs']) for v in wf.values())
            patch=base/ref['developer_patch'];digest=ref['sha256']
        else:
            wf=ref['states']['repair']
            assert ref['verified_passing_reference_for_selected_workflows'] and all(v['conclusion']=='success' and v['executed_green_jobs']>0 for v in wf.values())
            assert all((p/y).is_file() for y in t['workflows']['repair'].values())
            patch=p/'developer-fix.patch';digest=t['developer_patch']['sha256']
        from workflow_status_gates import status_gates
        gates=status_gates(p,t)
        validations=len(set(wf)-set(gates))
        assert validations==int(row['workflows_excluding_status_gates']) and validations>=2
        assert len(wf)==int(row['workflow_files'])>=2
        assert all((p/y).is_file() for y in t['workflows']['fault'].values())
        raw=patch.read_bytes()
        assert b'diff --git ' in raw and hashlib.sha256(raw).hexdigest()==digest
        checked.append(dict(id=row['id'],fault=row['fault'],joint_green=sha,patch=str(patch.resolve().relative_to(ROOT)),sha256=digest,workflow_files=len(wf),status_only_workflows=gates,workflows_excluding_status_gates=validations,failed_runs_with_original_logs=len(bad),previously_failed_jobs_now_executed=len(execution['job_results']),material_count=int(row['material_count'])))
    assert len({r['id'] for r in checked})==len(rows)
    save(out/'review-evidence-audit.json',checked)
    print('Rows checked:',len(checked),'eight material categories:',sum(r['material_count']==8 for r in checked))
if __name__=='__main__':audit()
