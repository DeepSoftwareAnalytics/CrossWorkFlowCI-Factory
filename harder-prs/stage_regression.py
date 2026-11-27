"""Archive all three states of a real PR that fixed a workflow and regressed another."""
import argparse
import subprocess
import tempfile
from pathlib import Path
from collect_episodes import HERE,assemble,archived,load,save
from audit import api

def stage(name):
    r=load(HERE/'historical-evidence'/(name+'.json'))
    if r['type']!='swap' or not r['later_green']:raise ValueError('no verified later passing commit')
    dest=HERE/'pending-episodes'/name
    repo=r['repo']
    runs={}
    for side,key,runs_key in [('fault','parent','before'),('partial','child','after'),('repair','later_green','later_runs')]:
        rows={}
        for info in r[runs_key]:
            obj=api(f'repos/{repo}/actions/runs/{info["id"]}')
            assert obj['head_sha']==r[key] and obj['event']=='pull_request' and obj['status']=='completed'
            rows[obj['path']]=obj
        runs[side]=rows
    common=set.intersection(*(set(items) for items in runs.values()))
    paths=[path for path in sorted(common) if runs['repair'][path]['conclusion']=='success' and
           {runs['fault'][path]['conclusion'],runs['partial'][path]['conclusion']}=={'success','failure'}]
    assert {runs['partial'][path]['conclusion'] for path in paths}=={'success','failure'}
    source=HERE/'sources'/repo.replace('/','__')
    if not source.exists():subprocess.run(['git','init','--bare','--quiet',source],check=True)
    git=['git','-C',str(source)]
    final=r['later_green']
    subprocess.run(git+['fetch','--quiet','--no-tags','--depth=12','https://github.com/'+repo+'.git',final+':refs/benchmark/'+name+'-green'],check=True)
    task=dict(id=name,repo=repo,pr=r['pr'],bad=r['parent'],fix=final)
    with tempfile.TemporaryDirectory() as tmp:
        patch=Path(tmp)/'reference.patch'
        patch.write_bytes(subprocess.check_output(git+['diff','--binary',task['bad'],final]))
        assemble((task,source,patch,{s:[runs[s][p] for p in paths] for s in ('fault','repair')},{},0),dest.parent)
    records=[]
    for path in paths:
        obj=runs['partial'][path]
        wf=dest/'workflows/partial'/path;wf.parent.mkdir(exist_ok=True,parents=True)
        wf.write_bytes(subprocess.check_output(git+['show',r['child']+':'+path]))
        records.append(dict(workflow=path,run_id=obj['id'],url=obj['html_url'],outcome=obj['conclusion'],logs=archived(dict(obj,repo=repo),dest)))
    (dest/'developer-partial.patch').write_bytes(subprocess.check_output(git+['diff','--binary',r['parent'],r['child']]))
    save(dest/'partial-repair.json',dict(sha=r['child'],runs=records,causal_local_validation='pending'))
    print(name,[(x['workflow'],x['outcome'],x['logs']['status']) for x in records],flush=True)
if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('id');stage(parser.parse_args().id)
