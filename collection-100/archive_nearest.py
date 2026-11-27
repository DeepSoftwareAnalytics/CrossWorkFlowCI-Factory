"""Archive the earlier joint success, including actual successful jobs, reference diff, and YAML blobs."""
import base64
from concurrent.futures import ThreadPoolExecutor
import hashlib
import re
from urllib.parse import quote
from collect import ROOT,api,fetch,load,save
def archive(a, destination=None, job_pages=None):
    folder=ROOT/'tasks'/a['id'];t=load(folder/'task.json')
    repo=t['repository']['repo'];pr=t['repository']['pr'];number=int(pr.rsplit('/',1)[1]);base='repos/'+repo
    fault=t['commits']['fault'];target=a['nearest_sha'];branch=tuple(a['branches'][0])
    out=destination or folder/'nearest-reference';out.mkdir(exist_ok=True,parents=True)
    compare=api(base+'/compare/'+fault+'...'+target)
    assert compare['status']=='ahead' and compare['merge_base_commit']['sha']==fault
    patch=out/'developer-fix.patch'
    ok,error=fetch(['gh','api','-H','Accept: application/vnd.github.diff',base+'/compare/'+fault+'...'+target],patch)
    assert ok and patch.read_bytes().startswith(b'diff --git '),error
    observed=next(s for s in a['examined'] if s['commit']==target)['workflows']
    assert set(observed)==set(a['workflow_files'])
    verified={}
    for path,status in observed.items():
        assert re.fullmatch(r'\.github/workflows/[\w.-]+\.ya?ml',path)
        rid=int(status['url'].rsplit('/',1)[1]);run=api(base+f'/actions/runs/{rid}')
        assert run['event']=='pull_request' and run['head_sha']==target and run['path']==path and run['conclusion']=='success'
        assert (run['head_repository']['full_name'],run['head_branch'])==branch
        assert not run['pull_requests'] or any(p['number']==number for p in run['pull_requests'])
        jobs_route=base+f'/actions/runs/{rid}/jobs?per_page=100'
        if job_pages is not None:
            jobs=job_pages(jobs_route,'jobs')
        else:
            jobs=[];page=1
            while True:
                result=api(jobs_route+f'&page={page}')
                jobs+=result['jobs']
                if len(result['jobs'])<100:break
                page+=1
            assert result['total_count']==len(jobs)
        assert any(j['conclusion']=='success' and any(s['conclusion']=='success' for s in j['steps']) for j in jobs)
        info=api(base+'/contents/'+quote(path)+'?ref='+target)
        body=base64.b64decode(info['content'])
        assert hashlib.sha1(b'blob '+str(len(body)).encode()+b'\0'+body).hexdigest()==info['sha']
        dest=out/'workflows'/path;dest.parent.mkdir(parents=True,exist_ok=True);dest.write_bytes(body)
        verified[path]=dict(id=rid,url=run['html_url'],created_at=run['created_at'],workflow=str(dest.relative_to(out)),jobs=[dict(id=j['id'],url=j['html_url'],name=j['name'],conclusion=j['conclusion'],steps=j['steps']) for j in jobs])
    save(out/'ground-truth.json',dict(id=a['id'],pr=pr,branch=branch,fault=fault,repair=target,originally_archived_repair=a['observed_repair'],relationship=compare['status'],runs=verified,developer_patch=patch.name,sha256=hashlib.sha256(patch.read_bytes()).hexdigest(),local_replay='pending'))
    print(a['id'],len(verified),'workflow files',flush=True)
if __name__=='__main__':
    rs=[a for a in load(ROOT/'recent-90d/nearest-joint-green.json') if a['status']=='earlier_joint_green_found']
    with ThreadPoolExecutor(3) as pool:list(pool.map(archive,rs))
