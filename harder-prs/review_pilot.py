"""Review all prior stable tasks and probe whether the reference's schema changes are necessary."""
from pathlib import Path
import json,subprocess as sp,sys,csv,re
from concurrent.futures import ThreadPoolExecutor
root=Path(__file__).resolve().parent;b=root.parent/'benchmark';sys.path.insert(0,str(b))
from replay import execute
tables=[];jobs=[]
for t in json.loads((b/'verified.json').read_text()):
 n=t['number'];files=t['changed']
 schema=[f for f in files if f.startswith('src/schemas/')]
 other=[f for f in files if f not in schema]
 failure=(b/'calibration'/t['id']/'bad-validate-1.log').read_text()
 err=next((line.strip() for line in failure.splitlines() if line.startswith(('>>','Error:','SyntaxError:'))),'')
 err=re.sub(r'\x1b\[[0-9;]+m','',err)
 if n=='5558':cls='hard: complementary dependency and formatter constraints'
 elif len(files)==1 and files[0]=='src/api/json/catalog.json':cls='catalog-only; keep in stable pool'
 elif schema and other:cls='multi-file schema/fixture; evaluate schema-only contribution'
 else:cls='schema-only; review semantic complexity separately'
 tables.append([t['id'],t['pr'],'3x fault/fix stable + gold scored',cls,len(files),err])
 if schema and other and n in {'6413','6132','5998','5915','5603','5529','5301','5790','5717','5447'}:
  d=root/'controls'/t['id']/'without-schema-change';d.mkdir(parents=True,exist_ok=True)
  patch=d/'partial.patch'
  # Include both endpoints of every rename outside the schema directory.
  content=sp.check_output(['git','-C',str(b/'sources/SchemaStore__schemastore'),'diff','--binary',t['bad'],t['fix'],'--','.',':(exclude)src/schemas/**'])
  if patch.exists() and patch.read_bytes()!=content:
   d=d/'all-rename-endpoints';d.mkdir(exist_ok=True);patch=d/'partial.patch'
  patch.write_bytes(content);jobs.append((t,d,patch))
with (root/'pilot-review.tsv').open('w') as f:
 w=csv.writer(f,delimiter='\t',lineterminator='\n');w.writerow(['id','pr','existing_replay','review','changed_files','baseline_diagnostic']);w.writerows(tables)
def run(j):
 t,d,patch=j
 if (d/'bad-validate-1.json').exists():return
 v=execute(t,'bad','validate',1,d,patch);print(t['id'],v['outcome'],v.get('step'),flush=True)
with ThreadPoolExecutor(8) as p:list(p.map(run,jobs))
