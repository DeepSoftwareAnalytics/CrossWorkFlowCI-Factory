"""Select up to 100 distinct recent PRs with original failed-run logs and verified same-branch CI references."""
from collections import Counter
import csv
from collect import ROOT,load
from workflow_status_gates import status_gates

def shortlist():
    out=ROOT/'recent-90d'
    audit={a['id']:a for a in load(out/'nearest-joint-green.json')}
    held=load(out/'causal-review.json') if (out/'causal-review.json').exists() else {}
    from verify_job_execution import main as verify_executions
    verify_executions()
    exercised={r["id"]:r for r in load(out/"job-execution-audit.json")}
    candidates=[]
    for r in csv.DictReader((out/'catalog.csv').open()):
        name=r['id'];a=audit[name]
        if name in held or r['difficulty']=='not_high' or r['all_selected_failed_runs_have_log']!='True':continue
        folder=ROOT/'tasks'/name;task=load(folder/'task.json')
        original=load(folder/'ground-truth.json')
        if not original['verified_passing_reference_for_selected_workflows']:continue
        if a['status']=='verified_nearest_observed_joint_green':
            assert a['nearest_sha']==task['commits']['repair']
            complete=bool(original['all_runs_inventoried'] and not original['additional_fault_failures'] and not original['fault_failures_without_later_green'] and not original['any_failure_at_reference'])
            ref='ground-truth.json'
        elif a['status']=='earlier_joint_green_found':
            ref='nearest-reference/ground-truth.json'
            if not (folder/ref).exists():continue
            g=load(folder/ref)
            assert g['repair']==a['nearest_sha'] and set(g['runs'])==set(a['workflow_files'])
            complete=None
        else:continue
        observed=exercised[name]
        if observed['status']!='observed_jobs_and_steps_passed' or observed['reference']!=a['nearest_sha']:continue
        gates=status_gates(folder,task)
        validations=len(set(a['workflow_files'])-set(gates))
        if validations<2:continue
        candidates.append(dict(id=name,pr=r['pr'],repo=r['repo'],language=task['repository']['language'],stars=int(r['stars']),
            workflow_files=int(r['workflows']),workflows_excluding_status_gates=validations,complete_inventory_no_extra_failures=complete,material_count=task['material_count'],
            fault=task['commits']['fault'],joint_green=a['nearest_sha'],local_stability=r['local_stability'],formally_accepted=r['formally_accepted'],
            materials=f'../tasks/{name}/task.json',reference=f'../tasks/{name}/{ref}'))
    selected=[];counts=Counter()
    while candidates and len(selected)<100:
        def priority(i):
            c=candidates[i]
            return (c['formally_accepted']=='True',c['material_count'],c['complete_inventory_no_extra_failures'] is True,-counts[c['repo']],c['workflows_excluding_status_gates'])
        row=candidates.pop(max(range(len(candidates)),key=priority))
        counts[row['repo']]+=1;selected.append(row)
    assert len({r['pr'].casefold() for r in selected})==len(selected)
    tmp=out/'review-100.csv.tmp'
    with tmp.open('w',newline='') as stream:
        w=csv.DictWriter(stream,fieldnames=selected[0]);w.writeheader();w.writerows(selected)
    tmp.replace(out/'review-100.csv')
    print(len(selected),'candidates;',len(counts),'repos;',Counter(r['material_count'] for r in selected))
if __name__=='__main__':shortlist()
