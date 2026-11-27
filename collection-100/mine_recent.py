"""Verify recent high-impact public PR leads against real workflow runs and failed job steps."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime,timezone,timedelta
from collections import defaultdict,deque
import re,itertools
from collect import H,ROOT,load,save,api
from audit import bad_step
def recent(date):
    now=datetime.now(timezone.utc)
    return bool(date and now-timedelta(days=90)<=datetime.fromisoformat(date.replace('Z','+00:00'))<=now)
def check(r):
    if r.get('type')=='single_candidate':return
    from pr_scope import changed_files,size_status
    if size_status(changed_files(r['pr']))!='eligible':return
    slug=r['repo'];id=slug.replace('/','__')+'-'+r['pr'].rsplit('/',1)[1];base='repos/'+slug
    output=H/'historical-evidence'/(id+'.json')
    if output.exists():return
    pairs=[];seen=set()
    for a,b in zip(r['before'],r['after']):
        if a['verdict']!='FAILURE' or b['verdict']!='SUCCESS':continue
        side=[]
        for x,sha in [(a,r['parent']),(b,r['child'])]:
            obj=api(base+'/actions/runs/'+str(x['id']))
            if not obj or not recent(obj.get('created_at')) or obj.get('head_sha')!=sha or obj.get('event')!='pull_request' or obj.get('conclusion')!=x['verdict'].lower() or (obj['pull_requests'] and not any(str(q['number'])==r['pr'].rsplit('/',1)[1] for q in obj['pull_requests'])):break
            path=obj['path']
            if path in seen or re.search(r'(label|pr-title|[Cc][Ll][Aa]|automerge|codeql|security|spellcheck)',path):break
            js=api(base+'/actions/runs/'+str(x['id'])+'/jobs?per_page=100')
            if not js or not js.get('jobs'):break
            bad=[]
            if x==a:
                for j in js['jobs']:
                    steps=[s['name'] for s in j.get('steps',[]) if s['conclusion']=='failure' and not bad_step.search(s['name'])]
                    if j['conclusion']=='failure' and steps:bad.append(dict(name=j['name'],url=j['html_url'],labels=j['labels'],steps=steps))
                if not bad:break
            elif not any(j['conclusion']=='success' for j in js['jobs']):break
            side.append(dict(id=x['id'],sha=sha,path=path,conclusion=obj['conclusion'],url=obj['html_url'],failed_jobs=bad))
        if len(side)==2 and side[0]['path']==side[1]['path']:
            pairs.append(side);seen.add(side[0]['path'])
    if len(pairs)<2:return
    comp=api(base+'/compare/'+r['parent']+'...'+r['child'])
    if comp.get('status')!='ahead' or not comp.get('files'):return
    files=[{k:v[k] for k in ['filename','additions','deletions','status']} for v in comp['files']]
    for x in files:x['path']=x.pop('filename')
    if not any(not re.search(r'(\.md$|\.rst$|changelog|\.txt$)',x['path'],re.I) for x in files):return
    save(output,dict(r,type=r.get('type','multi_repair'),message=comp['commits'][-1]['commit']['message'].splitlines()[0],files=files,run_evidence=pairs,status='historical_candidate_only',later_green=None))
    print('new',id,len(pairs),flush=True)
def main(start=0,limit=100):
    leads={};queues=defaultdict(deque)
    for path in [H/'multicommit-leads.json',H/'cached-transitions.json']:
        for r in load(path):
            if not recent(r.get('merged_at')) or r['stars']<=100 or r.get('type','multi_repair')!='multi_repair' or len(r['before'])<2:continue
            if re.search(r'vuln|security|CVE-|bypass|injection|exploit|arbitrary code execution|denial.of.service',r['title'],re.I):continue
            if (H/'historical-evidence'/(r['repo'].replace('/','__')+'-'+r['pr'].rsplit('/',1)[1]+'.json')).exists():continue
            if 'parent' not in r:r=dict(r,parent=r['bad'],child=r['fix'])
            if r['pr'] not in leads or len(r['before'])>len(leads[r['pr']]['before']):leads[r['pr']]=r
    for r in sorted(leads.values(),key=lambda r:(len(r['before'])>=3,r['merged_at']),reverse=True):queues[r['repo']].append(r)
    ranked=[]
    while any(queues.values()):
        for q in queues.values():
            if q:ranked.append(q.popleft())
    with ThreadPoolExecutor(6) as pool:list(pool.map(check,ranked[start:start+limit]))
if __name__=='__main__':
    import argparse
    a=argparse.ArgumentParser(description=__doc__);a.add_argument('--start',type=int,default=0);a.add_argument('--limit',type=int,default=100)
    opts=a.parse_args();main(opts.start,opts.limit)
