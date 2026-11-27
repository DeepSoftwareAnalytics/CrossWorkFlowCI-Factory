"""Preserve upstream execution logs early for a candidate, separate from the validated catalog."""
import argparse,json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from audit import api
from collect_episodes import archived,save,HERE
a=argparse.ArgumentParser(description=__doc__);a.add_argument('id');args=a.parse_args()
d=json.loads((HERE/'historical-evidence'/(args.id+'.json')).read_text());out=HERE/'pending-episodes'/args.id;out.mkdir(parents=True,exist_ok=True)
pairs=d['run_evidence']
def fetch(member):
    rec=api(f'repos/{d["repo"]}/actions/runs/{member["id"]}');assert rec['head_sha']==member['sha'] and rec['path']==member['path']
    return dict(sha=rec['head_sha'],workflow=rec['path'],outcome=rec['conclusion'],logs=archived(dict(rec,repo=d['repo']),out))
with ThreadPoolExecutor(3) as pool: rows=list(pool.map(fetch,[r for pair in pairs for r in pair]))
save(out/'upstream.json',dict(pr=d['pr'],candidate_only=True,runs=rows))
print(d['pr'],sum(r['logs']['status']=='archived' for r in rows),'/',len(rows))
