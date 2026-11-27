"""Top up historical job transcripts and verify each of the eight material categories."""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import csv,gzip,hashlib,json,os,re,shutil,sys,zipfile
import yaml
from collect import ROOT,H,load,save,fetch,api,parse,stepclass

def normalize(text):
    return re.sub(r'[^\w]+','',text).casefold()
def log_categories(d,folder):
    labels=[];byid={r['id']:r for r in d['workflow_runs']}
    for x in d['execution_logs']:
        fp=folder/x['file'];run=byid.get(x.get('run_id'))
        if run and run['conclusion']!='failure':continue
        def add(stream,member):
            for item in parse(stream,member):
                labels.append(dict(item,source_file=x['file'],run_id=x.get('run_id'),job_id=x.get('job_id'),method='keyword_in_failed_job_log_unreviewed'))
        if x['source']=='github_failed_job':
            with gzip.open(fp,'rb') as f:add(f,None)
        elif x['source']=='github_run_archive' and run:
            names={normalize(j['name']) for j in run['jobs'] if j['conclusion']=='failure'}
            with zipfile.ZipFile(fp) as z:
                for n in z.namelist():
                    if '/' in n or not n.endswith('.txt') or normalize(re.sub(r'^\d+_','',n[:-4])) not in names:continue
                    with z.open(n) as f:add(f,n)
                    if len(labels)>8:break
        elif x['source']=='local_replay' and x.get('verdict'):
            v=load(folder/x['verdict'])
            if v.get('outcome')=='failure' or isinstance(v.get('exit'),int) and v['exit']!=0:
                with fp.open('rb') as f:add(f,None)
        if len(labels)>8:break
    return labels
def finalize(row):
    folder=ROOT/'tasks'/row['id'];file=folder/'task.json';d=load(file)
    for r in d['workflow_runs']:
        runid=r['id']
        if r['conclusion']!='failure' or any(x.get('run_id')==runid for x in d['execution_logs']):continue
        if any(str(runid)+' log expired' in v for v in d['limitations']):continue
        jobs=[j for j in r['jobs'] if j['conclusion']=='failure']
        def priority(j):
            s=' '.join(a['name'] for a in j['steps'] or [] if a['conclusion']=='failure')
            return (bool(re.search('test|lint|check|compile|build|analysis',s,re.I)),bool(s))
        jobs.sort(key=priority,reverse=True)
        for j in jobs[:1]:
            jid=j['id'];plain=folder/'logs/github'/('job-'+str(jid)+'.txt');gz=Path(str(plain)+'.gz')
            ok,why=fetch(['gh','api','--allow-escape-sequences','repos/'+row['repo']+'/actions/jobs/'+str(jid)+'/logs'],plain)
            d['limitations']=[x for x in d['limitations'] if not x.startswith('job log '+str(jid)+' ')]
            if not ok:
                d['limitations'].append('job log '+str(jid)+' '+why);continue
            with plain.open('rb') as a,gzip.open(gz,'wb') as b:shutil.copyfileobj(a,b)
            plain.unlink()
            d['execution_logs'].append(dict(source='github_failed_job',phase=r['phase'],run_id=runid,job_id=jid,file=str(gz.relative_to(folder))))
    cls=log_categories(d,folder)
    supplemental=[]
    for r in d['workflow_runs']:
        if r['conclusion']!='failure':continue
        for j in r['jobs']:
            failures=[s['name'] for s in j['steps'] or [] if s['conclusion']=='failure']
            if failures:supplemental.append(dict(run_id=r['id'],job=j['name'],steps=failures,method='github_step_conclusion'))
    d['failure_classification']=cls+supplemental
    d['coverage']['failure_classification']='present' if cls else 'partial' if supplemental else 'missing'
    d['coverage']['execution_logs']='present' if d['execution_logs'] else 'missing'
    from early_screen import coverage_with_steps
    d['coverage'] = coverage_with_steps(d)
    # Names, dates and links refer to source commits, not to a subsequent replay.
    for k in ('fault','repair'):
        sha=d['commits'][k];d['commits'][k+'_url']='https://github.com/'+row['repo']+'/commit/'+sha
        dates=set()
        for run in d['workflow_runs']:
            if run['phase']!=k:continue
            from collect import run_metadata
            meta=run_metadata(row,run['id'],('head_commit',))
            head=(meta.get('head_commit') or {})
            if head.get('id')==sha and head.get('timestamp'):dates.add(head['timestamp'])
        if dates:d['commits'][k+'_date']=sorted(dates)[0]
    patch=d['developer_patch']
    if patch['file']:
        raw=(folder/patch['file']).read_bytes()
        patch['sha256']=hashlib.sha256(raw).hexdigest()
        names=[]
        for line in raw.splitlines():
            if line.startswith((b'+++ b/',b'--- a/')):names.append(line[6:].decode(errors='replace').rstrip())
        patch['changed_files']=sorted(set(names))
        patch['comparison_url']=f"https://github.com/{row['repo']}/compare/{row['fault']}...{row['repair']}"
    d['cross_workflow_evidence']='locally_calibrated' if row['stable'] else 'observed_in_github_history; causal_attribution_unverified'
    absolute_names=[]
    for x in d['execution_logs']:
        p=folder/x['file']
        assert p.is_file() and p.stat().st_size>0
        if x['source']=='github_failed_job':
            with gzip.open(p,'rb') as inp:assert inp.read(100).strip()
    for side,paths in d['workflows'].items():
        for pth,rel in paths.items():
            doc=yaml.safe_load((folder/rel).read_bytes())
            assert isinstance(doc,dict) and 'jobs' in doc,(row['id'],pth)
    for phase in ('fault','repair'):
        rs=[x for x in d['workflow_runs'] if x['phase']==phase]
        assert len({x['workflow'] for x in rs}) >= 2, (row['id'], phase, 'workflow count')
        assert all(x['head_sha']==row[phase] for x in rs), (row['id'], phase, 'SHA mismatch')
        assert (any(x['conclusion']=='failure' for x in rs) if phase=='fault' else all(x['conclusion']=='success' for x in rs))
    if row.get('native_episode'):
        n=ROOT.parent/row['native_episode']
        ep=load(n/'episode.json');d['developer_patch']['recreates_reference_tree']=ep['developer_fix']['recreates_fix_tree']
        if (n/'repository.json').exists():d['repository']['upstream_metadata']=load(n/'repository.json')
    d['material_count']=sum(x=='present' for x in d['coverage'].values());save(file,d)
    return d
def publish(rows,ds):
    fields=list(ds[0]['coverage'])
    detail=[];count=Counter();coverage={k:Counter(d['coverage'][k] for d in ds) for k in fields}
    for d in ds:
        r=d['repository'];phase=d['coverage'];cnt=d['material_count'];count[cnt]+=1
        detail.append(dict(id=d['id'],repo=r['repo'],language=r['language'],pr=r['pr'],stars=r['stars'],workflow_count=len({w['workflow'] for w in d['workflow_runs']}),local_stability=d['local_stability'],difficulty=d['difficulty'],material_count=cnt,**phase,file='tasks/'+d['id']+'/task.json'))
    with (ROOT/'catalog.csv').open('w',newline='') as out:
        writer=csv.DictWriter(out,fieldnames=list(detail[0]));writer.writeheader();writer.writerows(detail)
    with (ROOT/'tasks.jsonl').open('w') as out:
        for item in ds:out.write(json.dumps(item,ensure_ascii=False,separators=(',',':'))+'\n')
    assert len(ds)==len({r['pr'].casefold() for r in detail})==100
    def log_source(d,t):return any(x['source'] in t for x in d['execution_logs'])
    summary=dict(tasks=len(ds),repositories=len({r['repo'].casefold() for r in detail}),primary_languages=Counter(r['language'] for r in detail),minimum_repository_stars=min(d['repository']['stars'] for d in ds),workflow_counts=Counter(r['workflow_count'] for r in detail),materials=coverage,
        all_eight_present=count[8],material_count_distribution=count,locally_stable=sum(r['local_stability']=='verified' for r in detail),reviewed_high_and_locally_stable=sum(r['difficulty']=='high' and r['local_stability']=='verified' for r in detail),tasks_with_upstream_transcripts=sum(log_source(d,{'github_failed_job','github_run_archive'}) for d in ds),tasks_with_local_transcripts=sum(log_source(d,{'local_replay'}) for d in ds))
    save(ROOT/'summary.json',summary);print(json.dumps(summary,ensure_ascii=False),flush=True)
if __name__=='__main__':
    rows=load(ROOT/'selection.json')
    with ThreadPoolExecutor(12) as pool:ds=list(pool.map(finalize,rows))
    publish(rows,ds)
