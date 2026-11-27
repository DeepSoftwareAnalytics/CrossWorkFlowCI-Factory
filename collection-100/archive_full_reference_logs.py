"""Keep run archives and the actual checkout of a repository-wide green PR reference."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import re
import subprocess
from zipfile import ZipFile
from collect import ROOT,api,load,save
from collect_episodes import archived
from record_checkout import git_head_command,merge_line,match_logged_sha

def materialize(name,head,scope='full-scope-reference'):
    assert re.fullmatch(r'[\w.-]+',name) and re.fullmatch(r'[a-f0-9]{40}',head)
    task=ROOT/'tasks'/name
    assert scope in ('full-scope-reference','exercised-reference')
    dest=task/scope/head
    truth=load(dest/'ground-truth.json')
    slug=load(task/'task.json')['repository']['repo']
    assert truth['repair']==head
    def fetch(item):
        path,record=item
        run=api(f"repos/{slug}/actions/runs/{record['id']}")
        assert run['conclusion']=='success' and run['head_sha']==head and run['path']==path and run['event']=='pull_request'
        logs=archived(dict(run,repo=slug),dest)
        row=dict(path=path,run=record['id'],logs=logs,jobs_with_checkout={})
        if logs['status']!='archived':return row
        with ZipFile(dest/logs['file']) as z:
            for n in z.namelist():
                if '/' in n or not n.endswith('.txt'):continue
                raw=z.read(n);lines=raw.decode(errors='replace').splitlines()
                merge={m[1]:m[3] for line in lines for m in [merge_line.search(line)] if m and m[2]==head}
                for i,line in enumerate(lines[:-1]):
                    if not git_head_command.search(line):continue
                    m=match_logged_sha(lines[i+1])
                    if not m:continue
                    sha=m[1];base=next((v for prefix,v in merge.items() if sha.startswith(prefix)),None)
                    if sha==head or base:
                        row['jobs_with_checkout'][n]=dict(sha=sha,base=base,sha256=hashlib.sha256(raw).hexdigest());break
        return row
    with ThreadPoolExecutor(3) as pool:rows=list(pool.map(fetch,truth['runs'].items()))
    trees={}
    src=ROOT.parent/'harder-prs/sources'/slug.replace('/','__')
    for r in rows:
        for j in r['jobs_with_checkout'].values():
            rev=j['sha']
            if rev not in trees:
                d=api(f'repos/{slug}/git/commits/{rev}')
                assert d['sha']==rev
                trees[rev]=dict(tree=d['tree']['sha'],parents=[p['sha'] for p in d['parents']])
            if j['base']:assert trees[rev]['parents']==[j['base'],head]
        shas=sorted({v['sha'] for v in r['jobs_with_checkout'].values()})
        if len(shas)==1 and src.is_dir():
            sha=shas[0]
            if subprocess.run(['git','-C',src,'cat-file','-e',sha+'^{commit}'],stderr=subprocess.DEVNULL).returncode:
                subprocess.run(['git','-C',src,'fetch','-q','--depth=1','--no-tags','https://github.com/'+slug+'.git',sha],check=True)
            assert subprocess.check_output(['git','-C',src,'rev-parse',sha+'^{tree}'],text=True).strip()==trees[sha]['tree']
            real=dest/'runner-workflows'/r['path'];real.parent.mkdir(parents=True,exist_ok=True)
            real.write_bytes(subprocess.check_output(['git','-C',src,'show',sha+':'+r['path']]))
            r['tested_workflow']=dict(checkout=sha,file=str(real.relative_to(dest)),sha256=hashlib.sha256(real.read_bytes()).hexdigest())
    failures=[]
    if scope=='exercised-reference':
        for r in load(dest/'failed-job-history.json'):
            run=api(f"repos/{slug}/actions/runs/{r['id']}")
            assert run['head_sha']==r['commit'] and run['path']==r['workflow']
            assert run['event']=='pull_request' and run['conclusion']=='failure'
            log=archived(dict(run,repo=slug),dest)
            failures.append(dict(path=r['workflow'],commit=r['commit'],run=r['id'],logs=log,
                                 failed_jobs=[j['id'] for j in r['jobs'] if j['conclusion']=='failure']))
    save(dest/'run-archives.json',dict(commit=head,trees=trees,runs=rows,failures=failures))
    print(name,'archives',sum(r['logs']['status']=='archived' for r in rows),'runner workflows',sum('tested_workflow' in r for r in rows))
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('task');p.add_argument('head')
    p.add_argument('--scope',choices=['full-scope-reference','exercised-reference'],default='full-scope-reference')
    args=p.parse_args();materialize(args.task,args.head,args.scope)
