#!/usr/bin/env python3
"""Prepare 3-regime evaluation task overlays (`nolog`, `wfonly`, `offline_log`).

Ported from `ci-bench-test` Hard v2 (`ci_bench/eval_modes.py`) and adapted for `cwci`:
Creates a temporary copy of a Harbor tasks directory without modifying tracked task files:
  - `nolog`:       Zero-spoiler `instruction.md` naming workflow(s) + job scope, without failure logs
                   (strips `/ci_context` copies when building a pure no-log overlay).
  - `wfonly`:      Minimal instruction naming only `/app`, source repo, and `.github/workflows/*.yml`
                   (omits specific job IDs and logs).
  - `offline_log`: Appends a sanitized excerpt of each task's own `nop` offline verifier failure log
                   (100% faithful to the actual evaluated Linux jobs, zero online/non-Linux leakage).
"""

from __future__ import annotations

import argparse
import glob
import json
import re
import shutil
import sys
from pathlib import Path

RUNNER_NOISE_RE = re.compile(
    r"(\[airgap-docker-shim\]|##\[command\]/opt/(?:cwci|ci_bench)_gha|docker (create|start|rm|network|inspect|pull)|"
    r"Downloading Logs|Stopped (Server|Runner)|Initialize containers|Stop containers|Complete job|"
    r"Post Run actions/|Post Checkout|Cleaning up orphan processes)",
    re.I,
)


def extract_sanitized_nop_log(task_slug: str, jobs_roots: list[Path], max_lines: int = 180) -> str | None:
    """Locate the latest `nop` verifier ci_evaluation.log for `task_slug` and sanitize it."""
    candidates: list[Path] = []
    for root in jobs_roots:
        if not root.exists():
            continue
        for pat in (
            f"{root}/{task_slug}__nop/*/*/verifier/gha_logs/ci_evaluation.log",
            f"{root}/*/{task_slug}__nop/*/*/verifier/gha_logs/ci_evaluation.log",
            f"{root}/{task_slug}/nop/*/verifier/gha_logs/ci_evaluation.log",
            f"{root}/{task_slug}/evaluations/*/nop/*/verifier/gha_logs/ci_evaluation.log",
        ):
            candidates.extend(Path(p) for p in glob.glob(pat))
    if not candidates:
        return None

    log_path = sorted(candidates, key=lambda p: p.stat().st_mtime)[-1]
    raw_lines = log_path.read_text(encoding="utf-8", errors="replace").splitlines()

    cleaned: list[str] = []
    for ln in raw_lines:
        if RUNNER_NOISE_RE.search(ln):
            continue
        s = re.sub(r"/tmp/(?:cwci|ci_bench)_gha_work/[^\s\"']+", "<runner_work>", ln)
        s = re.sub(r"/dev/shm/[^\s\"']+/gha_work/[^\s\"']+", "<runner_work>", s)
        s = re.sub(r"/__w/[^/\s]+/[^/\s]+", "/app", s)
        cleaned.append(s)

    fail_indices = [i for i, l in enumerate(cleaned) if "] Failed:" in l or "Process completed with exit code" in l]
    if fail_indices:
        end_idx = min(len(cleaned), fail_indices[-1] + 5)
        start_idx = max(0, end_idx - max_lines)
        snippet = cleaned[start_idx:end_idx]
    else:
        snippet = cleaned[-max_lines:]

    text = "\n".join(snippet).strip()
    if len(text) > 16000:
        text = "... [truncated] ...\n" + text[-16000:]
    return text or None


def build_nolog_instruction(spec: dict) -> str:
    repo = spec.get("repo_slug", "repository")
    wfs = spec.get("workflows") or []
    jobs_map = spec.get("jobs") or {}
    lines = [
        f"# Repair Failing CI Workflows ({repo})",
        "",
        f"The `{repo}` repository checked out at `/app` is currently failing GitHub Actions CI.",
        "",
        "## Failing Scope",
    ]
    for wf in wfs:
        jlist = jobs_map.get(wf) if isinstance(jobs_map, dict) else None
        if jlist:
            jstr = ", ".join(f"`{j}`" for j in jlist)
            lines.append(f"- `.github/workflows/{wf}` — job(s): {jstr}")
        else:
            lines.append(f"- `.github/workflows/{wf}`")
    lines.extend([
        "",
        "## Task Requirements",
        "- Diagnose and fix the underlying root cause in `/app` so that all active CI workflows pass cleanly.",
        "- Work strictly offline inside `/app` using the pre-installed toolchains and caches.",
        "- Do not weaken, skip, or disable tests, linters, or CI checks.",
        "",
    ])
    return "\n".join(lines)


def build_wfonly_instruction(spec: dict) -> str:
    repo = spec.get("repo_slug", "repository")
    wfs = ", ".join(f"`.github/workflows/{w}`" for w in (spec.get("workflows") or []))
    return (
        f"# Repair Failing CI Workflows ({repo})\n\n"
        f"The `{repo}` repository checked out at `/app` is currently failing GitHub Actions CI "
        f"({wfs}).\n\n"
        "## Task Requirements\n"
        "- Diagnose and fix the underlying root cause in `/app` so that all active CI workflows pass cleanly.\n"
        "- Work strictly offline inside `/app` using the pre-installed toolchains and caches.\n"
        "- Do not weaken, skip, or disable tests, linters, or CI checks.\n"
    )


def prepare_eval_dir(
    tasks_dir: Path,
    out_dir: Path,
    mode: str,
    jobs_roots: list[Path],
    *,
    preserve_existing_nolog: bool = False,
) -> tuple[int, list[str]]:
    if mode not in ("nolog", "wfonly", "offline_log"):
        raise ValueError(f"Unsupported eval mode: {mode!r}")

    if out_dir.exists():
        shutil.rmtree(out_dir)
    shutil.copytree(tasks_dir, out_dir, symlinks=True)

    missing_logs: list[str] = []
    count = 0
    for td in sorted(out_dir.iterdir()):
        if not td.is_dir() or not (td / "task.toml").exists():
            continue
        count += 1
        instr_path = td / "instruction.md"
        spec_path = td / "tests/verify_spec.json"
        spec = json.loads(spec_path.read_text(encoding="utf-8")) if spec_path.exists() else {}

        # Strip historical /ci_context copies in overlay so only the chosen regime's information is visible
        ci_ctx = td / "environment" / "ci_context"
        if ci_ctx.exists():
            shutil.rmtree(ci_ctx)

        if mode == "wfonly":
            instr_path.write_text(build_wfonly_instruction(spec), encoding="utf-8")
        elif mode == "nolog":
            if not preserve_existing_nolog and spec:
                instr_path.write_text(build_nolog_instruction(spec), encoding="utf-8")
        elif mode == "offline_log":
            log_txt = extract_sanitized_nop_log(td.name, jobs_roots)
            if not log_txt:
                missing_logs.append(td.name)
                continue
            base_instr = (
                instr_path.read_text(encoding="utf-8").rstrip()
                if (preserve_existing_nolog or not spec)
                else build_nolog_instruction(spec).rstrip()
            )
            augmented = (
                f"{base_instr}\n\n"
                "## Offline CI Failure Log (`nop` baseline)\n\n"
                "Below is the exact failure output produced when running the repository's active Linux CI workflows offline against the baseline `/app` state:\n\n"
                f"```text\n{log_txt}\n```\n"
            )
            instr_path.write_text(augmented, encoding="utf-8")
    return count, missing_logs


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Prepare a 3-regime (nolog/wfonly/offline_log) Harbor tasks directory")
    parser.add_argument("--tasks-dir", required=True, help="Source harbor_tasks/ directory")
    parser.add_argument("--out-dir", required=True, help="Output overlay directory")
    parser.add_argument("--mode", choices=("nolog", "wfonly", "offline_log"), default="nolog")
    parser.add_argument(
        "--preserve-instruction",
        action="store_true",
        help="Keep existing instruction.md wording as base in nolog/offline_log modes",
    )
    parser.add_argument(
        "--jobs-root",
        action="append",
        default=[],
        help="Jobs or campaign evidence directory containing nop verifier logs (repeatable)",
    )
    args = parser.parse_args(argv)

    repo_root = Path(__file__).resolve().parent.parent
    jobs_roots = [Path(p) for p in args.jobs_root] if args.jobs_root else [
        repo_root / "jobs/qa_verify",
        repo_root / "jobs/qa_gha_v1",
    ]
    n, missing = prepare_eval_dir(
        Path(args.tasks_dir),
        Path(args.out_dir),
        args.mode,
        jobs_roots,
        preserve_existing_nolog=args.preserve_instruction,
    )
    print(f"Prepared {n} task(s) in mode='{args.mode}' -> {args.out_dir}")
    if missing:
        print(f"WARNING: no nop log found for {len(missing)} task(s): {', '.join(missing)}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
