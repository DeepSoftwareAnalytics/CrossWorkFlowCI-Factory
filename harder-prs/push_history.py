"""Find additional PR-head transitions where CI uses a push trigger on a contributor branch."""
from collections import Counter
import gzip
import json
from pathlib import Path
from portable_history import original
from collect_episodes import HERE,save
import discover

def checks(commit):
    runs={}
    for suite in commit['checkSuites']['nodes']:
        run=suite.get('workflowRun')
        if not run or run['event'] not in ('push','pull_request') or not run.get('workflow'):
            continue
        wf=run['workflow']
        if discover.EXCLUDE.search(wf['name']):
            continue
        key=(wf['databaseId'],run['event'])
        identifier=int(run['url'].rsplit('/',1)[1])
        if key not in runs or identifier>runs[key]['id']:
            runs[key]=dict(id=identifier,event=run['event'],name=wf['name'],workflow_id=key[0],url=run['url'],outcome=suite['conclusion'])
    return runs

def transitions(page):
    for pr in page['pullRequests']['nodes']:
        if not pr.get('mergedAt') or pr['mergedAt']<'2026-08-28':continue
        chain={r['commit']['oid']:r['commit'] for r in pr['commits']['nodes']}
        states={sha:checks(c) for sha,c in chain.items()}
        for tip in reversed(list(chain)):
            right=states[tip]
            if len({k[0] for k,v in right.items() if v['outcome']=='SUCCESS'})<2:continue
            head=tip
            for distance in range(1,len(chain)):
                parents=chain[head]['parents']['nodes']
                if len(parents)!=1 or parents[0]['oid'] not in chain:break
                head=parents[0]['oid']; left=states[head]
                changed=[k for k in left.keys()&right.keys() if left[k]['outcome']=='FAILURE' and right[k]['outcome']=='SUCCESS']
                if len({k[0] for k in changed})<2 or not any(k[1]=='push' for k in changed):continue
                yield dict(pr=pr['url'],repo='/'.join(pr['url'].split('/')[3:5]),merged_at=pr['mergedAt'],title=pr['title'],
                           stars=page['stargazerCount'],language=(page.get('primaryLanguage') or {}).get('name'),parent=head,child=tip,
                           message=chain[tip]['messageHeadline'],distance=distance,
                           paired_runs=[[left[k],right[k]] for k in sorted(changed)])

def main():
    best={};seen=set()
    for directory in (original,original/'portable-history'):
        for file in directory.glob('*/*.json.gz'):
            if file.resolve() in seen:continue
            seen.add(file.resolve())
            for r in transitions(json.loads(gzip.decompress(file.read_bytes()))):
                n=len({pair[0]['workflow_id'] for pair in r['paired_runs']})
                quality=(n,-r['distance'])
                if r['pr'] not in best or quality>best[r['pr']][0]:best[r['pr']]=(quality,r)
    rows=[entry[1] for entry in best.values()]
    save(HERE/'push-history-leads.json',rows)
    print(len(rows),Counter(r['repo'] for r in rows).most_common(30),flush=True)
if __name__=='__main__':main()
