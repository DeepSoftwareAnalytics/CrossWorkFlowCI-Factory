"""Check that a staged PR's published developer patch actually produces its repair tree."""
import argparse
import hashlib
import os
from pathlib import Path
import subprocess
import tempfile
from collect import H,ROOT,load,save

def verify(name):
    ep=H/'pending-episodes'/name
    folder=ROOT/'tasks'/name
    t=load(folder/'task.json')
    repo=H/'sources'/load(ep/'repository.json')['full_name'].replace('/','__')
    git=['git','-c','core.hooksPath=/dev/null','-C',repo]
    commits=t['commits'];fault,repair=commits['fault'],commits['repair']
    episode=load(ep/'episode.json')
    assert (episode['fail_to_pass']['fault'],episode['fail_to_pass']['fix'])==(fault,repair)
    path=folder/t['developer_patch']['file']
    def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
    def tree(commit):return subprocess.check_output(git+['rev-parse',commit+'^{tree}'],text=True).strip()
    def apply(p,commit):
        with tempfile.TemporaryDirectory() as temp:
            env=dict(os.environ,GIT_INDEX_FILE=temp+'/index')
            subprocess.run(git+['read-tree',commit],check=True,env=env)
            proc=subprocess.run(git+['apply','--cached','--binary',p.resolve()],env=env,capture_output=True)
            if proc.returncode:return None
            return subprocess.check_output(git+['write-tree'],text=True,env=env).strip()
    original=folder/'original-compare.diff'
    incoming=original if original.exists() else path
    incoming_sha=sha(incoming)
    expected=tree(repair)
    actual=apply(incoming,fault)
    source=ep/episode['developer_fix']['file']
    if actual!=expected:
        assert not t.get('formally_accepted') and not (folder/'stability.json').exists()
        assert sha(source)==episode['developer_fix']['sha256'] and apply(source,fault)==expected
        if not original.exists():original.write_bytes(path.read_bytes())
        if sha(source)!=sha(path):
            temp=path.with_suffix('.patch.tmp');temp.write_bytes(source.read_bytes());temp.replace(path)
    assert apply(path,fault)==expected
    files=subprocess.check_output(git+['diff','--name-only','-z',fault,repair]).decode().strip('\0').split('\0')
    checked=load(ep/'tested-commits.json')
    base=checked['checkouts']['fault']['commit']
    applied=apply(path,base)
    assert applied==checked.get('resulting_tree')
    proof=dict(pr=t['repository']['pr'],fault=fault,repair=repair,repair_head_tree=expected,published_patch_sha256=sha(path),
               published_patch_recreates_pr_repair_tree=True,original_compare_sha256=incoming_sha,original_compare_result_tree=actual,
               alternate_binary_patch_required=actual!=expected,changed_files=files,
               runner_fault=base,applied_to_runner_tree=applied,runner_repair_tree=checked['checkouts']['repair']['tree'],
               recreates_exact_runner_repair=applied==checked['checkouts']['repair']['tree'])
    if original.exists():proof['original_compare_file']=original.name
    t['developer_patch'].update(sha256=sha(path),changed_files=files,
        changed_file_headers=[line[11:].decode(errors='replace') for line in path.read_bytes().splitlines() if line.startswith(b'diff --git ')],
        tree_verification='developer-tree-check.json')
    save(folder/'developer-tree-check.json',proof)
    save(folder/'task.json',t)
    print(name,'binary replacement',actual!=expected,'runner exact',proof['recreates_exact_runner_repair'],flush=True)
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('ids',nargs='+')
    for name in p.parse_args().ids:verify(name)
