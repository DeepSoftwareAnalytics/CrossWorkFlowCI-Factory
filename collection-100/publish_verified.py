"""Publish the selected PRs with dated GitHub star counts and independently checked reference outcomes."""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime,timezone
import csv,json,subprocess,sys
from collect import ROOT,load,save
from finish import publish
from repair_difficulty import QUALIFYING_DIFFICULTIES
from admission import apply_admission, apply_stability

def stars(slug):
    result=subprocess.check_output(['gh','api','repos/'+slug,'--jq','{id,full_name,html_url,stargazers_count}'],text=True,timeout=45)
    r=json.loads(result)
    assert isinstance(r['id'],int) and isinstance(r['stargazers_count'],int)
    if r['full_name'].casefold()!=slug.casefold():
        canonical_id=subprocess.check_output(['gh','api','repos/'+r['full_name'],'--jq','.id'],text=True,timeout=45)
        assert int(canonical_id)==r['id'],(slug,r['full_name'])
        r['requested_repository_name']=slug
    return slug,dict(r,checked_at=datetime.now(timezone.utc).isoformat(),api='https://api.github.com/repos/'+slug)

def release():
    rows=load(ROOT/'selection.json');alt=load(ROOT/'alternate-selection.json')
    replacement=next(r for r in alt if r['id']=='scala__scala3-27428')
    # The runs for id-tagging-schema 3170 belong to a different pull request.
    rows=[replacement if r['id']=='openstreetmap__id-tagging-schema-3170' else r for r in rows]
    assert len(rows)==len({r['pr'].casefold() for r in rows})==100
    repos=sorted({r['repo'] for r in rows})
    with ThreadPoolExecutor(6) as pool:stars_by_repo=dict(pool.map(stars,repos))
    save(ROOT/'repository-stars.json',stars_by_repo)
    low=[s for s in repos if stars_by_repo[s]['stargazers_count']<=100]
    if low:raise ValueError(('ineligible repositories',low))
    data=[];refs=[];formal=[]
    for r in rows:
        folder=ROOT/'tasks'/r['id'];d=load(folder/'task.json');g=load(folder/'ground-truth.json')
        snapshot=stars_by_repo[r['repo']];r.setdefault('stars_at_discovery',r['stars']);r['stars']=snapshot['stargazers_count']
        repo=d['repository'];repo.setdefault('stars_at_discovery',repo['stars']);repo['stars']=r['stars'];repo['stars_checked_at']=snapshot['checked_at'];repo['stars_source']=snapshot['api']
        states=g['states'];p=states['repair'];f=states['fault'];paths=set(p)
        same_pr=bool(g['pr_merged'] and g['repair_in_pr_commits'] and (g['fault_in_pr_commits'] or g['force_push_proof']))
        order=bool(g['ancestral'] or g['force_push_proof'])
        endpoint=bool(len(paths)>=2 and paths==set(f) and same_pr and order and any(v['conclusion']=='failure' for v in f.values()) and all(v['head_and_pr_match'] for v in f.values()) and all(v['conclusion']=='success' and v['head_and_pr_match'] for v in p.values()))
        assert endpoint,(r['id'],'unverified fail-to-pass pair')
        failed={k for side in ['fault','partial'] for k,v in states.get(side,{}).items() if v['conclusion']=='failure' and v['head_and_pr_match']}
        allredcovered=g['all_runs_inventoried'] and not g['additional_fault_failures'] and not g['fault_failures_without_later_green']
        if apply_stability(folder,d):
            r.update(stable=True,difficulty=d['difficulty'])
        if apply_admission(folder,d):
            r.update(stable=True,difficulty=d['difficulty'])
        accepted=bool(r['stable'] and r['difficulty'] in QUALIFYING_DIFFICULTIES and endpoint and len(failed)>=2 and allredcovered and not g['any_failure_at_reference'])
        d['ground_truth']=dict(file='ground-truth.json',verified_later_success_for_listed_workflows=endpoint,job_details_corroborated=g['verified_passing_reference_for_selected_workflows'],all_initial_failed_workflows_covered=allredcovered,additional_workflows_failing_at_reference=g['any_failure_at_reference'])
        d['formally_accepted']=accepted;save(folder/'task.json',d);data.append(d)
        rec=dict(id=r['id'],repo=r['repo'],language=r['language'],stars=r['stars'],pr=r['pr'],sha_fail=r['fault'],sha_success=r['repair'],n_workflows=len(paths),historically_failed_paths=len(failed),all_initial_failures_covered=allredcovered,local_stability=d['local_stability'],difficulty=d['difficulty'],formal=accepted,proof='tasks/'+r['id']+'/ground-truth.json')
        refs.append(rec)
        if accepted:formal.append(rec)
    save(ROOT/'selection.json',rows);publish(rows,data)
    summary=load(ROOT/'summary.json');summary.update(stars_rule='>100',stars_audit='repository-stars.json',historical_reference_pass=len(refs),formal_verified=len(formal),formal_repositories=len({r['repo'] for r in formal}),formal_languages=sorted({r['language'] for r in formal}),three_or_more_historically_failed_paths=sum(r['historically_failed_paths']>=3 for r in refs))
    save(ROOT/'summary.json',summary)
    for name,items in [('ground-truth.csv',refs),('accepted.csv',formal)]:
        with (ROOT/name).open('w',newline='') as out:
            w=csv.DictWriter(out,fieldnames=list(refs[0]));w.writeheader();w.writerows(items)
    print(json.dumps(summary,ensure_ascii=False),flush=True)
if __name__=='__main__':release()
