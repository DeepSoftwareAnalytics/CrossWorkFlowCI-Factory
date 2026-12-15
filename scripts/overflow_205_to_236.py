#!/usr/bin/env python3
"""Reverse overflow: server-205 -> 108.236 for lightweight sources_ready tasks.

Whenever 108.236 has idle build slots and server-205 has a backlog of unbuilt `sources_ready` light tasks,
move the lightest ones (shortest historical CI) to 108.236: atomic `sharded_to_108_236_overflow` marker on
server-205 first (zero duplicate builds), stream build dir + harvest candidate files, remap paths and append
to 108.236 salvage_build_ready.json.
"""
import json, os, shlex, subprocess, sys, time
from pathlib import Path

os.environ.setdefault("HARDCI_STATE_DIR", "/var/tmp/huangy956-cwci-state")
sys.path.insert(0, "/mnt/sdc/home/huangy956/CrossWorkFlowCI-Factory-publish")
from cwci import packager  # noqa: E402

KEEP_MIN_205 = 6           # keep 6 ready tasks buffer for server-205 build slots; overflow surplus to 108.236
SLOTS_236 = 13             # 8 imgbuild + 5 imgboost
MAX_PER_CYCLE = 6
POLL_SEC = 30
SSH = ["ssh", "-o", "ControlMaster=no", "-o", "ControlPath=none", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10", "jiang-server"]
L = "/var/tmp/huangy956-cwci-state"
R = "/var/tmp/jiangty9-cwci-state"
LB = Path(L) / "harbor-intake"
FAILED: set[str] = set()


def remote_load() -> tuple[int, int]:
    """(active builds on 236, pending unbuilt salvage rows on 236)."""
    py = r'''
import json, os, glob, time
b = "/var/tmp/jiangty9-cwci-state/harbor-intake"
act = set()
for f in ("image-build-status.json", "image-build-boost-status.json"):
    try: act |= set(json.load(open(f"{b}/{f}")).get("active", []))
    except Exception: pass
pend = 0
try:
    for r in json.load(open(f"{b}/salvage_build_ready.json")):
        d = f"{b}/builds/{r['repository'].replace('/', '__')}/{r['wrong']}..{r['right']}"
        if not os.path.exists(d + "/workflow-build/status.json"): pend += 1
except Exception: pass
print(json.dumps([len(act), pend]))
'''
    r = subprocess.run(SSH + ["python3 -"], input=py, capture_output=True, text=True, timeout=30)
    a, p = json.loads(r.stdout.strip().splitlines()[-1])
    return int(a), int(p)


def local_candidates() -> list[dict]:
    act = set()
    for f in ("image-build-status.json", "image-build-boost-status.json"):
        try:
            act |= set(json.load(open(LB / f)).get("active", []))
        except Exception:
            pass
    flaky = packager.blocked_repos(LB.parent)
    out = []
    for r in packager._all_build_ready_rows(LB):
        k = r["repository"].casefold() + "@" + r["wrong"] + ".." + r["right"]
        if k in act:
            continue
        w = packager.directory(r, "builds")
        if (w / "workflow-build" / "status.json").exists():
            continue
        if (packager.read(w / "source-status.json") or {}).get("state") != "sources_ready" if (w / "source-status.json").exists() else True:
            continue
        if packager.is_pair_published_in_harbor_tasks(r) or flaky.get(r["repository"].casefold()):
            continue
        if packager._is_heavy_compile_repo(r["repository"]) or packager._has_heavy_ml_deps(w):
            continue
        if any(not str(v).startswith(L + "/") for v in (r.get("workflows") or {}).values()):
            continue
        out.append(r)
    def _slow(r):
        try:
            return packager._is_slow_build_pool_row(r, packager._has_sibling_image_ready(r["repository"]))
        except Exception:
            return True
    out.sort(key=lambda r: (_slow(r), float(r.get("max_ci_job_duration_sec") or r.get("ci_job_duration_sec") or 9999)))
    return out


def _git(g: Path, *a, timeout=900):
    return subprocess.run(["git", "-C", str(g), *a], capture_output=True, timeout=timeout)


def make_standalone(git_dir: Path, wrong: str, right: str) -> bool:
    """source.git borrows objects from server-205 git-mirrors via objects/info/alternates.

    Pin wrong/right with refs so they are reachable, repack (copies borrowed objects in), drop the
    alternates and verify both trees are readable. On any failure restore the alternates and refuse."""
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


def transfer(row: dict) -> bool:
    repo = row["repository"]; pair = f"{row['wrong']}..{row['right']}"
    rel_b = f"harbor-intake/builds/{repo.replace('/', '__')}/{pair}"
    rels = [rel_b] + sorted({os.path.dirname(v[len(L) + 1:]) for v in (row.get("workflows") or {}).values()})
    st = Path(L) / rel_b / "workflow-build" / "status.json"
    act = set()
    for f in ("image-build-status.json", "image-build-boost-status.json"):
        try:
            act |= set(json.load(open(LB / f)).get("active", []))
        except Exception:
            pass
    if st.exists() or f"{repo.casefold()}@{pair}" in act:
        return False
    st.parent.mkdir(parents=True, exist_ok=True)
    tmp = st.with_suffix(".json.tmp")
    tmp.write_text(json.dumps({"state": "filtered_out", "reason": "sharded_to_108_236_overflow", "gha_prefiltered_v6": True}))
    os.replace(tmp, st)
    if not make_standalone(Path(L) / rel_b / "source.git", row["wrong"], row["right"]):
        FAILED.add(f"{repo.casefold()}@{pair}")
        print(f"[overflow205] repack failed {repo}; keep on 205", flush=True)
        st.unlink(missing_ok=True)
        return False
    tar = subprocess.Popen(["tar", "-C", L, "--exclude=workflow-build/status.json", "-cf", "-", *rels], stdout=subprocess.PIPE)
    dst = subprocess.run(SSH + [f"tar -C {shlex.quote(R)} -xf -"], stdin=tar.stdout, capture_output=True, timeout=300)
    tar.wait(timeout=60)
    if tar.returncode != 0 or dst.returncode != 0:
        st.unlink(missing_ok=True)
        print(f"[overflow205] tar failed {repo}: {dst.stderr[:150]}", flush=True)
        return False
    new_row = dict(row, salvage_override=True, kickoff_priority=True, force_local_shard=True,
                   workflows={k: v.replace(L, R) for k, v in (row.get("workflows") or {}).items()})
    apply = r'''
import json, os, sys
from pathlib import Path
L, R = sys.argv[1], sys.argv[2]
row = json.loads(sys.stdin.read())
import subprocess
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
    Path("/tmp/_ovf205_apply.py").write_text(apply)
    subprocess.run(["scp", "-q", "/tmp/_ovf205_apply.py", "jiang-server:/tmp/_ovf205_apply.py"], timeout=30)
    r = subprocess.run(SSH + [f"python3 /tmp/_ovf205_apply.py {L} {R}"], input=json.dumps(new_row), capture_output=True, text=True, timeout=60)
    if "OK" not in r.stdout:
        st.unlink(missing_ok=True)
        print(f"[overflow205] apply failed {repo}: {r.stdout[-150:]} {r.stderr[-150:]}", flush=True)
        return False
    print(f"[overflow205] {time.strftime('%H:%M:%S')} MOVED {repo}@{pair[:17]} (ci={row.get('max_ci_job_duration_sec')}s) -> 108.236", flush=True)
    return True


def run_once():
    act, pend = remote_load()
    idle = max(0, SLOTS_236 - act - pend)
    cands = local_candidates()
    room = max(0, len(cands) - KEEP_MIN_205)
    n = min(idle, room, MAX_PER_CYCLE)
    print(f"[overflow205] {time.strftime('%H:%M:%S')} 236 active={act} pending={pend} idle={idle} | 205 backlog={len(cands)} -> move {n}", flush=True)
    moved = 0
    for r in cands:
        if moved >= n:
            break
        if f"{r['repository'].casefold()}@{r['wrong']}..{r['right']}" in FAILED:
            continue
        if transfer(r):
            moved += 1


if __name__ == "__main__":
    while True:
        try:
            run_once()
        except Exception as e:
            print(f"[overflow205] loop error: {e}", flush=True)
        if "--once" in sys.argv:
            break
        time.sleep(POLL_SEC)
