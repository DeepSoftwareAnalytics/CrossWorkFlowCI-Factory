"""Complete recent candidates and append qualified records to the dated cohort."""
from concurrent.futures import ThreadPoolExecutor,as_completed
from datetime import datetime,timedelta,timezone
from collect import ROOT,load,save,select,enrich
from finish import finalize
from verify_ground_truth import check
from publish_verified import stars
from recent_window import write
from admission import apply_admission, apply_stability

def extend():
    existing={r['id'] for r in load(ROOT/'selection.json')}
    candidates=select(1000)
    cut=(datetime.now(timezone.utc)-timedelta(days=90)).isoformat()
    todo=[r for r in candidates if r['id'] not in existing and r['merged_at']>=cut]
    known=load(ROOT/'repository-stars.json')
    for slug in sorted({r['repo'] for r in todo}-known.keys()):
        name,record=stars(slug);known[name]=record
    def process(r):
        id=r['id'];folder=ROOT/'tasks'/id
        if known[r['repo']]['stargazers_count']<=100:return None
        if not (folder/'task.json').is_file():enrich(r)
        t=load(folder/'task.json')
        if 'material_count' not in t:t=finalize(r)
        g=load(folder/'ground-truth.json') if (folder/'ground-truth.json').is_file() else check(r)
        if not g['verified_passing_reference_for_selected_workflows']:
            # Retain an explicitly audited hold as a partial candidate in the inventory.
            identity=folder/'pr-run-identity.json'
            if identity.is_file() and not load(identity)['verified']:
                assert not t.get('formally_accepted') and not t['ground_truth']['verified_later_success_for_listed_workflows']
                return r
            return None
        r['stars']=known[r['repo']]['stargazers_count'];t['repository']['stars']=r['stars'];t['repository']['stars_checked_at']=known[r['repo']]['checked_at']
        t['ground_truth']=dict(file='ground-truth.json',verified_later_success_for_listed_workflows=True,job_details_corroborated=True,
                              all_initial_failed_workflows_covered=g['all_runs_inventoried'] and not g['additional_fault_failures'] and not g['fault_failures_without_later_green'],additional_workflows_failing_at_reference=g['any_failure_at_reference'])
        apply_stability(folder,t)
        t['formally_accepted']=apply_admission(folder,t);save(folder/'task.json',t)
        return r
    rows=[];errors=[]
    with ThreadPoolExecutor(8) as pool:
        futures={pool.submit(process,r):r['id'] for r in todo}
        for f in as_completed(futures):
            try:r=f.result()
            except Exception as exc:errors.append([futures[f],str(exc)]);continue
            if r:rows.append(r)
    saved=ROOT/'recent-90d'/'additional-selection.json'
    previous=load(saved) if saved.exists() else []
    # Preserve prior evidence on transient API failures; the rolling publisher rechecks eligibility.
    errored={name for name,msg in errors}
    combined={r['id']:r for r in previous if r['id'] in errored}
    combined.update({r['id']:r for r in rows})
    save(saved,sorted(combined.values(),key=lambda r:r['id']))
    save(ROOT/'recent-90d'/'additional-errors.json',errors)
    write()
if __name__=='__main__':extend()
