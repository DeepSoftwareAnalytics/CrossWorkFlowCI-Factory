#!/usr/bin/env python3
"""Safe 30-minute Docker image / container / cache cleanup for BOTH 108.205 and remote jiangty9-156-15.

Designed for jty1 Codex scheduled execution (`--once` every 30m or `--daemon --interval 1800`).

Safety guarantees:
- NEVER runs unfiltered `docker image prune -a`.
- NEVER touches `hardci-eval-dind` / GLM-5.3 evaluation containers.
- NEVER kills active `cwci-rec-*`, running Harbor verifier, or `evaluating` / `image_ready` images.
- Reuses `cwci.gc.run_gc_cycle` (which protects base images, verifier image, sidecars, and active tags)
  plus prunes exited containers older than 15m, leaked `label=cwci.gha=1` networks, and BuildKit cache >30m.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

LOCAL_STATE_DIR = Path(os.environ.get("HARDCI_STATE_DIR", "/var/tmp/huangy956-cwci-state"))
REMOTE_HOST = os.environ.get("CWCI_REMOTE_HOST", "jiangty9-156-15")
REMOTE_REPO = "/mnt/sda/home/jiangty9/CrossWorkflowCIBench/CrossWorkFlowCI-Factory-publish"
REMOTE_STATE = "/mnt/sda/home/jiangty9/CrossWorkflowCIBench/HardCI-300"
REMOTE_PYTHON = "/mnt/sda/home/jiangty9/CrossWorkflowCIBench/swebench-pro-v2-runtime/bin/python3"
REMOTE_DOCKER_SOCK = "unix:///mnt/sda/home/jiangty9/CrossWorkflowCIBench/dind/sock/docker.sock"


def _run_local_cleanup(dry_run: bool = False) -> dict:
    os.environ["CWCI_GC_STOPPED_ONLY"] = "1"
    os.environ["DOCKER_HOST"] = "unix:///var/run/docker.sock"
    os.environ.pop("DOCKER_CONTEXT", None)
    from cwci import gc

    subprocess.run(["docker", "version", "--format", "{{.Server.Version}}"], check=True, capture_output=True, timeout=15)
    report = gc.run_gc_cycle(LOCAL_STATE_DIR, dry_run=dry_run)
    if not dry_run:
        # Prune ONLY dangling (<none>) images and BuildKit cache older than 30m (never `-a`!)
        subprocess.run(["docker", "image", "prune", "-f"], capture_output=True, check=True, timeout=120)
        if 0 <= report.get("dind_avail_gb_before", -1) < 55:
            subprocess.run(
                ["docker", "builder", "prune", "-f", "--filter", "until=30m", "--keep-storage", "8GB"],
                capture_output=True,
                check=True, timeout=120,
            )
        # Skip network prune while Harbor verifier trials are active to avoid docker network disconnect timeouts.
        active_verifiers = subprocess.run(
            ["docker", "ps", "-q", "--filter", "name=verifier__trial"],
            capture_output=True, text=True, timeout=15,
        )
        if active_verifiers.returncode == 0 and not active_verifiers.stdout.strip():
            subprocess.run(
                ["docker", "network", "prune", "-f", "--filter", "label=cwci.gha=1", "--filter", "until=30m"],
                capture_output=True,
                check=True, timeout=30,
            )
    df = subprocess.run(["df", "-h", "/"], capture_output=True, text=True, timeout=15)
    report["host_root_df"] = df.stdout.splitlines()[-1].strip() if df.returncode == 0 and df.stdout.strip() else ""
    return report


def _run_remote_cleanup(dry_run: bool = False) -> dict:
    dry_flag = " --dry-run" if dry_run else ""
    remote_cmd = (
        f"set -e; unset DOCKER_CONTEXT; export CWCI_GC_STOPPED_ONLY=1 DOCKER_HOST={REMOTE_DOCKER_SOCK} HARDCI_STATE_DIR={REMOTE_STATE}; "
        f"cd {REMOTE_REPO}; docker version --format '{{{{.Server.Version}}}}' >/dev/null; "
        f"REPORT=$({REMOTE_PYTHON} -m cwci gc --state-dir {REMOTE_STATE}{dry_flag}); "
        + (
            ""
            if dry_run
            else (
                "docker image prune -f >/dev/null; "
                "AVAIL_G=$(df -BG /mnt/sda 2>/dev/null | awk 'NR==2{gsub(/G/,\"\",$4); print $4+0}'); "
                "if [ \"${AVAIL_G:-9999}\" -lt 200 ]; then docker builder prune -f --filter until=4h --keep-storage 16GB >/dev/null; fi; "
                "if [ -z \"$(docker ps -q --filter name=verifier__trial 2>/dev/null)\" ]; then docker network prune -f --filter label=cwci.gha=1 --filter until=30m >/dev/null; fi; "
            )
        )
        + 'DDF=$(df -h /mnt/sda 2>/dev/null | tail -n 1 || true); '
        + 'echo "$REPORT"; echo "__DIND_DF__:$DDF"'
    )
    res = subprocess.run(
        ["ssh", "-o", "ConnectTimeout=10", REMOTE_HOST, remote_cmd],
        capture_output=True,
        text=True,
        timeout=360,
    )
    if res.returncode != 0:
        return {"error": (res.stderr or res.stdout or f"ssh rc={res.returncode}")[-400:]}
    stdout = res.stdout
    dind_df = ""
    if "__DIND_DF__:" in stdout:
        body, _, tail = stdout.rpartition("__DIND_DF__:")
        dind_df = tail.strip()
    else:
        body = stdout
    try:
        jstart = body.find("{")
        jend = body.rfind("}")
        parsed = json.loads(body[jstart : jend + 1]) if jstart >= 0 and jend > jstart else {"raw": body[-300:]}
    except Exception:
        parsed = {"raw": body[-300:]}
    parsed["dind_ram_df"] = dind_df
    return parsed


def run_once(*, local: bool = True, remote: bool = True, dry_run: bool = False) -> dict:
    out = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "dry_run": dry_run,
    }
    if local:
        try:
            out["local_108_205"] = _run_local_cleanup(dry_run=dry_run)
        except Exception as exc:
            out["local_108_205"] = {"error": str(exc)}
    if remote:
        try:
            out["remote_156_15"] = _run_remote_cleanup(dry_run=dry_run)
        except Exception as exc:
            out["remote_156_15"] = {"error": str(exc)}
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--once", action="store_true", help="Run a single cleanup pass and exit (default)")
    ap.add_argument("--daemon", action="store_true", help="Loop continuously every --interval seconds")
    ap.add_argument("--interval", type=int, default=1800, help="Cleanup interval in seconds (default 1800 = 30m)")
    ap.add_argument("--dry-run", action="store_true", help="Report reclaimable items without deleting")
    ap.add_argument("--local-only", action="store_true")
    ap.add_argument("--remote-only", action="store_true")
    args = ap.parse_args()

    do_local = not args.remote_only
    do_remote = not args.local_only

    while True:
        report = run_once(local=do_local, remote=do_remote, dry_run=args.dry_run)
        print(json.dumps(report, ensure_ascii=False), flush=True)
        if args.daemon:
            failures = [f"{host} {result['error']}" for host, result in report.items()
                        if isinstance(result, dict) and result.get("error")]
            if failures:
                with (REPO_ROOT / "docs/CODEX_PATROL_LOG.md").open("a", encoding="utf-8") as log:
                    log.write(f"\n- {report['timestamp']} | 30 分钟清理异常 | " + " | ".join(failures) + "\n")
        if not args.daemon:
            break
        time.sleep(max(60, args.interval))


if __name__ == "__main__":
    main()
