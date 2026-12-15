#!/usr/bin/env python3
"""Two-lane reverse overflow: server-205 -> 108.236 (ready-sources lane + metadata-only unstaged lane).

Why two lanes:
1. Lane A (`sources_ready`): When server-205 already has >=10 active builds, keep only 1 ready buffer locally
   (adaptive `keep_ready = 1 if local_act >= 10 else max(2, 12 - local_act)`) and stream surplus `sources_ready`
   tasks (`source.git` standalone repacked + harvest JSONs) so 108.236 build slots start immediately.
2. Lane B (`unstaged` `no_source_status_yet`): Because `revpkt` caps `source_workers=12` per server, server-205
   accumulates hundreds of `build_ready` rows awaiting `git fetch` while 108.236's `revpkt` (12 source workers)
   and 13 build slots sit under-utilized, and ~80% of rows fast-prefilter in <2s. Keeping 108.236's pending
   buffer topped up to `TARGET_PENDING_236 = 40` via lightweight (~50KB) harvest-JSON batch transfers lets
   108.236's own `revpkt` (`stage` + `ScopeQueue`) clone directly on 108.236 and saturate all 13 build slots!
"""
from __future__ import annotations

import hashlib
import json
import os
import shlex
import subprocess
import sys
import time
from pathlib import Path

os.environ.setdefault("HARDCI_STATE_DIR", "/var/tmp/huangy956-cwci-state")
sys.path.insert(0, "/mnt/sdc/home/huangy956/CrossWorkFlowCI-Factory-publish")
from cwci import packager  # noqa: E402

SLOTS_236 = 18             # 8 imgbuild + 5 imgboost + 5 imgboost2
TARGET_PENDING_236 = 55    # absorb ~80% fast prefilter rate so all 18 Docker slots on 108.236 stay full
KEEP_UNSTAGED_205 = 45     # keep 45 unstaged rows for server-205's own 24 revpkt source workers
MAX_READY_PER_CYCLE = 10
MAX_UNSTAGED_PER_CYCLE = 25
POLL_SEC = 15
SSH = ["ssh", "-o", "ControlMaster=no", "-o", "ControlPath=none", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10", "jiang-server"]
L = "/var/tmp/huangy956-cwci-state"
R = "/var/tmp/jiangty9-cwci-state"
LB = Path(L) / "harbor-intake"
FAILED: set[str] = set()


def local_active_set() -> set[str]:
    act: set[str] = set()
    now_ts = time.time()
    for fp in LB.glob("image-build*-status.json"):
        try:
            doc = json.load(open(fp))
            if now_ts - float(doc.get("updated") or 0) < 120.0:
                act |= set(doc.get("active", []))
        except Exception:
            pass
    return act


def remote_load() -> tuple[int, int, int]:
    """Return (active_builds_236, pending_sources_ready_236, pending_unstaged_236)."""
    py = r'''
import glob, json, os, sys, time
os.environ["HARDCI_STATE_DIR"] = "/var/tmp/jiangty9-cwci-state"
sys.path.insert(0, "/home/jiangty9/CrossWorkFlowCI-Factory-publish")
from cwci import packager
b = "/var/tmp/jiangty9-cwci-state/harbor-intake"
act = set()
now_ts = time.time()
for fp in glob.glob(f"{b}/image-build*-status.json"):
    try:
        doc = json.load(open(fp))
        if now_ts - float(doc.get("updated") or 0) < 120.0:
            act |= set(doc.get("active", []))
    except Exception: pass
p_ready = p_unstaged = 0
flaky = packager.blocked_repos(packager.STORE.parent)
seen_p = set()
for qf in (f"{b}/salvage_build_ready.json", f"{b}/queue.json"):
    try:
        raw = json.load(open(qf))
        rows = raw if isinstance(raw, list) else (raw.get("build_ready") or [])
        for r in rows:
            rcf = r.get("repository", "").casefold()
            pk = (rcf, r.get("wrong"), r.get("right"))
            if pk in seen_p or flaky.get(rcf) or packager.is_pair_published_in_harbor_tasks(r) or packager._is_slow_build_pool_row(r, False):
                continue
            seen_p.add(pk)
            d = f"{b}/builds/{r['repository'].replace('/', '__')}/{r['wrong']}..{r['right']}"
            if os.path.exists(d + "/workflow-build/status.json"):
                continue
            ss = d + "/source-status.json"
            if os.path.exists(ss):
                st = (json.load(open(ss)).get("state") or "")
                if st == "sources_ready":
                    p_ready += 1
                elif st != "source_error":
                    p_unstaged += 1
            else:
                p_unstaged += 1
    except Exception:
        pass
print(json.dumps([len(act), p_ready, p_unstaged]))
'''
    r = subprocess.run(SSH + ["python3 -"], input=py, capture_output=True, text=True, timeout=30)
    a, pr, pu = json.loads(r.stdout.strip().splitlines()[-1])
    return int(a), int(pr), int(pu)


def local_candidates_split(act: set[str]) -> tuple[list[dict], list[dict]]:
    """Return (ready_candidates, unstaged_candidates) sorted fastest/lightest first."""
    flaky = packager.blocked_repos(LB.parent)
    ready_out: list[dict] = []
    unstaged_out: list[dict] = []
    for r in packager._all_build_ready_rows(LB):
        k = r["repository"].casefold() + "@" + r["wrong"] + ".." + r["right"]
        if k in act or k in FAILED:
            continue
        w = packager.directory(r, "builds")
        if (w / "workflow-build" / "status.json").exists():
            continue
        if packager.is_pair_published_in_harbor_tasks(r) or flaky.get(r["repository"].casefold()):
            continue
        if packager._is_heavy_compile_repo(r["repository"]) or packager._is_slow_build_pool_row(r, False):
            continue
        wfs = (r.get("workflows") or {}).values()
        if not wfs or any(not str(v).startswith(L + "/") or not os.path.isfile(str(v)) for v in wfs):
            continue
        ss_p = w / "source-status.json"
        if ss_p.is_file():
            st = (packager.read(ss_p) or {}).get("state")
            if st == "sources_ready":
                if not packager._has_heavy_ml_deps(w):
                    ready_out.append(r)
        else:
            unstaged_out.append(r)

    def _key(r: dict):
        try:
            slow = packager._is_slow_build_pool_row(r, packager._has_sibling_image_ready(r["repository"]))
        except Exception:
            slow = True
        return (slow, float(r.get("max_ci_job_duration_sec") or r.get("ci_job_duration_sec") or 9999))

    ready_out.sort(key=_key)
    unstaged_out.sort(key=_key)
    return ready_out, unstaged_out


def _git(g: Path, *a, timeout=900):
    return subprocess.run(["git", "-C", str(g), *a], capture_output=True, timeout=timeout)


def make_standalone(git_dir: Path, wrong: str, right: str) -> bool:
    def ok() -> bool:
        return all(_git(git_dir, "cat-file", "-e", f"{s}^{{tree}}", timeout=60).returncode == 0 for s in (wrong, right))

    alt = git_dir / "objects" / "info" / "alternates"
    if not ok():
        return False
    if not alt.exists():
        return True
    saved = alt.read_text()
    if any(p.strip() and not Path(p.strip()).is_dir() for p in saved.splitlines()):
        return False
    _git(git_dir, "update-ref", "refs/cwci/wrong", wrong)
    _git(git_dir, "update-ref", "refs/cwci/right", right)
    if _git(git_dir, "repack", "-a", "-d", "-q").returncode != 0:
        return False
    alt.unlink()
    if ok():
        return True
    alt.write_text(saved)
    return False


def transfer_ready(row: dict) -> bool:
    repo = row["repository"]
    pair = f"{row['wrong']}..{row['right']}"
    rel_b = f"harbor-intake/builds/{repo.replace('/', '__')}/{pair}"
    up_rel = f"upstream/{hashlib.sha256(repo.encode()).hexdigest()}.json"
    extra_rels = [up_rel] if (Path(L) / up_rel).is_file() else []
    rels = [rel_b] + extra_rels + sorted({os.path.dirname(v[len(L) + 1:]) for v in (row.get("workflows") or {}).values()})
    st = Path(L) / rel_b / "workflow-build" / "status.json"
    if st.exists() or f"{repo.casefold()}@{pair}" in local_active_set():
        return False
    st.parent.mkdir(parents=True, exist_ok=True)
    tmp = st.with_suffix(".json.tmp")
    tmp.write_text(json.dumps({"state": "filtered_out", "reason": "sharded_to_108_236_overflow", "gha_prefiltered_v6": True}))
    os.replace(tmp, st)
    if not make_standalone(Path(L) / rel_b / "source.git", row["wrong"], row["right"]):
        FAILED.add(f"{repo.casefold()}@{pair}")
        st.unlink(missing_ok=True)
        return False
    tar = subprocess.Popen(
        ["tar", "--warning=no-file-changed", "-C", L, "--exclude=workflow-build/status.json", "-cf", "-", *rels],
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
    )
    dst = subprocess.run(SSH + [f"tar -C {shlex.quote(R)} -xf -"], stdin=tar.stdout, capture_output=True, timeout=300)
    tar.wait(timeout=60)
    if tar.returncode not in (0, 1) or dst.returncode != 0:
        st.unlink(missing_ok=True)
        print(f"[overflow205] tar failed {repo}: rc={tar.returncode}/{dst.returncode}", flush=True)
        return False
    new_row = dict(
        row,
        salvage_override=True,
        kickoff_priority=True,
        force_local_shard=True,
        workflows={k: v.replace(L, R) for k, v in (row.get("workflows") or {}).items()},
    )
    apply = r'''
import json, os, subprocess, sys
from pathlib import Path
L, R = sys.argv[1], sys.argv[2]
row = json.loads(sys.stdin.read())
g = Path(R) / "harbor-intake" / "builds" / row["repository"].replace("/", "__") / (row["wrong"] + ".." + row["right"]) / "source.git"
for s in (row["wrong"], row["right"]):
    if subprocess.run(["git", "-C", str(g), "cat-file", "-e", s + "^{tree}"], capture_output=True).returncode != 0:
        print("GITMISSING", s); raise SystemExit(4)
for v in row["workflows"].values():
    p = Path(v)
    if not p.is_file(): print("MISSING", v); raise SystemExit(3)
    t = p.read_text(encoding="utf-8"); n = t.replace(L + "/", R + "/")
    if n != t: tmp = p.with_suffix(p.suffix + ".tmp"); tmp.write_text(n, encoding="utf-8"); os.replace(tmp, p)
sp = Path(R) / "harbor-intake" / "salvage_build_ready.json"
ex = json.loads(sp.read_text()) if sp.exists() else []
key = lambda x: (x.get("repository", "").casefold(), x.get("wrong"), x.get("right"))
if key(row) not in {key(x) for x in ex if isinstance(x, dict)}:
    ex.insert(0, row); t = sp.with_suffix(".json.tmp"); t.write_text(json.dumps(ex, indent=2)); os.replace(t, sp)
print("OK")
'''
    r = subprocess.run(SSH + [f"python3 -c {shlex.quote(apply)} {shlex.quote(L)} {shlex.quote(R)}"], input=json.dumps(new_row), capture_output=True, text=True, timeout=60)
    if "OK" not in r.stdout:
        st.unlink(missing_ok=True)
        print(f"[overflow205] apply failed {repo}: {r.stdout[-120:]} {r.stderr[-120:]}", flush=True)
        return False
    print(f"[overflow205] {time.strftime('%H:%M:%S')} MOVED-READY {repo}@{pair[:17]} (ci={row.get('max_ci_job_duration_sec')}s) -> 108.236", flush=True)
    return True


def transfer_unstaged_batch(batch: list[dict]) -> int:
    """Stream harvest JSONs + upstream metadata for a batch of unstaged rows in ONE tar + ONE ssh call."""
    if not batch:
        return 0
    claimed: list[tuple[dict, Path]] = []
    rels_set: set[str] = set()
    act = local_active_set()
    for row in batch:
        repo = row["repository"]
        pair = f"{row['wrong']}..{row['right']}"
        rel_b = f"harbor-intake/builds/{repo.replace('/', '__')}/{pair}"
        st = Path(L) / rel_b / "workflow-build" / "status.json"
        ss = Path(L) / rel_b / "source-status.json"
        if st.exists() or ss.exists() or f"{repo.casefold()}@{pair}" in act:
            continue
        st.parent.mkdir(parents=True, exist_ok=True)
        tmp = st.with_suffix(".json.tmp")
        tmp.write_text(json.dumps({"state": "filtered_out", "reason": "sharded_to_108_236_overflow", "gha_prefiltered_v6": True}))
        os.replace(tmp, st)
        claimed.append((row, st))
        for v in (row.get("workflows") or {}).values():
            rels_set.add(os.path.dirname(v[len(L) + 1:]))
        up_rel = f"upstream/{hashlib.sha256(repo.encode()).hexdigest()}.json"
        if (Path(L) / up_rel).is_file():
            rels_set.add(up_rel)

    if not claimed:
        return 0

    tar = subprocess.Popen(
        ["tar", "--warning=no-file-changed", "-C", L, "-cf", "-", *sorted(rels_set)],
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
    )
    dst = subprocess.run(SSH + [f"tar -C {shlex.quote(R)} -xf -"], stdin=tar.stdout, capture_output=True, timeout=180)
    tar.wait(timeout=60)
    if tar.returncode not in (0, 1) or dst.returncode != 0:
        for _, st in claimed:
            st.unlink(missing_ok=True)
        print(f"[overflow205] unstaged batch tar failed: rc={tar.returncode}/{dst.returncode}", flush=True)
        return 0

    new_rows = [
        dict(
            row,
            salvage_override=True,
            kickoff_priority=True,
            force_local_shard=True,
            workflows={k: v.replace(L, R) for k, v in (row.get("workflows") or {}).items()},
        )
        for row, _ in claimed
    ]
    apply_batch = r'''
import json, os, sys
from pathlib import Path
L, R = sys.argv[1], sys.argv[2]
rows = json.loads(sys.stdin.read())
good = []
for row in rows:
    ok = True
    for v in row["workflows"].values():
        p = Path(v)
        if not p.is_file():
            ok = False; break
        t = p.read_text(encoding="utf-8"); n = t.replace(L + "/", R + "/")
        if n != t:
            tmp = p.with_suffix(p.suffix + ".tmp"); tmp.write_text(n, encoding="utf-8"); os.replace(tmp, p)
    if ok:
        good.append(row)
sp = Path(R) / "harbor-intake" / "salvage_build_ready.json"
ex = json.loads(sp.read_text()) if sp.exists() else []
key = lambda x: (x.get("repository", "").casefold(), x.get("wrong"), x.get("right"))
seen = {key(x) for x in ex if isinstance(x, dict)}
added = []
for r in good:
    if key(r) not in seen:
        seen.add(key(r))
        added.append(r)
if added:
    # Prepend after any already-staged items at front so ready tasks build first while revpkt stages these!
    ex = added + ex
    t = sp.with_suffix(".json.tmp"); t.write_text(json.dumps(ex, indent=2)); os.replace(t, sp)
print("BATCH_OK", len(good))
'''
    r = subprocess.run(
        SSH + [f"python3 -c {shlex.quote(apply_batch)} {shlex.quote(L)} {shlex.quote(R)}"],
        input=json.dumps(new_rows),
        capture_output=True,
        text=True,
        timeout=60,
    )
    if "BATCH_OK" not in r.stdout:
        for _, st in claimed:
            st.unlink(missing_ok=True)
        print(f"[overflow205] unstaged apply failed: {r.stdout[-120:]} {r.stderr[-120:]}", flush=True)
        return 0
    print(
        f"[overflow205] {time.strftime('%H:%M:%S')} MOVED-UNSTAGED-BATCH +{len(claimed)} tasks -> 108.236 revpkt+imgbuild! "
        f"(sample={[c[0]['repository'] for c in claimed[:4]]})",
        flush=True,
    )
    return len(claimed)


def run_once():
    local_act = local_active_set()
    act236, pready236, punst236 = remote_load()
    ready_cands, unstaged_cands = local_candidates_split(local_act)

    keep_ready = 2 if len(local_act) >= 10 else max(4, 12 - len(local_act))
    idle_ready = max(0, (SLOTS_236 + 6) - act236 - pready236)
    room_ready = max(0, len(ready_cands) - keep_ready)
    n_ready = min(idle_ready, room_ready, MAX_READY_PER_CYCLE)

    moved_r = 0
    for r in ready_cands:
        if moved_r >= n_ready:
            break
        if transfer_ready(r):
            moved_r += 1

    pend_total_236 = pready236 + punst236 + moved_r
    need_unstaged = max(0, TARGET_PENDING_236 - pend_total_236)
    room_unstaged = max(0, len(unstaged_cands) - KEEP_UNSTAGED_205)
    n_unstaged = min(need_unstaged, room_unstaged, MAX_UNSTAGED_PER_CYCLE)
    moved_u = transfer_unstaged_batch(unstaged_cands[:n_unstaged]) if n_unstaged > 0 else 0

    print(
        f"[overflow205] {time.strftime('%H:%M:%S')} 236(act={act236},ready={pready236},unstaged={punst236}) | "
        f"205(act={len(local_act)},ready={len(ready_cands)},unstaged={len(unstaged_cands)}) -> "
        f"moved ready={moved_r}, unstaged={moved_u}",
        flush=True,
    )


if __name__ == "__main__":
    while True:
        try:
            run_once()
        except Exception as e:
            print(f"[overflow205] loop error: {e}", flush=True)
        if "--once" in sys.argv:
            break
        time.sleep(POLL_SEC)
