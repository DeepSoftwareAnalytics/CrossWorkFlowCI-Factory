"""Inventory the selected reference's other PR workflows as potential regression checks."""
import csv
from collections import Counter,defaultdict
from collect import ROOT,load,save

def build():
    out=ROOT/'recent-90d'
    audit=[]
    for row in csv.DictReader((out/'catalog.csv').open()):
        folder=ROOT/'tasks'/row['id']
        t=load(folder/'task.json');g=load(folder/'ground-truth.json')
        primary=set(t['workflows']['repair'])
        refs=defaultdict(list)
        for run in g['all_pr_runs']['repair']:
            refs[run['path']].append(dict(id=run['id'],conclusion=run['conclusion'],url=run['html_url']))
        fault_paths={r['path'] for r in g['all_pr_runs']['fault']}
        missing=sorted(fault_paths-refs.keys())
        mixed=sorted(path for path,runs in refs.items() if {r['conclusion'] for r in runs}!={'success'})
        absent=sorted(primary-refs.keys())
        identity=load(folder/'pr-run-identity.json')['verified'] if (folder/'pr-run-identity.json').exists() else False
        eligible=bool(identity and g['verified_passing_reference_for_selected_workflows'] and g['all_runs_inventoried'] and refs and not (missing or absent or mixed))
        audit.append(dict(id=row['id'],reference=g['repair'],all_observed_workflows_green=eligible,
                          selected=sorted(primary),other_reference_workflows=sorted(refs.keys()-primary),
                          seen_only_on_fault=missing,missing_selected=absent,non_success_or_mixed=mixed,
                          recorded_reference_runs=refs))
    summary=dict(standard_entries=len(audit),all_observed_workflows_green=sum(v['all_observed_workflows_green'] for v in audit),
                 with_extra_reference_workflows=sum(bool(v['other_reference_workflows']) for v in audit),
                 all_green_with_extra_workflows=sum(v['all_observed_workflows_green'] and bool(v['other_reference_workflows']) for v in audit),
                 source='Original indexed repair SHA. Includes independently triggered PR workflows outside the selected failing set. Job execution and local coverage require separate checks.')
    save(out/'reference-workflow-scope.json',dict(summary=summary,records=audit))
    print(summary,flush=True)
if __name__=='__main__':build()
