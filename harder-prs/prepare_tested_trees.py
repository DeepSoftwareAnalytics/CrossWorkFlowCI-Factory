"""Materialize the commits actually run by Actions and compare the developer patch against those trees."""
import argparse
import os
import subprocess
import tempfile
from collect_episodes import HERE,load,save

def prepare(name):
    folder=HERE/'pending-episodes'/name
    episode=load(folder/'episode.json')
    repo=load(folder/'repository.json')['full_name']
    source=HERE/'sources'/repo.replace('/','__')
    git=['git','-C',str(source)]
    actual={}
    records=load(folder/'checkout-evidence.json')
    for side in ('fault','repair'):
        rr=records[side]
        shas={r['actual_sha'] for r in rr}
        if len(shas)!=1 or {r['run'] for r in rr}!={r['run_id'] for r in episode['workflow_runs'][side]}:
            raise ValueError((name,side,'no single proven checkout across affected workflows'))
        sha=shas.pop()
        if subprocess.run(git+['cat-file','-e',sha+'^{commit}'],stderr=subprocess.DEVNULL).returncode:
            subprocess.run(git+['fetch','--quiet','--no-tags','--depth=1','https://github.com/'+repo+'.git',sha+':refs/benchmark/'+name+'-tested-'+side],check=True)
        tree=subprocess.check_output(git+['rev-parse',sha+'^{tree}'],text=True).strip()
        assert {r['tree_sha'] for r in rr}=={tree}
        actual[side]={'commit':sha,'tree':tree}
    with tempfile.TemporaryDirectory() as tmp:
        env=dict(os.environ,GIT_INDEX_FILE=tmp+'/index',GIT_OBJECT_DIRECTORY=tmp,GIT_ALTERNATE_OBJECT_DIRECTORIES=str(source/'objects'))
        subprocess.run(git+['read-tree',actual['fault']['commit']],env=env,check=True)
        apply=subprocess.run(git+['apply','--cached','--binary','--whitespace=nowarn',folder/'developer-fix.patch'],env=env,capture_output=True)
        result_tree=subprocess.check_output(git+['write-tree'],env=env,text=True).strip() if apply.returncode==0 else None
    save(folder/'tested-commits.json',dict(checkouts=actual,developer_patch_applies=apply.returncode==0,
        resulting_tree=result_tree,recreates_tested_repair_tree=result_tree==actual['repair']['tree']))
    from runner_workflows import archive
    archive(folder)
    print(name,'developer patch reproduces original runner tree:',result_tree==actual['repair']['tree'],flush=True)

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('name')
    prepare(parser.parse_args().name)
