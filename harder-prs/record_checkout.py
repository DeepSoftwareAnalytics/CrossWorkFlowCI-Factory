"""Recover the checked-out commit from the archived job log and verify its Git tree."""
import argparse
from collections import defaultdict
import re
import subprocess
import zipfile
from collect_episodes import HERE, OUT, load, save
from audit import api

sha_line=re.compile(r'^[^ ]+\s+([a-f0-9]{40})\s*$')
quoted_sha_line=re.compile(r"^[^ ]+\s+'([a-f0-9]{40})'\s*$")

def match_logged_sha(line):
    return sha_line.match(line) or quoted_sha_line.match(line)

merge_line=re.compile(r'HEAD is now at ([a-f0-9]{7,40}) Merge ([a-f0-9]{40}) into ([a-f0-9]{40})')
# Checkout uses a quoted git.exe path on the Windows runner.
git_head_command = re.compile(r'\[command\](?:"[^"\r\n]*[\\/]git\.exe"|(?:[^\s"]+/)?git) log -1 --format=(?:%H|\'%H\')\s*$', re.I)

def evidence(folder):
    episode=load(folder/'episode.json')
    repo=load(folder/'repository.json')['full_name']
    records={}
    all_trees={}
    for side,rev in [('fault','fault'),('partial','partial'),('repair','fix')]:
        if side not in episode['workflow_runs']:continue
        head=episode['fail_to_pass'][rev]
        rows=[]
        for run in episode['workflow_runs'][side]:
            z=run['logs']
            if z['status']!='archived':continue
            with zipfile.ZipFile(folder/z['file']) as archive:
                for n in archive.namelist():
                    if '/' in n or not n.endswith('.txt'):continue
                    lines=archive.read(n).decode(errors='replace').splitlines()
                    merge={}
                    for s in lines:
                        match=merge_line.search(s)
                        if match and head==match[2]:merge[match[1]]=match[3]
                    for i,s in enumerate(lines[:-1]):
                        if not git_head_command.search(s):continue
                        sh=match_logged_sha(lines[i+1])
                        if not sh:continue
                        sha=sh[1]
                        base=next((b for prefix,b in merge.items() if sha.startswith(prefix)),None)
                        if sha!=head and not base:continue
                        if sha not in all_trees:
                            obj=api(f'repos/{repo}/git/commits/{sha}')
                            if not obj or obj.get('sha')!=sha:continue
                            parents=[c['sha'] for c in obj['parents']]
                            assert not base or parents==[base,head],(repo,sha,parents)
                            all_trees[sha]=obj['tree']['sha']
                        rows.append(dict(run=run['run_id'],job_log=n,actual_sha=sha,base_sha=base,
                            tree_sha=all_trees[sha],matches_head_tree=all_trees[sha]==episode['fail_to_pass'][rev+'_tree']))
                        break
        records[side]=rows
    save(folder/'checkout-evidence.json',records)
    print(folder.name,{s:{(r['actual_sha'][:10],r['matches_head_tree']) for r in rows} for s,rows in records.items()},flush=True)

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('names',nargs='+')
    for name in parser.parse_args().names:
        folder=HERE/'pending-episodes'/name
        evidence(folder if folder.exists() else OUT/name)
