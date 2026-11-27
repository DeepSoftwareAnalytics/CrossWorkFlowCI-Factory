"""Compile historical workflow evidence into immutable offline developer-baseline packages."""
from collections import Counter, defaultdict
from pathlib import Path
from zipfile import ZipFile, BadZipFile
import argparse
import fcntl
import hashlib
import json
import os
import re
import shlex
import itertools
import shutil
import subprocess
import tempfile
import time

import yaml
from graphlib import TopologicalSorter
from bundle_runtime import digest, signature
from capture_manifest import read_entries
from collect import ROOT, load, save
from current_replay_queue import OUT, QUEUE, candidates, history_path
from checkout_evidence import project_checkouts
from reusable_workflows import expand_calls, MissingWorkflow
from replay_scope import exclusions, excluded
from replay_matrix import archive_label, member_name
from matrix_names import render, same_template

GENERATED=OUT/'generated-bundles'
STATE=QUEUE/'bundle-factory'
IMAGE=r'[a-z0-9][a-z0-9._:/-]*@sha256:[0-9a-f]{64}'
BAD=(OSError,ValueError,KeyError,TypeError,IndexError,BadZipFile,subprocess.SubprocessError,yaml.YAMLError)


def canonical(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,ensure_ascii=False).encode()).hexdigest()


def git(repo,*args):
    return subprocess.check_output(['git','-C',repo,*args],stderr=subprocess.DEVNULL)


def yaml_doc(raw):
    data=yaml.load(raw,Loader=yaml.BaseLoader)
    if not isinstance(data,dict) or not isinstance(data.get('jobs'),dict) or not data['jobs']:
        raise ValueError('Invalid workflow or empty job inventory')
    return data


def log_context(log):
    return dict(actions=sorted(re.findall(r"Download action repository '([^']+)' \(SHA:([a-f0-9]{40})\)",log)),
                runner=re.findall(r'Included Software: (https://\S+)',log),
                jdk=re.findall(r'Setting Java (\S+) as the default',log))


def blob(folder,name):
    path=(folder/name).resolve()
    if not path.is_relative_to(folder.resolve()) or not path.is_file():
        raise ValueError('Archive input missing or outside root: '+str(name))
    return path


def log_for(entry,member,checksums):
    path=blob(entry['folder'],entry['archive'])
    st=path.stat()
    key=(path,st.st_mtime_ns,st.st_size)
    if key not in checksums:
        checksums[key]=digest(path)
    if checksums[key]!=entry['sha256']:
        raise ValueError('Archive hash mismatch: '+str(path))
    with ZipFile(path) as z:
        return z.read(member).decode(errors='replace')


def inventory():
    archive=defaultdict(list);profiles={};errors=[];checksums={}
    for manifest in sorted((OUT/'image-inputs').glob('*/actions/manifest.json')):
        try:
            for r in read_entries(manifest):
                archive[r['head'],r['path'],r['side']].append(dict(r,folder=manifest.parent))
        except BAD as exc:
            errors.append([str(manifest),str(exc)])
    # Extract reusable job profiles from the archived toolchain and its historical observations.
    calibrated={receipt.get('manifest_sha256') for path in (QUEUE/'replay').glob('*/round-1.json')
                if (receipt:=load(path)).get('matched')}
    for path in sorted((OUT/'image-bundles').glob('*/upstream/runs.json')):
        try:
            pkg=path.parents[1];m=load(pkg/'manifest.json')
            if 'workflows' not in m or not (pkg/'image.tar').is_file():continue
            for r in load(path):
                phase=r['side'];wf=r['workflow'];run=r['run']
                meta=next(v for v in m['workflows'][phase] if v['run']==run and v['workflow']==wf)
                entry=dict(r,folder=path.parent,head=meta['head'],path=wf,attempt=1,conclusion=meta['historical_conclusion'],
                           jobs={r['member']:dict(checkouts=[meta['checkout']])})
                archive[meta['head'],wf,phase].append(entry)
                raw=blob(path.parent,r['workflow_yaml']).read_bytes()
                if hashlib.sha256(raw).hexdigest()!=r['workflow_sha256']:raise ValueError('workflow hash mismatch')
                job=yaml_doc(raw)['jobs'].get('build',{})
                if [s['run'] for s in job.get('steps',[]) if 'run' in s]!=['mvn -B install --file pom.xml']:continue
                log=log_for(entry,r['member'],checksums);ctx=log_context(log)
                if not ctx['actions'] or not ctx['runner'] or len(ctx['jdk'])!=1:continue
                if digest(pkg/'manifest.json') not in calibrated:continue
                profiles[canonical([job,ctx])]=dict(image=m['image'],tar=pkg/'image.tar',sha=m['image_archive_sha256'],
                    major=ctx['jdk'][0].split('.')[0],model_repo=m['task'],model_tree=m['tree'])
        except (StopIteration,*BAD) as exc:
            errors.append([str(path),str(exc)])
    return archive,profiles,errors,checksums


def job_info(job):
    if not isinstance(job,dict):raise ValueError('Malformed job definition')
    return dict(runner=job.get('runs-on'),uses=job.get('uses'),matrix=job.get('strategy',{}).get('matrix',{}),
                services=job.get('services',{}),container=job.get('container'),
                steps=[{k:s[k] for k in ('name','uses','run','with','if','shell','working-directory') if k in s}
                       for s in job.get('steps',[]) if isinstance(s,dict)])


def model_inputs(repo,tree):
    listing=git(repo,'ls-tree','-r','-z',tree).split(b'\0')
    return sorted(line for line in listing if line and (line.split(b'\t',1)[1].split(b'/')[-1]==b'pom.xml'
                  or line.split(b'\t',1)[1].startswith(b'.mvn/')))


class MissingInventory(ValueError):
    def __init__(self,repository,entry,side):
        super().__init__('Missing complete job inventory for archived attempt on '+side)
        self.request=dict(repository=repository,run=entry['run'],attempt=entry['attempt'],head=entry['head'])


def inventory_file(request):
    return QUEUE/'job-inventories'/request['repository'].replace('/','__')/(
        str(request['run'])+'-'+str(request['attempt'])+'-'+request['head']+'.json')


def verified_jobs(result,entry):
    jobs=(result or {}).get('jobs',[])
    return (bool(jobs) and len(jobs)==result.get('total_count')==len({j.get('id') for j in jobs})
            and all(j.get('id') and j.get('run_id')==entry['run'] and j.get('run_attempt')==entry['attempt']
                    and j.get('head_sha')==entry['head'] and j.get('status')=='completed' for j in jobs))


def original_entry(index,row,side,wf,task):
    phase='fault' if side=='fault' else 'repair'
    head=row['fault' if side=='fault' else 'success']
    runs=[r for r in task['workflow_runs'] if r['phase']==phase and r['workflow']==wf and r['head_sha']==head]
    target={w['workflow']:w['run'] for w in row['target_workflows']}
    observed=index.get((head,wf,phase),[])
    if side=='fault' and wf in target:
        runs=[r for r in runs if str(r['id'])==str(target[wf])]
        observed=[r for r in observed if str(r['run'])==str(target[wf])]
    if len(runs)==1:
        run=runs[0]
        observed=[r for r in observed if str(r['run'])==str(run['id']) and r['conclusion']==run['conclusion']]
    else:
        run=None
    entries={(e['run'],e['sha256'],e['attempt']):e for e in observed}
    if len(entries)!=1:raise ValueError('Missing or ambiguous archived run/attempt on '+side)
    entry=next(iter(entries.values()))
    if not run or not run.get('jobs_complete'):
        from audit import cached
        route=f"repos/{row['repository']}/actions/runs/{entry['run']}"
        missing=MissingInventory(row['repository'],entry,side)
        snapshot=inventory_file(missing.request)
        sources=[load(snapshot)] if snapshot.is_file() else []
        sources.extend([cached(route+f"/attempts/{entry['attempt']}/jobs?per_page=100"),
                        cached(route+'/jobs?per_page=100')])
        result=next((value for value in sources if verified_jobs(value,entry)),None)
        if result is None:
            raise missing
        run=dict(id=entry['run'],jobs=result['jobs'],conclusion=entry['conclusion'])
    return entry,run


def native_script(commands):
    return ("set -eu\nmkdir -p /tmp/project /tmp/home\nexport HOME=/tmp/home CI=true GITHUB_ACTIONS=true\n"
            "cd /tmp/project\ngit init -q\necho /source/objects > .git/objects/info/alternates\n"
            "git checkout -q --detach \"$2\"\nif [ \"$1\" = developer ]; then git apply --index /fix.patch; fi\n"
            "tree=$(git write-tree)\ntest \"$tree\" = \"$3\"\nprintf 'CANDIDATE_TREE %s\\n' \"$tree\"\n"
            + ''.join("echo CWCI_STEP_"+str(i)+"\n(set -e\n"+c+"\n)\n" for i,c in enumerate(commands)))



def native_output(log,command):
    lines=[re.sub(r'^\d{4}-\d\d-\d\dT[\d:.]+Z ','',s) for s in log.splitlines()]
    marker='##[group]Run '+command
    if lines.count(marker)!=1:raise ValueError('Original command did not execute exactly once')
    start=lines.index('##[endgroup]',lines.index(marker))+1
    result=[]
    for line in lines[start:]:
        if line.startswith(('Post job cleanup.', '##[error]Process completed with exit code','##[group]Post ','##[group]Run ')):
            break
        result.append(line)
    text=signature('\n'.join(result),'text')
    return text


def image_ref(value):
    ref=value.get('image') if isinstance(value,dict) else value
    if not isinstance(ref,str) or not re.fullmatch(IMAGE,ref):raise ValueError('Missing immutable container image digest')
    return ref


def recorded_image(value,log):
    ref=value.get('image') if isinstance(value,dict) else value
    if not isinstance(ref,str) or not re.fullmatch(r'[a-z0-9][a-zA-Z0-9._:/@-]+',ref):
        raise ValueError('Container image reference unresolved')
    lines=log.splitlines()
    pulls=set()
    for i,line in enumerate(lines):
        if not re.search(r'\bdocker pull '+re.escape(ref)+r'\s*$',line):
            continue
        for after in lines[i+1:]:
            if '[command]' in after or '##[group]' in after:break
            value=re.search(r'\bDigest: (sha256:[a-f0-9]{64})\s*$',after)
            if value:pulls.add(value[1])
    if len(pulls)!=1:
        raise ValueError('Missing unique docker pull digest: '+ref)
    observed=pulls.pop()
    if '@' in ref:
        if ref.split('@')[1]!=observed:raise ValueError('Historical pull digest differs')
        return image_ref(ref)
    return image_ref(ref.split('@')[0]+'@'+observed)


def literal_env(values):
    if not isinstance(values,dict) or any(not re.fullmatch(r'[A-Za-z_][A-Za-z_0-9]*',k)
            or not isinstance(v,str) or '$'+'{{' in v for k,v in values.items()):
        raise ValueError('Unresolved environment values')
    return dict(values)


def service_spec(services,log,pull):
    if not services:return None
    if len(services)!=1:raise ValueError('Multiple service network namespaces need an adapter')
    name,svc=next(iter(services.items()))
    if not re.fullmatch(r'[a-z0-9][a-z0-9-]*',name) or not isinstance(svc,dict) or set(svc)-{'image','env','options','ports'}:
        raise ValueError('Service needs unsupported network/volume configuration')
    if any(not re.fullmatch(r'[0-9]+(?::[0-9]+)?',str(port)) for port in svc.get('ports',[])):
        raise ValueError('Invalid original service port')
    options=shlex.split(svc.get('options',''));health=[]
    while options:
        flag=options.pop(0);key,sep,arg=flag.partition('=')
        if key not in ('--health-cmd','--health-interval','--health-timeout','--health-retries','--health-start-period'):
            raise ValueError('Unsupported service option: '+key)
        if not sep:
            if not options:raise ValueError('Missing healthcheck value')
            arg=options.pop(0)
        if '$'+'{{' in arg:raise ValueError('Unresolved service healthcheck')
        health.append(key+'='+arg)
    ref=recorded_image(svc,log)
    return dict(alias=name,image=local_image(ref,pull),env=literal_env(svc.get('env',{})),health=health)


def expanded_jobs(jobs):
    result={}
    pattern=re.compile(r'\$\{\{\s*matrix\.([\w-]+(?:\.[\w-]+)*)\s*\}\}')
    def substitute(match,axes):
        value=axes
        for key in match[1].split('.'):
            if not isinstance(value,dict):
                raise ValueError('Invalid matrix property '+match[1])
            value=value.get(key,'')
        if not isinstance(value,str):
            raise ValueError('Matrix object needs an explicit scalar property')
        return value
    def bind(value,axes):
        if isinstance(value,str):return pattern.sub(lambda m:substitute(m,axes),value)
        if isinstance(value,list):return [bind(v,axes) for v in value]
        if isinstance(value,dict):return {k:bind(v,axes) for k,v in value.items()}
        return value
    for key,job in jobs.items():
        strategy=job.get('strategy',{})
        if not strategy:
            result[key]=job;continue
        axes=strategy.get('matrix')
        if not isinstance(axes,dict) or not axes:raise ValueError('Dynamic or empty matrix')
        axes=dict(axes);include=axes.pop('include',[]);exclude=axes.pop('exclude',[])
        if (not all(isinstance(v,list) and all(isinstance(a,str) or isinstance(a,dict) and all(isinstance(x,str) for x in a.values()) for a in v) for v in axes.values())
                or not all(isinstance(a,dict) and all(isinstance(v,str) for v in a.values()) for a in include+exclude)):
            raise ValueError('Dynamic matrix values need review')
        import math
        if math.prod(len(v) for v in axes.values())+len(include)>256:raise ValueError('Matrix exceeds Actions job limit')
        originals=[dict(zip(axes,x)) for x in itertools.product(*axes.values())] if axes else []
        originals=[x for x in originals if not any(all(x.get(k)==v for k,v in e.items()) for e in exclude)]
        values=[x.copy() for x in originals]
        for item in include:
            merged=False
            for i,x in enumerate(originals):
                if all(k not in x or x[k]==v for k,v in item.items()):
                    values[i].update(item);merged=True
            if not merged:values.append(item.copy())
        for i,axis in enumerate(values):
            mapped=bind({k:v for k,v in job.items() if k!='strategy'},axis)
            display=render(job.get('name', key),axis).strip()
            if '${{' not in job.get('name', ''):
                label=[axis[k] for k in axes] if i<len(originals) else list(axis.values())
                display+=' ('+', '.join(x for item in label for x in (item.values() if isinstance(item,dict) else [item]))+')'
            cell=key+':'+canonical(axis)[:16]
            if cell in result:
                raise ValueError('Duplicate matrix combination')
            mapped['name']=display
            result[cell]=mapped
    return result


def input_evidence(job):
    """Only literal action inputs can distinguish cells with identical API labels."""
    return {(step['uses'], k, v) for step in job.get('steps', []) if 'uses' in step
            for k,v in step.get('with', {}).items() if isinstance(v,str) and '${{' not in v}


STAMP=r'\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?Z '


def logged_inputs(log):
    evidence=set()
    action=None
    in_with=False
    for line in log.splitlines():
        match=re.match(STAMP,line)
        if not match:
            continue
        line=line[match.end():]
        if line.startswith('##[group]Run '):
            action=line.removeprefix('##[group]Run ')
            in_with=False
        elif action and line=='with:':
            in_with=True
        elif in_with and line.startswith('  ') and ': ' in line:
            key,value=line[2:].split(': ',1)
            evidence.add((action,key,value))
        else:
            action=None
            in_with=False
    return evidence


def job_bindings(jobs,entry,run,side,checksums):
    """Join YAML cells, API job IDs and archive members without relying on ZIP order."""
    expected=defaultdict(list)
    observed=defaultdict(list)
    ids=[jr['id'] for jr in run['jobs']]
    if len(set(ids))!=len(ids):
        raise ValueError('Repeated original job ID: '+side)
    for jr in run['jobs']:
        observed[jr['name']].append(jr)
    for cell,job in jobs.items():
        name=job.get('name',cell)
        if name not in observed and ':' in cell and len(name)>100:
            name=name[:97]+'...'
        expected[name].append(cell)
    if expected.keys()!=observed.keys() or any(len(cells)!=len(observed[n]) for n,cells in expected.items()):
        raise ValueError('Original jobs need matrix/call expansion or job inventory is incomplete: '+side)
    members=defaultdict(list)
    for m in entry['jobs']:
        members[member_name(m)].append(m)
    result={}
    used=set()
    for name,cells in expected.items():
        files=members[archive_label(name)]
        if len(cells)==1 and not files and observed[name][0].get('conclusion') in ('skipped','cancelled') and not observed[name][0].get('steps'):
            result[cells[0]]=(observed[name][0],None)
            continue
        if len(files)!=len(cells) or used.intersection(files):
            raise ValueError('Missing or ambiguous job log: '+side)
        used.update(files)
        if len(cells)==1:
            result[cells[0]]=(observed[name][0],files[0])
            continue
        # A truncated display label can be shared by several different matrix cells.
        # Bind the API job by the runner setup timestamp, and the YAML cell by
        # a distinguishing action input recorded in the runner's step header.
        inputs={c:input_evidence(jobs[c]) for c in cells}
        distinct={c:inputs[c].difference(*(inputs[k] for k in cells if k!=c)) for c in cells}
        matched_ids=set()
        for m in files:
            log=log_for(entry,m,checksums)
            setup=re.match(r'^\ufeff?(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)(?:\.\d+)?Z Current runner version:',log)
            starts=setup[1]+'Z' if setup else None
            records=[jr for jr in observed[name] if starts and any(
                st.get('number')==1 and st.get('name')=='Set up job' and st.get('started_at')==starts
                for st in jr.get('steps',[]))]
            evidence=logged_inputs(log)
            matches=[c for c in cells if distinct[c]&evidence]
            if (len(records)!=1 or len(matches)!=1 or matches[0] in result
                    or records[0]['id'] in matched_ids):
                raise ValueError('Ambiguous matrix job identity in original logs: '+side)
            result[matches[0]]=(records[0],m)
            matched_ids.add(records[0]['id'])
    return result


def event_matrix(value,event):
    """Resolve event-dependent strategy inputs, using only the original run event."""
    if isinstance(value,list):return [event_matrix(v,event) for v in value]
    if isinstance(value,dict):return {k:event_matrix(v,event) for k,v in value.items()}
    if not isinstance(value,str) or not event:return value
    expr=re.fullmatch(r"\$\{\{\s*(.*?)\s*\}\}",value)
    if not expr:return value
    if expr[1]=='github.event_name':return event
    # Literal JSON arrays selected by the original event. Never evaluate workflow code.
    cond=r"github\.event_name\s*==\s*'([^']+)'\s*&&\s*"
    for form in (r"fromJSON\(\s*"+cond+r"'([^']+)'\s*\|\|\s*'([^']+)'\s*\)",
                 cond+r"fromJSON\('([^']+)'\)\s*\|\|\s*fromJSON\('([^']+)'\)"):
        selected=re.fullmatch(form,expr[1],re.I)
        if selected:
            v=json.loads(selected[2] if event==selected[1] else selected[3])
            if isinstance(v,list) and all(isinstance(x,str) for x in v):return v
    return value


def endpoint_jobs(doc,entry,run):
    jobs={}
    rows=run['jobs']
    for jr in rows:
        url=jr.get('html_url','')
        if (not jr.get('steps') and not jr.get('labels') and
                re.fullmatch(r'https://github[.]com/[\w.-]+/[\w.-]+/runs/'+str(jr['id']),url)):
            raise ValueError('External check requires scope review: '+jr['name'])
    observed_names={r['name'] for r in rows if r['conclusion']!='skipped'}
    for key,job in doc['jobs'].items():
        display=job.get('name',key)
        skipped=[r for r in rows if r['conclusion']=='skipped' and not r.get('steps') and same_template(display,r['name'])]
        if len(skipped)>1:
            raise ValueError('Multiple unexecuted jobs share an indistinguishable display name')
        if 'strategy' in job:
            job=dict(job,strategy=event_matrix(job['strategy'],entry.get('event')))
        if len(skipped)==1 and ('strategy' in job or 'uses' in job):
            shared=sum(same_template(display,v.get('name',k)) for k,v in doc['jobs'].items())>1
            if shared:
                expanded=expanded_jobs({key:job})
                names={v.get('name',k) for k,v in expanded.items()}
                if names & observed_names and not names.issubset(observed_names):
                    raise ValueError('Partial execution of multiple jobs sharing the same display template')
            if not shared or not names.issubset(observed_names):
                jobs[key]=dict(job,name=skipped[0]['name'])
                continue
        expanded=expanded_jobs({key:job})
        for cell,config in expanded.items():
            name=config.get('name',key)
            children=[r for r in rows if r['name'].startswith(name+' / ')] if 'uses' in config else []
            if children:
                # Preserve the caller reference and every original child job. A caller
                # binding alone is insufficient to freeze or execute a reusable workflow.
                for child in children:
                    label=child['name']
                    child_key=cell+' / '+label[len(name)+3:]
                    if child_key in jobs:raise ValueError('Ambiguous reusable workflow child '+label)
                    jobs[child_key]=dict(config,name=label)
            else:
                jobs[cell]=config
    return jobs


def local_image(ref,pull):
    inspect=['docker','image','inspect','--format','{{.Id}}',ref]
    found=subprocess.run(inspect,capture_output=True,text=True)
    if found.returncode and pull:
        first=ref.split('/',1)[0]
        if ('/' in ref and ('.' in first or ':' in first or first=='localhost')
                and first not in ('docker.io','ghcr.io','registry-1.docker.io')):
            raise ValueError('Image from registry without an automatic preparation rule: '+ref)
        with tempfile.TemporaryDirectory() as config:
            subprocess.run(['docker','--config',config,'pull',ref],stdout=subprocess.DEVNULL,check=True,timeout=240)
        found=subprocess.run(inspect,capture_output=True,text=True)
    if found.returncode:raise ValueError('Pinned image needs preparation: '+ref)
    iid=found.stdout.strip()
    if not re.fullmatch('sha256:[a-f0-9]{64}',iid):raise ValueError('Invalid image ID')
    return iid


def literal_signal(job):
    steps = job.get('steps', [])
    return (not set(job) - {'name','runs-on','needs','if','steps'}
            and str(job.get('runs-on','')).startswith('ubuntu-')
            and len(steps) == 1 and not set(steps[0]) - {'name','run'}
            and steps[0].get('run','').strip() == 'true')


def compile_cell(row,wf,job_id,job,observations,repo,prep,profiles,pull):
    observed={};images={};script=None;engine=None;service=None
    for side,(entry,member,job_run,log) in observations.items():
        phase='failure' if side=='fault' and wf in {w['workflow'] for w in row['target_workflows']} else 'success'
        if entry['conclusion']!=phase or job_run['conclusion'] not in ('success','failure'):
            raise ValueError('Original run/job is incomplete or outside fault scope')
        if side=='developer' and job_run['conclusion']!='success':raise ValueError('Repair job did not succeed')
        if any(s.get('conclusion') in ('cancelled','timed_out') for s in job_run['steps']):
            raise ValueError('Cancelled or timed out original step')
        codes=re.findall(r'##\[error\]Process completed with exit code (\d+)',log)
        if job_run['conclusion']=='failure' and len(codes)!=1 or job_run['conclusion']=='success' and codes:
            raise ValueError('Could not bind original exit code')
        rc=int(codes[0]) if codes else 0
        profile=profiles.get(canonical([job,log_context(log)]))
        if literal_signal(job):
            # Runner cleanup is logged after the step in the combined ZIP member.
            output=native_output(log,'true')
            step_name=job['steps'][0].get('name','Run true')
            executed=[s for s in job_run['steps'] if s.get('name')==step_name]
            if (rc or job_run['conclusion']!='success' or len(executed)!=1
                    or executed[0]['conclusion']!='success' or output not in ('','Cleaning up orphan processes')):
                raise ValueError('Literal signal differs from its successful empty historical output')
            # Only the shell builtin executes; no runner filesystem or project inputs.
            kind='literal_true'
            img=local_image('alpine@sha256:5b10f432ef3da1b8d4c7eb6c487f2f5a8f096bc91145e68878dd4a5019afde11',pull)
            images[img]={};env={};sig={'0':''}
        elif profile:
            kind='maven';ref_repo=OUT/'source-preflight'/profile['model_repo']/'git'
            if model_inputs(repo,prep['fault_tree' if side=='fault' else 'patched_tree'])!=model_inputs(ref_repo,profile['model_tree']):
                raise ValueError('Maven dependency model needs a new offline snapshot')
            img=profile['image'];images[img]=profile
            sig=signature(log,kind)
            if not sig['tests'] or not sig['modules']:raise ValueError('Historical Maven test inventory missing')
            major=profile['major']
            env=dict(JAVA_HOME='/jdks/'+major,PATH='/jdks/'+major+'/bin:/usr/local/bin:/usr/bin:/bin',HOME='/tmp/home',
                     MAVEN_LIFECYCLE='install',JDK_MAJOR=major,LANG='C.UTF-8',LC_ALL='C.UTF-8',
                     MAVEN_OPTS='-Duser.home=/tmp/home -XX:ActiveProcessorCount=3')
        else:
            kind='shell'
            if set(job)-{'name','runs-on','container','steps','services','env'} or not isinstance(job.get('runs-on'),str) or not job['runs-on'].startswith('ubuntu-'):
                raise ValueError('Needs adapter for runner, matrix, job conditions or environment')
            steps=job.get('steps',[])
            if len(steps)<2 or set(steps[0])-{'name','uses'} or not re.fullmatch(r'actions/checkout@(?:v[2-7](?:\.\d+)*|[0-9a-f]{40})',steps[0].get('uses','')):
                raise ValueError('Needs setup/validation step adapter')
            commands=[]
            for step in steps[1:]:
                command=step.get('run','').strip()
                if set(step)-{'name','run'} or not command or '\n' in command or '$'+'{{' in command:
                    raise ValueError('Needs shell step adapter')
                commands.append(command)
            if len(commands)!=len(set(commands)):raise ValueError('Repeated original shell invocation is ambiguous')
            ref=recorded_image(job.get('container'),log)
            if isinstance(job['container'],dict) and set(job['container'])!={'image'}:raise ValueError('Container options need review')
            service=service_spec(job.get('services',{}),log,pull)
            if service:images[service['image']]={}
            img=local_image(ref,pull);images[img]={};env=literal_env(job.get('env',{}));script=native_script(commands)
            sig={}
            for i,command in enumerate(commands):
                if '##[group]Run '+command not in log:break
                sig[str(i)]=native_output(log,command)
            if not sig or not any(sig.values()) or (not rc and len(sig)!=len(commands)):
                raise ValueError('Incomplete original validation steps/output')
        identity=(kind,img,env,service)
        if engine is not None and engine!=identity:raise ValueError('Runtime changed between endpoints')
        engine=identity
        observed[side]=dict(run=entry['run'],attempt=entry['attempt'],member=member,exit=rc,signature=sig,
                            log_archive_sha256=entry['sha256'])
    return dict(workflow=wf,job=job_id,engine=engine[0],image=engine[1],env=engine[2],service=service,observed=observed),images,script

def control_expectation(cell,repair_history):
    baseline=cell['observed']['fault']
    if baseline['exit']!=0:
        raise ValueError('Regression control failed on historical baseline')
    return dict(run=None,repair_history=repair_history,expectation_source='fault_baseline',
                baseline_run=baseline['run'],exit=0,signature=baseline['signature'])


def enabled_for_event(job, event):
    condition = str(job.get('if', 'true')).strip()
    if condition.startswith('$' + '{{') and condition.endswith('}}'):
        condition = condition[3:-2].strip()
    if condition.lower() in ('true', 'success()'):
        return True
    if condition.lower() == 'false':
        return False
    match = re.fullmatch(r"github[.]event_name\s*(==|!=)\s*'([\w-]+)'", condition, re.I)
    if match and event:
        return (event.lower() == match[2].lower()) == (match[1] == '==')
    # These two event gates have an unambiguous short-circuit result even
    # when the PR body or ref was not archived. Otherwise require the input.
    if event and event != 'push' and re.fullmatch(
            r"github[.]event_name\s*==\s*'push'\s*&&\s*startsWith\(github[.]event[.]ref,\s*'refs/tags/'\)", condition):
        return False
    if event and event != 'pull_request' and re.fullmatch(
            r"github[.]event_name\s*!=\s*'pull_request'\s*\|\|\s*contains\(github[.]event[.]pull_request[.]body,\s*'[^']*'\)", condition):
        return True
    raise ValueError('Job condition needs additional historical inputs or semantics: ' + condition)


def expand_skipped_matrices(per_side, bindings, templates):
    """A skipped whole matrix has one Actions job ID, not an ID per unstarted cell."""
    for side, jobs in per_side.items():
        other = per_side.get('developer' if side == 'fault' else 'fault', {})
        for key, job in list(jobs.items()):
            historical = bindings[side][key]
            if ('strategy' not in job or historical[0]['conclusion'] != 'skipped'
                    or not any(k.startswith(key + ':') for k in other)):
                continue
            # Use the original YAML name template, never the skipped API display label.
            original = dict(job)
            original['name'] = templates[key].get('name', key)
            expanded = expanded_jobs({key: original})
            if set(expanded) != {k for k in other if k.startswith(key + ':')}:
                raise ValueError('Skipped matrix differs from executed matrix: ' + key)
            del jobs[key], bindings[side][key]
            jobs.update(expanded)
            bindings[side].update({cell: historical for cell in expanded})


def execution_rules(jobs, endpoints, bindings, review):
    """Verify historical reachability before compiling any runner or requiring its log."""
    dependencies = {}
    groups = defaultdict(list)
    for cell in jobs:
        groups[cell.split(':', 1)[0]].append(cell)
    for cell, job in jobs.items():
        needs = job.get('needs', [])
        needs = [needs] if isinstance(needs, str) else needs
        if not isinstance(needs, list) or any(n not in groups for n in needs):
            raise ValueError('Invalid or missing prerequisite: ' + cell)
        dependencies[cell] = [parent for group in needs for parent in groups[group]]
    ordered = list(TopologicalSorter(dependencies).static_order())
    rules = {}
    for cell in ordered:
        parents = dependencies[cell]
        enabled = None
        for side, (entry, _) in endpoints.items():
            jr = bindings[side][cell][0]
            outcome = jr['conclusion']
            if outcome not in ('success', 'failure', 'skipped'):
                raise ValueError(f'{side}/{cell}: original job {outcome}; execution evidence incomplete')
            gate = enabled_for_event(jobs[cell], entry.get('event'))
            if enabled is not None and enabled != gate:
                raise ValueError('Original event changes job applicability: ' + cell)
            enabled = gate
            upstream = [p for p in parents if bindings[side][p][0]['conclusion'] != 'success']
            if (outcome == 'skipped') != (not gate or bool(upstream)):
                raise ValueError(f'{side}/{cell}: historical outcome contradicts job condition or needs')
            if outcome == 'skipped' and any(s.get('conclusion') != 'skipped' for s in jr.get('steps', [])):
                raise ValueError(f'{side}/{cell}: skipped job reports executed steps')
            if side == 'developer' and outcome == 'failure':
                raise ValueError('Repair job did not succeed: ' + cell)
            if outcome == 'skipped':
                review.setdefault(side, {})[cell] = dict(job_id=jr['id'], run=entry['run'],
                    attempt=entry['attempt'], blocked_by=upstream, condition=jobs[cell].get('if'))
        rules[cell] = dict(needs=parents, enabled=enabled)
    for side, bound in bindings.items():
        if all(jr['conclusion'] == 'skipped' for jr, _ in bound.values()):
            raise ValueError('Retained workflow has no executed validation jobs: ' + side)
    return rules


def plan(row,index,profiles,checksums,pull=False):
    task_id=row['id']; source=ROOT/'tasks'/task_id
    report=dict(task=task_id,fault=row['fault'],success=row['success'],workflows={},blockers=[])
    blocked=report['blockers']
    prep_path=QUEUE/'prepare'/task_id/'status.json'
    if not prep_path.exists() or load(prep_path)['status']!='runner_tree_prepared':
        blocked.append(dict(reason='Runner checkout and patched tree not prepared'))
        return report,None
    prep=load(prep_path);repo=OUT/'source-preflight'/task_id/'git';task=load(source/'task.json')
    history=load(history_path(row))
    scope=history['success_scope']
    pending=set(history.get('pending_local_controls',[]))
    targets={t['workflow'] for t in row['target_workflows']}
    if (len(targets)<2 or not targets.issubset(scope) or pending & targets or not pending.issubset(scope)
            or any(v!=('missing' if wf in pending else 'success') for wf,v in scope.items())
            or (prep['fault'],prep['success'])!=(row['fault'],row['success'])):
        blocked.append(dict(reason='Unverified fault/repair pair or regression scope'))
        return report,None
    commit_pair=dict(fault=row['fault'],repair=row['success'])
    exempt=exclusions(source,commit_pair)
    cells=[];images={};scripts={};files={};inputs={}
    for wf in sorted(scope):
        if not re.fullmatch(r'\.github/workflows/[^/\x00]+\.ya?ml',wf):
            blocked.append(dict(workflow=wf,reason='Invalid workflow path'));continue
        if wf not in targets and excluded(exempt,wf):
            report['workflows'][wf]={'reviewed_exclusion':True};continue
        location=dict(workflow=wf)
        try:
            raw=git(repo,'show',prep['checkout']+':'+wf)
            if raw!=git(repo,'show',prep['patched_tree']+':'+wf):raise ValueError('Patch changes workflow')
            doc=yaml_doc(raw)
            report['workflows'][wf]={k:job_info(v) for k,v in doc['jobs'].items()}
            if set(doc)-{'name','on','jobs','concurrency','permissions','run-name','env'}:
                raise ValueError('Workflow-level settings need normalization')
            if any(not isinstance(v,dict) for v in doc['jobs'].values()):raise ValueError('Invalid job definition')
            files['workflows/'+Path(wf).name]=raw
            endpoints={'fault':original_entry(index,row,'fault',wf,task)}
            local_control=wf in pending
            if not local_control:
                try:
                    endpoints['developer']=original_entry(index,row,'developer',wf,task)
                except ValueError:
                    # A known passing control with no repair-side archive can also be replayed.
                    # Conflicting archives or target failures still require historical evidence.
                    if (wf in targets or scope[wf]!='success' or endpoints['fault'][0]['conclusion']!='success'
                            or index.get((row['success'],wf,'repair'))):
                        raise
                    local_control=True
            if local_control:
                if wf in targets or endpoints['fault'][0]['conclusion']!='success':
                    raise ValueError('Offline control requires historical fault-side success')
                report.setdefault('offline_controls',{})[wf]=dict(repair_history=scope[wf],
                    required='three passing rounds on both trees')
            per_side={}
            bindings={}
            view=report.setdefault('job_bindings',{}).setdefault(wf,{})
            for side,(entry,run) in endpoints.items():
                effective=doc
                if any('uses' in job for job in doc['jobs'].values()):
                    evidence=report.setdefault('reusable_sources',{}).setdefault(wf,{}).setdefault(side,{})
                    try:
                        effective=expand_calls(doc,row['repository'],repo,entry,files,evidence)
                    finally:
                        # Preserve the resolved YAML even when another input prevents packaging.
                        for source_info in evidence.values():
                            source_file=STATE/'sources'/(source_info['sha256']+'.yaml')
                            source_file.parent.mkdir(parents=True,exist_ok=True)
                            if not source_file.exists():
                                with tempfile.NamedTemporaryFile(dir=source_file.parent,delete=False) as fp:
                                    fp.write(files[source_info['path']])
                                os.replace(fp.name,source_file)
                            if digest(source_file)!=source_info['sha256']:
                                raise ValueError('Frozen reusable source digest differs')
                            source_info['source_file']=str(source_file.relative_to(ROOT.parent))
                jobs=endpoint_jobs(effective,entry,run)
                if doc.get('env'):
                    for job in jobs.values():job['env']={**doc['env'],**job.get('env',{})}
                per_side[side]=jobs
                bound=job_bindings(jobs,entry,run,side,checksums)
                bindings[side]=bound
                view[side]={cell:dict(id=jr['id'],name=jr['name'],conclusion=jr['conclusion'],member=member,
                                      **({'caller_uses':jobs[cell]['uses']} if 'uses' in jobs[cell] else {}))
                            for cell,(jr,member) in bound.items()}
            sources=report.get('reusable_sources',{}).get(wf,{})
            if 'developer' in sources and {k:r['sha256'] for k,r in sources['fault'].items()} != {
                    k:r['sha256'] for k,r in sources['developer'].items()}:
                raise ValueError('Called workflow definition changed between original endpoints')
            expand_skipped_matrices(per_side,bindings,doc['jobs'])
            jobs=per_side['fault']
            if not local_control and jobs!=per_side['developer']:
                raise ValueError('Original endpoints have different job coverage or event inputs')
            review=report.setdefault('skip_evidence',{}).setdefault(wf,{})
            rules=execution_rules(jobs,endpoints,bindings,review)
            for k,job in jobs.items():
                location=dict(workflow=wf,job=k)
                observations={};skips={}
                for side,(entry,run) in endpoints.items():
                    jr,member=bindings[side][k]
                    if jr['conclusion']=='skipped':
                        skips[side]=dict(status='skipped',exit=None,run=entry['run'],attempt=entry['attempt'],job_id=jr['id'])
                        continue
                    log=log_for(entry,member,checksums)
                    if not literal_signal(job):
                        shas=project_checkouts(log,row['repository'])
                        if len(shas)!=1:raise ValueError('Missing unique original checkout: '+side)
                        tree=git(repo,'rev-parse','--verify',shas[0]+'^{tree}').decode().strip()
                        if tree!=prep['fault_tree' if side=='fault' else 'patched_tree']:
                            raise ValueError('Historical and prepared Git trees differ: '+side)
                    inputs['logs/'+entry['sha256']+'.zip']=blob(entry['folder'],entry['archive'])
                    observations[side]=(entry,member,jr,log)
                executable={name:value for name,value in job.items() if name not in ('needs','if')}
                if observations:
                    cell,material,script=compile_cell(row,wf,k,executable,observations,repo,prep,profiles,pull)
                else:
                    cell,material,script=dict(workflow=wf,job=k,observed={}),{},None
                cell.update(rules[k])
                cell['observed'].update(skips)
                if local_control:
                    if cell.get('engine')=='maven' and model_inputs(repo,prep['fault_tree'])!=model_inputs(repo,prep['patched_tree']):
                        raise ValueError('Maven control needs both dependency models in the frozen environment')
                    if 'if' in job and 'github.' in str(job['if']):
                        raise ValueError('Offline control lacks repair event evidence for job condition')
                    if 'fault' in skips:
                        cell['observed']['developer']=dict(status='skipped',exit=None,run=None,
                            expectation_source='frozen_job_condition',baseline_run=skips['fault']['run'])
                    else:
                        cell['observed']['developer']=control_expectation(cell,scope[wf])
                cell['index']=len(cells)
                if script:
                    cell['script']='jobs/'+str(cell['index'])+'.sh';files[cell['script']]=script.encode()
                cells.append(cell);images.update(material)
        except (StopIteration,*BAD) as exc:
            problem=dict(location,reason=str(exc) or type(exc).__name__)
            if isinstance(exc,MissingWorkflow):problem['source_endpoint']=exc.endpoint
            if isinstance(exc,MissingInventory):problem['inventory_request']=exc.request
            blocked.append(problem)
    if not blocked and {c['workflow'] for c in cells if c['observed']['fault']['exit'] not in (None,0)}!=targets:
        blocked.append(dict(reason='Compiled cells do not reproduce all target failure endpoints'))
    report['compiled_jobs']=len(cells)
    if blocked:return report,None
    patch=source/'developer-fix.patch'
    if digest(patch)!=prep['patch_sha256']:raise ValueError('Developer patch hash mismatch')
    inputs['developer.patch']=patch
    previous=source/'developer-applicability.json'
    applicability=load(previous) if previous.exists() else {}
    if (applicability.get('status')!='applicable' or applicability.get('fault') not in (row['fault'],prep['checkout'])
            or applicability.get('patched_tree')!=prep['patched_tree'] or applicability.get('patch_sha256')!=prep['patch_sha256']):
        import sys
        sys.path.insert(0,str(ROOT.parent/'benchmark'))
        try:
            from patch_applicability import inspect_patch
        finally:
            sys.path.pop(0)
        applicability=inspect_patch(repo,prep['checkout'],patch)
    if applicability.get('status')!='applicable' or applicability.get('patched_tree')!=prep['patched_tree']:
        blocked.append(dict(reason='Patch applicability or syntax unverified',details=applicability.get('issues')))
        return report,None
    files['applicability.json']=json.dumps(applicability,sort_keys=True).encode()
    files['replay.py']=(ROOT/'bundle_runtime.py').read_bytes()
    spec=dict(format='workflow-bundle-v1',task=task_id,fault=row['fault'],success=row['success'],
              checkout=prep['checkout'],trees=dict(fault=prep['fault_tree'],developer=prep['patched_tree']),
              cells=cells,scope=sorted(scope),targets=sorted(targets))
    return report,(repo,spec,files,inputs,images)


def link_file(src,dst):
    dst.parent.mkdir(parents=True,exist_ok=True)
    try:os.link(src,dst)
    except OSError:shutil.copyfile(src,dst)


def assemble(parts):
    repo,spec,files,inputs,images=parts
    # Bind publication to all generated instructions, source checkout, patch, and image IDs.
    key=canonical([spec,{k:hashlib.sha256(v).hexdigest() for k,v in files.items()},digest(inputs['developer.patch']),
                   sorted(images)])
    parent=GENERATED/spec['task'];parent.mkdir(parents=True,exist_ok=True)
    target=parent/key
    if (target/'manifest.json').exists():return target
    with tempfile.TemporaryDirectory(dir=parent) as tmp:
        bundle=Path(tmp)/'package';bundle.mkdir()
        for name,raw in files.items():
            p=bundle/name;p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(raw)
        for name,path in inputs.items():link_file(path,bundle/name)
        image_files={}
        for img,material in images.items():
            name='images/'+img.split(':')[1]+'.tar';path=bundle/name;path.parent.mkdir(exist_ok=True)
            if material:
                link_file(material['tar'],path)
            else:
                subprocess.run(['docker','save','-o',path,img],check=True,timeout=300)
            image_files[img]=name
        tree=spec['trees']['fault']
        objects=[spec['checkout'],*[line.split()[0].decode() for line in git(repo,'rev-list','--objects',tree).splitlines()]]
        with (bundle/'fault.pack').open('wb') as fp:
            subprocess.run(['git','-C',repo,'pack-objects','--stdout'],input=('\n'.join(objects)+'\n').encode(),stdout=fp,check=True)
        hashes={str(p.relative_to(bundle)):digest(p) for p in bundle.rglob('*') if p.is_file()}
        for img,material in images.items():
            if material and hashes[image_files[img]]!=material['sha']:raise ValueError('Frozen runtime archive changed')
        for name in inputs:
            if name.startswith('logs/') and hashes[name]!=Path(name).stem:raise ValueError('Historical log changed during packaging')
        save(bundle/'manifest.json',dict(spec,files=hashes,images=image_files))
        bundle.rename(target)
    return target


def dispatchable(rows,errors=None):
    eligible={r['id']:r for r in rows}
    index=STATE/'latest.json'
    if not index.is_file():return
    for task,key in load(index)['ready'].items():
        if task not in eligible or not re.fullmatch('[a-f0-9]{64}',key):continue
        try:
            path=GENERATED/task/key;manifest=path/'manifest.json'
            m=load(manifest);r=eligible[task]
            if (m['fault'],m['success'])!=(r['fault'],r['success']) or m['files']['developer.patch']!=digest(ROOT/'tasks'/task/'developer-fix.patch'):continue
            if set(m['scope'])!=set(load(history_path(r))['success_scope']):continue
            yield hashlib.sha256((digest(manifest)+digest(ROOT/'bundle_runtime.py')).encode()).hexdigest(),(path,'generated')
        except BAD as exc:
            if errors is not None:errors.append(dict(task=task,reason=str(exc)))


def scan(task_id=None,pull=False):
    archive,profiles,errors,checksums=inventory()
    rows=candidates()
    if task_id:
        rows=[r for r in rows if r['id']==task_id]
        if not rows:raise ValueError('Task is not a current eligible candidate')
    ready={};counts=Counter();results=[]
    for row in rows:
        try:
            report,parts=plan(row,archive,profiles,checksums,pull)
            if parts:
                bundle=assemble(parts);ready[row['id']]=bundle.name;report['bundle']=str(bundle)
        except BAD as exc:
            report=dict(task=row['id'],blockers=[dict(reason=repr(exc))])
        counts.update({b['reason'] for b in report['blockers']})
        save(STATE/'tasks'/row['id']/'plan.json',report)
        results.append(report)
    if not task_id:
        save(STATE/'latest.json',dict(updated=time.time(),considered=len(rows),ready=ready,
                                       held=len(rows)-len(ready),blocker_counts=counts,archive_errors=errors))
    return results


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--task');p.add_argument('--watch',action='store_true')
    p.add_argument('--pull-images',action='store_true',help='prepare missing digest-pinned OCI images before offline replay')
    args=p.parse_args()
    if args.watch and args.task:p.error('--watch scans the full queue')
    STATE.mkdir(parents=True,exist_ok=True)
    with (STATE/'factory.lock').open('a') as fp:
        while True:
            fcntl.flock(fp,fcntl.LOCK_EX)
            try:
                rows=scan(args.task,args.pull_images)
                print(json.dumps(dict(considered=len(rows),ready=[r['task'] for r in rows if r.get('bundle')]),ensure_ascii=False),flush=True)
            finally:
                fcntl.flock(fp,fcntl.LOCK_UN)
            if not args.watch or len(load(OUT/'accepted.json'))>=100:break
            time.sleep(300)


if __name__=='__main__':
    main()
