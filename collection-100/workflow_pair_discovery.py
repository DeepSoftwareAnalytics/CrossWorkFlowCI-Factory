"""Find multi-workflow repairs starting with actual recent failed Actions runs."""
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
import re
from urllib.parse import urlencode
from collect import ROOT, api, save
from mine_recent import recent,check
from audit import bad_step

def get_pages(url, key=None):
    sep = "&" if "?" in url else "?"
    rows=[]
    for page in range(1,11):
        data=api(url+sep+urlencode(dict(per_page=100,page=page)))
        if not data and not isinstance(data,list):
            raise RuntimeError(url)
        if key:
            data=data[key]
        rows.extend(data)
        if len(data)<100:
            break
    return rows

def dated_workflow_runs(prefix,workflow,status,lower,upper):
    """Split busy periods before paging so every matching run is reachable."""
    def runs(start,end):
        fmt=lambda d:d.strftime('%Y-%m-%dT%H:%M:%SZ')
        query=urlencode(dict(event='pull_request',status=status,created=fmt(start)+'..'+fmt(end)))
        endpoint=f'{prefix}/actions/workflows/{workflow}/runs?'+query
        first=api(endpoint+'&per_page=100&page=1')
        if not isinstance(first,dict) or 'workflow_runs' not in first:
            raise RuntimeError(f'Workflow runs unavailable for {workflow} {fmt(start)} {fmt(end)}')
        total=first['total_count']
        if total>1000:
            if start>=end:raise ValueError('Too many workflow runs in one second')
            split=start+timedelta(seconds=int((end-start).total_seconds())//2)
            return runs(start,split)+runs(split+timedelta(seconds=1),end)
        rows=list(first['workflow_runs'])
        for page in range(2,(total+99)//100+1):
            rows.extend(api(endpoint+f'&per_page=100&page={page}')['workflow_runs'])
        if len({r['id'] for r in rows})!=total:
            if start==end:
                raise ValueError(f'Incomplete GitHub run inventory for {workflow} at {fmt(start)}')
            # GitHub may return short pages for a long range even below the 1000-result cap.
            split=start+timedelta(seconds=int((end-start).total_seconds())//2)
            return runs(start,split)+runs(split+timedelta(seconds=1),end)
        return rows
    return runs(lower,upper)

def collect_project(config, *, enrich=True, output=None):
    slug, a, b=config
    prefix="repos/"+slug
    end=datetime.now(timezone.utc).replace(microsecond=0)
    start=end-timedelta(days=90)
    since=start.isoformat()
    def stream(pair):
        workflow,status=pair
        runs=dated_workflow_runs(prefix,workflow,status,start,end)
        index={}
        for r in sorted(runs,key=lambda r:r["id"]):
            if r.get("head_repository") and recent(r["created_at"]):
                index[(r["head_sha"],r["head_repository"]["id"],r["head_branch"])]=r
        return index
    with ThreadPoolExecutor(2) as pool:
        red_a,red_b=pool.map(stream,[(a,"failure"),(b,"failure")])
        red=red_a.keys() & red_b.keys()
        if red:
            green_a,green_b=pool.map(stream,[(a,"success"),(b,"success")])
        else:
            green_a,green_b={},{}
    green=green_a.keys() & green_b.keys()
    dirs={}
    prior={}
    commits={}
    gaps=[]
    def meaningful(run):
        jobs=get_pages(prefix+'/actions/runs/'+str(run['id'])+'/jobs', 'jobs')
        return any(j["conclusion"]=="failure" and any(s["conclusion"]=="failure" and not bad_step.search(s["name"]) for s in j.get("steps",[])) for j in jobs)
    for key in sorted(red):
        sha,repo_id,branch=key
        run=red_a[key]
        fixed=[k for k in green if k[1:]==key[1:] and green_a[k]["created_at"]>=run["created_at"]]
        if not fixed:
            gaps.append([sha,"no later joint success on branch"]);continue
        owner=run['head_repository']['owner']['login']
        if (owner,branch) not in prior:
            prior[owner,branch]=get_pages(prefix+'/pulls?'+urlencode(dict(state='closed',head=owner+':'+branch)))
        for pr in prior[owner,branch]:
            if not pr['merged_at'] or not recent(pr['merged_at']) or re.search(r'security|CVE-|vulnerab|exploit|bypass|denial.of.service|injection',pr['title'],re.I):continue
            from pr_scope import changed_files,size_status
            if size_status(changed_files(pr['html_url']))!='eligible':continue
            if not meaningful(run) or not meaningful(red_b[key]):
                gaps.append([sha,"no executed failing step in both workflows"]);break
            if pr['number'] not in commits:
                commits[pr['number']]=[r['sha'] for r in get_pages(prefix+'/pulls/'+str(pr['number'])+'/commits')]
            sequence=commits[pr['number']]
            if sha not in sequence:continue
            eligible=[k for k in fixed if k[0] in sequence and sequence.index(k[0])>sequence.index(sha)]
            if not eligible:continue
            end=min(eligible,key=lambda k:sequence.index(k[0]))
            def item(r):
                return dict(id=r['id'],verdict=r['conclusion'].upper(),name=r['name'],url=r['html_url'])
            repo=api(prefix)
            row=dict(repo=slug,pr=pr['html_url'],title=pr['title'],merged_at=pr['merged_at'],stars=repo['stargazers_count'],language=repo['language'],type='multi_repair',parent=sha,child=end[0],before=[item(red_a[key]),item(red_b[key])],after=[item(green_a[end]),item(green_b[end])],later_green=None)
            if row['stars']>100:
                dirs.setdefault(pr['html_url'],[]).append(row)
    path=output or ROOT/'recent-90d'/'workflow-first'/(slug.replace('/','__')+'.json')
    rows=[r for group in dirs.values() for r in group]
    save(path,dict(slug=slug,cutoff=since,workflows=[a,b],joint_failure_revisions=len(red),joint_success_revisions=len(green),materialized_leads=rows,exclusions=gaps))
    if enrich:
        for row in rows:check(row)
    print(slug,len(red),'joint-red SHAs',len(dirs),'PR leads',flush=True)
    return rows

if __name__=='__main__':
    import sys
    collect_project(tuple(sys.argv[1:]))
