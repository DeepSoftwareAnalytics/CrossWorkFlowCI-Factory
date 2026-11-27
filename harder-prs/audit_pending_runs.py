"""Inventory all PR workflow runs at the two commits, including cancelled jobs and additional failures."""
import argparse
from collections import defaultdict
from audit import api
from collect_episodes import HERE, load, save

def runs(repo, sha, number):
    endpoint=f'repos/{repo}/actions/runs?head_sha={sha}&event=pull_request&per_page=100'
    result=[]
    page=1
    while True:
        batch=api(endpoint+f'&page={page}')['workflow_runs']
        for r in batch:
            if r['head_sha'] != sha or (r['pull_requests'] and not any(pr['number']==number for pr in r['pull_requests'])):
                continue
            result.append({k:r[k] for k in ['id','path','html_url','conclusion','run_attempt','head_sha']})
        if len(batch)<100:
            return result
        page+=1

def inspect(episode):
    p=episode.parent
    d=load(episode)
    meta=load(p/'repository.json')
    repo=meta['full_name']
    observed={}
    for side,key in [('fault','fault'),('repair','fix')]:
        observed[side]=runs(repo,d['fail_to_pass'][key],meta['pull_request']['number'])
    outcomes={s:defaultdict(set) for s in observed}
    for side,rows in observed.items():
        for r in rows:
            outcomes[side][r['path']].add(r['conclusion'])
    archived=set(d['workflow_configurations']['fault'])
    other_failed=sorted(path for path,values in outcomes['fault'].items() if 'failure' in values and path not in archived)
    no_green=sorted(path for path in other_failed if 'success' not in outcomes['repair'][path])
    save(p/'all-pr-workflow-runs.json',dict(runs=observed,additional_failed_workflows=other_failed,
         additional_failures_without_historical_green_at_repair=no_green))
    print(d['id'], 'additional fault failures:', other_failed, 'without repair green:',no_green,flush=True)

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('names',nargs='*')
    names=parser.parse_args().names
    for ep in sorted((HERE/'pending-episodes').glob('*/episode.json')):
        if not names or ep.parent.name in names:
            inspect(ep)
