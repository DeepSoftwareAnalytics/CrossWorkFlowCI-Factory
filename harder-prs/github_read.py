"""Share GitHub request limits between collection stages in the same process."""
from collections import Counter, defaultdict
import json
import re
import subprocess
import threading
import time

MAX_CONCURRENT_REQUESTS = 4
MIN_REQUEST_INTERVAL = 1.0
EXPLORATORY_INTERVAL = 8.0
_slots = threading.BoundedSemaphore(MAX_CONCURRENT_REQUESTS)
_lock = threading.Lock()
_resume = 0.0
_next_request = 0.0
_next_exploration = 0.0


_stats_lock = threading.Lock()
_counts = defaultdict(Counter)
_quota = {}
_penalty = 0


def count(metric):
    stage = threading.current_thread().name.rsplit('_',1)[0]
    with _stats_lock:
        _counts[stage][metric] += 1


def stats():
    with _stats_lock:
        return {stage: dict(counts) for stage, counts in _counts.items()}


def observe(headers):
    try:
        remaining = int(headers['x-ratelimit-remaining'])
        reset = int(headers['x-ratelimit-reset'])
        resource = headers['x-ratelimit-resource']
    except (KeyError, ValueError):
        return
    with _lock:
        last = _quota.get(resource)
        if last and (last[1] > reset or last[1] == reset and last[0] < remaining):
            return
        _quota[resource] = (remaining, reset)


def interval(resource, now):
    remaining, reset = _quota.get(resource, (0, 0))
    if reset <= now:
        return MIN_REQUEST_INTERVAL
    reserve = 25 if resource == 'core' else 1
    return max(MIN_REQUEST_INTERVAL, (reset - now + 2) / max(1, remaining - reserve))


def quota_status():
    with _lock:
        return {key: dict(remaining=q[0], reset=q[1], interval_seconds=round(interval(key,time.time()),2))
                for key,q in _quota.items()}


def restore(deadline, resources):
    global _resume
    with _lock:
        _resume = max(_resume, deadline)
    for resource, value in resources.items():
        observe({'x-ratelimit-resource':resource,'x-ratelimit-remaining':value['remaining'],
                 'x-ratelimit-reset':value['reset']})


def json_response(endpoint, retry=False):
    result = run(['gh','api','--include',endpoint], capture_output=True,text=True,timeout=45,
                 resource='search' if endpoint.startswith('search/') else 'core', retry=retry)
    if result.returncode:
        return result
    headers, sep, body = result.stdout.replace('\r\n','\n').partition('\n\n')
    if not sep or not headers.startswith('HTTP/'):
        raise ValueError('Missing gh api response headers')
    observe({k.lower():v.strip() for line in headers.splitlines()[1:] if ':' in line
             for k,v in [line.split(':',1)]})
    result.stdout = body
    return result


_mode = threading.local()


class CacheMiss(RuntimeError):
    pass


def cached_only(fn, arg):
    _mode.offline = True
    try:
        return fn(arg)
    finally:
        _mode.offline = False


class Backoff(RuntimeError):
    pass


def resume_at():
    with _lock:
        return _resume


def wait_for_request(resource):
    global _next_request, _next_exploration, _resume
    exploratory=threading.current_thread().name.startswith('probe_remote_')
    while True:
        with _lock:
            if _resume > time.time():
                raise Backoff(f'GitHub backoff until {int(_resume)}')
            remaining, reset = _quota.get(resource,(100,0))
            if remaining <= (25 if resource=='core' else 1) and reset+2 > time.time():
                _resume = max(_resume,reset+2)
                raise Backoff(f'GitHub quota reserve until {int(_resume)}')
            now = time.monotonic()
            delay = max(_next_request, _next_exploration if exploratory else 0) - now
            if delay <= 0:
                _next_request = now + interval(resource, time.time())
                if exploratory: _next_exploration = now + EXPLORATORY_INTERVAL
                return
        time.sleep(min(delay, 2))


def run(args, **kwargs):
    global _resume, _penalty
    resource = kwargs.pop('resource', 'search' if any(str(a).startswith('search/') for a in args) else 'core')
    retry = kwargs.pop('retry', False)
    if getattr(_mode,'offline',False):
        raise CacheMiss('Queued for an uncached GitHub request')
    with _slots:
        wait_for_request(resource)
        check = kwargs.pop('check', False)
        count('outbound')
        count(resource)
        if retry: count('retry_requests')
        result = subprocess.run(args, **kwargs)
        if not result.returncode:
            count('successful_requests')
            return result
        message = result.stderr or result.stdout or ''
        if isinstance(message, bytes):
            message = message.decode(errors='replace')
        if not re.search(r'rate limit|\b429\b|secondary rate|abuse detection', message, re.I):
            if check:
                result.check_returncode()
            return result
        headers = {}
        if '--include' in args and isinstance(result.stdout,str):
            head = result.stdout.replace('\r\n','\n').partition('\n\n')[0]
            headers = {k.lower():v.strip() for line in head.splitlines()[1:] if ':' in line
                       for k,v in [line.split(':',1)]}
            observe(headers)
        with _lock:
            if _resume <= time.time():
                count('rate_limited')
                _penalty = min(6, _penalty+1) if 'secondary' in message.lower() else 0
                delay = re.search(r'retry.after\D{0,8}(\d+)',message,re.I)
                _resume = time.time() + (max(60,int(delay[1])) if delay else max(120, 60*2**_penalty))
                if headers.get('retry-after','').isdigit():
                    _resume=max(_resume,time.time()+int(headers['retry-after']))
                if headers.get('x-ratelimit-remaining')=='0' and headers.get('x-ratelimit-reset','').isdigit():
                    _resume=max(_resume,int(headers['x-ratelimit-reset'])+3)
                elif 'secondary' not in message.lower() and not headers.get('retry-after'):
                    try:
                        count('outbound')
                        count('quota_probe')
                        quotas = subprocess.run(['gh','api','rate_limit'],capture_output=True,text=True,timeout=10)
                        resource = 'graphql' if 'graphql' in args else resource
                        quota = json.loads(quotas.stdout)['resources'][resource]
                        if quota['remaining']==0:_resume=max(_resume,quota['reset']+3)
                    except (subprocess.TimeoutExpired,ValueError,KeyError):
                        pass
        raise Backoff(f'GitHub backoff until {int(resume_at())}')
