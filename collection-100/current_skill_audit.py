"""Write a local snapshot of rule coverage for already materialized commit pairs."""
from collections import Counter, defaultdict
from datetime import datetime
import hashlib
from pathlib import Path

from collect import ROOT, load, save
from repair_difficulty import known_simple

out = ROOT/'current-review'
project = ROOT.parent


def audit():
    rows=load(out/'archive-review.json')
    rules = project/'collect-crossworkflow-ci'
    rule_hashes = {str(p.relative_to(project)):hashlib.sha256(p.read_bytes()).hexdigest()
                   for p in [rules/'SKILL.md',rules/'references/operations.md',rules/'references/acceptance.md']}
    history={(r['fault'],r['success']):r for r in (load(f) for f in (out/'history').glob('*.json'))}
    official={(r['fault'],r['success']):r for r in load(out/'accepted.json')}
    old={(r['fault'],r['success']) for r in load(out/'legacy-review.json')}
    new={(r['fault'],r['success']) for r in load(out/'new-history-archives.json')}
    groups=defaultdict(list)
    for row in rows:groups[row['fault'],row['success']].append(row)
    details=[]
    for pair,group in sorted(groups.items()):
        blocked=[r for r in group if r['status'].startswith('excluded_')]
        pending=[r for r in group if r['status'].startswith('hold_') or r['status']=='missing_evidence']
        stages={r['status'] for r in group}
        hist=history.get(pair,{}); decision=hist.get('decision')
        reasons=sorted({x['reason'] for x in group if x.get('reason')})
        if known_simple(*pair) or decision in ('excluded_simple', 'excluded_tiny_diff'):
            disposition='excluded_simple'
        elif blocked or decision in ('excluded_file_count','excluded_workflow_change','not_ancestor','fewer_than_two_targets','nearer_failure_found','earlier_joint_success'):
            disposition='excluded_other'
        elif decision and decision not in ('existing_archive_for_scope_review','new_archive_for_scope_review'):
            disposition='hold_history_or_scope'
        elif pending and stages.isdisjoint({'evidence_review','dependency_review'}):
            disposition='hold_evidence_or_coverage'
        elif pair in official:
            disposition='formally_accepted'
        else:
            disposition='requires_evidence_review'
        record=dict(fault=pair[0],success=pair[1],repositories=sorted({r['repository'] for r in group}),
                    archive_ids=[r['id'] for r in group],historic_100=pair in old,new_archive=pair in new,
                    outcome=disposition,reasons=reasons,source_status=sorted(stages),
                    history_decision=decision,formally_registered=pair in official)
        details.append(record)
    scopes={name:dict(Counter(row['outcome'] for row in details if pred(row))) for name,pred in
            [('all',lambda r:True),('historic_100',lambda r:r['historic_100']),('newly_archived',lambda r:r['new_archive'])]}
    save(out/'skill-audit.json',dict(updated=datetime.now().astimezone().isoformat(timespec='seconds'),
         skill_sha256=rule_hashes,archive_directories=len(rows),unique_pairs=len(groups),counts=scopes,
         accepted=len(official),records=details))
    print(scopes,flush=True)

if __name__=='__main__':audit()
