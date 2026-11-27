"""Identify corroborating independent workflow runs for public CI-Repair-Bench commit pairs."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import json, re
import pyarrow.parquet as parquet
from audit import api,bad_step
from discover import ROOT

dest=ROOT/'repair-corpus-leads'
dest.mkdir(exist_ok=True)
dataset=ROOT.parents[1]/'ci-repair-bench/dataset/ci_repair_dataset.parquet'
cols=['repo_owner','repo_name','sha_fail','sha_success','id','workflow_path','head_branch']
rows=parquet.read_table(dataset,columns=cols).to_pylist()
exclude=re.compile(r'codeql|zizmor|security|cla.yml|cla.yaml|changelog|codecov|scorecard|label|publish|release|dependabot|triage|code-scanning',re.I)

def check(r):
    repo=r['repo_owner']+'/'+r['repo_name']
    def runs(sha):
        all_runs=api(f'repos/{repo}/actions/runs?head_sha={sha}&per_page=100').get('workflow_runs',[])
        return {(x['path'],x['event']):x for x in sorted(all_runs,key=lambda x:x['id'])
                if x['event'] in ('pull_request','push') and not exclude.search(x['path'])}
    a,b=runs(r['sha_fail']),runs(r['sha_success'])
    keys=[k for k in a.keys()&b.keys() if a[k]['conclusion']=='failure' and b[k]['conclusion']=='success']
    if len({k[0] for k in keys})<2:return
    evidence=[]
    for k in keys:
        jobs=api(f'repos/{repo}/actions/runs/{a[k]["id"]}/jobs?per_page=100').get('jobs',[])
        failed=[(j['name'],s['name']) for j in jobs for s in j.get('steps',[]) if j['conclusion']=='failure' and s['conclusion']=='failure' and not bad_step.search(s['name'])]
        if failed:evidence.append(dict(path=k[0],event=k[1],before=a[k]['html_url'],after=b[k]['html_url'],failures=failed))
    if len({x['path'] for x in evidence})<2:return
    associations={sha:api(f'repos/{repo}/commits/{sha}/pulls') for sha in (r['sha_fail'],r['sha_success'])}
    prs={p['html_url'] for lst in associations.values() if isinstance(lst,list) for p in lst if p.get('merged_at')}
    out=dict(row=r,evidence=evidence,associated_merged_prs=sorted(prs),stage='historical lead requiring PR attribution and local validation')
    (dest/(r['id']+'.json')).write_text(json.dumps(out,indent=2)+'\n')
    print(repo,r['id'],len(evidence),sorted(prs),flush=True)

allowed=set('canonical/cloud-init beetbox/beets encode/uvicorn encode/starlette octodns/octodns django-import-export/django-import-export celery/celery tobymao/sqlglot aider-ai/aider nicolargo/glances conan-io/conan wandb/wandb aws/aws-cli'.split())
selected=[r for r in rows if (r['repo_owner']+'/'+r['repo_name']).lower() in allowed]
with ThreadPoolExecutor(3) as pool:list(pool.map(check,selected))
print('pairs inspected',len(selected))
