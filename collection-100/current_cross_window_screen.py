"""Spend at most one uncached comparison per boundary lead before scheduling job and log inspection."""
from collections import Counter
from pathlib import Path

from collect import ROOT, github_read, load, save
from commit_pairs import changed_workflows, comparison
from current_network import session
from repair_difficulty import simple_comparison
import current_history as history


def screen(row):
    c = comparison(row['repo'], row['parent'], row['child'])
    if c.get('status') != 'ahead' or c.get('merge_base_commit', {}).get('sha') != row['parent']:
        return 'not_ancestor'
    if not 1 <= len(c['files']) <= 15:
        return 'excluded_file_count'
    if changed_workflows(c['files']):
        return 'excluded_workflow_change'
    if c.get('simple_reason') or simple_comparison(c['files']):
        return 'excluded_simple'
    if c['ahead_by'] > 20:
        return 'deferred_long_history'
    return 'verify_history'


def main():
    out = ROOT/'current-review'
    skipped={(r['fault'],r['success']) for r in load(out/'cross-window-cache-review.json')['records'] if not r['decision'].startswith('retry:')}
    history.ARCHIVED={(r['repository'].lower(),r['fault'],r['success']):r['id'] for r in load(out/'archive-review.json') if r['repository']}
    path=out/'cross-window-comparisons.json'
    records=load(path) if path.exists() else []
    done={(r['fault'],r['success']) for r in records if r['decision']!='verify_history' or r.get('history_checked')}
    leads=load(out/'cross-window-leads.json')['leads']
    # Start with short-lived feature branches and repositories whose runner inputs already exist.
    leads.sort(key=lambda x:(x['head_branch'] in ('master','main','develop','trunk'), x['repo'] not in ('doctrine/DoctrineBundle','guzzle/psr7','eclipse-jnosql/jnosql'), -len(x['before'])))
    for row in leads:
        pair=row['parent'],row['child']
        if pair in skipped|done:
            continue
        with session():
            decision=screen(row)
        entry=dict(repository=row['repo'],fault=pair[0],success=pair[1],decision=decision)
        records=[r for r in records if (r['fault'],r['success'])!=pair]+[entry]
        save(path,records)
        if decision=='verify_history':
            with session():
                history.work(row)
            hist=out/'history'/(row['repo'].replace('/','__')+'-'+pair[0]+'-'+pair[1]+'.json')
            if hist.exists():
                entry['history_checked']=not load(hist)['decision'].startswith('retry:')
                entry['history_decision']=load(hist)['decision']
            save(path,records)
        print(row['repo'],pair[0][:8],decision,entry.get('history_decision',''),flush=True)
    print(Counter(r['decision'] for r in records),flush=True)


if __name__=='__main__':
    main()
