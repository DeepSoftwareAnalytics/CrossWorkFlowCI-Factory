"""Resolve historical workflow calls and inline the subset with reproducible inputs."""
from base64 import b64decode
from hashlib import sha1, sha256
from pathlib import PurePosixPath
import re
import subprocess

import yaml
from audit import cached

FILE = r'\.github/workflows/[A-Za-z0-9_.-]+\.ya?ml'
REPO = r'[\w.-]+/[\w.-]+'
SHA = r'[a-f0-9]{40}'


class MissingWorkflow(ValueError):
    def __init__(self, endpoint):
        super().__init__('Pinned reusable workflow source not cached: ' + endpoint)
        self.endpoint = endpoint


def pinned_call(uses, repository, entry):
    if uses.startswith('./') and re.fullmatch(FILE, uses[2:]):
        owner, path, ref = repository, uses[2:], None
    else:
        match = re.fullmatch(f'({REPO})/({FILE})@([^\\s@]+)', uses)
        if not match:
            raise ValueError('Invalid reusable workflow reference: ' + uses)
        owner, path, ref = match.groups()
        if re.fullmatch(SHA, ref):
            return owner, path, ref
    route = f"repos/{repository}/actions/runs"
    listed = cached(f"{route}?head_sha={entry['head']}&per_page=100&page=1") or {}
    runs = [*listed.get('workflow_runs', []), cached(f"{route}/{entry['run']}"),
            cached(f"{route}/{entry['run']}/attempts/{entry['attempt']}")]
    revisions = set()
    for run in runs:
        if not run or (run.get('id'),run.get('run_attempt'),run.get('head_sha'),run.get('path')) != (
                entry['run'],entry['attempt'],entry['head'],entry['path']):
            continue
        for item in run.get('referenced_workflows') or []:
            name, _, recorded_ref = item.get('path','').partition('@')
            if name.casefold() != f'{owner}/{path}'.casefold():
                continue
            if ref and recorded_ref not in (ref, 'refs/heads/'+ref, 'refs/tags/'+ref):
                continue
            if re.fullmatch(SHA, item.get('sha','')):
                revisions.add(item['sha'])
    if len(revisions) != 1:
        raise ValueError('Missing unambiguous run-attempt revision for reusable workflow: ' + uses)
    return owner, path, revisions.pop()


def read_pinned(owner, path, revision, repo, repository):
    if owner.casefold() == repository.casefold():
        obj = subprocess.run(['git','-C',repo,'show',revision+':'+path],capture_output=True)
        if obj.returncode == 0:
            return obj.stdout
    endpoint = f'repos/{owner}/contents/{path}?ref={revision}'
    src = cached(endpoint)
    if not src:
        raise MissingWorkflow(endpoint)
    if src.get('encoding')!='base64' or src.get('type')!='file' or src.get('path')!=path:
        raise ValueError('Unexpected GitHub Contents response for '+endpoint)
    raw = b64decode(''.join(src['content'].split()),validate=True)
    if sha1(b'blob '+str(len(raw)).encode()+b'\0'+raw).hexdigest()!=src.get('sha'):
        raise ValueError('Reusable workflow Git blob mismatch')
    return raw


def expand_calls(doc, repository, repo, entry, files, evidence):
    if not any('uses' in job for job in doc['jobs'].values()):
        return doc
    jobs = {}
    groups = {}
    for key, caller in doc['jobs'].items():
        if 'uses' not in caller:
            jobs[key] = dict(caller)
            groups[key] = [key]
            continue
        owner, path, revision = pinned_call(caller['uses'],repository,entry)
        raw = read_pinned(owner,path,revision,repo,repository)
        name = 'reusable/'+owner+'/'+revision+'/'+PurePosixPath(path).name
        files[name] = raw
        evidence[key] = dict(uses=caller['uses'],commit=revision,path=name,sha256=sha256(raw).hexdigest())
        child = yaml.load(raw,Loader=yaml.BaseLoader)
        if not isinstance(child,dict) or not isinstance(child.get('jobs'),dict):
            raise ValueError('Invalid reusable workflow: '+path)
        evidence[key]['jobs']=list(child['jobs'])
        extra = set(caller)-{'uses','name','needs'}
        if extra:
            raise ValueError('Frozen workflow needs caller semantics: '+', '.join(sorted(extra)))
        if set(child)-{'name','on','jobs','env'} or not child['jobs']:
            raise ValueError('Frozen workflow needs child workflow settings: '+path)
        trigger = child.get('on')
        contract = trigger.get('workflow_call') if isinstance(trigger,dict) else None
        if not (trigger=='workflow_call' or isinstance(trigger,list) and 'workflow_call' in trigger or
                isinstance(trigger,dict) and 'workflow_call' in trigger):
            raise ValueError('Frozen workflow has no workflow_call trigger: '+path)
        if contract or doc.get('env'):
            raise ValueError('Frozen workflow needs reusable input, output, secret or environment binding: '+path)
        groups[key] = []
        for local, config in child['jobs'].items():
            if not isinstance(config,dict) or 'uses' in config or 'strategy' in config:
                raise ValueError('Frozen workflow needs nested call or child matrix expansion: '+path)
            ident = key+'/'+local
            job = dict(config,name=caller.get('name',key)+' / '+config.get('name',local))
            if child.get('env'):
                job['env']={**child['env'],**job.get('env',{})}
            needs = config.get('needs',[])
            needs = [needs] if isinstance(needs,str) else needs
            if not isinstance(needs,list) or any(n not in child['jobs'] for n in needs):
                raise ValueError('Unknown child workflow prerequisite')
            parents = caller.get('needs',[])
            parents = [parents] if isinstance(parents,str) else parents
            job['needs']=[key+'/'+n for n in needs]+list(parents)
            jobs[ident]=job
            groups[key].append(ident)
    for job in jobs.values():
        needs=job.get('needs',[])
        needs=[needs] if isinstance(needs,str) else needs
        if needs:
            job['needs']=[cell for n in needs for cell in groups.get(n,[n])]
    return dict(doc,jobs=jobs)
