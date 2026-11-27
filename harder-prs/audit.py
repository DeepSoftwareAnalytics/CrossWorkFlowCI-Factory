"""Check exact patches and failed job steps, before attempting a local replay."""
import github_read
import concurrent.futures as cf
import functools,json,re,subprocess,threading,time
from pathlib import Path
from discover import ROOT,CACHE
DEST=ROOT/'historical-evidence';DEST.mkdir(exist_ok=True)
REST=CACHE/'rest';REST.mkdir(exist_ok=True)
bad_step=re.compile(r'^(set up job|complete job|checkout|post |initialize|set up runner)|codecov|upload artifact|download artifact|all jobs|all required|all checks|comment on|publish to|deploy to|publish results|setup buildx',re.I)
weak_file=re.compile(r'(^|/)(docs?|changelog|changesets?|\.changeset|news|translations?)(/|\.)|(^|/)(readme|license|changelog)[^/]*$|\.(md|rst|txt|svg|png|jpe?g)$',re.I)
_flight_lock = threading.Lock()
_flights = {}


def cache_paths(endpoint):
    if '/jobs?' in endpoint:
        base, query = endpoint.split('?', 1)
        parts = query.split('&')
        if set(parts) in ({'per_page=100'}, {'per_page=100','page=1'}):
            keys = [base+'?'+q for q in ('per_page=100','per_page=100&page=1','page=1&per_page=100')]
        else:
            keys = [endpoint]
    else:
        keys = [endpoint]
    return [REST/(key.replace('/','--').replace('?','__')+'.json') for key in keys]


def cached(endpoint):
    for file in cache_paths(endpoint):
        if file.is_file():
            github_read.count('cache_hits')
            return json.loads(file.read_text())
    return None


def api(endpoint):
    file = cache_paths(endpoint)[0]
    with _flight_lock:
        future = _flights.get(file)
        owner = future is None
        if owner:
            future = _flights[file] = cf.Future()
    if not owner:
        github_read.count('coalesced')
        return future.result()
    try:
        value = cached(endpoint)
        if value is None:
            value = {}
            for attempt in range(2):
                try:
                    result = github_read.json_response(endpoint, retry=bool(attempt))
                except subprocess.TimeoutExpired:
                    continue
                if result.returncode:
                    if re.search(r'HTTP (404|410|422)',result.stderr or ''):
                        break
                    time.sleep(1)
                    continue
                value = json.loads(result.stdout)
                tmp=file.with_suffix('.'+str(threading.get_ident())+'.tmp')
                tmp.write_text(json.dumps(value))
                tmp.replace(file)
                break
        future.set_result(value)
        return value
    except BaseException as exc:
        future.set_exception(exc)
        raise
    finally:
        with _flight_lock:
            del _flights[file]


def score(x):
    return (int(bool(x['later_green'])),int(x['type']=='swap'),int(bool(re.search('fix|regenerat|correct|compat|repair',x['message'],re.I))),-len(x['before']))
def audit(candidates):
    for x in sorted(candidates,key=score,reverse=True)[:5]:
        repo=x['repo'];pr=x['pr'].split('/')[-1]
        if re.search(r're.?run|retry CI|empty commit|trigger CI|^merge |^bump changelog|^replace tab|^update changelog|^fix typo|^formatting|^update snapshots?$',x['message'],re.I):continue
        c=api(f'repos/{repo}/commits/{x["child"]}')
        files=c.get('files',[])
        if [z['sha'] for z in c.get('parents',[])]!=[x['parent']] or not any(not weak_file.search(f['filename']) for f in files):continue
        evidence=[];paths=set()
        for old,new in zip(x['before'],x['after']):
            if len(evidence)>=5:break
            pair=[]
            for run,sha in ((old,x['parent']),(new,x['child'])):
                rd=api(f'repos/{repo}/actions/runs/{run["id"]}')
                if rd.get('head_sha')!=sha or rd.get('event')!='pull_request' or rd.get('conclusion')!=run['verdict'].lower():break
                p=rd['path'];jobs=[]
                if run['verdict']=='FAILURE':
                    ns=api(f'repos/{repo}/actions/runs/{run["id"]}/jobs?per_page=100').get('jobs',[])
                    for j in ns:
                        steps=[s['name'] for s in j.get('steps',[]) if s['conclusion']=='failure' and not bad_step.search(s['name'])]
                        if j['conclusion']=='failure' and steps:jobs.append({'name':j['name'],'url':j['html_url'],'steps':steps,'labels':j.get('labels',[])})
                    if not jobs:break
                pair.append(dict(id=run['id'],sha=sha,path=p,url=rd['html_url'],conclusion=rd['conclusion'],failed_jobs=jobs))
            if len(pair)==2 and pair[0]['path']==pair[1]['path'] and pair[0]['path'] not in paths:
                evidence.append(pair);paths.add(pair[0]['path'])
        ups=sum(a['conclusion']=='failure' for a,b in evidence)
        if not (ups>=2 or ups and len(evidence)>ups):continue
        result=x|{'type':'swap' if 0<ups<len(evidence) else 'multi_repair','run_evidence':evidence,'files':[{'path':f['filename'],'status':f['status'],'additions':f['additions'],'deletions':f['deletions']} for f in files],'status':'historical_candidate_only'}
        (DEST/(repo.replace('/','__')+'-'+pr+'.json')).write_text(json.dumps(result,indent=1)+'\n');return
if __name__=='__main__':
    groups={}
    for p in CACHE.glob('*/hits.json'):
        try:hits=json.loads(p.read_text())
        except ValueError:continue
        for h in hits:
            if h['repo'].startswith(('SchemaStore/','openstreetmap/')):continue
            groups.setdefault(h['pr'],[]).append(h)
    priority=lambda k: (not any(k.startswith('https://github.com/'+n+'/') for n in ['exercism','grpc/grpc-go','vuejs/core','graphql-python/graphql-core','prometheus','tree-sitter','pytest-dev','pypa','ansible','openapi-generators','scala/scala3','dask/dask','python','pydata']),k)
    todo=[groups[k] for k in sorted(groups,key=priority) if not (DEST/('__'.join(k.split('/')[3:5])+'-'+k.split('/')[-1]+'.json')).exists()]
    import sys
    with cf.ThreadPoolExecutor(7) as e:list(e.map(audit,todo[:int(sys.argv[1]) if len(sys.argv)>1 else 150]))
