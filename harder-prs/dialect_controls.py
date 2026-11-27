"""Test a mechanical dialect-header fix against the complete repository validator."""
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
import json, os, subprocess as sp, sys, tempfile

root=Path(__file__).resolve().parent
bench=root.parent/'benchmark'
sys.path.insert(0,str(bench))
from replay import execute

def test(t):
    repo=bench/'sources/SchemaStore__schemastore'
    out=root/'controls'/t['id']/'header-only-with-other-files'
    out.mkdir(exist_ok=True)
    if (out/'bad-validate-1.json').exists():return
    with tempfile.TemporaryDirectory() as tmp:
        # A private index starts at the gold tree. Replace only the schemas.
        env=dict(os.environ,GIT_INDEX_FILE=tmp+'/index',GIT_OBJECT_DIRECTORY=tmp,GIT_ALTERNATE_OBJECT_DIRECTORIES=str(repo/'objects'))
        def git(*args, data=None):
            return sp.check_output(['git','-C',repo,*args],input=data,env=env)
        git('read-tree',t['fix'])
        for path in (f for f in t['changed'] if f.startswith('src/schemas/')):
            old=git('show',t['bad']+':'+path)
            source=b'https://json-schema.org/draft/2020-12/schema'
            assert source in old
            blob=git('hash-object','-w','--stdin',data=old.replace(source,b'http://json-schema.org/draft-07/schema#')).decode().strip()
            git('update-index','--cacheinfo','100644,'+blob+','+path)
        patch=out/'partial.patch';patch.write_bytes(git('diff','--binary','--cached',t['bad']))
    result=execute(t,'bad','validate',1,out,patch)
    print(t['id'],result['outcome'],result.get('step'),flush=True)
if __name__=='__main__':
    tasks=json.loads((bench/'verified.json').read_text())
    with ThreadPoolExecutor(2) as pool:list(pool.map(test,[t for t in tasks if t['number'] in ('5915','5603')]))
