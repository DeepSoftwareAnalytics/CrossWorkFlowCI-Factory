"""Build an evidence-first collection of 100 unique cross-workflow CI repair PRs."""
from collections import Counter,defaultdict
from concurrent.futures import ThreadPoolExecutor,as_completed
from pathlib import Path
from urllib.parse import quote
import csv,gzip,hashlib,json,os,re,shutil,subprocess,sys,tempfile,threading,zipfile
ROOT=Path(__file__).resolve().parent
H=ROOT.parent/'harder-prs'
sys.path.insert(0,str(H))
from audit import api
import github_read
def load(p):return json.loads(p.read_text())
def save(p,obj):
    p.parent.mkdir(parents=True,exist_ok=True)
    tmp=p.with_suffix(p.suffix+'.tmp');tmp.write_text(json.dumps(obj,ensure_ascii=False,indent=1)+'\n');tmp.replace(p)
def select(limit=100):
    pool={};extra={}
    for folder in [ROOT.parent/'episodes', H/'pending-episodes']:
        for p in sorted(folder.glob('*/episode.json')):
            e=load(p);m=load(p.parent/'repository.json');url=m['pull_request']['url']
            row=dict(id=p.parent.name,repo=m['full_name'],pr=url,title=m['pull_request']['title'],merged_at=m['pull_request']['merged_at'],stars=m['stargazers_count'],language=m['language'],fault=e['fail_to_pass']['fault'],repair=e['fail_to_pass']['fix'],native_episode=str(p.parent.relative_to(ROOT.parent)),stable=folder.name=='episodes',difficulty=e['difficulty_review'],runs=e['workflow_runs'])
            if row['stars'] <= 100:continue
            if row['stable']:pool[url.lower()]=row
            else:extra[url.lower()]=row
    candidates=[]
    for p in sorted((H/'historical-evidence').glob('*.json')):
        r=load(p);url=r['pr'].lower()
        if r['stars'] <= 100 or url in pool or p.stem in {'dask__dask-12423','openstreetmap__id-tagging-schema-3170'}:continue
        if r['type']=='swap' and not r.get('later_green'):continue
        if r['repo']=='OpenAPITools/openapi-generator' and p.stem.endswith(('-25737','-25596')):continue # documented 429 on intermediate runs
        if url in extra:row=extra[url]
        else:
            pairs=r['run_evidence'];runs=defaultdict(list)
            for a,b in pairs:
                for side,x in [('fault',a),('partial' if r['type']=='swap' else 'repair',b)]:
                    runs[side].append(dict(run_id=x['id'],workflow=x['path'],conclusion=x['conclusion'],url='https://github.com/'+r['repo']+'/actions/runs/'+str(x['id'])))
            if r['type']=='swap':
                later={x['name']:x for x in r['later_runs']};before={x['id']:x['name'] for x in r['before']}
                for a,b in pairs:
                    x=later[before[a['id']]]
                    runs['repair'].append(dict(run_id=x['id'],workflow=a['path'],conclusion='success',url=x['url']))
            row=dict(id=p.stem,repo=r['repo'],pr=r['pr'],title=r['title'],merged_at=r['merged_at'],stars=r['stars'],language=r['language'],fault=r['parent'],repair=r.get('later_green') if r['type']=='swap' else r['child'],stable=False,difficulty='not_reviewed',runs=dict(runs))
            if r['type']=='swap':row['partial']=r['child']
        row['history']=p.name
        if len({w['workflow'] for w in row['runs']['repair']})<2:continue
        score=(int(url in extra),int(r['merged_at']>='2026-09-01'),len(row['runs']['repair']),int(bool(re.search('fix|regress|implement|compiler|compatib|inference|dependency',r['title'],re.I))),r['merged_at'])
        candidates.append((score,row))
    grouped=defaultdict(list)
    for score,row in sorted(candidates,key=lambda t:t[0],reverse=True):grouped[row['repo']].append(row)
    while len(pool)<limit and any(grouped.values()):
        for repo in sorted(grouped,key=lambda k:-int(bool(grouped[k] and grouped[k][0].get('native_episode')))):
            if grouped[repo] and len(pool)<limit:
                r=grouped[repo].pop(0);pool[r['pr'].lower()]=r
    assert len({r['id'] for r in pool.values()})==len(pool) and (limit!=100 or len(pool)==100)
    return list(pool.values())
if __name__=='__main__' and sys.argv[1:] == ['select']:
    data=select();save(ROOT/'selection.json',data)
    print(len(data),len({r['repo'] for r in data}),Counter(r['language'] for r in data),flush=True)
def run_metadata(row, run_id, fields):
    meta = row.get('run_metadata', {}).get(str(run_id), {})
    if (meta.get('status') == 'completed' and meta.get('run_attempt')
            and all(meta.get(k) is not None for k in fields)):
        github_read.count('run_list_reuse')
        return meta
    return api(f"repos/{row['repo']}/actions/runs/{run_id}")


def fetch(command,target):
    if target.is_file() and target.stat().st_size:
        if command[0]=='gh': github_read.count('artifact_cache_hits')
        return True,''
    target.parent.mkdir(parents=True,exist_ok=True)
    path=target.with_suffix(target.suffix+'.part')
    try:
        with path.open('wb') as out:
            done=(github_read.run if command[0]=="gh" else subprocess.run)(command,stdout=out,stderr=subprocess.PIPE,timeout=65)
        if done.returncode==0 and path.stat().st_size:
            path.replace(target);return True,''
        return False,done.stderr.decode(errors='replace').strip()[-280:]
    except subprocess.TimeoutExpired:return False,'timeout'
    finally:path.unlink(missing_ok=True)
def cp(src,dst):
    dst.parent.mkdir(parents=True,exist_ok=True)
    if not dst.exists():shutil.copyfile(src,dst)
def stepclass(line):
    tests=[
      ('dependency_resolution',r'could not resolve|unable to resolve|Could not find a version that satisfies|ERESOLVE|lock file not up.to.date|failed to resolve|no matching distribution|package .* (not found|is not available)'),
      ('infrastructure_or_network',r'too many requests|response code 429|HTTP.{0,12}429|connection timed out|no space left on device'),
      ('static_type_check',r'error TS\d+:|incompatible types|has invalid return type|undefined (method|property)|contains unknown class|mypy: error|Cannot find (module|name)|cannot find symbol|cannot be assigned'),
      ('test_assertion',r'AssertionError|AssertionFailed|expected .* (but|received)|assertion failed|failed asserting|\bassert .* == '),
      ('syntax_or_parse',r'SyntaxError|Syntax Error:|unexpected token|parse error|JSONDecodeError|expected .* got'),
      ('format_or_lint',r'Code style issues found|would reformat|formatting issues|lint problems|files were modified by this hook|eslint.{1,60}error'),
      ('compilation',r'compilation (failed|error)|error\[E\d+\]|error CS\d+|fatal error:.*No such file'),
    ]
    for label,expr in tests:
        if re.search(expr,line,re.I):return label
def evidence_lines(path):
    if path.suffix=='.zip':
        with zipfile.ZipFile(path) as z:
            names=[n for n in z.namelist() if '/' not in n and n.endswith('.txt')]
            for n in names:
                with z.open(n) as f:
                    for out in parse(f,n):yield out
    else:
        with (gzip.open(path,'rb') if path.suffix=='.gz' else path.open('rb')) as f:
            yield from parse(f,None)
def parse(stream,member):
    chosen=set()
    for nr,raw in enumerate(stream,1):
        if nr>30000:return
        if not any(term in raw.lower() for term in (b'error',b'failed',b'could not',b'cannot',b'exception',b'expected',b'incompatible',b'unknown class',b'not found',b'lint',b'warning',b'assert',b'format',b'429',b'invalid',b'mismatch')):continue
        line=re.sub(r'\x1b\[[\d;]*[a-zA-Z]','',raw[:4096].decode(errors='replace')).strip()
        if len(line)>1100:continue
        label=stepclass(line)
        if label and label not in chosen:
            yield {'label':label,'evidence':line[:540],'line':nr,'member':member}
            chosen.add(label)
        if len(chosen)>=3:return
def enrich(row):
    dest=ROOT/'tasks'/row['id'];dest.mkdir(parents=True,exist_ok=True)
    native=ROOT.parent/row['native_episode'] if 'native_episode' in row else None
    episode=load(native/'episode.json') if native else {}
    hist=load(H/'historical-evidence'/row['history']) if 'history' in row else {}
    issues=[]; metadata={k:row[k] for k in ('id','repo','pr','title','merged_at','language','stars')}
    if row.get('track')=='commit_pair':
        metadata['all_events']=True
        metadata.update({k:row[k] for k in ('event','head_branch','head_repository_id','pair_changed_files')})
    rev={'fault':row['fault'],'repair':row['repair']}
    if 'partial' in row:rev['partial']=row['partial']
    slug=row['repo'];base='repos/'+slug;patch=dest/'developer-fix.patch'
    if native:cp(native/'developer-fix.patch',patch)
    else:
        ok,err=fetch(['gh','api','-H','Accept: application/vnd.github.diff',base+'/compare/'+rev['fault']+'...'+rev['repair']],patch)
        if not ok:issues.append('developer diff: '+err)
    paths=[]
    if patch.exists():
        with patch.open('rb') as f:
            for l in f:
                if l.startswith(b'diff --git '):paths.append(l.decode(errors='replace').strip()[11:])
    if not paths and patch.exists():issues.append('downloaded response lacks unified diff headers')
    configs={};run_rows=[];logs=[];diagnoses=[];stats={};alljobs=True
    if native:
        for phase,records in episode.get('local_execution_logs',{}).items():
            for log in records:
                for key in ('log','verdict'):
                    if log.get(key):cp(native/log[key],dest/log[key])
                logs.append(dict(source='local_replay',phase=phase,file=log['log'],verdict=log.get('verdict')))
        for fn in ('checkout-evidence.json','tested-commits.json','all-pr-workflow-runs.json'):
            if (native/fn).exists():cp(native/fn,dest/fn)
    for phase,runs in row['runs'].items():
        configs[phase]={}
        for w in runs:
            runid=w['run_id'];wf=w['workflow'];state=w['conclusion'];valid=re.fullmatch(r'\.github/workflows/[\w.-]+\.ya?ml',wf)
            if not valid:raise ValueError(wf)
            y=dest/'workflows'/phase/wf
            if native and (native/'workflows'/phase/wf).exists():cp(native/'workflows'/phase/wf,y)
            else:
                ok,err=fetch(['curl','-fsSL','--retry','1','--max-time','35','https://raw.githubusercontent.com/'+slug+'/'+rev[phase]+'/'+quote(wf)],y)
                if not ok:issues.append('YAML '+phase+' '+wf+' '+err)
            if y.exists():configs[phase][wf]=str(y.relative_to(dest))
            run=run_metadata(row,runid,('head_sha','path','conclusion','head_branch','event'))
            if run and (run.get('head_sha')!=rev[phase] or run.get('path')!=wf or run.get('conclusion')!=state):
                raise ValueError(('run identity',row['id'],runid))
            if run.get('head_branch') and 'head_branch' not in metadata:metadata['head_branch']=run['head_branch']
            runurl='https://github.com/'+slug+'/actions/runs/'+str(runid)
            info=dict(id=runid,url=runurl,head_sha=rev[phase],workflow=wf,phase=phase,conclusion=state)
            if run.get('event'):info['event']=run['event']
            jobs=[];page=1;total=None
            while True:
                endpoint=base+'/actions/runs/'+str(runid)+'/jobs?per_page=100'+('' if page==1 else '&page='+str(page))
                res=api(endpoint)
                if not isinstance(res,dict) or 'jobs' not in res:break
                total=res['total_count']
                for j in res['jobs']:
                    jobs.append({k:j.get(k) for k in ('id','name','conclusion','html_url','labels','steps')})
                if len(jobs)>=total or not res['jobs']:break
                page+=1
            complete=total is not None and total==len({j['id'] for j in jobs}) and len(jobs)>0
            if not complete:alljobs=False
            info['jobs_complete']=complete;info['jobs']=jobs
            run_rows.append(info)
            stats[str(runid)]=dict(jobs=len(jobs),steps=sum(len(j['steps'] or []) for j in jobs),failed_jobs=sum(j['conclusion']=='failure' for j in jobs),failed_steps=sum(s.get('conclusion')=='failure' for j in jobs for s in j['steps'] or []),complete=complete)
            source=w.get('logs',{});art=None
            if source.get('status')=='archived' and native:
                art=dest/source['file'];cp(native/source['file'],art)
                logs.append(dict(source='github_run_archive',phase=phase,run_id=runid,file=str(art.relative_to(dest))))
            elif state=='failure' and source.get('http_status')!=410:
                bad=[j for j in jobs if j['conclusion']=='failure']
                def priority(j):
                    steps=' '.join(s['name'] for s in j['steps'] or [] if s['conclusion']=='failure')
                    return (bool(re.search(r'test|build|analy|lint|check|compil',steps,re.I)),bool(steps))
                bad.sort(key=priority,reverse=True)
                for j in bad[:1]:
                    plain=dest/'logs/github'/f"job-{j['id']}.txt";art=Path(str(plain)+'.gz')
                    if not art.exists():
                        ok,err=fetch(['gh','api','--allow-escape-sequences',base+'/actions/jobs/'+str(j['id'])+'/logs'],plain)
                        if ok:
                            with plain.open('rb') as src,gzip.open(art,'wb') as output:shutil.copyfileobj(src,output)
                            plain.unlink()
                        else:
                            issues.append('job log '+str(j['id'])+' '+err);art=None
                    if art:logs.append(dict(source='github_failed_job',phase=phase,run_id=runid,job_id=j['id'],file=str(art.relative_to(dest))))
            elif source.get('http_status')==410:issues.append('GitHub run '+str(runid)+' log expired (HTTP 410)')
            if state=='failure':
                if art:
                    for v in evidence_lines(art):
                        diagnoses.append(dict(v,source_file=str(art.relative_to(dest)),run_id=runid,method='keyword_in_log_unreviewed'))
                        if sum(x.get('run_id')==runid for x in diagnoses)>=3:break
                if not any(x.get('run_id')==runid for x in diagnoses):
                    for j in jobs:
                        failed=[s['name'] for s in j['steps'] or [] if s.get('conclusion')=='failure']
                        if failed:
                            diagnoses.append(dict(label='failed_step_only',job=j['name'],steps=failed,run_id=runid,method='github_step_conclusion'));break
    if not any(x['method']=='keyword_in_log_unreviewed' for x in diagnoses):
        for x in logs:
            if x['source']=='local_replay' and x.get('verdict'):
                v=load(dest/x['verdict'])
                if v.get('outcome')=='failure' or v.get('exit') not in (None,0):
                    evidence=next(evidence_lines(dest/x['file']),None)
                    if evidence:diagnoses.append(dict(evidence,source_file=x['file'],method='keyword_in_log_unreviewed'));break
    coverage=dict(repository='present',workflows='present' if all(set(configs[p])=={w['workflow'] for w in row['runs'][p]} for p in row['runs']) else 'partial',commits='present',developer_patch='present' if paths else 'missing',execution_logs='present' if logs else 'missing',jobs_steps='present' if alljobs else 'partial',execution_counts='present' if alljobs else 'partial',failure_classification='present' if any(x['method']=='keyword_in_log_unreviewed' for x in diagnoses) else 'partial' if diagnoses else 'missing')
    data=dict(id=row['id'],repository=metadata,commits=rev,developer_patch=dict(file=patch.name if paths else None,changed_file_headers=paths),workflows=configs,workflow_runs=run_rows,execution_logs=logs,execution_counts=stats,failure_classification=diagnoses,coverage=coverage,local_stability='verified' if row['stable'] else 'not_fully_verified',difficulty=row['difficulty'],cross_workflow_evidence='historical_run_changes; causal attribution requires replay',limitations=issues)
    save(dest/'task.json',data)
    return data
def run():
    rows=load(ROOT/'selection.json');fail=[];done=0
    with ThreadPoolExecutor(12) as ex:
        futures={ex.submit(enrich,row):row for row in rows if not (ROOT/'tasks'/row['id']/'task.json').exists()}
        for fu in as_completed(futures):
            row=futures[fu]
            try:fu.result();done+=1
            except Exception as exc:fail.append((row['id'],repr(exc)));print('error',*fail[-1],flush=True)
            if done and done%10==0:print('saved',done,flush=True)
    save(ROOT/'collection-errors.json',fail)
if __name__=='__main__' and sys.argv[1:]==['enrich']:run()
