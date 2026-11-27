"""Recombine already downloaded Actions pages across date boundaries and emit novel historical leads."""
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlencode

from collect import ROOT, load, save
from audit import cached
from commit_pairs import find_pairs


def scan_repo(item):
    repo, windows = item
    runs = {}
    conflicts = set()
    for window in windows:
        for page in range(1, (window['runs_read'] + 99) // 100 + 1):
            endpoint = f'repos/{repo}/actions/runs?' + urlencode(dict(created=window['window'], per_page=100, page=page))
            response = cached(endpoint)
            if not response:
                continue
            for run in response['workflow_runs']:
                rid = run['id']
                prev = runs.get(rid)
                if prev is None or run['updated_at'] > prev['updated_at']:
                    runs[rid] = run
                    conflicts.discard(rid)
                elif run['updated_at'] == prev['updated_at'] and run.get('conclusion') != prev.get('conclusion'):
                    conflicts.add(rid)
    return repo, len(runs), find_pairs(repo, (r for k, r in runs.items() if k not in conflicts))


def main():
    out = ROOT / 'current-review'
    windows = defaultdict(list)
    known = set()
    for path in (out/'discovery').glob('*.json'):
        result = load(path)
        windows[result['repository']].append(result)
        known.update((row['repo'].lower(), row['parent'], row['child']) for row in result['leads'])
    for row in load(out/'archive-review.json'):
        if row['repository']:
            known.add((row['repository'].lower(),row['fault'],row['success']))
    result = []
    total = 0
    with ThreadPoolExecutor(4) as pool:
        for repo, n, leads in pool.map(scan_repo, windows.items()):
            total += n
            for row in leads:
                key = repo.lower(), row['parent'], row['child']
                if key in known:
                    continue
                known.add(key)
                result.append(row)
    save(out/'cross-window-leads.json',dict(unique_cached_runs=total,repositories=len(windows),outbound_api_requests=0,leads=result))
    print(len(result),'new leads from', total,'distinct cached runs in',len(windows),'repositories',flush=True)


if __name__ == '__main__':
    main()
