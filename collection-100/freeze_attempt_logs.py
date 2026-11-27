"""Archive missing run attempts from the selected Scala PRs and bind them to head SHA."""
import hashlib,json,subprocess,tempfile
from pathlib import Path
from zipfile import ZipFile
from concurrent.futures import ThreadPoolExecutor
from collect import ROOT,api,load,save
from recover_exercised_reference import pages

def freeze(name):
    folder=ROOT/'tasks'/name
    task=load(folder/'task.json')
    result=[]
    for r in task['workflow_runs']:
        route=f"repos/{task['repository']['repo']}/actions/runs/{r['id']}"
        main=api(route)
        assert main['path']==r['workflow'] and main['head_sha']==r['head_sha']
        if main['run_attempt']==1:continue
        for attempt in range(1,main['run_attempt']+1):
            url=route+f'/attempts/{attempt}'
            detail=api(url)
            assert detail['id']==r['id'] and detail['head_sha']==r['head_sha'] and detail['run_attempt']==attempt
            dest=folder/'retry-history/archives';dest.mkdir(parents=True,exist_ok=True)
            archive=dest/f"{r['id']}-attempt-{attempt}.zip"
            orig=ROOT.parent/'harder-prs/pending-episodes'/name/'logs/github'/archive.name
            if not archive.exists() and orig.is_file():archive.hardlink_to(orig)
            if not archive.exists():
                with tempfile.NamedTemporaryFile(dir=dest,delete=False) as f:
                    temp=Path(f.name)
                    try:
                        subprocess.run(['gh','api',url+'/logs'],stdout=f,check=True,timeout=150)
                        f.flush()
                        with ZipFile(temp) as z:assert z.testzip() is None
                        temp.replace(archive)
                    finally:temp.unlink(missing_ok=True)
            jobs=pages(url+'/jobs?per_page=100','jobs')
            with ZipFile(archive) as z:
                logs=[n for n in z.namelist() if '/' not in n and n.endswith('.txt')]
                assert len(logs)>0 and z.testzip() is None
            result.append(dict(phase=r['phase'],workflow=r['workflow'],head=r['head_sha'],run=r['id'],attempt=attempt,
                        conclusion=detail['conclusion'],job_count=len(jobs),root_log_count=len(logs),
                        source=detail['logs_url'],file=str(archive.relative_to(folder)),sha256=hashlib.sha256(archive.read_bytes()).hexdigest()))
    save(folder/'retry-history'/'archived-log-index.json',result)
    print(name,len(result),'archived attempts',flush=True)

if __name__=='__main__':
    import sys
    with ThreadPoolExecutor(3) as pool:list(pool.map(freeze,sys.argv[1:]))
