"""Mine pull-request run histories directly, including intermediate heads absent from PR listings."""
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
import json,re,sys
from audit import api
from discover import CACHE,EXCLUDE
PR_ADMIN=re.compile(r'validate (pr|label|description)|pr.validation|code scanning|pr dependencies|i18n completeness|size report|^release$|shellcheck|coverage upload|challenge description',re.I)
def mine(repo,pages):
    d=CACHE/repo.replace('/','__');d.mkdir(exist_ok=True)
    red=defaultdict(dict)
    for i in range(1,pages+1):
        data=api(f'repos/{repo}/actions/runs?event=pull_request&status=failure&per_page=100&page={i}').get('workflow_runs',[])
        if not data:break
        for r in data:
            if EXCLUDE.search(r['name'] or '') or PR_ADMIN.search(r['name'] or ''): continue
            sha=r['head_sha'];wid=r['workflow_id']
            if wid not in red[sha]:red[sha][wid]=r
        if len(data)<100:break
    leads=[v for v in red.values() if len(v)>=2]
    (d/'rest-leads.json').write_text(json.dumps([[{k:r[k] for k in ('id','path','event','conclusion','head_sha','head_branch','display_title','pull_requests','html_url','name')} for r in v.values()] for v in leads]))
    print(repo,len(leads),flush=True)
if __name__=='__main__':
    with ThreadPoolExecutor(5) as pool:list(pool.map(lambda r:mine(r,3),sys.argv[1:]))
