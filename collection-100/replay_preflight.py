"""Cache-only archive admission. Deferred leads keep their evidence for adapter/scope review."""
from collections import Counter
from datetime import datetime
from functools import lru_cache
from math import ceil

from collect import ROOT, load
from audit import cached
from developer_batch import BENCH
from replay_inventory import platform
from replay_scope import excluded, exclusions

SCHEMA = {'.github/workflows/validate.yml','.github/workflows/pre-commit-checks.yml'}
SLOTS = 2


@lru_cache(maxsize=1)
def registry():
    return {r['id']: r for r in load(BENCH/'verified.json')}


def assess(row):
    from repair_difficulty import known_simple
    if reason := known_simple(row['fault'], row['repair']):
        return dict(status='excluded_simple',reason=reason)
    units = exclusions(ROOT/'tasks'/row['id'], row)
    inventory = {side:[r for r in row['runs'][side] if not excluded(units,r['workflow'])]
                 for side in ('fault','repair')}
    paths = {r['workflow'] for runs in inventory.values() for r in runs}
    fault_paths = {r['workflow'] for r in inventory['fault'] if r['conclusion']=='failure'}
    reg = registry().get(row['id'])
    adapter = None
    if reg and (reg['bad'],reg['fix']) == (row['fault'],row['repair']) and paths == {
            f'.github/workflows/{name}.yml' for name in reg['workflows']}:
        adapter = 'schema'
    elif row['repo'].casefold()=='schemastore/schemastore' and paths == SCHEMA:
        changed = row.get('changed_paths')
        if not changed:
            diff = cached(f"repos/{row['repo']}/compare/{row['fault']}...{row['repair']}?per_page=1")
            changed = [f.get('filename','') for f in (diff or {}).get('files',[])]
        if (len(changed)==row['pair_changed_files'] and changed
                and all(p.startswith(('src/schemas/','src/api/')) for p in changed)):
            adapter = 'schema_family'
    review_file=ROOT/'tasks'/row['id']/'schema-runner-review.json'
    if row['repo'].casefold()=='schemastore/schemastore' and paths==SCHEMA and review_file.is_file():
        review=load(review_file)
        if (review.get('fault'),review.get('repair'))==(row['fault'],row['repair']) and review.get('patch_sha256'):
            adapter='reviewed_schema'
    missing, platforms, runs_seen = set(), Counter(), {}
    total = lower = 0
    for side,runs in inventory.items():
        durations = []
        # A historical rerun does not add a second mandatory replay of that workflow.
        latest={}
        for run in runs:
            key=(run['workflow'],run.get('event'))
            if key not in latest or latest[key]['run_id'] < run['run_id']:
                latest[key]=run
        for run in latest.values():
            rid = run['run_id']
            page = 1
            seen = set()
            while True:
                endpoint = f"repos/{row['repo']}/actions/runs/{rid}/jobs?per_page=100"
                data = cached(endpoint+(f'&page={page}' if page>1 else ''))
                if not data or not data.get('jobs'):
                    missing.add(rid)
                    break
                for job in data['jobs']:
                    if job['id'] in seen: continue
                    seen.add(job['id'])
                    if job['conclusion']=='skipped' or excluded(units,run['workflow'],job['name']): continue
                    platforms[platform(job)] += 1
                    try:
                        start,end = [datetime.fromisoformat(job[k].replace('Z','+00:00'))
                                     for k in ('started_at','completed_at')]
                        elapsed=(end-start).total_seconds()
                        if elapsed < 0: raise ValueError()
                        durations.append(elapsed)
                    except (ValueError,KeyError,AttributeError):
                        missing.add(rid)
                if len(seen)==data.get('total_count'): break
                if len(data['jobs'])<100 or page*100>=data.get('total_count',0):
                    missing.add(rid)
                    break
                page += 1
            runs_seen[str(rid)] = len(seen)
        total += sum(durations)
        lower += max(max(durations,default=0),sum(durations)/SLOTS)
    # The model covers one fault/repair pass, with sequential phases. Job dependencies
    # and slower local hardware can increase wall time. Final replay enforces its deadline.
    status = ('scope_review' if len(fault_paths)<2 else
              'platform_review' if set(platforms) & {'windows','macos','arm64'} else
              'needs_runner' if not adapter else 'archive')
    return dict(status=status, adapter=adapter, retained_workflows=sorted(paths),
                reviewed_exemptions=units, historical_job_seconds=int(total),
                estimated_wall_lower_seconds=ceil(lower), slots=SLOTS,
                incomplete_timing_runs=sorted(missing), cached_jobs_per_run=runs_seen, platforms=dict(platforms))
