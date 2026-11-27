"""Assemble auditable CI failure episodes from stable local replay and upstream Git history."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime,timezone
from pathlib import Path
import argparse,csv,hashlib,json,os,re,shutil,subprocess as sp,tempfile,zipfile
from audit import api

HERE=Path(__file__).resolve().parent
B=HERE.parent/'benchmark'
OUT=HERE.parent/'episodes'
def load(f):return json.loads(f.read_text())
def save(f,obj):
    f.parent.mkdir(parents=True,exist_ok=True)
    tmp=f.with_suffix(f.suffix+'.tmp')
    tmp.write_text(json.dumps(obj,ensure_ascii=False,indent=2)+'\n');tmp.replace(f)
def sha(f):return hashlib.sha256(f.read_bytes()).hexdigest()
def now():return datetime.now(timezone.utc).isoformat()
def tasks():
    cases=[]
    for t in load(B/'verified.json'):
        name=t['id']
        runs=load(B/'upstream'/f'{name}-runs.json')
        cases.append((t,B/'sources/SchemaStore__schemastore',B/'tasks'/name/'reference.patch',
                      {'fault':list(runs['before'].values()),'repair':list(runs['after'].values())},
                      {'calibration':B/'calibration'/name,'gold':B/'reference-scores'/name},3))
    p=HERE/'probes/osm-2775'
    t=load(HERE/'qualified/osm-id-tagging-schema-2775.json')
    runs={k:[r for r in load(p/(side+'-upstream-runs.json')) if r['event']=='pull_request'] for k,side in [('fault','bad'),('repair','fix')]}
    cases.append((dict(id=t['id'],repo=t['repo'],pr=t['pr'],bad=t['fault'],fix=t['fix']),B/'sources/openstreetmap__id-tagging-schema',p/'reference.patch',runs,{'fault':p/'calibrated-bad','repair':p/'calibrated-fix','gold':p/'reference-score'},3))
    p=HERE/'probes/exercism-typescript'
    if (p/'calibration-1602/summary.json').exists():
        s=load(p/'calibration-1602/summary.json');repo='exercism/typescript'
        history=next(r for r in load(HERE/'cached-transitions.json') if r['pr']==s['pr'])
        record=p/'calibration-1602/upstream-runs.json'
        if record.exists():
            runs=load(record)
        else:
            runs={}
            for k,pairs in [('fault',history['before']),('repair',history['later_runs'])]:
                runs[k]=[api(f'repos/{repo}/actions/runs/{r["id"]}') for r in pairs]
            save(record,runs)
        cases.append((dict(id='exercism-typescript-1602',repo=repo,pr=s['pr'],bad=s['fault'],fix=s['fix']),
                      HERE/'sources/exercism__typescript',p/'reference-1602.patch',runs,
                      {d.name:d for d in sorted((p/'calibration-1602').iterdir()) if d.is_dir()},3))
    return cases
def git(repo,*args,env=None):
    return sp.check_output(['git','-C',str(repo),*args],env=env)
def archived(run,episode):
    n=run['id'];attempt=run['run_attempt'];d=episode/'logs'/'github';d.mkdir(parents=True,exist_ok=True)
    dest=d/f'{n}-attempt-{attempt}.zip';status=dest.with_suffix('.json')
    if status.exists():
        prev=load(status)
        if (prev['status']=='archived' and dest.is_file() and sha(dest)==prev['sha256']) or prev.get('http_status')==410:return prev
    endpoint=f'repos/{run["repo"]}/actions/runs/{n}/attempts/{attempt}/logs'
    record={'run_id':n,'attempt':attempt,'checked_at':now(),'source':'https://api.github.com/'+endpoint}
    with tempfile.NamedTemporaryFile(dir=d) as f:
        result=sp.run(['gh','api',endpoint],stdout=f,stderr=sp.PIPE,timeout=120);f.flush()
        is_zip=zipfile.is_zipfile(f.name)
        if result.returncode==0 and is_zip:
            with zipfile.ZipFile(f.name) as archive:
                members=[m for m in archive.infolist() if not m.is_dir() and m.file_size>0]
                textfiles=[m for m in members if m.filename.lower().endswith(('.txt','.log')) and m.filename.split('/')[-1]!='system.txt']
                if not textfiles or archive.testzip() is not None:raise ValueError('empty or damaged upstream execution log '+str(n))
            shutil.copyfile(f.name,dest)
            record.update(status='archived',file=str(dest.relative_to(episode)),sha256=sha(dest),size=dest.stat().st_size,log_files=len(textfiles))
        else:
            match=re.search(r'HTTP (\d{3})',result.stderr.decode(errors='replace'))
            record.update(status='unavailable',http_status=int(match[1]) if match else None)
    save(status,record);return record
def assemble(case,destination=OUT):
    t,repo,patch,runs,replays,repeats=case;slug=t['repo'];name=t['id'];ep=destination/name;ep.mkdir(parents=True,exist_ok=True)
    n=int(t['pr'].rstrip('/').split('/')[-1]);pr=api(f'repos/{slug}/pulls/{n}')
    if not pr.get('merged_at'):raise ValueError(name+' missing merged PR evidence')
    meta=api('repos/'+slug)
    assert all(k in meta for k in ('full_name','default_branch','language','stargazers_count','html_url'))
    short=lambda obj:{k:(obj or {}).get(k) for k in ('login','type')}
    metadata={k:meta.get(k) for k in ('full_name','html_url','default_branch','language','stargazers_count','fork','archived')}
    metadata.update(license=(meta.get('license') or {}).get('spdx_id'),observed_at=now(),pull_request={'number':n,'url':pr['html_url'],'title':pr['title'],'author':short(pr.get('user')),'merged_at':pr['merged_at'],'merge_commit_sha':pr['merge_commit_sha']})
    save(ep/'repository.json',metadata)
    fault,fix=t['bad'],t['fix'];target=git(repo,'rev-parse',fix+'^{tree}').decode().strip()
    shutil.copyfile(patch,ep/'developer-fix.patch')
    with tempfile.TemporaryDirectory() as d:
        env=dict(os.environ,GIT_INDEX_FILE=d+'/index',GIT_OBJECT_DIRECTORY=d,GIT_ALTERNATE_OBJECT_DIRECTORIES=str(repo/'objects'))
        git(repo,'read-tree',fault,env=env);git(repo,'apply','--cached','--binary','--whitespace=nowarn',str(patch),env=env)
        assert git(repo,'write-tree',env=env).decode().strip()==target,name
    chain=git(repo,'rev-list','--ancestry-path','--reverse',fault+'..'+fix).decode().splitlines()
    prcommits=api(f'repos/{slug}/pulls/{n}/commits?per_page=100')
    assert isinstance(prcommits,list),name
    relationship='ancestral commits'
    if not chain:
        query='query($owner:String!,$repo:String!,$n:Int!){repository(owner:$owner,name:$repo){pullRequest(number:$n){url timelineItems(itemTypes:[HEAD_REF_FORCE_PUSHED_EVENT],first:100){nodes{... on HeadRefForcePushedEvent{createdAt beforeCommit{oid} afterCommit{oid} actor{login}}}pageInfo{hasNextPage}}}}}'
        owner,project=slug.split('/')
        timeline=json.loads(sp.check_output(['gh','api','graphql','-f','query='+query,'-f','owner='+owner,'-f','repo='+project,'-F',f'n={n}']))['data']['repository']['pullRequest']
        assert timeline['url'].casefold()==t['pr'].casefold() and not timeline['timelineItems']['pageInfo']['hasNextPage']
        current=fault;events=[]
        for event in timeline['timelineItems']['nodes']:
            if (event.get('beforeCommit') or {}).get('oid')!=current:continue
            current=event['afterCommit']['oid'];events.append(event)
            if current==fix:break
        assert current==fix and events,(name,'unproven force-push transition')
        save(ep/'force-push-events.json',events)
        relationship='PR head replacement proved by GitHub force-push events'
        chain=[fix]
    assert chain[-1]==fix,name
    membership={r['sha']:r for r in prcommits}
    authors=[]
    for commit in chain:
        obj=membership.get(commit) or api(f'repos/{slug}/commits/{commit}')
        if obj.get('sha')!=commit:raise ValueError('fix provenance unavailable '+commit)
        authors.append({'sha':commit,'url':obj['html_url'],'subject':obj['commit']['message'].splitlines()[0],
                        'author':short(obj.get('author')),'committer':short(obj.get('committer')),'git_author_name':obj['commit']['author']['name'],
                        'in_merged_pr_commit_list':commit in membership})
    configs={};remote={};local={}
    for side,commit in [('fault',fault),('repair',fix)]:
        configs[side]={};remote[side]=[]
        for r in runs[side]:
            if 'run_attempt' not in r:r=api(f'repos/{slug}/actions/runs/{r["id"]}')
            assert r['event']=='pull_request' and r['head_sha']==commit and r['status']=='completed',(name,r['id'])
            path=r['path'];assert re.fullmatch(r'\.github/workflows/[\w.-]+\.ya?ml',path)
            dest=ep/'workflows'/side/path;dest.parent.mkdir(parents=True,exist_ok=True);dest.write_bytes(git(repo,'show',commit+':'+path))
            configs[side][path]={'file':str(dest.relative_to(ep)),'sha256':sha(dest),'source':f'https://github.com/{slug}/blob/{commit}/{path}'}
            remote[side].append({'run_id':r['id'],'url':r['html_url'],'workflow':path,'conclusion':r['conclusion'],'logs':archived(dict(r,repo=slug),ep)})
    assert set(configs['fault'])==set(configs['repair']) and len(configs['fault'])>=2
    assert any(r['conclusion']=='failure' for r in remote['fault']) and all(r['conclusion']=='success' for r in remote['repair'])
    for group,folder in replays.items():
        records=[]
        for log in sorted(folder.glob('*.log')):
            verdict=log.with_suffix('.json')
            if not verdict.is_file():continue
            assert log.stat().st_size>0
            dest=ep/'logs/local'/group/log.name;dest.parent.mkdir(parents=True,exist_ok=True)
            shutil.copyfile(log,dest);shutil.copyfile(verdict,dest.with_suffix('.json'))
            records.append({'log':str(dest.relative_to(ep)),'sha256':sha(dest),'verdict':str(dest.with_suffix('.json').relative_to(ep))})
        assert records,(name,group);local[group]=records
    hasarchives=all(r['logs']['status']=='archived' for rows in remote.values() for r in rows)
    out={'id':name,'local_calibration_status':'stable' if repeats>=3 and replays else 'pending','repository_metadata':'repository.json','fail_to_pass':{'fault':fault,'fix':fix,'fault_tree':git(repo,'rev-parse',fault+'^{tree}').decode().strip(),'fix_tree':target,'relationship':relationship},
         'developer_fix':{'file':'developer-fix.patch','sha256':sha(ep/'developer-fix.patch'),'recreates_fix_tree':True,'commits':authors,
                          'all_commits_in_merged_pr':all(a['in_merged_pr_commit_list'] for a in authors),
                          'has_linked_user_author':any(a['author']['type']=='User' for a in authors)},
         'workflow_configurations':configs,'workflow_runs':remote,'local_execution_logs':local,'repetitions_per_state_workflow':repeats,
         'full_upstream_logs_for_all_runs':hasarchives,'difficulty_review':'high' if (HERE/'qualified'/(name+'.json')).exists() else 'not_admitted_as_high'}
    save(ep/'episode.json',out);print(name,'archived',sum(r['logs']['status']=='archived' for rows in remote.values() for r in rows),'/',sum(map(len,remote.values())),flush=True)
def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('ids',nargs='*');args=p.parse_args()
    cases=[c for c in tasks() if not args.ids or c[0]['id'] in args.ids]
    with ThreadPoolExecutor(5) as pool:list(pool.map(assemble,cases))
if __name__=='__main__':main()
