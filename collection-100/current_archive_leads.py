"""Feed locally archived high-priority pairs through the same history and whole-repository checks."""
from collections import defaultdict
from datetime import datetime,timezone
from collect import ROOT,load,save
from audit import cached
from current_difficulty import main as rank
from current_review import OUT

def cached_binding(task, targets):
    """Recover an omitted fork ID from bound historical run details without a request."""
    repo=task['repository']['repo']
    refs=set()
    observed=defaultdict(set)
    evidence=[]
    for run in task['workflow_runs']:
        if run['workflow'] not in targets:
            continue
        side=run['phase']
        raw=cached(f"repos/{repo}/actions/runs/{run['id']}")
        if not raw or (raw.get('id'),raw.get('head_sha'),raw.get('path')) != (
                run['id'],task['commits'][side],run['workflow']):
            return None
        head=(raw.get('head_repository') or {}).get('id')
        branch=raw.get('head_branch')
        if not head or not branch:
            return None
        refs.add((head,branch))
        observed[side].add(run['workflow'])
        evidence.append(run['id'])
    if len(refs)!=1 or any(observed[side]!=targets for side in ('fault','repair')):
        return None
    (head,branch),=refs
    return head,branch,sorted(evidence)

def collect():
    rank()
    index=load(OUT/'difficulty-shortlist.json')
    leads={}
    for r in index:
        if r['stage']!='candidate_for_image_preflight':continue
        p=ROOT/'tasks'/r['id'];t=load(p/'task.json');identity=p/'pr-run-identity.json'
        binding=load(identity) if identity.exists() else {}
        if binding.get('verified') is False:
            continue
        repo=t['repository'];head=repo.get('head_repository_id') or binding.get('expected_fork')
        branch=repo.get('head_branch') or binding.get('expected_branch')
        targets={x['workflow'] for x in r['target_workflows']}
        evidence=[]
        if not head or not branch:
            ref=cached_binding(t, targets)
            if not ref or (head and ref[0]!=head) or (branch and ref[1]!=branch):
                continue
            head,branch,evidence=ref
        by=defaultdict(list)
        for run in t['workflow_runs']:
            if run['workflow'] not in targets:continue
            by[run['phase']].append(dict(id=run['id'],path=run['workflow'],verdict=str(run['conclusion']).upper(),url=run['url']))
        if len({x['path'] for x in by['fault'] if x['verdict']=='FAILURE'})<2:continue
        key=r['repository'],r['fault'],r['success']
        leads[key]=dict(repo=r['repository'],parent=r['fault'],child=r['success'],head_branch=branch,head_repository_id=head,pr=repo.get('pr'),before=by['fault'],after=by['repair'],source='archived_difficulty_preflight',cached_binding_run_ids=evidence)
    save(OUT/'local-leads.json',list(leads.values()))
    print('local archived pairs with bound refs:',len(leads))
if __name__=='__main__':collect()
