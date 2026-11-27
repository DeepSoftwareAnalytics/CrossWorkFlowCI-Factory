"""Read-only Actions discovery. Matches are leads pending full same-ref ancestry and offline verification."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode

from collect import ROOT, load, save, github_read
from current_network import session
from audit import api, cached
from commit_pairs import find_pairs

SCAN_WORKERS = 8

REPOS = ('larastan/larastan', 'doctrine/DoctrineBundle', 'eclipse-jnosql/jnosql',
         'typeddjango/django-stubs', 'narwhals-dev/narwhals', 'python-attrs/cattrs',
         'pydantic/pydantic', 'sqlalchemy/sqlalchemy', 'pandas-dev/pandas', 'phpstan/phpstan-src',
         'astral-sh/ty', 'pydata/xarray')
EXTRA = ('doctrine/orm','doctrine/dbal','phpstan/phpstan-doctrine','phpstan/phpstan-phpunit','sebastianbergmann/phpunit','composer/composer','phpdocumentor/reflection-docblock','python-attrs/attrs','python/mypy','microsoft/pyright','python-jsonschema/jsonschema','dbt-labs/dbt-core','polarsource/polar','beartype/beartype','pyjanitor-devs/pyjanitor','pola-rs/polars','pyvista/pyvista','rubocop/rubocop','dry-rb/dry-types','hanami/hanami','spring-projects/spring-data-commons','hibernate/hibernate-orm','google/gson','go-git/go-git','go-playground/validator','serde-rs/serde','tokio-rs/bytes','apache/arrow')
OUT = ROOT / 'current-review' / 'discovery'

def discover(repo, date, pages):
    days = (date - timedelta(days=6)).date().isoformat() + '..' + date.date().isoformat()
    observed = {}
    result = {'repository': repo, 'window': days, 'complete_window': False, 'leads': []}
    for page in range(1, pages + 1):
        query = urlencode(dict(created=days, per_page=100, page=page))
        response = api(f'repos/{repo}/actions/runs?{query}')
        if not response or 'workflow_runs' not in response:
            result['request_error_page'] = page
            break
        observed.update((run['id'], run) for run in response['workflow_runs'])
        if len(observed) >= response['total_count'] or len(response['workflow_runs']) < 100:
            result['complete_window'] = True
            break
    result['runs_read'] = len(observed)
    result['leads'] = find_pairs(repo, observed.values())
    save(OUT / (repo.replace('/', '__') + '-' + days + '.json'), result)
    print(repo, days, len(observed), len(result['leads']), flush=True)

def rescreen_archived_windows():
    """Rebuild leads from already archived pages without consuming the GitHub quota."""
    leads={}
    scanned=0
    new=set()
    for file in sorted(OUT.glob('*.json')):
        window=load(file)
        if not window.get('window') or not window.get('runs_read'):
            continue
        repo=window['repository']
        runs={}
        for page in range(1,(window['runs_read']+99)//100+1):
            query=urlencode(dict(created=window['window'],per_page=100,page=page))
            data=cached(f'repos/{repo}/actions/runs?{query}') or {}
            runs.update((r['id'],r) for r in data.get('workflow_runs',[]))
        if len(runs)!=window['runs_read']:
            continue
        scanned+=1
        known={(r['parent'],r['child']) for r in window['leads']}
        for row in find_pairs(repo,runs.values()):
            key=(repo,row['parent'],row['child'])
            if row['pending_local_controls']:
                leads[key]=row
                if key[1:] not in known:
                    new.add(key)
    save(OUT/'offline-control-leads.json',dict(windows=scanned,new_at_rescreen=len(new),leads=list(leads.values())))
    print('cached windows',scanned,'distinct leads with pending controls',len(leads),'new relative to windows',len(new),flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--weeks', type=int, default=2)
    parser.add_argument('--pages', type=int, default=2)
    parser.add_argument('--group', choices=['initial','additional'], default='initial')
    parser.add_argument('--rescreen-cached', action='store_true')
    args = parser.parse_args()
    if args.rescreen_cached:
        rescreen_archived_windows()
        raise SystemExit(0)
    now = datetime.now(timezone.utc)
    # Completed calendar days can be cached safely.
    with session(), ThreadPoolExecutor(SCAN_WORKERS, thread_name_prefix='probe_remote') as pool:
        for week in range(min(args.weeks, 12)):
            end = now - timedelta(days=1 + 7*week)
            list(pool.map(lambda repo: discover(repo, end, args.pages), REPOS if args.group=='initial' else EXTRA))
