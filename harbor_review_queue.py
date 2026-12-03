"""Prepare cached review evidence and source inputs for approved Harbor builds."""
import argparse
import fcntl
import gzip
import hashlib
import json
import logging
import os
import re
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from harbor_intake import campaign_target_reached, pair_key
from replay import ROOT, save

STORE = ROOT / "harbor-intake"


def directory(row, stage):
    if not re.fullmatch(r"[\w.-]+/[\w.-]+", row["repository"]) or not all(
        re.fullmatch("[0-9a-f]{40}", row[side]) for side in ("wrong", "right")
    ):
        raise ValueError("Invalid collection identity")
    return STORE / stage / row["repository"].replace("/", "__") / (row["wrong"] + ".." + row["right"])


def read(path):
    return json.loads(path.read_bytes())


def evidence(row):
    dest = directory(row, "review-packets") / "evidence.json"
    sources = [Path(s) for s in sorted(set(row["workflows"].values()))]
    inputs = {}
    checks = []
    patches = set()
    for path in sources:
        t = read(path)
        patch = Path(t["patch"])
        inputs.update({str(p): p.stat().st_mtime_ns for p in (path, patch)})
        patches.add(str(patch))
        for wf in t["workflows"]:
            jobs = wf.get("fault_jobs", [])
            logs = {j["name"] + "/" + str(j["id"]): j.get("log") for j in jobs if j.get("conclusion") == "failure"}
            if t.get("original_log") and t["original_log"] not in logs.values():
                logs["archived target"] = t["original_log"]
            for log in filter(None, logs.values()):
                p = Path(log)
                inputs[str(p)] = p.stat().st_mtime_ns if p.is_file() else None
            checks.append(dict(workflow=wf["workflow"], wrong_run=wf["wrong_run"], right_run=wf["right_run"],
                               logs=logs, signatures=t.get("signatures", []), has_job_inventory="fault_jobs" in wf))
    if dest.exists() and read(dest).get("inputs") == inputs:
        return read(dest)["failure_group"]
    for check in checks:
        matches = {}
        expected = [s for group in check["signatures"] for s in group if s]
        for job, logfile in check["logs"].items():
            if not logfile or not Path(logfile).is_file():
                continue
            opener = gzip.open if logfile.endswith(".gz") else open
            hits = set()
            with opener(logfile, "rt", errors="replace") as log:
                for line in log:
                    hits.update(s for s in expected if s in line)
                    if len(hits) == len(set(expected)):
                        break
            matches[job] = sorted(hits)
        check["matched_fragments"] = matches
    signatures = sorted({s for c in checks for group in c["signatures"] for s in group})
    group = hashlib.sha256(json.dumps([row["repository"], signatures or [pair_key(row)]]).encode()).hexdigest()
    save(dest, dict(pair=pair_key(row), inputs=inputs, checks=checks, patch_paths=sorted(patches),
                    failure_group=group, updated=time.time()))
    return group


def stage(row):
    dest = directory(row, "builds")
    dest.mkdir(parents=True, exist_ok=True)
    receipt = dest / "source-status.json"
    key = pair_key(row)
    paths = sorted(row["workflows"])
    if receipt.exists():
        old = read(receipt)
        if old.get("pair") == key and old.get("workflows") == paths:
            if old.get("state") == "sources_ready" or old.get("retry_after", 0) > time.time():
                return
    repo = dest / "source.git"
    def git(*args):
        return subprocess.check_output(["git", "-C", str(repo), *args], stderr=subprocess.STDOUT, timeout=180)
    try:
        if not repo.is_dir():
            subprocess.run(["git", "init", "-q", "--bare", str(repo)], check=True)
        missing = [row[s] for s in ("wrong", "right") if subprocess.run(
            ["git", "-C", str(repo), "cat-file", "-e", row[s] + "^{commit}"], capture_output=True).returncode]
        if missing:
            git("-c", "credential.helper=", "fetch", "--no-tags", "--depth=1",
                "https://github.com/" + row["repository"] + ".git", *missing)
        trees = {}
        configs = {}
        for side in ("wrong", "right"):
            sha = row[side]
            trees[side] = git("rev-parse", sha + "^{tree}").decode().strip()
            configs[side] = {}
            for name in git("ls-tree", "-r", "--name-only", sha, ".github/workflows/").decode().splitlines():
                if not name.endswith((".yml", ".yaml")):
                    continue
                data = git("show", sha + ":" + name)
                output = dest / side / name
                output.parent.mkdir(parents=True, exist_ok=True)
                output.write_bytes(data)
                configs[side][name] = hashlib.sha256(data).hexdigest()
        diff = git("diff", "--binary", row["wrong"], row["right"])
        (dest / "developer.patch").write_bytes(diff)
        save(receipt, dict(state="sources_ready", pair=key, workflows=paths, trees=trees,
                           workflow_sha256=configs, patch_sha256=hashlib.sha256(diff).hexdigest(), updated=time.time()))
    except (OSError, subprocess.SubprocessError) as exc:
        save(receipt, dict(state="source_error", pair=key, workflows=paths, error=str(exc), retry_after=time.time()+900))


def collect_packets(queue):
    groups, errors = {}, {}
    with ThreadPoolExecutor(max_workers=6) as readers:
        futures = {readers.submit(evidence, row): pair_key(row) for row in queue["pending_causal_review"]}
        for future in as_completed(futures):
            key = futures[future]
            try:
                groups.setdefault(future.result(), []).append(key)
            except (OSError, ValueError, KeyError, EOFError) as exc:
                errors[key] = str(exc)
        save(STORE / "review-packets/status.json", dict(updated=time.time(), source_queue_time=queue["updated"],
             review_workers=6, groups=groups, errors=errors))


class ScopeQueue:
    """Freeze scopes on ready sources independently of checkout and Docker slots."""
    def __init__(self, pool):
        self.pool = pool
        self.running = {}
        self.complete = {}

    @staticmethod
    def freeze(row, dest, sources):
        from workflow_scope import load_or_build
        src = read(dest/"source-status.json")
        if (src.get("state") != "sources_ready" or src.get("pair") != pair_key(row)
                or set(src.get("workflows", [])) != set(row["workflows"])):
            return False
        candidates = [read(path) for path in sources]
        scope = load_or_build(dest, row, src, candidates, STORE.parent/"upstream")
        return all(context is not None for side in scope["context"].values() for context in side)

    def observe(self, row):
        key = pair_key(row)
        dest = directory(row, "builds")
        src = dest/"source-status.json"
        if not src.is_file():
            return
        current = self.running.get(key)
        scope_path = dest/"workflow-scope.json"
        now = time.monotonic()
        if current is not None:
            future, started_stamp = current
            if not future.done():
                return
            del self.running[key]
            try:
                all_contexts = future.result()
                retry = float("inf") if all_contexts else now + 3600
            except Exception:
                logging.exception("Cannot prepare workflow scope for %s", key)
                retry = now + 60
            self.complete[key] = (started_stamp, self.stamp(scope_path), retry)
        sources = sorted({Path(path) for path in row["workflows"].values()})
        stamp = (self.stamp(src), tuple(sorted(row["workflows"].items())),
                 tuple(self.stamp(path) for path in sources))
        old_stamp, old_scope, retry = self.complete.get(key, (None, None, 0))
        if stamp != old_stamp or self.stamp(scope_path) != old_scope or now >= retry:
            self.running[key] = (self.pool.submit(self.freeze, row, dest, sources), stamp)

    @staticmethod
    def stamp(path):
        try:
            info = path.stat()
            return info.st_ino, info.st_size, info.st_mtime_ns
        except FileNotFoundError:
            return None


def run(follow):
    # Source preparation stays live while the next batch of evidence is being read.
    running = {}
    staged = set()
    packet_job = None
    packet_version = None
    source_workers = max(1, min(6, int(os.environ.get("HARDCI_SOURCE_WORKERS", "5"))))
    with (ThreadPoolExecutor(max_workers=source_workers) as sources, ThreadPoolExecutor(max_workers=1) as packets,
          ThreadPoolExecutor(max_workers=3) as scope_workers):
        scopes = ScopeQueue(scope_workers)
        while True:
            for key, future in list(running.items()):
                if future.done():
                    future.result()
                    del running[key]
            if campaign_target_reached(STORE):
                if not running and (packet_job is None or packet_job.done()):
                    if packet_job is not None:
                        packet_job.result()
                    return
                time.sleep(1)
                continue
            queue = read(STORE / "queue.json")
            for row in queue["build_ready"]:
                key = (pair_key(row), tuple(sorted(row["workflows"])))
                if key in staged:
                    scopes.observe(row)
                    continue
                if key in running:
                    continue
                receipt = directory(row, "builds") / "source-status.json"
                state = read(receipt) if receipt.exists() else {}
                if state.get("pair") == key[0] and state.get("workflows") == list(key[1]):
                    if state.get("state") == "sources_ready":
                        staged.add(key)
                        scopes.observe(row)
                        continue
                    if state.get("retry_after", 0) > time.time():
                        continue
                running[key] = sources.submit(stage, row)
            if packet_job is None or packet_job.done():
                if packet_job is not None:
                    packet_job.result()
                if packet_version != queue["updated"]:
                    packet_version = queue["updated"]
                    packet_job = packets.submit(collect_packets, queue)
            if not follow:
                for future in running.values():
                    future.result()
                # Include checkouts completed during this one-shot invocation.
                for row in queue["build_ready"]:
                    scopes.observe(row)
                for future, _ in scopes.running.values():
                    future.result()
                if packet_job is not None:
                    packet_job.result()
                return
            time.sleep(1)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--follow", action="store_true")
    args = parser.parse_args()
    with (STORE / "review-worker.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        run(args.follow)
