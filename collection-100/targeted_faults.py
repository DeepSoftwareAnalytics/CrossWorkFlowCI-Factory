"""Sample branches already known to have simultaneous failures in two real workflow files."""
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
from urllib.parse import quote, urlencode

import commit_pairs
from collect import ROOT, load


def seeds(accepted):
    counts=defaultdict(Counter)
    for case in accepted:
        ground=load(ROOT/'tasks'/case['id']/'ground-truth.json')
        paths=set(case['workflows']) & set(ground['failing_workflows_with_job_evidence'])
        counts[case['repo']].update(paths)
    day=datetime.now(timezone.utc).date()
    for repo, histogram in counts.items():
        anchor=[wf for wf,_ in sorted(histogram.items(),key=lambda x:(-x[1],x[0]))[:2]]
        if len(anchor)==2:
            yield dict(type='workflow_failures',repo=repo,paths=anchor,window=f'{day-timedelta(days=89)}..{day}')


def key(row):
    # Include the SHA and workflow anchors for this scan, independent of output order.
    return 'focus:'+hashlib.sha256(json.dumps(row,sort_keys=True).encode()).hexdigest()


def focused(row):
    repo=row['repo']
    if row['type']=='workflow_failures':
        runs=[]
        for path in row['paths']:
            if not commit_pairs.WORKFLOW.fullmatch(path):raise ValueError(path)
            query=urlencode(dict(status='failure',created=row['window'],per_page=100,page=1))
            endpoint=f"repos/{repo}/actions/workflows/{quote(Path(path).name,safe='')}/runs?{query}"
            data=commit_pairs.request(endpoint,'workflow_runs')
            runs.extend(data['workflow_runs'])
        return branches(repo,runs), ''
    query=dict(branch=row['branch'],created=row['window'],per_page=100)
    runs=list(row['anchors'])
    for page in range(1,3):
        data=commit_pairs.request(f'repos/{repo}/actions/runs?'+urlencode(dict(query,page=page)),'workflow_runs')
        batch=data['workflow_runs']
        runs.extend(r for r in batch if commit_pairs.context(r)==(row['fork'],row['branch']))
        if len(batch)<100:break
    fault_shas={r['head_sha'] for r in row['anchors']}
    dedup={r['id']:r for r in runs}
    return [dict(r,source='focused_branch') for r in commit_pairs.find_pairs(repo,dedup.values()) if r['parent'] in fault_shas], ''


def branches(repo,runs):
    rows=[]
    for (fork,branch),commits in commit_pairs.groups(runs).items():
        weeks=defaultdict(list)
        for paths in commits.values():
            if len(paths)<2 or any(commit_pairs.outcome(rs)!='failure' for rs in paths.values()):continue
            seen=[max(rs,key=lambda r:r['id']) for rs in paths.values()]
            if any(commit_pairs.UNSUITABLE.search(r.get('display_title') or '') for r in seen):continue
            day=min(datetime.fromisoformat(r['created_at'].replace('Z','+00:00')).date() for r in seen)
            monday=day-timedelta(days=day.weekday())
            weeks[monday].extend(seen)
        for start,records in weeks.items():
            end=min(datetime.now(timezone.utc).date(),start+timedelta(days=20))
            fields=('id','head_sha','head_branch','created_at','path','conclusion','html_url','event','display_title','pull_requests')
            anchors=[]
            for r in sorted(records,key=lambda x:x['id']):
                item={k:r[k] for k in fields if k in r}
                anchors.append(dict(item,head_repository={'id':fork}))
            rows.append(dict(type='branch_window',repo=repo,fork=fork,branch=branch,window=f'{start}..{end}',anchors=anchors))
    return rows
