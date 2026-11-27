"""Run the pinned formatter as a necessary-condition check for catalog-only text patches."""
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys

CATALOG = 'src/api/json/catalog.json'
ANSI = re.compile(r'\x1b\[[0-?]*[ -/]*[@-~]')

def formatter_verdict(output, returncode=None):
    """Classify this single-file hook. Older transcripts do not record an exit code."""
    lines = [line.strip() for line in ANSI.sub('', output).splitlines()]
    headers = [m.group(1) for line in lines if (m := re.fullmatch(r'prettier\.+(Failed|Passed)', line))]
    if headers == ['Passed'] and returncode in (None, 0):
        return 'format_pass'
    if headers != ['Failed'] or returncode not in (None, 1):
        return 'inconclusive'
    names_file = any(line in ('[warn] ' + CATALOG, CATALOG) for line in lines)
    modified = '- files were modified by this hook' in lines
    style_warning = any(line.lower().startswith('[warn] code style issues ') for line in lines)
    if '- hook id: prettier' in lines and names_file and (modified or style_warning):
        return 'format_failure'
    return 'inconclusive'

def main():
    import worker
    spec=next(t for t in json.loads(Path('/registry.json').read_text()) if t['id']==sys.argv[1])
    name=CATALOG
    if spec['changed']!=[name] or 'pre-commit run --all-files' not in spec['workflows']['pre-commit-checks']:
        raise ValueError('Only the same catalog file and upstream pre-commit hook are supported')
    worker.prepare(spec,spec['bad'])
    base=worker.run(spec,'pre-commit-checks')
    if base['outcome']!='failure' or 'prettier' not in base.get('hooks',[]):
        raise ValueError('Formatter failed to reproduce its baseline')
    for patch in sorted(Path('/candidates').glob('*/candidate.patch')):
        digest=hashlib.sha256(patch.read_bytes()).hexdigest()
        if patch.parent.name!=digest:raise ValueError('patch digest')
        worker.command(['git','reset','--hard','-q',spec['bad']])
        worker.command(['git','apply','--index',str(patch)])
        if worker.command(['git','diff','--cached','--name-only'],capture_output=True).stdout.strip()!=name:
            raise ValueError('unexpected patch scope')
        proc=subprocess.run(['pre-commit','run','prettier','--files',name],cwd=worker.SRC,
                            stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True)
        print('FORMAT_RESULT '+json.dumps(dict(task=spec['id'],fault=spec['bad'],patch_sha256=digest,
                    returncode=proc.returncode,outcome=formatter_verdict(proc.stdout,proc.returncode),
                    output=proc.stdout)),flush=True)
if __name__=='__main__':main()
