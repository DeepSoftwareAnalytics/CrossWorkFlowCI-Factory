"""Time one complete collection replay on one side of a commit pair."""
from concurrent.futures import ThreadPoolExecutor
from time import monotonic

from collect import load, save

SIDE_LIMIT_SECONDS = 20 * 60
EXCLUSION = 'excluded_replay_timeout'
ENVIRONMENT_EXCLUSION = 'excluded_unstable_environment'


def timeout_exclusion(folder, commits):
    for name in ('replay-time-exclusion.json', 'replay-environment-exclusion.json'):
        file = folder / name
        if file.is_file():
            record = load(file)
            if all(record[key] == commits.get(key) for key in ('fault', 'repair')):
                return record
    return None


def timed_side(folder, logs, commits, side, trial, units, workers, execute):
    """execute(unit, attempt_directory, seconds_left) returns one workflow/job receipt."""
    exclusion = timeout_exclusion(folder, commits)
    if exclusion:
        raise ReplayExcluded(exclusion['status'], exclusion['reason'])
    attempts = []
    outcomes = []
    attempt = 0
    while True:
        attempt += 1
        dest = logs / side / f'trial-{trial}-attempt-{attempt}'
        dest.mkdir(parents=True)
        started = monotonic()

        def run(unit):
            remaining = SIDE_LIMIT_SECONDS - (monotonic() - started)
            if remaining < 0:
                return {'error': 'not_started_before_deadline'}
            return execute(unit, dest, remaining)

        with ThreadPoolExecutor(max_workers=workers) as pool:
            results = list(pool.map(run, units))
        elapsed = monotonic() - started
        infrastructure = any(row.get('outcome') == 'infrastructure' and row.get('error') != 'timeout'
                             for row in results)
        ran = any(row.get('error') != 'not_started_before_deadline' for row in results)
        over = ran and elapsed > SIDE_LIMIT_SECONDS and not infrastructure
        record = dict(**commits, side=side, trial=trial, attempt=attempt, seconds=elapsed,
                      limit_seconds=SIDE_LIMIT_SECONDS, over_limit=over, infrastructure=infrastructure,
                      units=list(units), results=results)
        file = dest / 'timing.json'
        save(file, record)
        attempts.append(str(file.relative_to(folder)))
        if not over and not infrastructure:
            return results
        outcomes.append('infrastructure' if infrastructure else 'timeout')
        if outcomes[-3:] == ['infrastructure'] * 3:
            message = f'{side}: three independent environment failures'
            save(folder/'replay-environment-exclusion.json', dict(**commits, side=side, trial=trial,
                 attempts=attempts[-3:], status=ENVIRONMENT_EXCLUSION, reason=message))
            raise ReplayExcluded(ENVIRONMENT_EXCLUSION, message)
        if outcomes[-2:] == ['timeout'] * 2:
            break
        if attempt >= 3 and len(set(outcomes[-3:])) > 1:
            # Mixed watchdog and environment failures do not prove either exclusion.
            raise ReplayExcluded('undetermined', f'{side}: mixed incomplete attempts; see {dest}')
    record = dict(**commits, side=side, trial=trial, attempts=attempts[-2:], status=EXCLUSION,
                  reason=f'{side}: two consecutive full-scope attempts exceeded 20 minutes')
    save(folder / 'replay-time-exclusion.json', record)
    raise ReplayTimeExceeded(EXCLUSION, record['reason'])


class ReplayExcluded(Exception):
    def __init__(self, status, reason):
        self.status = status
        super().__init__(reason)


class ReplayTimeExceeded(ReplayExcluded):
    """Both actual attempts exceeded the same side's limit."""
