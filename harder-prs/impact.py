"""Rank related merged PRs by confirmed, independent technical workflow transitions."""
import json,csv,re
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from audit import api
from discover import ROOT,EXCLUDE
D=ROOT/'impact-evidence';D.mkdir(exist_ok=True)
ADMIN=re.compile(r'pr.validation|pull.request.validation|dco|signed|zizmor|trufflehog|code scanning|security analysis|cve.scan|vulncheck|dependabot|all.green|dependency review|release drafter|release.for.testing|automated.fix|^.*pr.title|validate pr|sanity check',re.I)
BAD_STEP=re.compile(r'^set up job|^complete job|validate (pr |label|description)|sign.?off|upload.artifact|^post |report trivy|label.pr|wait for|require.*approval|^notify|^checkout|^check out|github.token',re.I)
def summarize(x):
 repo=x['repo'];n=x['pr'].split('/')[-1];dest=D/(repo.replace('/','__')+'-'+n+'.json')
 if dest.exists():return
 vals=[]
 for rev in ('parent','child'):
  runs=api('repos/'+repo+'/actions/runs?head_sha='+x[rev]+'&event=pull_request&per_page=100').get('workflow_runs',[])
  vals.append({r['path']:r for r in sorted(runs,key=lambda z:z['id']) if r['head_sha']==x[rev] and r['status']=='completed' and not EXCLUDE.search(r.get('name') or '') and not ADMIN.search((r.get('name') or '')+' '+r['path'])})
 paths=[]
 for path in vals[0].keys()&vals[1].keys():
  a,b=vals[0][path],vals[1][path]
  if {a['conclusion'],b['conclusion']}!={'failure','success'}:continue
  fail=a if a['conclusion']=='failure' else b
  jobs=api('repos/'+repo+'/actions/runs/'+str(fail['id'])+'/jobs?per_page=100').get('jobs',[])
  steps=[{'job':j['name'],'url':j['html_url'],'labels':j.get('labels',[]),'failed_steps':ss} for j in jobs if j['conclusion']=='failure' and (ss:=[s['name'] for s in j.get('steps',[]) if s['conclusion']=='failure' and not BAD_STEP.search(s['name'])])]
  if steps:paths.append(dict(file=path,parent=a['conclusion'],child=b['conclusion'],parent_run=a['html_url'],child_run=b['html_url'],failed_jobs=steps))
 if len(paths)<3:return
 dest.write_text(json.dumps(dict(repo=repo,pr=x['pr'],title=x['title'],parent=x['parent'],child=x['child'],stars=x['stars'],language=x['language'],workflows=sorted(paths,key=lambda v:v['file']),files=x['files'],stage='upstream_verified_only'),indent=1)+'\n')
if __name__=='__main__':
 candidates=[json.loads(f.read_text()) for f in (ROOT/'historical-evidence').glob('*.json')]
 candidates.sort(key=lambda x:-len(x['run_evidence']))
 with ThreadPoolExecutor(5) as pool:list(pool.map(summarize,candidates[:28]))
 rows=sorted([json.loads(p.read_text()) for p in D.glob('*.json')],key=lambda x:(-len(x['workflows']),x['pr']))
 with (ROOT/'high-impact-candidates.tsv').open('w') as f:
  w=csv.writer(f,delimiter='\t',lineterminator='\n');w.writerow(['pr','confirmed_workflows','title','paths','stage'])
  for x in rows:w.writerow([x['pr'],len(x['workflows']),x['title'],' | '.join(r['file'] for r in x['workflows']),x['stage']])
 print('3+ historical candidates',len(rows),flush=True)
