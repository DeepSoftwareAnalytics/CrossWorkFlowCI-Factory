#!/usr/bin/env python3
"""Layer-1 Zero-Token Dual-Server Patrol & Safe Hygiene Script.

Runs every 15 minutes with ZERO LLM tokens:
- Inspects local (108.205) and remote (jiangty9-156-15) pipeline state.
- Auto-heals stale missing-image `image_ready` (non-published) & legacy non-gha-runner states.
- Runs safe protected Docker & temp hygiene when disk thresholds trip (never kills running
  containers, never removes `cwci/gha-verifier:v1` or `harbor_tasks/` images).
- Checks GitHub token balances (masked) and recent build/admission failures + GLM-5.3 0.0 verdicts.
- Writes `docs/RUNTIME_STATUS_DIGEST.md` and `/var/tmp/huangy956-cwci-logs/patrol_state.json`.
"""
from __future__ import annotations

import inspect
import json
import os
import pathlib
import subprocess
import sys
import time
from datetime import datetime, timezone

REPO_DIR = pathlib.Path("/home/huangy956/CrossWorkFlowCI-Factory-publish")
LOCAL_STATE = pathlib.Path("/var/tmp/huangy956-cwci-state/harbor-intake")
LOCAL_GHA_WORK = pathlib.Path("/var/tmp/huangy956-gha-work")
DIGEST_PATH = REPO_DIR / "docs" / "RUNTIME_STATUS_DIGEST.md"
PATROL_LOG_MD = REPO_DIR / "docs" / "CODEX_PATROL_LOG.md"
STATE_OUT = pathlib.Path("/var/tmp/huangy956-cwci-logs/patrol_state.json")
REMOTE_HOST = os.environ.get("CWCI_REMOTE_HOST", "jiangty9-156-15")


def sh(cmd: str, timeout: int = 30) -> tuple[int, str]:
    try:
        p = subprocess.run(
            cmd, shell=True, text=True, capture_output=True, timeout=timeout
        )
        return p.returncode, (p.stdout or "").strip()
    except subprocess.TimeoutExpired:
        return 124, "TIMEOUT"


def df_avail_gb(path: str) -> float:
    rc, out = sh(f"df -BG --output=avail {path} 2>/dev/null | tail -n 1")
    if rc != 0 or not out:
        return -1.0
    try:
        return float(out.strip().rstrip("G"))
    except ValueError:
        return -1.0


def unbuilt_source_counts(state, rows, published_names):
    """Count new pairs awaiting a build, separating those still waiting on checkout."""
    ready = waiting = 0
    for row in rows:
        repository, wrong, right = row["repository"], row["wrong"], row["right"]
        repo_dir = repository.replace("/", "__")
        slug_prefix = f"{repository.lower().replace('/', '-')}-{wrong[:8]}-{right[:8]}-"
        if (state / "campaign-100" / "accepted" / repo_dir / (right + ".json")).is_file():
            continue
        if any(name.startswith(slug_prefix) for name in published_names):
            continue
        dest = state / "builds" / repo_dir / f"{wrong}..{right}"
        try:
            status = json.loads((dest / "workflow-build/status.json").read_bytes())
        except FileNotFoundError:
            status = {}
        except (OSError, ValueError):
            continue
        if status.get("state") not in (None, "queued", "pending"):
            continue
        try:
            source = json.loads((dest / "source-status.json").read_bytes())
        except (OSError, ValueError):
            source = {}
        if source.get("state") == "sources_ready":
            ready += 1
        else:
            waiting += 1
    return {"new_unbuilt_sources_ready": ready, "new_unbuilt_waiting_sources": waiting}


def kickoff_status(state, repo, server):
    def record(path):
        try:
            return json.loads(path.read_bytes())
        except (OSError, ValueError):
            return {}

    policy = record(repo / "configs/jty1_near_miss_kickoff.json")
    result = {}
    for item in policy.get("candidates", []):
        if item["server"] != server:
            continue
        repository = item["repository"]
        for pair in (state / "builds" / repository.replace("/", "__")).glob(item["pair_prefix"] + "*..*"):
            wrong, right = pair.name.split("..", 1)
            build = pair / "workflow-build"
            image = record(build / "status.json")
            repair = record(build / "gha-model-repair.json")
            slug = f"{repository.lower().replace('/', '-')}-{wrong[:8]}-{right[:8]}-"
            paths = (state / "campaign-100/evidence").glob(slug + "*/evaluations/*/admission.json")
            latest = max(paths, key=lambda path: path.stat().st_mtime, default=None)
            controls = "待验收"
            if latest:
                scores = [record(latest.parent / (role + ".json")).get("reward") for role in ("nop", "oracle")]
                controls = f"{latest.parents[2].name} {record(latest).get('status')} nop={scores[0]} oracle={scores[1]}"
            key = f"{repository}@{wrong[:8]}..{right[:8]}"
            result[key] = f"{image.get('state', 'queued')} | repair={repair.get('round')} feasible={repair.get('offline_feasible')} | {controls}"
    status = record(state / "image-build-status.json")
    active = len(status.get("active", [])) if time.time() - (status.get("updated") or 0) < 180 else 0
    return result, active


def check_local() -> dict:
    info: dict = {
        "head": sh(f"git -C {REPO_DIR} rev-parse --short HEAD")[1],
        "actions": [],
        "alerts": [],
    }
    # Disk before
    info["disk_root_gb"] = df_avail_gb("/")
    info["disk_sdc_gb"] = df_avail_gb("/mnt/sdc")
    info["disk_shm_gb"] = df_avail_gb("/dev/shm")

    # Running containers (excluding k8s)
    _, dps = sh("docker ps --format '{{.Names}}\t{{.Status}}\t{{.Image}}'")
    non_k8s = [l for l in dps.splitlines() if l.strip() and not l.startswith("k8s_")]
    recs = [l for l in non_k8s if "cwci-rec-" in l]
    info["running_non_k8s"] = non_k8s
    info["kickoff"], scheduled = kickoff_status(LOCAL_STATE, REPO_DIR, "local")
    info["active_builds"] = max(len(recs), scheduled)

    # Safe local cleanup if /mnt/sdc < 80G
    if 0 <= info["disk_sdc_gb"] < 80:
        # The host daemon is shared. Only release stopped project record containers.
        rc, candidates = sh("docker ps -aq --filter status=exited --filter name=^/cwci-rec-")
        removed = 0
        if rc == 0:
            for cid in candidates.splitlines():
                if cid.isalnum() and sh(f"docker rm {cid}")[0] == 0:
                    removed += 1
        after_gb = df_avail_gb("/mnt/sdc")
        info["actions"].append(f"Local cleanup: stopped cwci-rec removed={removed}, free={after_gb:.1f}G")
        info["disk_sdc_gb"] = after_gb

    # Published tasks
    pub_dir = REPO_DIR / "harbor_tasks"
    pub_names = sorted(p.name for p in pub_dir.iterdir() if p.is_dir()) if pub_dir.exists() else []
    info["published_names"] = pub_names
    info["published_count"] = len(pub_names)
    info["published_latest"] = pub_names[-5:]

    # Queue & stale check
    qfile = LOCAL_STATE / "queue.json"
    unbuilt = 0
    stale_resets = []
    if qfile.exists():
        q = json.loads(qfile.read_text(encoding="utf-8"))
        br = q.get("build_ready", [])
        info["build_ready_total"] = len(br)
        info["pending_causal_review"] = len(q.get("pending_causal_review", []))
        for it in br:
            repo = it.get("repository", "")
            w, r = it.get("wrong", ""), it.get("right", "")
            sf = LOCAL_STATE / "builds" / repo.replace("/", "__") / f"{w}..{r}" / "workflow-build" / "status.json"
            if not sf.exists():
                unbuilt += 1
                continue
            try:
                sd = json.loads(sf.read_text(encoding="utf-8"))
            except Exception:
                continue
            st = sd.get("state")
            if st in ("pending", "queued", None):
                unbuilt += 1
            elif st in ("filtered_out", "build_failed", "unsupported") and sd.get("recipe") and sd.get("recipe") != "gha-runner":
                bak = sf.with_name(f"status.json.bak-legacy-{int(time.time())}")
                sf.rename(bak)
                stale_resets.append(f"legacy:{repo}@{w[:8]}")
                unbuilt += 1
            elif st == "image_ready":
                img = sd.get("tag") or sd.get("image")
                if isinstance(img, dict):
                    img = img.get("tag") or img.get("id")
                slug_prefix = f"{repo.replace('/', '-').lower()}-{w[:8]}"
                already_pub = any(n.startswith(slug_prefix) for n in pub_names)
                if isinstance(img, str) and img and not already_pub:
                    rc_i, _ = sh(f"docker image inspect {img} >/dev/null 2>&1")
                    if rc_i != 0:
                        bak = sf.with_name(f"status.json.bak-missing-{int(time.time())}")
                        sf.rename(bak)
                        stale_resets.append(f"missing_img:{repo}@{w[:8]}")
                        unbuilt += 1
        info.update(unbuilt_source_counts(LOCAL_STATE, br, pub_names))
    info["build_ready_unbuilt"] = unbuilt
    if stale_resets:
        info["actions"].append("Local reset stale: " + ", ".join(stale_resets))

    # Recent 60m local admission failures
    now = time.time()
    recent_adm_fails = []
    ev_dir = LOCAL_STATE / "campaign-100" / "evidence"
    if ev_dir.exists():
        for slug_d in ev_dir.iterdir():
            if not slug_d.is_dir():
                continue
            evals_d = slug_d / "evaluations"
            if not evals_d.exists():
                continue
            for hdir in evals_d.iterdir():
                af = hdir / "admission.json"
                if af.exists() and now - af.stat().st_mtime < 3600:
                    try:
                        j = json.loads(af.read_text(encoding="utf-8"))
                        st = j.get("status")
                        if st and st != "accepted":
                            recent_adm_fails.append(f"{j.get('repository', slug_d.name)}@{str(j.get('wrong',''))[:8]}:{st}")
                    except Exception:
                        pass
    info["recent_adm_fails_60m"] = sorted(set(recent_adm_fails))[:15]
    if recent_adm_fails:
        info["alerts"].append(f"local_admission_failures({len(info['recent_adm_fails_60m'])})")

    # Check key local daemons alive
    _, ps_out = sh("ps -eo cmd | grep -E 'cwci (scan|intake|model-build|image-build|eval|gc)' | grep -v grep")
    for required in ("cwci scan", "cwci intake", "cwci model-build", "cwci image-build", "cwci eval", "cwci gc"):
        if required not in ps_out:
            info["alerts"].append(f"local_daemon_down:{required}")

    # Local GitHub token health (masked)
    tok_path = pathlib.Path("/home/huangy956/cwci-local/github_tokens_shard1.txt")
    tok_health = []
    if tok_path.exists():
        toks = [l.strip() for l in tok_path.read_text().splitlines() if l.strip() and not l.startswith("#")]
        for i, t in enumerate(toks, 1):
            p = subprocess.run(
                ["curl", "-sS", "--max-time", "8", "-x", "http://127.0.0.2:7896",
                 "-H", f"Authorization: token {t}", "https://api.github.com/rate_limit"],
                text=True, capture_output=True,
            )
            if p.returncode == 0:
                try:
                    rem = json.loads(p.stdout).get("resources", {}).get("core", {}).get("remaining", -1)
                    tok_health.append(f"L#{i}:{rem}")
                except Exception:
                    tok_health.append(f"L#{i}:err")
            else:
                tok_health.append(f"L#{i}:neterr")
    info["tokens"] = tok_health

    if info["disk_sdc_gb"] >= 0 and info["disk_sdc_gb"] < 45:
        info["alerts"].append(f"local_sdc_low:{info['disk_sdc_gb']:.1f}G")
    return info


REMOTE_INSPECT_PY = inspect.getsource(unbuilt_source_counts) + inspect.getsource(kickoff_status) + r"""
import json, pathlib, subprocess, time

def sh(cmd):
    p = subprocess.run(cmd, shell=True, text=True, capture_output=True)
    return p.returncode, (p.stdout or "").strip()

COLL = "DOCKER_HOST=unix:///mnt/sda/home/jiangty9/CrossWorkflowCIBench/dind/sock/docker.sock"
REPO = pathlib.Path("/mnt/sda/home/jiangty9/CrossWorkflowCIBench/CrossWorkFlowCI-Factory-publish")
STATE = pathlib.Path("/mnt/sda/home/jiangty9/CrossWorkflowCIBench/HardCI-300/harbor-intake")
EVAL_BASE = pathlib.Path("/mnt/sda/home/jiangty9/CrossWorkflowCIBench/eval-auto-glm53")

out = {"actions": [], "alerts": []}
out["head"] = sh(f"git -C {REPO} rev-parse --short HEAD")[1]

# Disk
def avail_gb(cmd):
    rc, s = sh(cmd)
    if rc != 0 or not s: return -1.0
    try: return float(s.splitlines()[-1].strip().rstrip("G"))
    except Exception: return -1.0

out["disk_sda_gb"] = avail_gb("df -BG --output=avail /mnt/sda | tail -n 1")
out["disk_shm_gb"] = avail_gb("df -BG --output=avail /dev/shm | tail -n 1")
out["disk_dind_ram_gb"] = avail_gb("docker exec hardci-dind-jiangty9 df -k /dind-ram 2>/dev/null | awk 'NR==2{print $4/1048576}'")

# Containers
_, cps = sh(f"{COLL} docker ps --format '{{{{.Names}}}}\t{{{{.Status}}}}'")
coll_lines = [l for l in cps.splitlines() if l.strip()]
out["coll_running"] = coll_lines
out["kickoff"], scheduled = kickoff_status(STATE, REPO, "remote")
out["active_builds"] = max(scheduled, sum(1 for l in coll_lines if "cwci-rec-" in l))

_, eps = sh("docker exec hardci-eval-dind docker ps --format '{{.Names}}\t{{.Status}}'")
eval_lines = [l for l in eps.splitlines() if l.strip()]
out["eval_dind_running"] = eval_lines

# Safe remote cleanup if dind-ram < 25G or /dev/shm < 100G
if 0 <= out["disk_dind_ram_gb"] < 25:
    sh(f"{COLL} docker container prune -f --filter until=30m >/dev/null 2>&1")
    sh(f"{COLL} docker image prune -f --filter dangling=true >/dev/null 2>&1")
    after_ram = avail_gb("docker exec hardci-dind-jiangty9 df -k /dind-ram 2>/dev/null | awk 'NR==2{print $4/1048576}'")
    out["actions"].append(f"Remote safe cleanup (dind-ram {out['disk_dind_ram_gb']:.1f}G -> {after_ram:.1f}G)")
    out["disk_dind_ram_gb"] = after_ram

# Published tasks
pub_dir = REPO / "harbor_tasks"
pub_names = sorted(p.name for p in pub_dir.iterdir() if p.is_dir()) if pub_dir.exists() else []
out["published_names"] = pub_names
out["published_count"] = len(pub_names)
out["published_latest"] = pub_names[-5:]

# Queue & stale state heal
qfile = STATE / "queue.json"
unbuilt = 0
stale = []
if qfile.exists():
    q = json.loads(qfile.read_text(encoding="utf-8"))
    br = q.get("build_ready", [])
    out["build_ready_total"] = len(br)
    out["pending_causal_review"] = len(q.get("pending_causal_review", []))
    for it in br:
        repo = it.get("repository", "")
        w, r = it.get("wrong", ""), it.get("right", "")
        sf = STATE / "builds" / repo.replace("/", "__") / f"{w}..{r}" / "workflow-build" / "status.json"
        if not sf.exists():
            unbuilt += 1
            continue
        try:
            sd = json.loads(sf.read_text(encoding="utf-8"))
        except Exception:
            continue
        st = sd.get("state")
        if st in ("pending", "queued", None):
            unbuilt += 1
        elif st in ("filtered_out", "build_failed", "unsupported") and sd.get("recipe") and sd.get("recipe") != "gha-runner":
            sf.rename(sf.with_name(f"status.json.bak-legacy-{int(time.time())}"))
            stale.append(f"legacy:{repo}@{w[:8]}")
            unbuilt += 1
        elif st == "image_ready":
            img = sd.get("tag") or sd.get("image")
            if isinstance(img, dict):
                img = img.get("tag") or img.get("id")
            slug_prefix = f"{repo.replace('/', '-').lower()}-{w[:8]}"
            already_pub = any(n.startswith(slug_prefix) for n in pub_names)
            if isinstance(img, str) and img and not already_pub:
                rc_i, _ = sh(f"{COLL} docker image inspect {img} >/dev/null 2>&1")
                if rc_i != 0:
                    sf.rename(sf.with_name(f"status.json.bak-missing-{int(time.time())}"))
                    stale.append(f"missing_img:{repo}@{w[:8]}")
                    unbuilt += 1
    out.update(unbuilt_source_counts(STATE, br, pub_names))
out["build_ready_unbuilt"] = unbuilt
if stale:
    out["actions"].append("Remote reset stale: " + ", ".join(stale))

# Check key remote daemons alive
_, ps_out = sh("ps -eo cmd | grep -E 'cwci (scan|intake|model-build|image-build|eval|gc|publish-accepted)' | grep -v grep")
for req in ("cwci scan", "cwci intake", "cwci model-build", "cwci image-build", "cwci eval", "cwci gc", "cwci publish-accepted"):
    if req not in ps_out:
        out["alerts"].append(f"remote_daemon_down:{req}")

def replay_reward(run_dir, trial_result):
    summary_path = run_dir / trial_result.relative_to(run_dir).parts[0] / "summary.json"
    try:
        summary = json.loads(summary_path.read_bytes())
        replay = summary.get("reverified") or {}
        if replay.get("patch") != str(trial_result.parent / "artifacts/tmp/agent_diff.patch"):
            return None
        verdict = json.loads((EVAL_BASE / replay["verdict_path"]).read_bytes())
    except (OSError, KeyError, ValueError, TypeError):
        return None
    reward = verdict.get("reward")
    if reward in (0, 1) and reward == summary.get("reward") and verdict.get("task_id") == summary.get("slug"):
        return {"reward": reward}
    return None

# Check GLM-5.3 completed trial results in last 6h (depth 2 or 3)
now = time.time()
recent_glm = []
zero_scores = []
for rdir in ("runs_nolog", "runs_wfonly", "runs_offline_log"):
    p = EVAL_BASE / rdir
    if not p.exists(): continue
    cand_rjs = list(p.glob("*/*/*/result.json")) + list(p.glob("*/*/result.json"))
    seen_rj = set()
    for rj in sorted(cand_rjs, key=lambda x: x.stat().st_mtime):
        if rj in seen_rj or now - rj.stat().st_mtime > 21600:
            continue
        seen_rj.add(rj)
        try:
            d = json.loads(rj.read_text(encoding="utf-8"))
            if "verifier_result" not in d and "trial_name" not in d:
                continue
            rew = (d.get("verifier_result") or {}).get("rewards")
            exc = d.get("exception_info")
            if rew is None and not exc:
                continue
            if not rew:
                rew = replay_reward(p, rj)
            label = rj.parent.name
            recent_glm.append(f"{rdir}/{label}: rewards={rew} exc={bool(exc)}")
            if isinstance(rew, dict) and any(v == 0.0 for v in rew.values()):
                zero_scores.append(f"{rdir}/{label}")
            elif exc and not rew:
                out["alerts"].append(f"unscored_trial:{rdir}/{label}")
        except Exception:
            pass
out["recent_glm_6h"] = recent_glm[-15:]
out["recent_glm_zeros_6h"] = zero_scores

# Check remote recent 60m admission fails
recent_adm_fails = []
ev_dir = STATE / "campaign-100" / "evidence"
if ev_dir.exists():
    for slug_d in ev_dir.iterdir():
        if not slug_d.is_dir(): continue
        evals_d = slug_d / "evaluations"
        if not evals_d.exists(): continue
        for hdir in evals_d.iterdir():
            af = hdir / "admission.json"
            if af.exists() and now - af.stat().st_mtime < 3600:
                try:
                    j = json.loads(af.read_text(encoding="utf-8"))
                    st = j.get("status")
                    if st and st != "accepted":
                        recent_adm_fails.append(f"{j.get('repository', slug_d.name)}@{str(j.get('wrong',''))[:8]}:{st}")
                except Exception:
                    pass
out["recent_adm_fails_60m"] = sorted(set(recent_adm_fails))[:15]
if recent_adm_fails:
    out["alerts"].append(f"remote_admission_failures({len(out['recent_adm_fails_60m'])})")

# Masked GitHub token check
tok_path = pathlib.Path("/home/jiangty9/github_tokens_shard0.txt")
tok_health = []
if tok_path.exists():
    toks = [l.strip() for l in tok_path.read_text().splitlines() if l.strip() and not l.startswith("#")]
    for i, t in enumerate(toks, 1):
        rem_str = "neterr"
        for proxy in ("http://192.168.227.1:17896", "http://127.0.0.1:17890"):
            p = subprocess.run(
                ["curl", "-sS", "--max-time", "6", "-x", proxy,
                 "-H", f"Authorization: token {t}", "https://api.github.com/rate_limit"],
                text=True, capture_output=True,
            )
            if p.returncode == 0 and p.stdout.strip().startswith("{"):
                try:
                    rem = json.loads(p.stdout).get("resources", {}).get("core", {}).get("remaining", -1)
                    rem_str = str(rem)
                    break
                except Exception:
                    rem_str = "err"
        tok_health.append(f"R#{i}:{rem_str}")
out["tokens"] = tok_health

if out["disk_dind_ram_gb"] >= 0 and out["disk_dind_ram_gb"] < 20:
    out["alerts"].append(f"remote_dind_ram_low:{out['disk_dind_ram_gb']:.1f}G")

print(json.dumps(out))
"""


def check_remote() -> dict:
    try:
        p = subprocess.run(
            ["ssh", "-o", "ConnectTimeout=10", REMOTE_HOST, "python3 -"],
            input=REMOTE_INSPECT_PY,
            text=True,
            capture_output=True,
            timeout=60,
        )
        if p.returncode != 0 or not p.stdout.strip():
            return {"error": (p.stderr or p.stdout or f"rc={p.returncode}")[:300], "alerts": ["remote_ssh_failed"]}
        return json.loads(p.stdout.strip().splitlines()[-1])
    except Exception as exc:
        return {"error": str(exc)[:300], "alerts": ["remote_ssh_exception"]}


def main() -> int:
    ts = datetime.now(timezone(datetime.now().astimezone().utcoffset())).strftime("%Y-%m-%d %H:%M:%S %Z")
    loc = check_local()
    rem = check_remote()

    reasons: list[str] = []
    reasons.extend(loc.get("alerts", []))
    reasons.extend(rem.get("alerts", []))

    if loc.get("head") and rem.get("head") and loc["head"] != rem["head"]:
        reasons.append(f"git_head_mismatch:local={loc['head']} vs remote={rem['head']}")

    # Flag unaudited GLM-5.3 0.0 scores
    log_txt = PATROL_LOG_MD.read_text(encoding="utf-8", errors="ignore") if PATROL_LOG_MD.exists() else ""
    unaudited_zeros = []
    for z in rem.get("recent_glm_zeros_6h", []):
        key = "AUDIT " + z
        if key not in log_txt:
            unaudited_zeros.append(z)
    if unaudited_zeros:
        reasons.append(f"unaudited_glm53_zeros({len(unaudited_zeros)}): " + ", ".join(unaudited_zeros[:5]))

    # Flag low build concurrency when unbuilt backlog exists
    if loc.get("active_builds", 0) < 2 and loc.get("new_unbuilt_sources_ready", 0) >= 3:
        reasons.append(f"local_low_build_concurrency(active={loc['active_builds']},source_ready={loc['new_unbuilt_sources_ready']})")
    if rem.get("active_builds", 0) < 2 and rem.get("new_unbuilt_sources_ready", 0) >= 3:
        reasons.append(f"remote_low_build_concurrency(active={rem['active_builds']},source_ready={rem['new_unbuilt_sources_ready']})")

    needs_codex = bool(reasons)

    # Render Markdown digest
    lines = [
        "# Runtime Status Digest (Layer-1 Zero-Token Patrol)",
        f"- **Updated**: `{ts}`",
        f"- **Git HEAD**: local=`{loc.get('head')}` | remote=`{rem.get('head')}`",
        f"- **Published `harbor_tasks/`**: local=`{loc.get('published_count')}` | remote=`{rem.get('published_count')}`",
        f"- **Latest Published**: {', '.join(rem.get('published_latest') or loc.get('published_latest') or [])}",
        f"- **Needs Codex Attention**: `{needs_codex}`" + (f" — `{' ; '.join(reasons)}`" if reasons else ""),
        "",
        "## Local (`108.205`)",
        f"- **Disk**: `/`={loc.get('disk_root_gb')}G, `/mnt/sdc`={loc.get('disk_sdc_gb')}G, `/dev/shm`={loc.get('disk_shm_gb')}G",
        f"- **Builds**: active builds={loc.get('active_builds')}, `build_ready`={loc.get('build_ready_total')} (raw unbuilt={loc.get('build_ready_unbuilt')}, new with source={loc.get('new_unbuilt_sources_ready')}, new waiting on source={loc.get('new_unbuilt_waiting_sources')}), `pending_causal`={loc.get('pending_causal_review')}",
        f"- **GitHub Tokens (masked)**: {', '.join(loc.get('tokens', []))}",
        f"- **Auto Actions**: {', '.join(loc.get('actions', [])) or 'none'}",
        f"- **Recent 60m Admission Fails**: {', '.join(loc.get('recent_adm_fails_60m', [])) or 'none'}",
        "",
        "## Remote (`jiangty9-156-15`)",
    ]
    if "error" in rem:
        lines.append(f"- **SSH ERROR**: `{rem['error']}`")
    else:
        lines.extend([
            f"- **Disk**: `/mnt/sda`={rem.get('disk_sda_gb')}G, `/dind-ram`={rem.get('disk_dind_ram_gb')}G, `/dev/shm`={rem.get('disk_shm_gb')}G",
            f"- **Collection Builds**: active builds={rem.get('active_builds')}, `build_ready`={rem.get('build_ready_total')} (raw unbuilt={rem.get('build_ready_unbuilt')}, new with source={rem.get('new_unbuilt_sources_ready')}, new waiting on source={rem.get('new_unbuilt_waiting_sources')}), `pending_causal`={rem.get('pending_causal_review')}",
            f"- **GLM-5.3 `eval-dind` Running ({len(rem.get('eval_dind_running', []))})**:",
            *[f"  - `{row}`" for row in rem.get("eval_dind_running", [])[:14]],
            f"- **GitHub Tokens (masked)**: {', '.join(rem.get('tokens', []))}",
            f"- **Auto Actions**: {', '.join(rem.get('actions', [])) or 'none'}",
            f"- **Recent 60m Admission Fails**: {', '.join(rem.get('recent_adm_fails_60m', [])) or 'none'}",
            f"- **Recent 6h GLM-5.3 Results**:",
            *([f"  - `{row}`" for row in rem.get("recent_glm_6h", [])] or ["  - none"]),
            f"- **Unaudited `0.0` Scores**: {', '.join(unaudited_zeros) or 'none'}",
        ])

    DIGEST_PATH.parent.mkdir(parents=True, exist_ok=True)
    DIGEST_PATH.write_text("\n".join(lines) + "\n", encoding="utf-8")

    with PATROL_LOG_MD.open("a", encoding="utf-8") as log:
        log.write(f"\n- {ts} | published L/R {loc.get('published_count')}/{rem.get('published_count')}"
                  f" | builds {loc.get('active_builds')}/{rem.get('active_builds')}"
                  f" | unbuilt {loc.get('build_ready_unbuilt')}/{rem.get('build_ready_unbuilt')}"
                  f" | new unbuilt with source {loc.get('new_unbuilt_sources_ready')}/{rem.get('new_unbuilt_sources_ready')}"
                  f" | local free {loc.get('disk_sdc_gb')} GiB | eval containers {len(rem.get('eval_dind_running', []))}"
                  f" | alerts {', '.join(reasons) or 'none'}\n")
    try:
        previous = json.loads(STATE_OUT.read_bytes())
    except (ValueError, OSError):
        previous = {}
    with PATROL_LOG_MD.open("a", encoding="utf-8") as log:
        for name, snapshot in (("local", loc), ("remote", rem)):
            for pair, current in snapshot.get("kickoff", {}).items():
                if current != previous.get(name, {}).get("kickoff", {}).get(pair):
                    log.write(f"- {ts} | {name} {pair} | {current}\n")
            before = previous.get(name, {}).get("published_names")
            if before is not None:
                for slug in sorted(set(snapshot.get("published_names", [])) - set(before)):
                    log.write(f"- {ts} | {name} 新入库 {slug}\n")
            for action in snapshot.get("actions", []):
                log.write(f"- {ts} | {name} {action}\n")
    STATE_OUT.parent.mkdir(parents=True, exist_ok=True)
    STATE_OUT.write_text(
        json.dumps(
            {
                "updated": ts,
                "epoch": time.time(),
                "needs_codex_attention": needs_codex,
                "reasons": reasons,
                "unaudited_zeros": unaudited_zeros,
                "local": loc,
                "remote": rem,
            },
            indent=2,
            ensure_ascii=False,
        )
        + "\n",
        encoding="utf-8",
    )
    print(f"[zero_token_patrol] {ts} | pub={rem.get('published_count', loc.get('published_count'))} | "
          f"builds=L:{loc.get('active_builds')}/R:{rem.get('active_builds')} | "
          f"eval_dind={len(rem.get('eval_dind_running', []))} | needs_codex={needs_codex} | reasons={reasons}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
