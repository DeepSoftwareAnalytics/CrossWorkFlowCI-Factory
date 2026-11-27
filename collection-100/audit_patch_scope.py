"""Reconcile archived PRs with the current size threshold and audit their developer patches."""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import csv
import hashlib
from pathlib import Path
import sys
from collect import ROOT,load,save
from pr_scope import changed_files,size_status
sys.path.insert(0,str(ROOT.parent/'benchmark'))
from patch_applicability import is_workflow_path, record

OUT=ROOT/'recent-90d'
def source_for(slug,fault):
    for base in (ROOT.parent/'benchmark/sources',ROOT.parent/'harder-prs/sources'):
        source=base/slug.replace('/','__')
        if source.is_dir():
            from patch_applicability import git
            if git(source,'cat-file','-e',fault+'^{commit}').returncode==0:return source
    return None

def developer_check(folder,slug,fault):
    patch=folder/'developer-fix.patch'
    if not patch.is_file():return {'status':'unverified','reason':'missing diff'}
    report=folder/'developer-applicability.json'
    source=source_for(slug,fault)
    if report.is_file() and source is not None and (folder/'task.json').is_file():
        prior=load(report)
        task=load(folder/'task.json')
        if (prior.get('status')=='applicable' and prior.get('fault')==fault==task['commits']['fault']
                and prior.get('patch_sha256')==hashlib.sha256(patch.read_bytes()).hexdigest()
                and prior.get('patched_tree') and prior.get('files')
                and not any(is_workflow_path(f['path']) for f in prior['files'])
                and all(f.get('syntax') or f.get('change')=='D' for f in prior['files'])):
            from patch_applicability import git
            tree=git(source,'rev-parse',task['commits']['repair']+'^{tree}')
            if tree.returncode==0 and tree.stdout.decode().strip()==prior['patched_tree']:
                return prior
    return record(source,fault,patch,report)

def audit(row):
    name,pr,stable=row
    count=changed_files(pr);state=size_status(count)
    out=dict(id=name,pr=pr,pr_changed_files=count,size_status=state,local_stable=stable)
    if state=='eligible':
        path=ROOT/'tasks'/name/'task.json'
        if path.exists():
            task=load(path)
            out['developer_patch_applicability']=developer_check(path.parent,task['repository']['repo'],task['commits']['fault'])['status']
        else:out['developer_patch_applicability']='unverified'
    return out

def main():
    rows={r['pr'].casefold():(r['id'],r['pr'],r['local_stability']=='verified') for r in csv.DictReader((OUT/'catalog.csv').open())}
    for r in load(OUT/'combined-manifest.json')['supplemental_candidates']:
        rows.setdefault(r['pr'].casefold(),(r['id'],r['pr'],False))
    for r in load(OUT/'quick-search/archive-results.json').values():
        if 'task' in r:rows.setdefault(r['pr'].casefold(),(r['id'],r['pr'],False))
    with ThreadPoolExecutor(6) as pool:result=list(pool.map(audit,rows.values()))
    counts=Counter(r['size_status'] for r in result)
    eligible=[r for r in result if r['size_status']=='eligible']
    save(OUT/'quick-search/eligible-catalog.json',dict(max_changed_files=15,archive_total=len(rows),scope_counts=counts,
         eligible_local_stable=sum(r['local_stable'] for r in eligible),developer_applicability=Counter(r['developer_patch_applicability'] for r in eligible),rows=result))
    print('whole PR size',dict(counts),'locally stable within size limit',sum(r['local_stable'] for r in eligible),flush=True)
if __name__=='__main__':main()
