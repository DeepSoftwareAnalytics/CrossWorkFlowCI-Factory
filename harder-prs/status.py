"""Report stable and difficulty-reviewed PRs separately; optionally check sealed OSM inputs."""
import argparse,hashlib,json
from pathlib import Path
from collections import Counter

here=Path(__file__).resolve().parent
bench=here.parent/'benchmark'
def load(p):return json.loads(p.read_text())
def hash_file(p):
    h=hashlib.sha256()
    with p.open('rb') as f:
        for buf in iter(lambda:f.read(1024*1024),b''):h.update(buf)
    return h.hexdigest()
def verify_osm(record,inputs):
    p=here/record['calibration_directory']
    assert hash_file(p/'reference.patch')==record['reference_patch_sha256']
    manifest=here/record['input_file_hash_manifest']
    assert hash_file(manifest)==record['input_file_hash_manifest_sha256']
    if inputs:
        for filename,expected in load(manifest).items():
            f=here.parent/filename
            assert ('link:'+str(f.readlink()) if f.is_symlink() else hash_file(f))==expected,filename
    for folder,repeats,sha,verdict in [('calibrated-bad',3,record['fault'],'failure'),('calibrated-fix',3,record['fix'],'success'),('reference-score',1,record['fault'],'success')]:
        for workflow in record['affected_workflows']:
            name=Path(workflow).stem
            for i in range(1,repeats+1):
                r=load(p/folder/f'{name}-{i}.json');assert (r['sha'],r['workflow'],r['trial'],r['outcome'])==(sha,name,i,verdict)
                if verdict=='failure':assert r['cause']=='typescript-peer-conflict'
def main():
    a=argparse.ArgumentParser(description=__doc__);a.add_argument('--verify-inputs',action='store_true');args=a.parse_args()
    stable={t['pr']:t['repo'] for t in load(bench/'verified.json')}
    prior=len(stable)
    records=[load(f) for f in sorted((here/'qualified').glob('*.json'))]
    assert len(records)==len({r['pr'] for r in records})
    for r in records:
        if r['source']=='previous-pilot-requalified':
            assert r['pr'] in stable and load(bench/'reference-scores'/r['id']/'exit.json')['code']==0
            assert hash_file(bench/'tasks'/r['id']/'reference.patch')==r['reference_patch_sha256']
        else:
            verify_osm(r,args.verify_inputs)
        stable[r['pr']]=r['repo']
    episodes_dir=here.parent/'episodes'
    for file in episodes_dir.glob('*/episode.json'):
        ep=load(file)
        meta=load(file.parent/ep['repository_metadata'])
        stable[meta['pull_request']['url']]=meta['full_name']
    log_summary=load(episodes_dir/'summary.json')
    assert len(stable)==log_summary['locally_stable_episodes']
    accepted=log_summary['high_difficulty_with_complete_original_logs']
    print(json.dumps({
        'formal_goal':100,
        'formally_accepted':accepted,
        'remaining_formal_tasks':100-accepted,
        'all_locally_stable':len(stable),
        'previously_stable':prior,
        'new_stable':len(stable)-prior,
        'locally_stable_with_complete_original_logs':log_summary['with_complete_original_logs'],
        'high_difficulty_locally_stable':len(records),
        'high_difficulty_locally_stable_by_repository':dict(Counter(r['repo'] for r in records)),
        'high_difficulty_locally_stable_ids':[r['id'] for r in records],
    },ensure_ascii=False,indent=2))
if __name__=='__main__':main()
