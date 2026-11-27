"""Run one developer baseline from a portable job manifest in isolated Docker containers."""
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from graphlib import TopologicalSorter
from pathlib import Path
import argparse
import hashlib
import json
import os
import re
import subprocess
import tempfile
import time
import uuid


def digest(path):
    h=hashlib.sha256()
    with path.open('rb') as f:
        for block in iter(lambda:f.read(1<<20),b''):
            h.update(block)
    return h.hexdigest()


def signature(output, mode):
    text=re.sub(r'\x1b\[[0-9;]*[A-Za-z]','',output)
    if mode=='text':
        return text.replace('\r\n','\n').strip()
    return dict(tests=sorted(re.findall(r'Tests run: (\d+), Failures: (\d+), Errors: (\d+), Skipped: (\d+), Time elapsed: [^\n]*? -- in ([^\r\n]+)',text)),
                modules=sorted(re.findall(r'\[INFO\] ([^\r\n]+?)\s+\.{3,}\s+(SUCCESS|FAILURE|SKIPPED)(?:\s|$)',text)),
                goals=sorted(set(re.findall(r'Failed to execute goal ([^\r\n]+? on project [\w.-]+):',text))),
                failures=sorted(set(re.findall(r'(?m)\[ERROR\] ([\w.$]+Test\.[\w$]+)\s+-- Time elapsed: [^\r\n]*?<<< (?:ERROR|FAILURE)!',text))))


def call(args,**kw):
    return subprocess.run(args,check=True,**kw)


def run_container(prefix,name,cell,args,stream):
    image=cell['image']
    service=cell.get('service')
    if not service:
        return subprocess.run(prefix+['--entrypoint',args[0],image,*args[1:]],stdout=stream,
                              stderr=subprocess.STDOUT,timeout=1200).returncode
    # Put both processes on the same loopback-only interface; publish no host ports.
    sidecar=name+'-service'
    try:
        call(prefix+['--detach','--add-host',service['alias']+':127.0.0.1','--entrypoint','/bin/sh',
                     image,'-c','sleep 1500'],stdout=stream,stderr=subprocess.STDOUT,timeout=30)
        options=['docker','run','--detach','--name',sidecar,'--network','container:'+name,'--pull=never',
                 '--cap-drop=ALL','--security-opt=no-new-privileges','--memory=2g','--cpus=2','--pids-limit=256']
        for k,v in service['env'].items():options+=['-e',k+'='+v]
        call(options+service['health']+[service['image']],stdout=stream,stderr=subprocess.STDOUT,timeout=30)
        for attempt in range(90):
            state=json.loads(subprocess.check_output(['docker','inspect','--format','{{json .State}}',sidecar]))
            if not state['Running']:raise RuntimeError('Service exited before validation: '+service['alias'])
            health=state.get('Health',{}).get('Status')
            if health is None or health=='healthy':break
            if health=='unhealthy':raise RuntimeError('Service failed its readiness check: '+service['alias'])
            time.sleep(1)
        else:raise RuntimeError('Service readiness timeout: '+service['alias'])
        return subprocess.run(['docker','exec',name,*args],stdout=stream,stderr=subprocess.STDOUT,timeout=1200).returncode
    finally:
        subprocess.run(['docker','rm','-fv',sidecar,name],capture_output=True,timeout=30)


def replay_side(cells, side, workers, run):
    """Schedule each job after its own workflow's prerequisites actually finish."""
    nodes = {(c['workflow'], c['job']): c for c in cells}
    if len(nodes) != len(cells):
        raise ValueError('Duplicate job in replay manifest')
    graph = TopologicalSorter()
    for key, cell in nodes.items():
        parents = [(key[0], job) for job in cell.get('needs', [])]
        if any(parent not in nodes for parent in parents):
            raise ValueError('Missing prerequisite for ' + str(key))
        graph.add(key, *parents)
    graph.prepare()
    rows = {}
    with ThreadPoolExecutor(workers) as pool:
        running = {}
        while graph.is_active():
            for key in graph.get_ready():
                cell = nodes[key]
                expected = cell['observed'][side]
                blocked = [p for p in cell.get('needs', []) if rows[(key[0], p)]['exit'] != 0]
                if blocked or not cell.get('enabled', True):
                    rows[key] = dict(workflow=key[0], job=key[1], state=side, status='skipped',
                                     exit=None, matched=expected.get('status') == 'skipped',
                                     blocked_by=blocked, historical_run=expected['run'])
                    graph.done(key)
                elif 'engine' not in cell:
                    raise ValueError('Reached job without a frozen executable: ' + str(key))
                else:
                    running[pool.submit(run, (cell, side))] = key
            if running:
                finished, _ = wait(running, return_when=FIRST_COMPLETED)
                for future in finished:
                    key = running.pop(future)
                    rows[key] = future.result()
                    graph.done(key)
    return [rows[key] for key in nodes]


def baseline(bundle,out,trial,workers=2):
    manifest=bundle/'manifest.json'
    m=json.loads(manifest.read_bytes())
    if m['format']!='workflow-bundle-v1':
        raise ValueError('Unknown package format')
    for name,expected in m['files'].items():
        p=(bundle/name).resolve()
        if not p.is_relative_to(bundle.resolve()) or digest(p)!=expected:
            raise ValueError('Package file mismatch: '+name)
    out.mkdir(parents=True,exist_ok=True)
    for image in m['images']:
        if not re.fullmatch(r'sha256:[a-f0-9]{64}',image):
            raise ValueError('Expected an immutable image ID')
        if subprocess.run(['docker','image','inspect',image],capture_output=True).returncode:
            call(['docker','load','-i',bundle/m['images'][image]],stdout=subprocess.DEVNULL)
        actual=subprocess.check_output(['docker','image','inspect','--format','{{.Id}}',image],text=True).strip()
        if actual!=image:
            raise ValueError('Restored image ID differs')
    with tempfile.TemporaryDirectory() as tmp:
        root=Path(tmp); repo=root/'source'
        call(['git','init','--quiet','--bare',repo])
        with (bundle/'fault.pack').open('rb') as f:
            call(['git','-C',repo,'index-pack','--stdin'],stdin=f,stdout=subprocess.DEVNULL)
        def git(*args,**kwargs):
            return subprocess.check_output(['git','-C',repo,*args],**kwargs)
        env=dict(os.environ,GIT_INDEX_FILE=str(root/'index'))
        git('read-tree',m['checkout'],env=env)
        if git('write-tree',env=env).decode().strip()!=m['trees']['fault']:
            raise ValueError('Fault checkout tree mismatch')
        git('apply','--cached','--check',bundle/'developer.patch',env=env)
        git('apply','--cached',bundle/'developer.patch',env=env)
        if git('write-tree',env=env).decode().strip()!=m['trees']['developer']:
            raise ValueError('Developer patch tree mismatch')
        def run(case):
            cell,side=case
            dest=out/side/str(cell['index']);dest.mkdir(parents=True,exist_ok=True)
            exp=cell['observed'][side]; log=dest/'run.log'
            name='cwci-'+uuid.uuid4().hex
            prefix=['docker','run','--name',name,'--rm','--pull=never','--network=none','--read-only',
                    '--user','65534:65534','--cap-drop=ALL','--security-opt=no-new-privileges',
                    '--cpus=3','--memory=6g','--pids-limit=512','--tmpfs','/tmp:rw,exec,nosuid,size=4g,mode=1777',
                    '-v',str(repo)+':/source:ro']
            if side=='developer':
                prefix+=['-v',str(bundle/'developer.patch')+':/fix.patch:ro']
            for k,v in cell['env'].items():
                prefix+=['-e',k+'='+v]
            if cell['engine']=='literal_true':
                args=['/bin/sh','-ec','echo CWCI_STEP_0; true']
            elif cell['engine']=='maven':
                args=['bash','/job.sh','patched' if side=='developer' else 'fault',m['checkout'],m['trees'][side]]
            else:
                script=bundle/cell['script']
                prefix+=['-v',str(script)+':/run-job:ro']
                args=['/bin/sh','/run-job',side,m['checkout'],m['trees'][side]]
            start=time.monotonic()
            try:
                with log.open('wb') as stream:
                    rc=run_container(prefix,name,cell,args,stream)
            except subprocess.TimeoutExpired:
                subprocess.run(['docker','rm','-f',name],capture_output=True)
                raise RuntimeError('Job exceeded the replay limit: '+cell['workflow'])
            text=log.read_text(errors='replace')
            if cell['engine']=='maven':
                sig=signature(text,'maven')
                matched=json.loads(json.dumps(sig))==exp.get('signature')
            else:
                segments=re.split(r'^CWCI_STEP_(\d+)\r?$',text,flags=re.M)
                actual={i:signature(stdout,'text') for i,stdout in zip(segments[1::2],segments[2::2])}
                matched=len(actual)==len(segments[1::2]) and actual==exp.get('signature')
            tree_verified = cell['engine']=='literal_true' or 'CANDIDATE_TREE '+m['trees'][side] in text.splitlines()
            matched=matched and rc==exp['exit'] and tree_verified
            return dict(workflow=cell['workflow'],job=cell['job'],state=side,exit=rc,status='success' if rc==0 else 'failure',matched=matched,
                        historical_run=exp['run'],expectation_source=exp.get('expectation_source','historical_run'),
                        baseline_run=exp.get('baseline_run'),seconds=round(time.monotonic()-start,2),log_sha256=digest(log))
        sides=[]
        for side in ('fault','developer'):
            start=time.monotonic()
            rows=replay_side(m['cells'],side,workers,run)
            sides.append(dict(state=side,rows=rows,seconds=round(time.monotonic()-start,2)))
        report=dict(manifest_sha256=digest(manifest),patch_sha256=m['files']['developer.patch'],trial=trial,
                    sides=sides,matched=all(r['matched'] for s in sides for r in s['rows']))
        (out/'baseline.json').write_text(json.dumps(report,indent=2)+'\n')
        return report


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('bundle',type=Path);p.add_argument('output',type=Path);p.add_argument('--round',type=int,choices=(1,2,3),default=1)
    args=p.parse_args()
    result=baseline(args.bundle.resolve(),args.output,args.round)
    print(json.dumps(result,indent=2))
    raise SystemExit(0 if result["matched"] else 2)
