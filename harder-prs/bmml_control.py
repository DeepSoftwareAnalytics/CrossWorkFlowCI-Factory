"""Check that the original BMML acceptance fixtures distinguish structurally placed but permissive schemas."""
import json,os,subprocess as sp,tempfile,sys
from pathlib import Path
root=Path(__file__).resolve().parent;bench=root.parent/'benchmark';sys.path.insert(0,str(bench))
from replay import execute
t=next(t for t in json.loads((bench/'verified.json').read_text()) if t['number']=='5301')
out=root/'controls'/t['id']/'without-meta-contract';out.mkdir(exist_ok=True)
repo=bench/'sources/SchemaStore__schemastore';path='src/schemas/json/bmml.json'
with tempfile.TemporaryDirectory() as tmp:
 env=dict(os.environ,GIT_INDEX_FILE=tmp+'/index',GIT_OBJECT_DIRECTORY=tmp,GIT_ALTERNATE_OBJECT_DIRECTORIES=str(repo/'objects'))
 def git(*args,data=None):return sp.check_output(['git','-C',repo,*args],env=env,input=data)
 git('read-tree',t['fix'])
 obj=json.loads(git('show',t['fix']+':'+path))
 meta=obj['$defs']['Meta'];meta['required'].remove('portfolio');del meta['allOf']
 blob=git('hash-object','-w','--stdin',data=(json.dumps(obj,ensure_ascii=False,indent=2)+'\n').encode()).decode().strip()
 git('update-index','--cacheinfo','100644,'+blob+','+path)
 patch=out/'partial.patch';patch.write_bytes(git('diff','--binary','--cached',t['bad']))
print(execute(t,'bad','validate',1,out,patch))
