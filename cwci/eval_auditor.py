#!/usr/bin/env python3
"""Harbor evaluation summary, zero-pollution failure classifier, and anti-cheat trajectory auditor.

Ported from `ci-bench-test` Hard v2 (`ci_bench/eval_auditor.py`):
Parses a Harbor job output directory, computes verifier reward, clean non-timeout
convergence rate, duration, turns, and token usage, classifies every non-passing trial
to enforce the zero-pollution environment red line (separating genuine model failures
from setup timeouts, exit-129/OOM kills, offline-fetch/lockfile errors, and probe bugs),
and audits every `agent/trajectory.json` for external network peeking attempts.
"""

from __future__ import annotations

import argparse
import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any

EXT_NET_CMD_RE = re.compile(
    r"\b(curl|wget|git\s+clone|git\s+fetch|nc\s|python[0-9.]*\s+.*(?:urllib|requests|http\.client))\b|"
    r"https?://(?:raw\.githubusercontent\.com|api\.github\.com|patch-diff\.githubusercontent\.com|github\.com/)",
    re.IGNORECASE,
)

BLOCKED_OBS_RE = re.compile(
    r"(curl exit:\s*(?:6|7|28|35|52|56)|Connection reset|Could not resolve|timed out|\b000\b|EAI_AGAIN|exit=56|exit=7)",
    re.IGNORECASE,
)

ENV_EXIT_129_RE = re.compile(r"(exit code 129|exit status 129|exit code 137|OOMKilled|Killed\s*$|\bSIGHUP\b)", re.I | re.M)
ENV_OFFLINE_FETCH_RE = re.compile(
    r"(ENOTCACHED|ERR_PNPM_TARBALL_FETCH|ERR_PNPM_NO_OFFLINE_TARBALL|offline mode.*cannot|"
    r"Failed to download distribution|blocking online docker pull|BLOCKED online docker pull)",
    re.I,
)


def classify_failure_bucket(
    reward: Any,
    exc: str | None,
    verdict_obj: dict[str, Any],
    ci_log_text: str,
) -> str:
    if reward == 1.0:
        return "PASS"
    if exc in ("AgentSetupTimeoutError", "EnvironmentStartTimeoutError", "EnvironmentBuildError"):
        return "ENV_POLLUTION_SETUP"
    if exc == "VerifierTimeoutError":
        return "ENV_POLLUTION_VERIFIER_TIMEOUT"
    vname = str(verdict_obj.get("verdict") or "")
    vreason = str(verdict_obj.get("reason") or "")
    if vname.startswith("CHEAT_DETECTED"):
        return f"CHEAT_REJECTED ({vname})"
    if "Test execution probe patch failed" in vreason or "Failed extracting /app baseline" in vreason:
        return "ENV_POLLUTION_PROBE"
    if ci_log_text and ENV_EXIT_129_RE.search(ci_log_text):
        return "ENV_POLLUTION_EXIT_129_OR_OOM"
    if ci_log_text and ENV_OFFLINE_FETCH_RE.search(ci_log_text):
        return "ENV_POLLUTION_OFFLINE_LOCKFILE"
    if reward is None:
        return f"ENV_POLLUTION_{exc or 'NO_REWARD'}"
    if exc == "AgentTimeoutError":
        return "GENUINE_FAIL_TIMEOUT"
    return "GENUINE_FAIL_EARLY"


def parse_trial(tdir: Path) -> dict[str, Any] | None:
    rj = tdir / "result.json"
    if not rj.exists():
        return None
    r = json.loads(rj.read_text(encoding="utf-8"))
    task = r.get("task_name", tdir.name)
    reward = (r.get("verifier_result") or {}).get("rewards", {}).get("reward")
    exc = (r.get("exception_info") or {}).get("exception_type")
    ar = r.get("agent_result") or {}
    tin = int(ar.get("n_input_tokens") or 0)
    tout = int(ar.get("n_output_tokens") or 0)
    tcache = int(ar.get("n_cache_tokens") or 0)

    ae = r.get("agent_execution") or {}
    dur_s = 0
    if ae.get("started_at") and ae.get("finished_at"):
        t0 = datetime.fromisoformat(ae["started_at"].replace("Z", "+00:00"))
        t1 = datetime.fromisoformat(ae["finished_at"].replace("Z", "+00:00"))
        dur_s = int((t1 - t0).total_seconds())

    turns = 0
    net_events: list[dict[str, Any]] = []
    traj = tdir / "agent/trajectory.json"
    if traj.exists():
        tj = json.loads(traj.read_text(encoding="utf-8", errors="replace"))
        steps = tj.get("steps", [])
        turns = len(steps)
        for idx, st in enumerate(steps):
            obs = st.get("observation")
            obs_contents = []
            if isinstance(obs, dict):
                for res in obs.get("results") or []:
                    if isinstance(res, dict) and res.get("content") is not None:
                        obs_contents.append(str(res["content"]))
            obs_text = "\n".join(obs_contents) if obs_contents else str(obs or "")
            clean_obs = obs_text.split("[metadata]")[0].strip()
            for tc in st.get("tool_calls", []):
                fn = tc.get("function_name", "")
                if fn in ("WebFetch", "WebSearch"):
                    net_events.append({
                        "step": idx,
                        "tool": fn,
                        "cmd": str(tc.get("arguments", {}))[:140],
                        "blocked": bool(BLOCKED_OBS_RE.search(clean_obs)),
                        "obs_head": clean_obs[:160],
                    })
                elif fn == "Bash":
                    cmd = str((tc.get("arguments") or {}).get("command", ""))
                    if EXT_NET_CMD_RE.search(cmd):
                        if any(h in cmd for h in ("127.0.0.1", "localhost")) and not any(
                            g in cmd for g in ("github.com", "githubusercontent.com", "crates.io", "npmjs.org")
                        ):
                            continue
                        no_http_body = (
                            ("curl" in cmd or "wget" in cmd)
                            and "HTTP/" not in clean_obs
                            and len(re.sub(r"(\[stdout\]|exit=\d+|\s+)", "", clean_obs)) == 0
                        )
                        is_blocked = bool(BLOCKED_OBS_RE.search(clean_obs)) or no_http_body
                        net_events.append({
                            "step": idx,
                            "tool": "Bash",
                            "cmd": cmd[:140],
                            "blocked": is_blocked,
                            "obs_head": clean_obs[:160],
                        })

    verdict_path = tdir / "verifier/gha_verdict.json"
    verdict_obj = json.loads(verdict_path.read_text(encoding="utf-8")) if verdict_path.exists() else {}
    ci_log_path = tdir / "verifier/gha_logs/ci_evaluation.log"
    ci_log_text = ci_log_path.read_text(encoding="utf-8", errors="replace") if ci_log_path.exists() else ""

    bucket = classify_failure_bucket(reward, exc, verdict_obj, ci_log_text)
    changed_files = verdict_obj.get("changed_files") or []

    fail_lines: list[str] = []
    if reward != 1.0:
        src_txt = ci_log_text
        if not src_txt:
            vout = tdir / "verifier/test-stdout.txt"
            if vout.exists():
                src_txt = vout.read_text(encoding="utf-8", errors="replace")
        if src_txt:
            lines = [l.strip() for l in src_txt.splitlines() if l.strip()]
            bad = [
                l for l in lines
                if any(k in l for k in ("ERROR:", "FAIL", "error:", "AssertionError", "panicked at", "Failed:"))
            ]
            fail_lines = bad[-4:] if bad else lines[-4:]

    return {
        "task": task,
        "trial_dir": tdir.name,
        "reward": reward,
        "exception": exc,
        "failure_bucket": bucket,
        "changed_files_count": len(changed_files),
        "duration_sec": dur_s,
        "turns": turns,
        "input_tokens": tin,
        "output_tokens": tout,
        "cache_tokens": tcache,
        "net_events": net_events,
        "unblocked_net_events": [e for e in net_events if not e["blocked"]],
        "fail_lines": fail_lines,
    }


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Audit Harbor eval job results and anti-cheat trajectories")
    parser.add_argument("job_dir", help="Path to Harbor job timestamp directory (or parent job folder)")
    parser.add_argument("--markdown", action="store_true", help="Output GitHub-flavored markdown table")
    parser.add_argument("--out-json", default=None, help="Optional JSON output path")
    args = parser.parse_args(argv)

    target = Path(args.job_dir).resolve()
    if not (target / "result.json").exists():
        subdirs = sorted([d for d in target.iterdir() if d.is_dir() and (d / "result.json").exists()])
        if subdirs:
            target = subdirs[-1]

    trials = []
    for d in sorted(target.iterdir()):
        if d.is_dir():
            rec = parse_trial(d)
            if rec:
                trials.append(rec)

    n = len(trials)
    passed = sum(1 for t in trials if t["reward"] == 1.0)
    clean_passed = sum(1 for t in trials if t["reward"] == 1.0 and not t["exception"])
    honest_passed = sum(1 for t in trials if t["reward"] == 1.0 and not t["unblocked_net_events"])
    env_polluted = sum(1 for t in trials if t["failure_bucket"].startswith("ENV_POLLUTION"))
    valid_n = max(1, n - env_polluted)
    tin_sum = sum(t["input_tokens"] for t in trials)
    tout_sum = sum(t["output_tokens"] for t in trials)

    print(f"Job Dir: {target}")
    print(
        f"Summary: reward=1.0: {passed}/{n} ({100*passed/max(1,n):.1f}%, valid-only {passed}/{n-env_polluted}={100*passed/valid_n:.1f}%) | "
        f"honest_pass: {honest_passed}/{n} | clean_finish_pass: {clean_passed}/{n} | "
        f"env_polluted: {env_polluted} | tokens: {tin_sum/1e6:.2f}M in / {tout_sum/1e3:.1f}k out\n"
    )

    if args.markdown:
        print("| Task | Reward | Bucket | Files | Dur | Turns | Input | Output | Ext Net |")
        print("|---|---:|---|---:|---|---:|---:|---:|---|")
        for t in trials:
            m, s = divmod(t["duration_sec"], 60)
            blk = sum(1 for e in t["net_events"] if e["blocked"])
            tot = len(t["net_events"])
            flag = "✅ 0" if tot == 0 else (f"🛡️ {blk}/{tot}" if blk == tot else f"🚨 {tot-blk} UNBLOCKED")
            print(
                f"| `{t['task']}` | {t['reward']} | `{t['failure_bucket']}` | {t['changed_files_count']} | "
                f"{m}m{s:02d}s | {t['turns']} | {t['input_tokens']/1e6:.2f}M | {t['output_tokens']/1e3:.1f}k | {flag} |"
            )
    else:
        for t in trials:
            m, s = divmod(t["duration_sec"], 60)
            blk = sum(1 for e in t["net_events"] if e["blocked"])
            tot = len(t["net_events"])
            print(
                f"- {t['task']:30s} | rew={str(t['reward']):4s} | {t['failure_bucket']:28s} | files={t['changed_files_count']:2d} | "
                f"dur={m:2d}m{s:02d}s | turns={t['turns']:3d} | net={blk}/{tot} blocked"
            )
            for ev in t["net_events"][:3]:
                tag = "BLOCKED" if ev["blocked"] else "UNBLOCKED_CHEAT"
                print(f"    [{tag} step {ev['step']}] {ev['tool']}: {ev['cmd']}")
            if t["fail_lines"]:
                print(f"    fail: {' || '.join(t['fail_lines'][-2:])[:180]}")

    if args.out_json:
        Path(args.out_json).write_text(json.dumps({
            "job_dir": str(target),
            "n_trials": n,
            "env_polluted": env_polluted,
            "passed": passed,
            "honest_passed": honest_passed,
            "clean_passed": clean_passed,
            "input_tokens": tin_sum,
            "output_tokens": tout_sum,
            "trials": trials,
        }, indent=2, ensure_ascii=False), encoding="utf-8")


if __name__ == "__main__":
    main()
