"""Check job execution and matrix portability before archiving/replaying a historical lead."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from collect_episodes import HERE,load,save
from audit import api

def inspect(record):
    out=HERE/'probes'/'multi-commit-matrices'
    data={}
    for side,key in [('fault','before'),('repair','after')]:
        output=[]
        for a in record[key]:
            run=api(f'repos/{record["repo"]}/actions/runs/{a["id"]}')
            if not run or run.get('head_sha')!=record['bad' if side=='fault' else 'fix']:continue
            jobs=[]
            page=1
            while True:
                obj=api(f'repos/{record["repo"]}/actions/runs/{a["id"]}/jobs?per_page=100&page={page}')
                for job in obj['jobs']:
                    jobs.append(dict(name=job['name'],result=job['conclusion'],labels=job['labels'],failures=[x['name'] for x in job['steps'] if x['conclusion']=='failure']))
                if len(jobs)>=obj['total_count'] or not obj['jobs']:break
                page+=1
            output.append(dict(id=a['id'],path=run['path'],conclusion=run['conclusion'],jobs=jobs))
        data[side]=output
    name=record['repo'].replace('/','__')+'-'+record['pr'].rsplit('/',1)[1]
    save(out/(name+'.json'),dict(candidate=record,runs=data))
    print(name,[(r['path'].split('/')[-1],len(r['jobs']),sorted({l for j in r['jobs'] for l in j['labels'] if j['result']=='success'})[:8]) for r in data['repair']],flush=True)
if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('prs',nargs='+');args=parser.parse_args()
    rows=[r for r in load(HERE/'multicommit-leads.json') if r['pr'].split('github.com/')[-1] in args.prs]
    with ThreadPoolExecutor(3) as pool:list(pool.map(inspect,rows))
