"""Follow actual failure runs to same-PR red/green reversals and later jointly passing heads."""
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import re
import sys
from urllib.parse import urlencode

from collect import H, ROOT, api, save
from mine_recent import recent
from pr_identity import binding, confirmed
from workflow_pair_discovery import dated_workflow_runs, get_pages
from audit import audit

def find(slug, filenames):
    base='repos/'+slug
    info=api(base)
    assert info['stargazers_count']>100
    end=datetime.now(timezone.utc).replace(microsecond=0)
    start=end-timedelta(days=90)
    # Only failure streams are needed to identify branches where each workflow failed on different commits.
    with ThreadPoolExecutor(2) as pool:
        streams=list(pool.map(lambda w:dated_workflow_runs(base,w,'failure',start,end), filenames))
    branches=defaultdict(lambda:defaultdict(list))
    for name,rows in zip(filenames,streams):
        for run in rows:
            fork=run.get('head_repository') or {}
            if fork.get('id') and run.get('head_branch'):
                branches[(fork['id'],run['head_branch'])][name].append(run)
    candidates={key:v for key,v in branches.items() if len(v)==2 and
                len({r['head_sha'] for group in v.values() for r in group})>=2}
    targets=['.github/workflows/'+w for w in filenames]
    leads=[];reviewed=[]
    def pair_at(sha,pr):
        runs=get_pages(base+'/actions/runs?'+urlencode(dict(head_sha=sha,event='pull_request')),'workflow_runs')
        result=[]
        for path in targets:
            rows=[r for r in runs if r['path']==path and r['head_sha']==sha and binding(r,pr) in confirmed]
            outcomes={r['conclusion'] for r in rows}
            # Repeated runs with conflicting results cannot establish a clean transition.
            if len(outcomes)!=1 or not outcomes<={'success','failure'}:return None
            r=max(rows,key=lambda r:(r['run_attempt'],r['id']))
            result.append(dict(id=r['id'],url=r['html_url'],name=path,verdict=r['conclusion'].upper()))
        return result
    for (fork,branch),items in candidates.items():
        allruns=[r for group in items.values() for r in group]
        first=allruns[0]
        owner=first['head_repository']['owner']['login']
        prs=get_pages(base+'/pulls?'+urlencode(dict(state='closed',head=owner+':'+branch)))
        for pr in prs:
            if not recent(pr.get('merged_at')) or not pr.get('head',{}).get('repo') or pr['head']['repo']['id']!=fork:continue
            if re.search(r'security|CVE-|vulnerab|exploit|bypass|denial.of.service|injection',pr['title'],re.I):continue
            cs=get_pages(base+'/pulls/'+str(pr['number'])+'/commits')
            shas=[c['sha'] for c in cs]
            reds=[{r['head_sha'] for r in items[w] if r['head_sha'] in shas and binding(r,pr) in confirmed} for w in filenames]
            pairs=[]
            for c in cs:
                parents=c['parents']
                if len(parents)!=1:continue
                old=parents[0]['sha'];new=c['sha']
                if (old in reds[0] and new in reds[1]) or (old in reds[1] and new in reds[0]):pairs.append((old,new))
            if not pairs:continue
            states={}
            def snapshot(sha):
                if sha not in states:states[sha]=pair_at(sha,pr)
                return states[sha]
            for old,new in pairs:
                a,b=snapshot(old),snapshot(new)
                if not a or not b:continue
                if {(x['verdict'],y['verdict']) for x,y in zip(a,b)}!={('FAILURE','SUCCESS'),('SUCCESS','FAILURE')}:continue
                for later in shas[shas.index(new)+1:]:
                    green=snapshot(later)
                    if not green or any(r['verdict']!='SUCCESS' for r in green):continue
                    comp=api(base+'/compare/'+new+'...'+later)
                    if comp.get('status')!='ahead' or comp.get('merge_base_commit',{}).get('sha')!=new:continue
                    child=cs[shas.index(new)]
                    row=dict(repo=slug,title=pr['title'],pr=pr['html_url'],merged_at=pr['merged_at'],stars=info['stargazers_count'],
                             language=info['language'],parent=old,child=new,before=a,after=b,later_green=later,later_runs=green,
                             type='swap',message=child['commit']['message'].splitlines()[0])
                    leads.append(row)
                    name=slug.replace('/','__')+'-'+str(pr['number'])
                    if not (H/'historical-evidence'/(name+'.json')).exists():audit([row])
                    break
            reviewed.append(dict(pr=pr['html_url'],direct_pairs=len(pairs),heads_checked=len(states)))
    out=ROOT/'recent-90d/workflow-swaps'/(slug.replace('/','__')+'.json')
    save(out,dict(repository=slug,workflows=targets,start=start.isoformat(),end=end.isoformat(),failure_runs=list(map(len,streams)),
                  branches_with_distinct_failures=len(candidates),reviewed=reviewed,transitions=leads))
    print(slug,len(candidates),'branches;',len(leads),'observed swaps;',len({l['pr'] for l in leads}),'distinct PRs',flush=True)

if __name__=='__main__':find(sys.argv[1],sys.argv[2:4])
