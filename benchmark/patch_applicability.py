"""Check one patch against an exact Git tree, without running repository code."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
from tempfile import TemporaryDirectory, NamedTemporaryFile
from xml.etree import ElementTree

class Unverified(Exception):
    pass

def run(argv, data=None):
    return subprocess.run(argv, input=data, capture_output=True, timeout=60,
                          env={k:v for k,v in os.environ.items() if not k.startswith('GIT_') and k not in ('NODE_OPTIONS','BASH_ENV','ENV')})

def git(folder, *args, data=None):
    return run(['git', '-C', str(folder), *args], data)

def required(result):
    if result.returncode:
        raise Unverified(result.stderr.decode(errors='replace')[:350])
    return result.stdout

def syntax(path, data):
    ext=Path(path).suffix.lower()
    if ext in {'.py','.pyi'}:
        compile(data,path,'exec',dont_inherit=True)
        return 'python compile'
    if ext in {'.json','.jsonc'}:
        if ext=='.jsonc':
            # Keep strings (including URLs and escaped quotes) intact. Replace
            # comments with whitespace so adjacent invalid tokens stay separate.
            tokens = re.compile(rb'"(?:[^"\\]|\\.)*"|//[^\r\n]*|/\*.*?\*/', re.S)
            data=tokens.sub(lambda m:b' ' if m[0].startswith(b'/') else m[0], data)
        def invalid_constant(value):
            raise ValueError('invalid JSON constant '+value)
        json.loads(data,parse_constant=invalid_constant)
        return ext[1:]
    if ext in {'.yaml','.yml'}:
        import yaml
        list(yaml.compose_all(data,Loader=yaml.SafeLoader))
        return 'yaml'
    if ext in {'.xml','.xsd','.csproj','.fsproj','.props'}:
        ElementTree.fromstring(data)
        return 'xml'
    if ext=='.toml':
        try:import tomllib as toml
        except ImportError:
            try:import tomli as toml
            except ImportError:raise Unverified('TOML parser unavailable')
        toml.loads(data.decode('utf-8'))
        return 'toml'
    if ext=='.txt' and b'\x00' not in data:
        data.decode('utf-8')
        return 'plain text'
    if ext in {'.mjs','.cjs'}:
        mode='module' if ext=='.mjs' else 'commonjs'
        cmd=['node','--check','--input-type='+mode]
    elif ext=='.go':
        cmd=[shutil.which('gofmt') or '/usr/local/go/bin/gofmt']
    elif ext=='.bash' or (ext=='.sh' and re.search(rb'^#![^\n]*\bbash\b',data)):
        cmd=['bash','--noprofile','--norc','-n']
    elif ext=='.sh' and re.search(rb'^#![^\n]*\b(?:da)?sh\b',data):
        cmd=['sh','-n']
    elif ext=='.rb':
        cmd=['ruby','--disable-gems','-c']
    elif ext=='.php':
        cmd=['php','-n','-l']
    else:
        raise Unverified('No syntax checker configured for '+path)
    proc=run(cmd,data)
    if proc.returncode:
        if proc.returncode<0:raise Unverified('syntax checker interrupted')
        raise ValueError((proc.stderr or proc.stdout).decode(errors='replace')[:350])
    return Path(cmd[0]).name

def is_workflow_path(path):
    return Path(path).parent.as_posix() == ".github/workflows" and path.endswith((".yml", ".yaml"))

def inspect_patch(source, fault, patch):
    content=patch.read_bytes()
    report=dict(fault=fault,patch_sha256=hashlib.sha256(content).hexdigest(),files=[],status='unverified')
    if not re.fullmatch(r'(?:[0-9a-f]{40}|[0-9a-f]{64})',fault):
        return dict(report,reason='Exact fault commit SHA required')
    if source is None or not source.is_dir():
        return dict(report,reason='Fault repository unavailable')
    try:
        required(git(source,'cat-file','-e',fault+'^{commit}'))
        objects=required(git(source,'rev-parse','--path-format=absolute','--git-path','objects')).rstrip(b'\n')
        with TemporaryDirectory() as temp:
            repo=Path(temp)
            fmt=required(git(source,'rev-parse','--show-object-format')).decode().strip()
            required(run(['git','init','--quiet','--bare','--object-format='+fmt,temp]))
            (repo/'objects/info/alternates').write_bytes(objects+b'\n')
            required(git(repo,'read-tree',fault))
            applied=git(repo,'apply','--cached','--whitespace=nowarn','-',data=content)
            if applied.returncode:
                message=applied.stderr.decode(errors='replace')
                if re.search(r'missing blob|unable to read|could not read|invalid object|unable to write|cannot create|no space',message,re.I):
                    raise Unverified(message[:350])
                return dict(report,status='inapplicable',reason='Patch did not apply cleanly',detail=message[:350])
            fields=required(git(repo,'diff','--cached','--no-renames','--name-status','-z',fault)).split(b'\0')[:-1]
            if not fields:return dict(report,status='inapplicable',reason='Empty change')
            unknown=[];invalid=[]
            for status,raw in zip(fields[::2],fields[1::2]):
                path=os.fsdecode(raw)
                row=dict(path=path,change=status.decode());report['files'].append(row)
                if is_workflow_path(path):
                    invalid.append(path+': CI workflow definition is fixed')
                    continue
                if status==b'A':
                    invalid.append(path+': new path');continue
                if status==b'D':
                    row['syntax']='deleted existing path';continue
                if status!=b'M':
                    unknown.append(path+': unsupported file type change');continue
                entry=required(git(repo,'ls-files','--stage','-z','--',':(literal)'+path)).split(b'\t',1)[0].split()
                if not entry or entry[0] not in {b'100644',b'100755'}:
                    unknown.append(path+': non-regular file');continue
                data=required(git(repo,'cat-file','blob',entry[1].decode()))
                try:row['syntax']=syntax(path,data)
                except (Unverified,OSError,ImportError,subprocess.TimeoutExpired,RecursionError) as exc:
                    row['checker_error']=str(exc);unknown.append(path)
                except (ValueError,SyntaxError,ElementTree.ParseError) as exc:
                    row['syntax_error']=str(exc)[:350];invalid.append(path)
                except Exception as exc:
                    import yaml
                    if not isinstance(exc,yaml.YAMLError):raise
                    row['syntax_error']=str(exc)[:350];invalid.append(path)
            report['status']='inapplicable' if invalid else 'unverified' if unknown else 'applicable'
            report['issues']=invalid+unknown
            report['patched_tree']=required(git(repo,'write-tree')).decode().strip()
    except (Unverified,OSError,subprocess.TimeoutExpired) as exc:
        report['reason']=str(exc)
    return report

def record(source,fault,patch,output):
    report=inspect_patch(source,fault,patch)
    output.parent.mkdir(exist_ok=True,parents=True)
    with NamedTemporaryFile('w',dir=output.parent,delete=False) as f:
        json.dump(report,f,indent=2,ensure_ascii=True);f.write('\n')
    Path(f.name).replace(output)
    return report

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source',type=Path,required=True);parser.add_argument('--fault',required=True)
    parser.add_argument('--patch',type=Path,required=True);parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    result=record(args.source,args.fault,args.patch,args.output)
    print(result['status'],args.output)
    raise SystemExit({'applicable':0,'inapplicable':1,'unverified':2}[result['status']])
