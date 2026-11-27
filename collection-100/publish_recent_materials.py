"""Index all eight material categories and the scope of every current CI reference."""
import csv
import json
from collections import Counter
from collect import ROOT,load,save
from admission import apply_admission, apply_stability
from exercised_materials import materialize

def publish():
    out=ROOT/'recent-90d'
    audit={r['id']:r for r in load(out/'nearest-joint-green.json')}
    reviews=load(out/'causal-review.json')
    rows=list(csv.DictReader((out/'catalog.csv').open()))
    hist=Counter()
    extended={}
    with (out/'tasks.jsonl.tmp').open('w') as f:
        for r in rows:
            name=r['id'];folder=ROOT/'tasks'/name;t=load(folder/'task.json')
            identity_file=folder/'pr-run-identity.json'
            if identity_file.exists():
                identity=load(identity_file)
                t['pr_run_identity']=identity_file.name
                t['ground_truth']['pr_run_identity_verified']=identity['verified']
                if not identity['verified']:
                    assert not t.get('formally_accepted')
                    t['ground_truth']['verified_later_success_for_listed_workflows']=False
                    t['ground_truth']['job_details_corroborated']=False
                r['ground_truth']=str(t['ground_truth']['verified_later_success_for_listed_workflows'])
            stable=apply_stability(folder,t)
            if apply_admission(folder,t) or stable or identity_file.exists():save(folder/'task.json',t)
            r.update(local_stability=t['local_stability'],difficulty=t['difficulty'],formally_accepted=str(t['formally_accepted']))
            count=sum(v=='present' for v in t['coverage'].values())
            assert count==t['material_count']
            hist[count]+=1
            check=audit[name]
            nearest_file=folder/'nearest-reference/ground-truth.json'
            alternate=None
            if check['status']=='earlier_joint_green_found' and nearest_file.exists():
                proof=load(nearest_file)
                assert proof['repair']==check['nearest_sha'] and set(proof['runs'])==set(check['workflow_files'])
                alternate=str(nearest_file.relative_to(folder))

            bundle=dict(id=name,pr=r['pr'],material_root='../tasks/'+name+'/',materials=t,
                        reference_check=dict(status=check['status'],nearest_observed_sha=check.get('nearest_sha'),archived_patch_target=t['commits']['repair'],earlier_reference_file=alternate),
                        causal_review=reviews.get(name))
            local_reports=[f for f in ('partial-causal-review.json','doctest-and-unit-review.json') if (folder/f).is_file()]
            if local_reports:
                assert all(load(folder/f)['task']==name for f in local_reports)
                bundle['local_causal_evidence']=local_reports
            reference=materialize(t)
            if reference:
                bundle['reference_check']['full_history_exercised_reference']=reference
                extended[name]=reference
            print(json.dumps(bundle,ensure_ascii=False),file=f)
    (out/'tasks.jsonl.tmp').replace(out/'tasks.jsonl')
    save(out/'exercised-materials.json',extended)
    for filename,items in [('catalog.csv',rows),('high-difficulty-accepted.csv',[r for r in rows if r['formally_accepted']=='True'])]:
        path=out/filename;tmp=path.with_suffix('.csv.tmp')
        with tmp.open('w',newline='') as stream:
            writer=csv.DictWriter(stream,fieldnames=rows[0]);writer.writeheader();writer.writerows(items)
        tmp.replace(path)
    summary=load(out/'summary.json')
    summary['with_verified_reference']=sum(r['ground_truth']=='True' for r in rows)
    summary['local_stable']=sum(r['local_stability']=='verified' for r in rows)
    summary['formal']=sum(r['formally_accepted']=='True' for r in rows)
    summary['material_count_distribution']=hist
    summary['same_branch_confirmed']=sum(r['status'] in ('verified_nearest_observed_joint_green','earlier_joint_green_found') for r in audit.values())
    summary['with_fault_log_and_same_branch_reference']=sum(r['all_selected_failed_runs_have_log']=='True' and audit[r['id']]['status'] in ('verified_nearest_observed_joint_green','earlier_joint_green_found') for r in rows)
    save(out/'summary.json',summary)
    from full_episode_index import publish as publish_full_episode_index
    publish_full_episode_index()
    print(hist)
if __name__=='__main__':publish()
