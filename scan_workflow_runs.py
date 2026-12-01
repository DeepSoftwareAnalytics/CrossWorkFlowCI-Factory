"""Poll known public CI workflows, keeping the bulk collector and Actions submitter separate."""
from collections import defaultdict
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from datetime import datetime, timedelta, timezone
from collections import deque
import fcntl
import json
import os
from pathlib import Path
import subprocess
import time
from urllib.parse import urlencode

from index_history import add_run, append_leads
from replay import OWNER, ROOT, record_backoff, save

STORE = ROOT / "harvest" / "readonly-scan"
ACCOUNT = OWNER
RESERVE = 300
WORKERS = 6
REFRESH = 15 * 60
BALANCE_CHECK = 120


class AccessDenied(Exception):
    pass


def request(endpoint):
    proc = subprocess.run(["gh", "api", "--include", endpoint], capture_output=True,
                          timeout=40)
    raw = proc.stdout.replace(b"\r\n", b"\n")
    header, _, body = raw.partition(b"\n\n")
    fields = dict(line.split(": ", 1) for line in header.decode(errors="replace").lower().splitlines()
                  if ": " in line)
    remaining = fields.get("x-ratelimit-remaining")
    remaining = int(remaining) if remaining is not None else None
    if proc.returncode:
        status = header.splitlines()[0][:80].decode(errors="replace") if header else ""
        if remaining is not None and remaining <= RESERVE:
            raise AccessDenied(f"核心 API 余额 {remaining} 次，已到 {RESERVE} 次预留线。")
        message = (body + proc.stderr).lower()
        if "429" in status or ("403" in status and
                any(term in message for term in (b"rate limit", b"abuse detection"))):
            retry = fields.get("retry-after", "")
            record_backoff(int(retry) if retry.isdigit() else 300)
            raise RuntimeError("GitHub requested temporary rate-limit backoff")
        if any(code in status for code in ("401", "403", "429")):
            raise AccessDenied(f"GitHub 返回 {status}，请查看账号状态或限流提示。")
        raise RuntimeError(status or "GitHub connection failed")
    return json.loads(body), remaining


def pause(reason, remaining, session):
    record = dict(account=ACCOUNT, timestamp=time.time(), remaining=remaining,
                  reserve=RESERVE, reason=reason, state="paused")
    save(STORE / "pause.json", record)
    save(STORE / "status.json", record)
    message = f"HardCI 只读扫描已暂停。{reason}"
    print(message, flush=True)
    from watch_accepted import deliver
    deliver(session, message)


def capacity(remaining):
    return max(0, min(WORKERS, remaining - RESERVE))


def scan(target, cutoff):
    repo, workflow = target
    endpoint = f"repos/{repo}/actions/workflows/{Path(workflow).name}/runs?"
    reserve_request(endpoint)
    page, remaining = request(endpoint + urlencode({"per_page": 50, "created": ">=" + cutoff}))
    rows = page["workflow_runs"]
    if any(r["repository"]["full_name"].casefold() != repo.casefold() or
           r["path"] != workflow for r in rows):
        raise ValueError("unexpected workflow identity")
    return rows, remaining


def reserve_request(endpoint):
    """Coordinate core quota reservations across the scanner and verifier."""
    from campaign import read
    STORE.mkdir(parents=True, exist_ok=True)
    with (STORE / "budget.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if read(ROOT / "api-backoff.json", {}).get("until", 0) > time.time():
            raise RuntimeError("GitHub requested temporary rate-limit backoff")
        if (STORE / "pause.json").exists():
            raise AccessDenied("额度或账户暂停标记已生效")
        path = STORE / "budget.json"
        budget = read(path, {})
        now = time.time()
        if now - budget.get("sampled", 0) >= 15 or now >= budget.get("reset", 0):
            try:
                fresh = request("rate_limit")[0]["resources"]["core"]
            except AccessDenied as exc:
                pause(str(exc), None, os.environ.get("HARDCI_NOTIFY_SESSION"))
                raise
            remaining = fresh["remaining"]
            if budget.get("reset") == fresh["reset"]:
                remaining = min(remaining, budget["remaining"])
            budget = dict(remaining=remaining, reset=fresh["reset"], sampled=now)
        if budget["remaining"] <= RESERVE:
            pause(f"扫描和验收已到 {RESERVE} 次核心 API 预留线。",
                  budget["remaining"], os.environ.get("HARDCI_NOTIFY_SESSION"))
            raise AccessDenied("核心 API 额度到达预留线")
        if endpoint not in ("rate_limit", "graphql") and not endpoint.startswith("search/"):
            budget["remaining"] -= 1
        save(path, budget)


def schedule(progress, now):
    from campaign import read
    from harvest import SCREEN_POLICY, STORE as harvest_store
    tasks = read(ROOT / "accepted.json", [])
    heads = sorted({(t["repository"], w["workflow"]) for t in tasks for w in t["workflows"]})
    jobs = [("head", repo, workflow) for repo, workflow in heads
            if now - progress.get("/".join((repo, workflow)), 0) >= REFRESH]
    repos = {repo for repo, _ in heads}
    recipes = read(ROOT / "recipes.json", {})
    for path in (ROOT / "plans").glob("*.json"):
        if path.stem in recipes:
            repos.add(read(path)["repository"])
    def work_for(repo):
        slug = repo.replace("/", "__", 1)
        indexed = harvest_store / "cached-pairs" / (slug + ".json")
        mark = read(harvest_store / "windows" / (slug + "--1.json"), {})
        if indexed.exists() and mark.get("retry", 0) <= now:
            cursor = mark.get("cursor", 0) if mark.get("range_policy") == SCREEN_POLICY else 0
            if cursor < len(read(indexed)["leads"]):
                yield ("archive", repo, -1)
        for week in range(13):
            mark_path = harvest_store / "windows" / (slug + "-" + str(week) + ".json")
            mark = read(mark_path, {})
            if mark.get("retry", 0) <= now and (
                    not mark.get("done") or now - mark_path.stat().st_mtime >= 7 * 86400):
                yield ("window", repo, week)

    primary = []
    for repo in sorted(repos):
        coverage = read(harvest_store / "coverage" / (repo.replace("/", "__") + ".json"), {})
        if coverage.get("policy") != 3 or coverage.get("workflows") != 0:
            primary.extend(work_for(repo))
    jobs.extend(sorted(primary, key=lambda job: job[2]))

    # Keep spare repositories in the queue before a worker finishes its last primary job.
    known = {repo.casefold() for repo in repos}
    coverage_files = sorted((harvest_store / "coverage").glob("*.json"))
    if coverage_files:
        offset = (int(now // 30) * WORKERS) % len(coverage_files)
        spare = 0
        for path in coverage_files[offset:] + coverage_files[:offset]:
            repo = path.stem.replace("__", "/", 1)
            if repo.casefold() in known:
                continue
            coverage = read(path, {})
            if coverage.get("policy") != 3 or not coverage.get("workflows"):
                continue
            job = next(work_for(repo), None)
            if job:
                jobs.append(job)
                known.add(repo.casefold())
                spare += 1
                if spare >= WORKERS * 4:
                    break
    # A fresh checkout has no learned coverage. Probe established public CI repositories
    # through the same eligibility checks, and give learned work priority on later scans.
    if len({job[1] for job in jobs}) < WORKERS * 4:
        from harvest import REPOS
        sources = list(dict.fromkeys(REPOS + read(harvest_store / "repositories.json", {}).get("repos", [])))
        busy = {j[1].casefold() for j in jobs}
        for repo in sources:
            coverage = harvest_store / "coverage" / (repo.replace("/", "__", 1) + ".json")
            if repo.casefold() in busy or coverage.exists():
                continue
            job = next(work_for(repo), None)
            if job:
                jobs.append(job)
                busy.add(repo.casefold())
            if len(busy) >= WORKERS * 4:
                break
    return heads, deque(jobs)


def run():
    import replay
    from campaign import read
    from harvest import expand, work
    session = os.environ.get("HARDCI_NOTIFY_SESSION")
    progress_file = STORE / "progress.json"
    progress = read(progress_file, {})
    replay.before_api_request = reserve_request
    refresh_at = 0
    search_at = 0
    outstanding = {}
    retry_at = {}
    heads, queue = [], deque()
    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        while not (STORE / "pause.json").exists():
            try:
                now = time.time()
                backoff = read(ROOT / "api-backoff.json", {}).get("until", 0) - now
                if backoff > 0:
                    time.sleep(min(30, backoff))
                    continue
                if now >= refresh_at:
                    login = subprocess.check_output(["gh", "config", "get", "user", "--host", "github.com"],
                                                    text=True, timeout=10).strip()
                    if login != ACCOUNT:
                        raise AccessDenied("当前 CLI 账号与指定账号不符")
                    if not refresh_at:
                        reserve_request("user")
                        if request("user")[0]["login"] != ACCOUNT:
                            raise AccessDenied("GitHub API 身份与指定账号不符")
                    heads, queue = schedule(progress, now)
                    active_jobs = set(outstanding.values())
                    queue = deque(job for job in queue if job not in active_jobs)
                    refresh_at = now + 30
                cutoff = (datetime.now(timezone.utc) - timedelta(days=90)).date().isoformat()
                for future in [f for f in outstanding if f.done()]:
                    kind, repo, item = outstanding.pop(future)
                    try:
                        result = future.result()
                        if kind == "head":
                            rows, _ = result
                            groups = defaultdict(dict)
                            for row in rows:
                                add_run(groups, repo, cutoff, row)
                            found = append_leads(repo, groups)
                            progress[repo + "/" + item] = now
                            save(progress_file, progress)
                            print(f"head {repo} {item}; new run pairs {found}", flush=True)
                    except AccessDenied:
                        raise
                    except Exception as exc:
                        retry_at[(kind, repo, item)] = now + 60
                        print("Retry after one minute:", kind, repo, str(exc)[:150], flush=True)
                busy = {job[1] for job in outstanding.values()}
                for _ in range(len(queue)):
                    if len(outstanding) >= WORKERS:
                        break
                    job = queue.popleft()
                    kind, repo, item = job
                    if repo in busy:
                        queue.append(job)
                        continue
                    if retry_at.get(job, 0) > now:
                        continue
                    if kind == "head" and now - progress.get(repo + "/" + item, 0) < REFRESH:
                        continue
                    future = (pool.submit(scan, (repo, item), cutoff) if kind == "head"
                              else pool.submit(work, (repo, item)))
                    outstanding[future] = job
                    busy.add(repo)
                budget = read(STORE / "budget.json", {})
                if not (STORE / "pause.json").exists():
                    save(STORE / "status.json", dict(account=ACCOUNT, state="running", workers=WORKERS,
                         active=len(outstanding), tasks=[list(t) for t in outstanding.values()],
                         timestamp=now, remaining=budget.get("remaining"), reserve=RESERVE,
                         targets=len(heads), scanned_targets=len(progress), refresh_seconds=REFRESH))
                if outstanding:
                    wait(outstanding, timeout=5, return_when=FIRST_COMPLETED)
                else:
                    reserve_request("rate_limit")
                    if now >= search_at:
                        search_at = now + REFRESH
                        if expand():
                            refresh_at = now
                    time.sleep(5)
            except AccessDenied as exc:
                if not (STORE / "pause.json").exists():
                    pause(str(exc), None, session)
                return
            except (RuntimeError, OSError, ValueError, KeyError, subprocess.SubprocessError) as exc:
                print("Transient scan error:", str(exc)[:150], flush=True)
                time.sleep(10)


if __name__ == "__main__":
    if not ACCOUNT:
        raise SystemExit("Set HARDCI_OWNER to the authenticated GitHub account.")
    STORE.mkdir(parents=True, exist_ok=True)
    with (STORE / "scanner.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        run()
