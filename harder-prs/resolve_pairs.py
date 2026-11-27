"""Resolve a shared failing Actions head to a merged PR and a later successful snapshot."""
from concurrent.futures import ThreadPoolExecutor
import json,re,sys,urllib.parse,os
from audit import api
from discover import CACHE,ROOT
from rest_pairs import PR_ADMIN
OUT=ROOT/'resolved-pairs';OUT.mkdir(exist_ok=True)
ADMIN=re.compile(r'dco|changelog|release pr|pull request size|lockdown|zizmor|safety|cla |sign.?off|approval|core team|pr validator|stale|triage|label|pr regenerate files|changesets|renovate hooks|^sanity check$|^all green$|^internal registry$|^continuous releases$|^release$',re.I)
def evaluate(arg):
 repo,group=arg;group=[r for r in group if not ADMIN.search(r['name']+' '+r['path'])]
 if len(group)<2:return
 bad=group[0]['head_sha'];slug=repo.replace('/','__')
 run=api('repos/'+repo+'/actions/runs/'+str(group[0]['id']))
 owner=((run.get('head_repository') or {}).get('owner') or {}).get('login')
 prs=group[0]['pull_requests']
 if not prs and owner:
  prs=api('repos/'+repo+'/pulls?state=closed&per_page=12&head='+urllib.parse.quote(owner+':'+run['head_branch'],safe=''))
 if not prs:
  prs=api('repos/'+repo+'/commits/'+bad+'/pulls')
 for pr in prs if isinstance(prs,list) else []:
  n=pr['number'];f=OUT/f'{slug}-{n}-{bad[:9]}.json'
  if f.exists():return
  pr=api(f'repos/{repo}/pulls/{n}')
  if not pr.get('merged_at'):continue
  commits=api(f'repos/{repo}/pulls/{n}/commits?per_page=100')
  shas=[v['sha'] for v in commits] if isinstance(commits,list) else []
  if bad in shas:try_shas=shas[shas.index(bad)+1:][:4]+[pr['head']['sha']]
  else:try_shas=[pr['head']['sha']]
  for good in dict.fromkeys(try_shas):
   if good==bad:continue
   runs=api(f'repos/{repo}/actions/runs?head_sha={good}&event=pull_request&per_page=100').get('workflow_runs',[])
   greens={r['path']:r for r in sorted(runs,key=lambda r:r['id'])}
   pairs=[(old,greens[old['path']]) for old in group if old['path'] in greens and greens[old['path']]['conclusion']=='success']
   if len(pairs)<2:continue
   diff=api(f'repos/{repo}/compare/{bad}...{good}')
   if diff.get('status')!='ahead':continue
   files=[f['filename'] for f in diff.get('files',[])]
   if not files or len(files)>80:continue
   confirmed=[]
   for old,new in pairs:
    jobs=api(f'repos/{repo}/actions/runs/{old["id"]}/jobs?per_page=100').get('jobs',[])
    fails=[{'job':j['name'],'platform':j.get('labels'),'url':j['html_url'],'steps':[s['name'] for s in j['steps'] if s['conclusion']=='failure']} for j in jobs if j['conclusion']=='failure' and any(s['conclusion']=='failure' for s in j.get('steps',[]))]
    if fails:confirmed.append({'path':old['path'],'old':old['html_url'],'new':new['html_url'],'failures':fails})
   if len(confirmed)<2:continue
   meta=api('repos/'+repo)
   if meta.get('stargazers_count',0)<=100:continue
   result=dict(repo=repo,pr=pr['html_url'],title=pr['title'],merged_at=pr['merged_at'],stars=meta['stargazers_count'],language=meta['language'],bad=bad,good=good,ahead_by=diff['ahead_by'],files=files,workflows=confirmed,stage='historical_only')
   f.write_text(json.dumps(result,indent=1)+'\n');print(repo,n,len(files),[p['path'] for p in confirmed],flush=True);return
if __name__=='__main__':
 args=[]
 for repo in sys.argv[1:]:
  f=CACHE/repo.replace('/','__')/'rest-leads.json'
  if f.exists():
   groups=json.loads(f.read_text());groups.sort(key=lambda g: -len({r['path'] for r in g if not ADMIN.search(r['name']+' '+r['path'])}))
   args.extend((repo,group) for group in groups[:int(os.environ.get('CWCI_LEADS_PER_REPO','28'))])
 with ThreadPoolExecutor(7) as pool:list(pool.map(evaluate,args))
