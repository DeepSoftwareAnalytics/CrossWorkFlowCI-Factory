"""Read historical workflow definitions at a candidate SHA; retain original files."""
import json,sys,subprocess,re,urllib.request,urllib.parse
from pathlib import Path
import concurrent.futures as cf
import yaml
from discover import CACHE

def inventory(repo_dir):
    hits=json.loads((repo_dir/'hits.json').read_text()) if (repo_dir/'hits.json').exists() else []
    if not hits and (repo_dir/'rest-leads.json').exists():
        leads=json.loads((repo_dir/'rest-leads.json').read_text())
        if leads:
            run=leads[0][0];hits=[{'repo':'/'.join(run['html_url'].split('/')[3:5]),'child':run['head_sha']}]
    if not hits:return
    sample=hits[0];repo=sample['repo'];ref=sample['child'];d=repo_dir/'sample_workflows';d.mkdir(exist_ok=True)
    f=d/'listing.json'
    if not f.exists():
        r=subprocess.run(['gh','api',f'repos/{repo}/contents/.github/workflows?ref={ref}'],capture_output=True,text=True)
        if r.returncode:return
        f.write_text(r.stdout)
    summary=[]
    for entry in json.loads(f.read_text()):
        n=entry['name']
        if not n.endswith(('.yaml','.yml')):continue
        dest=d/n
        if not dest.exists():
            try:dest.write_bytes(urllib.request.urlopen(entry['download_url'],timeout=15).read())
            except OSError:continue
        try:v=yaml.safe_load(dest.read_text());events=v.get('on',v.get(True,{})) or {}
        except (yaml.YAMLError,AttributeError):continue
        if not any(x in events for x in ('pull_request','pull_request_target','workflow_run','merge_group')):continue
        jobs=v.get('jobs') or {}
        summary.append({'name':v.get('name',n),'file':n,'events':events,'jobs':{str(k):{'runs-on':j.get('runs-on'),'uses':j.get('uses'),'matrix':(j.get('strategy') or {}).get('matrix'),'actions':[a.get('uses') for a in j.get('steps',[]) if 'uses' in a]} for k,j in jobs.items()}})
    (d/'summary.json').write_text(json.dumps(summary,default=str))
    print(repo,len(summary),flush=True)
if __name__=='__main__':
 with cf.ThreadPoolExecutor(10) as ex:list(ex.map(inventory,[p.parent for p in CACHE.glob('*/hits.json')]))
