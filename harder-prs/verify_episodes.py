"""Verify packaged episode artifacts and publish a per-PR inventory with original-log availability."""
import csv,hashlib,json,subprocess as sp,zipfile
from pathlib import Path
from collect_episodes import OUT,HERE,load,save,sha,tasks

def inventory():
    rows=[];manifest=[]
    for t,repo,upstream_patch,runs,groups,repeats in tasks():
        ep=OUT/t['id'];d=load(ep/'episode.json');meta=load(ep/d['repository_metadata'])
        assert meta['pull_request']['url'].lower()==t['pr'].lower() and meta['pull_request']['merged_at'] and meta['stargazers_count']>100
        assert d['fail_to_pass']['fault']==t['bad'] and d['fail_to_pass']['fix']==t['fix']
        assert t['bad']!=t['fix'] and d['developer_fix']['recreates_fix_tree']
        assert sha(ep/d['developer_fix']['file'])==sha(upstream_patch)==d['developer_fix']['sha256']
        assert d['developer_fix']['commits'][-1]['sha']==t['fix'] and d['developer_fix']['all_commits_in_merged_pr']
        counts={};statuses=[];run_ids=set();native=set();local=0
        for side,rev in [('fault',t['bad']),('repair',t['fix'])]:
            ws=d['workflow_configurations'][side]
            assert len(ws)>=2 and set(ws)==set(d['workflow_configurations']['fault'])
            for path,config in ws.items():
                body=(ep/config['file']).read_bytes()
                assert hashlib.sha256(body).hexdigest()==config['sha256']
                assert body==sp.check_output(['git','-C',repo,'show',rev+':'+path])
                native.add(path)
            rr=d['workflow_runs'][side];assert {x['workflow'] for x in rr}==set(ws)
            outcomes=[r['conclusion'] for r in rr]
            assert ('failure' in outcomes if side=='fault' else all(v=='success' for v in outcomes))
            for r in rr:
                assert r['run_id'] not in run_ids;run_ids.add(r['run_id'])
                z=r['logs'];statuses.append(z['status'])
                if z['status']=='archived':
                    p=ep/z['file'];assert sha(p)==z['sha256']
                    with zipfile.ZipFile(p) as a:assert a.testzip() is None and z['log_files']>0
                else:assert z['source'] and z['checked_at']
        # Match every raw local process transcript and its verdict to the original calibration output.
        for group,folder in groups.items():
            wanted={l.name for l in folder.glob('*.log') if l.with_suffix('.json').exists()}
            records=d['local_execution_logs'][group];assert {Path(r['log']).name for r in records}==wanted
            for r in records:
                p=ep/r['log'];v=ep/r['verdict'];orig=folder/p.name
                assert sha(p)==r['sha256']==sha(orig) and v.read_bytes()==orig.with_suffix('.json').read_bytes()
                local+=1
        verified=len(statuses)==statuses.count('archived')
        assert verified==d['full_upstream_logs_for_all_runs']
        fix_author='linked_user' if d['developer_fix']['has_linked_user_author'] else 'git_identity_only_or_bot'
        row={'id':t['id'],'pr':t['pr'],'workflows':len(native),'local_logs':local,'github_logs':statuses.count('archived'),'github_runs':len(statuses),'all_github_logs':verified,'developer_fix_provenance':fix_author,'hard_review':d['difficulty_review'],'episode':str((ep/'episode.json').relative_to(OUT))}
        rows.append(row)
    packaged={r['id'] for r in rows}
    assert {p.stem for p in (HERE/'qualified').glob('*.json')}<=packaged,'a qualified task lacks a verified episode'
    assert {p.parent.name for p in OUT.glob('*/episode.json')}==packaged,'catalog missing an episode'
    rows.sort(key=lambda r:r['id'])
    full=[r for r in rows if r['all_github_logs']]
    selected=[r for r in full if r['hard_review']=='high']
    for filename,subset in [('catalog.tsv',rows),('complete-upstream.tsv',full),('accepted-hard.tsv',selected)]:
        with (OUT/filename).open('w') as f:
            w=csv.DictWriter(f,fieldnames=list(rows[0]),delimiter='\t',lineterminator='\n')
            w.writeheader();w.writerows(subset)
    summary=dict(locally_stable_episodes=len(rows),with_workflow_snapshots_at_both_commits=len(rows),with_local_execution_logs=len(rows),with_repository_metadata=len(rows),with_verified_fail_to_pass_pair=len(rows),with_reference_patch_verified_against_developer_tree=len(rows),with_linked_user_among_fix_authors=sum(r['developer_fix_provenance']=='linked_user' for r in rows),with_complete_original_logs=sum(r['all_github_logs'] for r in rows),original_archives=sum(r['github_logs'] for r in rows),upstream_workflow_runs=sum(r['github_runs'] for r in rows),local_logs=sum(r['local_logs'] for r in rows),high_difficulty_locally_stable=sum(r['hard_review']=='high' for r in rows),high_difficulty_with_complete_original_logs=sum(r['all_github_logs'] and r['hard_review']=='high' for r in rows))
    save(OUT/'summary.json',summary)
    print(json.dumps(summary,indent=2))
if __name__=='__main__':inventory()
