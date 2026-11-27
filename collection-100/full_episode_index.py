"""Combine the rolling catalog with PRs whose original checkout proves a reused branch's identity."""
from collections import defaultdict
import csv
import hashlib
from datetime import datetime
from pathlib import Path
from collect import ROOT, load, save

def check_episode_identities(primary, supplemental):
    pairs=defaultdict(list)
    patches=defaultdict(list)
    for row in [*primary,*supplemental]:
        path=ROOT/row['materials'] if 'materials' in row else ROOT/'tasks'/row['id']/'task.json'
        data=load(path)
        fix=data['developer_patch']
        digest=hashlib.sha256((path.parent/fix['file']).read_bytes()).hexdigest()
        assert digest==fix['sha256'],row['id']
        repo=data['repository']['repo'].casefold()
        fault,repair=(row.get(k) or data['commits'][k] for k in ('fault','repair'))
        item=dict(id=row['id'],pr=row['pr'],fault=fault,repair=repair,patch_sha256=digest,
                  accepted=row.get('formally_accepted')=='True')
        pairs[repo,fault,repair].append(item)
        patches[repo,digest].append(item)
    duplicates=[group for group in pairs.values() if len(group)>1]
    assert all(sum(r['accepted'] for r in group)<=1 for group in duplicates)
    shared=[group for group in patches.values() if len({(r['fault'],r['repair']) for r in group})>1]
    report=dict(unique_repository_commit_pairs=len(pairs),same_commit_pairs=duplicates,
                identical_patch_bytes_at_distinct_pairs=shared)
    save(ROOT/'recent-90d'/'episode-identity-audit.json',report)
    return len(pairs)

def publish():
    out = ROOT / 'recent-90d'
    window = load(out / 'summary.json')
    start, end = (datetime.fromisoformat(window[x]) for x in ('window_start','window_end'))
    primary = list(csv.DictReader((out / 'catalog.csv').open()))
    primary_prs = {r['pr'].casefold() for r in primary}
    supplemental = {}
    for path in sorted((ROOT / 'tasks').glob('*/full-episode/materials.json')):
        material = load(path)
        episode = load(path.parent / 'episode.json')
        meta = material['repository']
        pr = meta['pr'].casefold()
        if pr in primary_prs:
            continue
        dates = [datetime.fromisoformat(r['created'].replace('Z','+00:00'))
                 for h in episode['history'] for r in h['workflows'].values()]
        if not dates or min(dates) < start or max(dates) > end or meta['stars'] <= 100:
            continue
        assert pr not in supplemental
        assert len(episode['workflow_files']) >= 2 and material['material_count'] == 8
        assert material['ground_truth']['first_observed_all_green'] == episode['repair']
        assert material['execution_counts']['jobs']['failure'] == len(material['failure_classification']) > 0
        assert all((path.parent / r['log']).is_file() for r in material['failure_classification'])
        supplemental[pr] = dict(id=meta['id'], pr=meta['pr'], repository=meta['repo'],
                                files_ever_failed=episode['workflow_files'], fault=episode['fault'],repair=episode['repair'],
                                materials=str(path.relative_to(ROOT)), material_count=8,
                                replay=material['local_stability'])
    complete = sum(load(ROOT/'tasks'/r['id']/'task.json')['material_count'] == 8 for r in primary)
    report = dict(standard_catalog='catalog.csv', standard_candidates=len(primary),
                  supplemental_candidates=list(supplemental.values()),
                  total_unique_prs=len(primary_prs) + len(supplemental),
                  repositories=len({r['repo'].casefold() for r in primary} |
                                   {r['repository'].casefold() for r in supplemental.values()}),
                  eight_materials=complete+len(supplemental),
                  with_original_failed_logs_for_all_selected_failures=sum(r['all_selected_failed_runs_have_log']=='True' for r in primary)+len(supplemental),
                  local_stable=window['local_stable'], formally_accepted=window['formal'])
    identities=out/'pr-run-identity-summary.json'
    if identities.exists():
        checked=load(identities)
        if checked['standard_prs']==len(primary):
            report['standard_candidates_with_all_runs_bound_to_pr']=checked['verified']
            report['standard_candidate_pr_bindings_held']=len(checked['needs_review'])
    assert len(primary_prs)==len(primary)
    report['unique_repository_commit_pairs']=check_episode_identities(primary,supplemental.values())
    save(out/'combined-manifest.json',report)
    return report

if __name__=='__main__':
    print(publish()['total_unique_prs'])
