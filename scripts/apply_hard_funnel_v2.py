#!/usr/bin/env python3
"""Apply hard_funnel_v2 policy (0/0/0 & 0/0/1 precision funnel) and optionally reset curated near-miss Dockerfile candidates.

Usage:
  python3 scripts/apply_hard_funnel_v2.py --state-dir /var/tmp/huangy956-cwci-state [--reset-near-miss] [--dry-run]
"""
from __future__ import annotations

import argparse
import json
import shutil
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_KICKOFF = REPO_ROOT / "configs" / "jty1_near_miss_kickoff.json"

POLICY_UPDATES = {
    "hard_funnel_v2": True,
    "hard_source_gate": True,
    "rule_only_intake": True,
    "minimum_non_test_files": 2,
    "minimum_non_test_lines": 35,
    "minimum_developer_effective_lines": 35,
    "max_accepted_per_repo": 2,
}


def apply_policy(state_dir: Path, *, dry_run: bool = False) -> dict:
    policy_path = state_dir / "harbor-intake" / "policy.json"
    if not policy_path.is_file():
        raise FileNotFoundError(f"policy.json not found: {policy_path}")
    doc = json.loads(policy_path.read_text(encoding="utf-8"))
    before = {k: doc.get(k) for k in POLICY_UPDATES}
    doc.update(POLICY_UPDATES)
    if not dry_run:
        bak = policy_path.with_name(f"policy.json.bak-{int(time.time())}")
        shutil.copy2(policy_path, bak)
        policy_path.write_text(json.dumps(doc, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return {"policy_path": str(policy_path), "before": before, "after": POLICY_UPDATES, "dry_run": dry_run}


def reset_near_miss_candidates(state_dir: Path, kickoff_path: Path, *, server_tag: str, dry_run: bool = False) -> dict:
    if not kickoff_path.is_file():
        return {"error": f"kickoff file not found: {kickoff_path}"}
    cfg = json.loads(kickoff_path.read_text(encoding="utf-8"))
    items = [x for x in cfg.get("candidates", []) if server_tag in ("all", x.get("server", "all"))]
    store = state_dir / "harbor-intake"
    reset_items = []
    for item in items:
        repo = item["repository"]
        pair_prefix = item["pair_prefix"]
        repo_dir = store / "builds" / repo.replace("/", "__")
        if not repo_dir.is_dir():
            continue
        for pair_dir in sorted(repo_dir.iterdir()):
            if not pair_dir.is_dir() or not pair_dir.name.startswith(pair_prefix):
                continue
            wb = pair_dir / "workflow-build"
            if not wb.is_dir():
                continue
            st_file = wb / "status.json"
            rep_file = wb / "gha-model-repair.json"
            # Preserve gha-context/Dockerfile and image_ready status (so model-build can inspect & overlay it directly!).
            # Only reset stale build_failed / filtered_out (from pre-v7.67/ENOSPC) or stale zero-LLM repair circuit breakers.
            st = json.loads(st_file.read_text(encoding="utf-8")) if st_file.is_file() else {}
            state = st.get("state")
            actions = []
            if state in ("build_failed", "filtered_out"):
                if not dry_run:
                    st_file.unlink(missing_ok=True)
                actions.append(f"unlink_status({state})")
            if rep_file.is_file():
                rep = json.loads(rep_file.read_text(encoding="utf-8"))
                if rep.get("offline_feasible") is False or "zero_llm" in str(rep.get("reason", "")):
                    if not dry_run:
                        rep_file.unlink(missing_ok=True)
                    actions.append("unlink_stale_repair")
            if actions:
                reset_items.append({"repo": repo, "pair": pair_dir.name[:17], "actions": actions})
    return {"server": server_tag, "checked": len(items), "reset_count": len(reset_items), "reset": reset_items, "dry_run": dry_run}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--state-dir", required=True)
    ap.add_argument("--kickoff", default=str(DEFAULT_KICKOFF))
    ap.add_argument("--server-tag", default="all", choices=("all", "local", "remote"))
    ap.add_argument("--reset-near-miss", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    state_dir = Path(args.state_dir)
    out = {"policy": apply_policy(state_dir, dry_run=args.dry_run)}
    if args.reset_near_miss:
        out["near_miss_reset"] = reset_near_miss_candidates(
            state_dir, Path(args.kickoff), server_tag=args.server_tag, dry_run=args.dry_run
        )
    print(json.dumps(out, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
