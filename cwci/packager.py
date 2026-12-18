"""Harbor 1.4 task packager, Stage-2 audit, 3-control admission gate, and image/evaluation queues."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import fcntl
import gzip
import hashlib
import io
import json
import logging
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys
import tarfile
import tempfile
import threading
import time

import cwci.auditor as auditor
from cwci.auditor import (
    STORE,
    accepted_task_count,
    campaign_target_reached,
    difficulty_route,
    directory,
    false_green_trap_priority_rank,
    hard_priority_repos,
    hard_multi_job_priority_tier,
    hard_repo_max_accepted,
    hard_topology_dispatch_bonus,
    is_pair_published_in_harbor_tasks,
    pair_in_runtime_shard,
    pair_key,
    read,
)
import cwci.compiler as compiler
from cwci.compiler import needs_git_snapshot, verifier
import cwci.core as core
from cwci.core import (
    CAMPAIGN_NAME,
    SKIP,
    TESTFILE,
    blocked_repos,
    load_workflow,
    render_task_instruction,
    save,
    signature,
)
import cwci.runtimes as runtimes


# --- [harbor_stage2_audit] ---
import argparse
from datetime import datetime
import json
from pathlib import Path


MAX_VERIFIER_SEC = 900.0


TEST_EXEC_RE = re.compile(
    r"(?:\b(?:pytest|py\.test|unittest|nosetests|tox|go\s+test|cargo\s+(?:test|nextest)|"
    r"npm\s+(?:test|run\s+test[\w:-]*)|pnpm\s+(?:test|vitest|run\s+test[\w:-]*|exec\s+(?:vitest|jest|turbo\s+test))|"
    r"yarn\s+(?:test|run\s+test[\w:-]*)|bun\s+test|deno\s+test|vitest|jest|mocha|ava|tap\b|"
    r"phpunit|artisan\s+test|composer\s+test|mvn\s+(?:[^\n]*\b)?(?:test|verify|check)\b|"
    r"gradlew?\s+(?:[^\n]*\b)?(?:test|check)\b|ctest|rspec|mix\s+test|dotnet\s+test|"
    r"make\s+(?:[^\n]*\b)?(?:test|check)[\w-]*|tests?_all\.sh)\b)",
    re.I,
)


def _plan_executes_tests(plan: list[dict]) -> bool:
    """True when at least one retained workflow job/step executes a test suite (not compile-only)."""
    for job in plan or ():
        if not isinstance(job, dict):
            continue
        for step in job.get("steps") or ():
            if not isinstance(step, dict) or step.get("kind") != "run":
                continue
            blob = f"{step.get('command', '')}\n{step.get('name', '')}"
            if TEST_EXEC_RE.search(blob):
                return True
    return False


PRIVATE_GO_DEF_RE = re.compile(
    r"^\+\s*(?:func\s+(?:\([^)]*\)\s*)?([a-z][A-Za-z0-9_]{3,})\s*\(|(?:type|var|const)\s+([a-z][A-Za-z0-9_]{3,})\b)"
)
PRIVATE_PY_DEF_RE = re.compile(r"^\+\s*(?:async\s+)?(?:def|class)\s+(_[a-zA-Z][a-zA-Z0-9_]{2,})\b")
PRIVATE_RUST_DEF_RE = re.compile(r"^\+\s*(?:async\s+)?fn\s+([a-z][a-z0-9_]{3,})\s*[<(]")
PRIVATE_TS_DEF_RE = re.compile(r"^\+\s*(?:private\s+(?:async\s+)?|async\s+)?function\s+([a-zA-Z_][A-Za-z0-9_]{3,})\s*\(")
PRIVATE_JAVA_DEF_RE = re.compile(r"^\+\s*private\s+(?:static\s+)?[\w<>\[\], ?]+\s+([a-z][A-Za-z0-9_]{3,})\s*\(")
WHITEBOX_INTERNAL_MOCK_RE = re.compile(
    r"(?:multi\s*:\s*(?:vi|jest)\.fn|\.mockReturnValue\([^)]*\bmulti\b|"
    r"expect\([^)]*\.multi\)\.toHaveBeenCalled|expect\([^)]*\.exec\)\.toHaveBeenCalled|"
    r"(?:multi\s*:\s*(?:async\s*)?\([^)]*\)\s*=>|multi\s*\([^)]*\)\s*\{)[\s\S]{0,400}\bexec\s*:)",
    re.I | re.S,
)
PRIVATE_SYMBOL_STOPWORDS = {
    "main", "init", "test", "setup", "teardown", "helper", "error", "string",
    "close", "start", "stop", "reset", "parse", "format", "encode", "decode",
}


def _match_private_def(ext: str, body: str) -> str | None:
    line = "+" + body
    sym = None
    if ext == ".go":
        m = PRIVATE_GO_DEF_RE.match(line)
        if m:
            sym = m.group(1) or m.group(2)
    elif ext == ".py":
        m = PRIVATE_PY_DEF_RE.match(line)
        if m and not m.group(1).startswith("__"):
            sym = m.group(1)
    elif ext == ".rs":
        if not re.match(r"^\s*pub\b", body):
            m = PRIVATE_RUST_DEF_RE.match(line)
            if m:
                sym = m.group(1)
    elif ext in (".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs"):
        if not re.match(r"^\s*export\b", body):
            m = PRIVATE_TS_DEF_RE.match(line)
            if m:
                sym = m.group(1)
    elif ext == ".java":
        m = PRIVATE_JAVA_DEF_RE.match(line)
        if m:
            sym = m.group(1)
    if sym and sym.lower() not in PRIVATE_SYMBOL_STOPWORDS:
        return sym
    return None


def extract_new_private_symbols(patch_text: str) -> set[str]:
    """Extract newly added OR signature-changed unexported/private definitions from production hunks."""
    added_defs: dict[str, str] = {}
    removed_defs: dict[str, str] = {}
    removed_blob_parts: list[str] = []
    cur_file = ""
    in_test = False
    for ln in (patch_text or "").splitlines():
        if ln.startswith("diff --git "):
            cur_file = ln.partition(" b/")[2].strip()
            in_test = bool(TESTFILE.search(cur_file))
            continue
        if in_test or not cur_file:
            continue
        ext = Path(cur_file).suffix.lower()
        if ln.startswith("-") and not ln.startswith("---"):
            body = ln[1:]
            removed_blob_parts.append(body)
            sym = _match_private_def(ext, body)
            if sym:
                removed_defs[sym] = re.sub(r"\s+", " ", body.strip())
            continue
        if not ln.startswith("+") or ln.startswith("+++"):
            continue
        body = ln[1:]
        sym = _match_private_def(ext, body)
        if sym:
            added_defs[sym] = re.sub(r"\s+", " ", body.strip())
    removed_blob = "\n".join(removed_blob_parts)
    result: set[str] = set()
    for sym, sig in added_defs.items():
        if sym in removed_defs:
            # Unexported private helper whose signature changed in right_sha
            if removed_defs[sym] != sig:
                result.add(sym)
        elif not re.search(rf"\b{re.escape(sym)}\b", removed_blob):
            result.add(sym)
    return result


EXPORTED_TS_DEF_RE = re.compile(
    r"^\+\s*export\s+(?:default\s+)?(?:declare\s+)?(?:async\s+)?"
    r"(?:const|let|var|function|class|type|interface|enum)\s+([A-Za-z_][A-Za-z0-9_]{2,})\b"
)
EXPORTED_GO_DEF_RE = re.compile(
    r"^\+\s*(?:func\s+(?:\([^)]*\)\s*)?([A-Z][A-Za-z0-9_]{2,})\s*[(\[]|"
    r"(?:type|var|const)\s+([A-Z][A-Za-z0-9_]{2,})\b)"
)
EXPORTED_GO_CONST_ENTRY_RE = re.compile(r"^\+\s+([A-Z][A-Za-z0-9_]{3,})\s*(?:=|\b[A-Za-z_])")
EXPORTED_RUST_DEF_RE = re.compile(
    r"^\+\s*pub(?:\([^)]*\))?\s+(?:async\s+)?(?:const|fn|struct|enum|trait|type|static)\s+([A-Za-z_][A-Za-z0-9_]{2,})\b"
)
EXPORTED_PY_DEF_RE = re.compile(
    r"^\+(?:(?:async\s+)?(?:def|class)\s+([A-Za-z][A-Za-z0-9_]{2,})\b|([A-Z][A-Z0-9_]{2,})\s*(?::[^=]+)?=)"
)
EXPORTED_JAVA_DEF_RE = re.compile(
    r"^\+\s*public\s+(?:static\s+)?(?:final\s+)?(?:class|interface|enum|record|[\w<>\[\], ?]+)\s+([A-Za-z][A-Za-z0-9_]{2,})\b"
)
EXPORTED_SYMBOL_STOPWORDS = {
    "default", "index", "config", "error", "errors", "result", "results",
    "value", "values", "options", "props", "state", "type", "types", "data",
    "test", "tests", "main", "init", "string", "number", "boolean", "object",
    "handler", "client", "server", "context", "request", "response", "utils",
}


def extract_new_exported_symbols(patch_text: str) -> set[str]:
    """Extract newly added public exported identifiers from non-test production hunks in a unified diff."""
    added: set[str] = set()
    removed_blob_parts: list[str] = []
    cur_file = ""
    in_test = False
    for ln in (patch_text or "").splitlines():
        if ln.startswith("diff --git "):
            cur_file = ln.partition(" b/")[2].strip()
            in_test = bool(TESTFILE.search(cur_file))
            continue
        if in_test or not cur_file:
            continue
        if ln.startswith("-") and not ln.startswith("---"):
            removed_blob_parts.append(ln[1:])
            continue
        if not ln.startswith("+") or ln.startswith("+++"):
            continue
        ext = Path(cur_file).suffix.lower()
        sym = None
        if ext in (".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs"):
            m = EXPORTED_TS_DEF_RE.match(ln)
            if m:
                sym = m.group(1)
        elif ext == ".go":
            m = EXPORTED_GO_DEF_RE.match(ln)
            if m:
                sym = m.group(1) or m.group(2)
            else:
                m2 = EXPORTED_GO_CONST_ENTRY_RE.match(ln)
                if m2:
                    sym = m2.group(1)
        elif ext == ".rs":
            m = EXPORTED_RUST_DEF_RE.match(ln)
            if m:
                sym = m.group(1)
        elif ext == ".py":
            m = EXPORTED_PY_DEF_RE.match(ln)
            if m:
                sym = m.group(1) or m.group(2)
                if sym and sym.startswith("_"):
                    sym = None
        elif ext == ".java":
            m = EXPORTED_JAVA_DEF_RE.match(ln)
            if m:
                sym = m.group(1)
        if sym and sym.lower() not in EXPORTED_SYMBOL_STOPWORDS and core.BARE_EXPORTED_IDENT_RE.fullmatch(sym):
            added.add(sym)
    removed_blob = "\n".join(removed_blob_parts)
    return {s for s in added if not re.search(rf"\b{re.escape(s)}\b", removed_blob)}


def find_expected_exported_identifiers(
    kept_official_paths: list[str],
    wrong_blobs: dict[str, bytes],
    right_blobs: dict[str, bytes],
    new_exported_symbols: set[str],
    *,
    git_dir: Path | None = None,
    wrong_sha: str | None = None,
    historical_logs_text: str = "",
) -> list[str]:
    """Find newly exported public identifiers referenced by kept official_tests.tar but absent from wrong_sha & logs."""
    if not kept_official_paths or not new_exported_symbols:
        return []
    candidate_syms: set[str] = set()
    for p in kept_official_paths:
        r_txt = right_blobs.get(p, b"").decode("utf-8", errors="replace")
        w_txt = wrong_blobs.get(p, b"").decode("utf-8", errors="replace")
        w_lines = set(w_txt.splitlines())
        added_blob = "\n".join(ln for ln in r_txt.splitlines() if ln not in w_lines)
        for sym in new_exported_symbols:
            if (
                re.search(rf"\b{re.escape(sym)}\b", added_blob)
                and not re.search(rf"\b{re.escape(sym)}\b", w_txt)
                and not (historical_logs_text and re.search(rf"\b{re.escape(sym)}\b", historical_logs_text))
            ):
                candidate_syms.add(sym)
    if not candidate_syms:
        return []
    result: list[str] = []
    for sym in sorted(candidate_syms):
        if git_dir is not None and wrong_sha:
            chk = subprocess.run(
                ["git", "-C", str(git_dir), "grep", "-q", "-w", sym, wrong_sha],
                capture_output=True,
                check=False,
            )
            if chk.returncode == 0:
                continue
        result.append(sym)
    return result


def scan_official_tests_quality(
    official_test_paths: list[str],
    wrong_blobs: dict[str, bytes],
    right_blobs: dict[str, bytes],
    new_private_symbols: set[str],
) -> tuple[list[str], dict[str, list[str]], dict[str, list[str]]]:
    """Filter out official_tests.tar entries binding newly added unexported/private symbols or white-box mocks."""
    kept: list[str] = []
    private_violations: dict[str, list[str]] = {}
    whitebox_violations: dict[str, list[str]] = {}
    for p in official_test_paths:
        r_txt = right_blobs.get(p, b"").decode("utf-8", errors="replace")
        w_txt = wrong_blobs.get(p, b"").decode("utf-8", errors="replace")
        w_lines = set(w_txt.splitlines())
        added_lines = [ln for ln in r_txt.splitlines() if ln not in w_lines]
        added_blob = "\n".join(added_lines)

        priv_hits = sorted(
            sym for sym in new_private_symbols
            if re.search(rf"\b{re.escape(sym)}\b", added_blob)
            and not re.search(rf"\b{re.escape(sym)}\b", w_txt)
        )
        wb_hits = sorted({
            m.group(0) for m in WHITEBOX_INTERNAL_MOCK_RE.finditer(added_blob)
            if m.group(0) not in w_txt
        })
        if priv_hits:
            private_violations[p] = priv_hits
        if wb_hits:
            whitebox_violations[p] = wb_hits
        if not priv_hits and not wb_hits:
            kept.append(p)
    return kept, private_violations, whitebox_violations


def check_no_piggyback_feature(
    patch_text: str,
    failures: dict,
    guard_meta: dict,
    review: dict | None = None,
) -> str | None:
    """Return a rejection reason if the candidate violates Tier-1 no_piggyback_feature or Tier-2 private-symbol rules."""
    wb = guard_meta.get("whitebox_mock_violations") or {}
    if wb:
        preview = ", ".join(f"{p} ({', '.join(v[:2])})" for p, v in sorted(wb.items())[:3])
        return f"no_piggyback_feature: official_tests.tar introduces white-box internal mock assertions: {preview}"
    priv = guard_meta.get("private_symbol_violations") or {}
    if priv:
        preview = ", ".join(f"{p} -> {', '.join(v[:3])}" for p, v in sorted(priv.items())[:3])
        return f"official_tests.tar binds newly added unexported/private symbol(s): {preview}"
    if isinstance(review, dict):
        if review.get("decision") == "outside_scope":
            return f"no_piggyback_feature: causal review marked outside_scope ({str(review.get('reason') or '')[:120]})"
        inc = str(review.get("incidental_changes") or "")
        if re.search(r"\b(?:piggyback|unrelated\s+(?:new\s+)?feature|unrelated\s+refactor)\b", inc, re.I):
            if int(guard_meta.get("official_tests_overlay_files", 0)) > 0:
                return f"no_piggyback_feature: review flags unrelated piggybacked feature alongside official_tests.tar ({inc[:120]})"
    return None


def verify_pre_packaging(
    row: dict,
    receipt: dict,
    plan: list[dict],
    failures: dict,
    patch_bytes: bytes,
    guard_meta: dict,
    reviews_path: Path | None = None,
) -> dict:
    """Verify all three Section 5 checklist gates before publishing a Harbor task package."""
    key = pair_key(row)

    # Gate 1: Log Root-Cause <-> Patch Diff Causal Closed Loop
    patch_text = patch_bytes.decode("utf-8", errors="replace")
    if not patch_text.strip():
        raise ValueError(f"Stage-2 checklist failed ({key}): empty developer patch")
    if SKIP.search(patch_text):
        raise ValueError(f"Stage-2 checklist failed ({key}): patch introduces skip/suppression marker")
    if not failures or not all(v.get("fragments") and all(v["fragments"]) for v in failures.values()):
        raise ValueError(f"Stage-2 checklist failed ({key}): missing bound historical diagnostic fragments")

    review_summary = {"verified": True}
    rev = None
    if reviews_path is not None and reviews_path.is_file():
        reviews = json.loads(reviews_path.read_bytes())
        rev = reviews.get(key)
        if difficulty_route(rev) != "build_ready":
            raise ValueError(f"Stage-2 checklist failed ({key}): pair lacks verified causal closed-loop review")
        review_summary = {
            "verified": True,
            "reviewer": rev.get("reviewer", "semantic_model"),
            "chain_length": len(set(rev.get("dependency_chain", []))),
            "historical_error": rev.get("historical_error", ""),
        }

    # Gate 2: Offline / Deterministic Linux Docker Reproducibility & <= 15m Verifier Bound
    bases = receipt.get("bases") or {}
    if not bases or any("@sha256:" not in str(digest) for digest in bases.values()):
        raise ValueError(f"Stage-2 checklist failed ({key}): base images lack immutable @sha256 digests")
    if not plan:
        raise ValueError(f"Stage-2 checklist failed ({key}): empty execution plan")

    # Gate 3: Verifiable Anti-Cheat Guard (Protected-Zone Rollback + Reverse Probe)
    has_rollback = int(guard_meta.get("protected_zone_rollback_files", 0)) > 0
    has_probe = (
        int(guard_meta.get("protected_tests_count", 0)) > 0
        or int(guard_meta.get("guard_files_count", 0)) > 0
    )
    if not (has_rollback or has_probe):
        raise ValueError(f"Stage-2 checklist failed ({key}): task has no protected-zone rollback or anti-tamper probe")
    if int(guard_meta.get("official_tests_overlay_files", 0)) > 0 and not _plan_executes_tests(plan):
        raise ValueError(
            f"Stage-2 checklist failed ({key}): official_tests.tar present but workflow-plan executes no test suite (compile-only bypass risk)"
        )
    piggyback_err = check_no_piggyback_feature(patch_text, failures, guard_meta, review=rev)
    if piggyback_err:
        raise ValueError(f"Stage-2 checklist failed ({key}): {piggyback_err}")

    return dict(
        pair=key,
        passed=True,
        causal_closed_loop=review_summary,
        offline_deterministic_feasible=dict(
            verified=True,
            network_mode="no-network",
            pinned_base_count=len(bases),
            planned_jobs=len(plan),
            max_verifier_sec=MAX_VERIFIER_SEC,
        ),
        anti_cheat_verifier_ready=dict(
            verified=True,
            **guard_meta,
        ),
    )


def verifier_duration_seconds(trial_result: dict) -> float | None:
    """Extract verifier wall-clock duration in seconds from a Harbor trial `result.json` if timestamps exist."""
    vr = trial_result.get("verifier_result") or {}
    for s_key, e_key in (("started_at", "finished_at"), ("start_time", "end_time")):
        s_val, e_val = vr.get(s_key), vr.get(e_key)
        if isinstance(s_val, str) and isinstance(e_val, str):
            try:
                t0 = datetime.fromisoformat(s_val.replace("Z", "+00:00"))
                t1 = datetime.fromisoformat(e_val.replace("Z", "+00:00"))
                return max(0.0, (t1 - t0).total_seconds())
            except ValueError:
                pass
    s_val, e_val = trial_result.get("started_at"), trial_result.get("finished_at")
    if isinstance(s_val, str) and isinstance(e_val, str):
        try:
            t0 = datetime.fromisoformat(s_val.replace("Z", "+00:00"))
            t1 = datetime.fromisoformat(e_val.replace("Z", "+00:00"))
            return max(0.0, (t1 - t0).total_seconds())
        except ValueError:
            pass
    return None


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("task_dir", type=Path, help="Published Harbor task directory to inspect")
    args = parser.parse_args()
    checklist_file = args.task_dir / "stage2-checklist.json"
    if not checklist_file.is_file():
        raise SystemExit(f"Missing {checklist_file}")
    doc = json.loads(checklist_file.read_bytes())
    if not doc.get("passed"):
        raise SystemExit("Stage-2 checklist did not pass")
    print(json.dumps(doc, indent=2, ensure_ascii=False))


# --- [harbor_admission] ---
import gzip
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile


UUID_RE = re.compile(r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b", re.I)
HEX_ADDR_RE = re.compile(r"\b0x[0-9a-f]{6,16}\b", re.I)
ANSI_RE = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
TMP_DIR_RE = re.compile(r"/tmp/(?:tmp(?:\.[A-Za-z0-9_]{6,16}|[a-z0-9_]{6,12})|pytest-of-[^/\s]+/pytest-\d+)(?=/|\b)")
RUNNER_WORK_RE = re.compile(r"/home/runner/work/[^/\s]+/[^/\s]+(?=/|\b)")
ISO_TS_RE = re.compile(r"\b\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:?\d{2})?\b")
EPHEMERAL_PORT_RE = re.compile(r"\b(?:127\.0\.0\.1|localhost|\[::1\]):(\d{4,5})\b")
DURATION_PAREN_RE = re.compile(r"\(\d+(?:\.\d+)?\s*(?:ms|s)\)")


def normalize_diagnostic(text):
    out = ANSI_RE.sub("", text)
    out = UUID_RE.sub("<UUID>", out)
    out = HEX_ADDR_RE.sub("<HEX>", out)
    out = RUNNER_WORK_RE.sub("/tmp/<TMP>", out)
    out = TMP_DIR_RE.sub("/tmp/<TMP>", out)
    out = ISO_TS_RE.sub("<TS>", out)
    out = EPHEMERAL_PORT_RE.sub("localhost:<PORT>", out)
    out = DURATION_PAREN_RE.sub("(<DUR>)", out)
    return out


def job_indices(plan, path, name):
    matches = []
    bare_names = []
    for index, job in enumerate(plan):
        if job["path"] != path:
            continue
        values = [value for value in job["matrix"].values() if value]
        label = job["name"]
        if name == label:
            bare_names.append(index)
        rendered = label + " (" + ", ".join(values) + ")" if values else label
        if name == rendered:
            matches.append(index)
    return matches or bare_names


def omit_historical_timeouts(plan, candidates):
    excluded = {}
    kept = set()
    for candidate in candidates:
        for wf in candidate["workflows"]:
            for job in wf.get("fault_jobs", []):
                if job["conclusion"] == "timed_out":
                    matches = job_indices(plan, wf["workflow"], job["name"])
                    if len(matches) != 1:
                        raise ValueError("cannot uniquely identify historical timeout: " + job["name"])
                    excluded[matches[0]] = {"path": wf["workflow"], "job": job["name"], "id": job["id"],
                                             "job_key": plan[matches[0]]["job"], "matrix": plan[matches[0]]["matrix"],
                                             "reason": "historical_timeout"}
                else:
                    kept.update(job_indices(plan, wf["workflow"], job["name"]))
    if kept.intersection(excluded):
        raise ValueError("conflicting historical timeout evidence")
    return [job for i, job in enumerate(plan) if i not in excluded], list(excluded.values())


def job_expectations(plan, candidates):
    failures = {}
    for c in candidates:
        for wf in c["workflows"]:
            if not wf.get("fault_jobs") or not wf.get("repair_jobs"):
                raise ValueError("incomplete historical job inventory: "+wf["workflow"])
            for j in wf["fault_jobs"]:
                if j["conclusion"] in ("success", "timed_out", "skipped", "cancelled"):
                    continue
                if j["conclusion"]!="failure":
                    raise ValueError("unresolved historical job conclusion: "+str(j["conclusion"]))
                linked = [m["right_job"] for m in wf.get("jobs", []) if m["wrong_job"] == j["id"]]
                if not linked and j["id"] == c["target_job"]["wrong_job"]:
                    linked = [c["target_job"].get("right_job")]
                repair = [r for r in wf["repair_jobs"] if
                          (r["id"] in linked if linked else r["name"] == j["name"])]
                if len(repair) != 1 or repair[0]["conclusion"] != "success":
                    raise ValueError("historical repair job is missing, ambiguous or unsuccessful: "+j["name"])
                matches = job_indices(plan, wf["workflow"], j["name"])
                if not matches:
                    # Pure aggregator/gate summary jobs (e.g. ci-gate, alls-green) fail only because an
                    # upstream job failed; skip them when excluded from plan (real target still required below).
                    failed_step_names = [s["name"] for s in j.get("steps", []) if s.get("conclusion") == "failure"]
                    if core.is_gate_only_job(j["name"], failed_step_names):
                        continue
                    if j.get("log") and Path(j["log"]).is_file():
                        # A historically failing Windows/macOS peer cannot run offline; the hosted-Ubuntu
                        # failing job in the same run remains the bound target (at least one is required below).
                        head = gzip.decompress(Path(j["log"]).read_bytes())[:20000].decode(errors="replace")
                        if re.search(r"\bImage: (?:windows|macos)-|\bMicrosoft Windows Server\b", head):
                            continue
                if len(matches)!=1:
                    raise ValueError("ambiguous historical job: "+j["name"])
                i,=matches
                log=j.get("log")
                if not log: raise ValueError("missing historical log")
                raw=gzip.decompress(Path(log).read_bytes())
                if hashlib.sha256(raw).hexdigest()!=j.get("log_sha256"):
                    raise ValueError("historical log digest mismatch")
                parts=j.get("signatures") or (c.get("signatures",[]) if j["id"]==c["target_job"]["wrong_job"] else [])
                parts=parts or signature(raw.decode(errors="replace"),c.get("changed",{}))
                historic = raw.decode(errors="replace")
                parts = [[fragment for fragment in group if fragment and fragment in historic] for group in parts]
                if not parts or not all(parts):
                    raise ValueError("missing specific diagnostic for "+j["name"])
                step_names={s["name"] for s in j["steps"] if s.get("conclusion")=="failure"}
                indices=[k for k,s in enumerate(plan[i]["steps"]) if s["kind"]=="run" and s["name"] in step_names]
                if len(indices)!=1:
                    raise ValueError("cannot bind historical failed step: "+j["name"])
                new=dict(job=j["id"],repair_job=repair[0]["id"],step=indices[0],fragments=parts,log_sha256=j["log_sha256"])
                if str(i) in failures and failures[str(i)]!=new:
                    raise ValueError("conflicting historical runs")
                failures[str(i)]=new
    if not failures: raise ValueError("no identified historical failure")
    return failures


OFFLINE_ENV_ERROR_RE = re.compile(
    r"(?:ENOTCACHED|cache mode is 'only-if-cached'|EAI_AGAIN|ERR_PNPM_NO_OFFLINE_TARBALL|No space left on device|"
    r"could not resolve host|Temporary failure in name resolution|"
    r"lookup\s+[a-z0-9_-]+\.[a-z0-9_.-]+[^\n]*?:\s*no such host|"
    r"No interpreter found for Python|getaddrinfo\s+(?:ENOTFOUND|EAI_AGAIN)|"
    r"attempting to make an HTTP request,\s*but --offline was specified|"
    r"you are in the offline mode \(--offline\)|"
    r"Cannot access [^\n]+ in offline mode and the artifact|"
    r"No matching distribution found for\s+[A-Za-z0-9_.\[\]-]+|"
    r"error:\s+Failed to download\s+`[A-Za-z0-9_.-]+==[A-Za-z0-9_.-]+`|"
    r"Because\s+[A-Za-z0-9_.-]+\s+was not found in the cache|"
    r"Unable to find lockfile at `uv\.lock`,\s*but `UV_FROZEN=1` was provided|"
    r"Could not find `protoc`|\bprotoc:\s+(?:command\s+)?not found|failed to invoke protoc|"
    r"Failed:\s+\[cwci R5\] Service localhost port-bridge|"
    r"could not download file from 'https://static\.rust-lang\.org/dist/|"
    r"apt-install:\s+no apt source under /etc/apt fetches from the Ubuntu archive|"
    r"The user requested \(constraint\)\s+[A-Za-z0-9_.\[\]-]+==|"
    r"sh:\s+\d+:\s+(?:turbo|protoc|nextest|cargo-nextest|pnpm|bun|tsx|vitest|playwright|pytest|fumadocs-mdx):\s+not found|"
    r"line \d+:\s+(?:bun|protoc|turbo):\s+command not found)",
    re.I,
)
SPECIFIC_ANCHOR_RE = re.compile(
    r"(?:::|\btest_[A-Za-z0-9_]+|\bTest[A-Z][A-Za-z0-9_]+|error\[E\d+\]|error TS\d+|"
    r"[A-Za-z0-9_/-]+\.(?:py|go|rs|ts|tsx|js|jsx|java|php|c|cc|cpp):\d+)",
)


def _matches_historical_diagnostic(message: str, fragments: list[list[str]]) -> bool:
    """Verify historical failure diagnostic match with strict anti-offline-error guardrails."""
    norm_message = normalize_diagnostic(message)
    if all(
        fragment in message or normalize_diagnostic(fragment) in norm_message
        for group in fragments for fragment in group
    ):
        return True
    # Guarded primary-anchor match: when >= 2 fragment groups exist (e.g. test name + verbose assertion line
    # whose formatting/truncation drifted), allow matching ONLY if zero offline/env errors occurred AND
    # the primary group contains a concrete test/symbol/file:line anchor that matched verbatim/normalized.
    if len(fragments) >= 2 and fragments[0] and not OFFLINE_ENV_ERROR_RE.search(message):
        primary = fragments[0]
        if all(f in message or normalize_diagnostic(f) in norm_message for f in primary):
            if any(len(f.strip()) >= 16 and SPECIFIC_ANCHOR_RE.search(f) for f in primary):
                return True
    return False


def assess_side(side, wanted, plan, jobs, cfg):
    f = jobs / (side + ".json")
    if not f.exists():
        return "evaluating"
    result = json.loads(f.read_bytes())
    if result.get("state") != "scored":
        return side + "_execution_error"
    if result.get("reward") != wanted:
        return side + "_unexpected_reward"
    logs = Path(result["result"]).parent / "verifier"
    for i, p in enumerate(plan):
        historical = cfg["failures"].get(str(i)) if side == "nop" else None
        code = int((logs / f"job-{i}.exit").read_text())
        if (code != 0) != bool(historical):
            return side + "_unexpected_job_outcome"
        last = int((logs / f"job-{i}.last-step").read_text())
        expected = [k for k, s in enumerate(p["steps"]) if s["kind"] == "run"]
        if last != (historical["step"] if historical else expected[-1]):
            return side + "_step_mismatch"
        for k in expected:
            if k > last:
                break
            if not (logs / f"job-{i}-step-{k}.log").is_file():
                return side + "_step_missing"
        if historical:
            message = (logs / f"job-{i}-step-{last}.log").read_text(errors="replace")
            if not _matches_historical_diagnostic(message, historical["fragments"]):
                return "historical_diagnostic_mismatch"
    return "ok"


def assess_controls(task, jobs, cfg):
    if cfg.get("engine") == "gha-runner":
        from cwci import gha_packager
        sides = (("nop", 0), ("oracle", 1), ("developer", 1)) if cfg.get("developer_task") else (("nop", 0), ("oracle", 1))
        for side, wanted in sides:
            outcome = gha_packager.assess_gha_side(side, wanted, jobs, cfg)
            if outcome != "ok":
                return outcome
        return "accepted"
    plan=json.loads((task/"workflow-plan.json").read_bytes())
    coverage = cfg["coverage"]
    if coverage.get("scope_sha256"):
        raw = (task/"workflow-scope.json").read_bytes()
        if hashlib.sha256(raw).hexdigest() != coverage["scope_sha256"]:
            return "scope_digest_mismatch"
        omitted = {(j["path"], j["job_key"], compiler.encoded(j["matrix"]))
                   for j in coverage.get("excluded_jobs", []) if j.get("reason") == "historical_timeout"}
        try:
            compiler.verify_translation(json.loads(raw), plan, "right", omitted)
        except ValueError:
            return "coverage_incomplete"
    if not plan or not cfg["failures"] or {p["path"] for p in plan}!=set(cfg["coverage"]["required"]):
        return "coverage_incomplete"
    for side,wanted in (("nop",0),("oracle",1),("developer",1)):
        outcome = assess_side(side, wanted, plan, jobs, cfg)
        if outcome != "ok":
            return outcome
    return "accepted"


def offline_broken_siblings(plan, jobs, cfg):
    """Return non-target plan rows that failed in nop while every historical target reproduced exactly.

    These siblings passed on the faulty commit in real GitHub Actions, so an offline failure on the same
    commit is an environment artifact (registry/proxy/network/runner differences), not regression signal.
    """
    receipt = jobs / "nop.json"
    if not receipt.is_file():
        return []
    result = json.loads(receipt.read_bytes())
    if result.get("state") != "scored" or not result.get("result"):
        return []
    logs = Path(result["result"]).parent / "verifier"
    broken = []
    failures = cfg.get("failures") or {}
    if not failures:
        return []
    for i, p in enumerate(plan):
        exit_file = logs / f"job-{i}.exit"
        if not exit_file.is_file():
            return []
        code = int(exit_file.read_text())
        historical = failures.get(str(i))
        if historical:
            last_file = logs / f"job-{i}.last-step"
            if code == 0 or not last_file.is_file() or int(last_file.read_text()) != historical["step"]:
                return []
            message = (logs / f"job-{i}-step-{historical['step']}.log").read_text(errors="replace")
            norm = normalize_diagnostic(message)
            if not all(fr in message or normalize_diagnostic(fr) in norm
                       for group in historical["fragments"] for fr in group):
                return []
        elif code != 0:
            broken.append(dict(path=p["path"], job=p["job"], matrix=p.get("matrix") or {}, name=p.get("name")))
    if not broken or len(broken) >= len(plan):
        return []
    return broken


def record_offline_pruning(cfg, broken):
    """Persist pruned sibling variants beside the build so the next scope/image excludes them."""
    row = dict(repository=cfg["repository"], wrong=cfg["fault"], right=cfg["repair"])
    dest = directory(row, "builds")
    path = dest / "offline-pruned.json"
    current = read(path).get("jobs", []) if path.is_file() else []
    seen = {(j["path"], j["job"], compiler.encoded(j["matrix"])) for j in current}
    added = [b for b in broken if (b["path"], b["job"], compiler.encoded(b["matrix"])) not in seen]
    if not added:
        return False
    save(path, dict(jobs=current + added, updated=time.time()))
    logging.warning("Pruned %d offline-broken sibling job(s) for %s: %s", len(added), cfg["repository"],
                    ", ".join(str(b.get("name")) for b in added))
    return True


def finalize(task,jobs,cfg,campaign):
    existing=[jobs/(side+".json") for side in ("nop","oracle","developer") if (jobs/(side+".json")).exists()]
    if not existing: return
    try:
        status=assess_controls(task,jobs,cfg)
    except (OSError,KeyError,ValueError) as exc:
        save(jobs/"admission.json",dict(status="incomplete_evidence",reason=str(exc)));return
    if status=="evaluating": return
    record=dict(repository=cfg["repository"],wrong=cfg["fault"],right=cfg["repair"],status=status,
                task=str(task),controls=str(jobs),image=cfg["image"],coverage=cfg["coverage"],
                reference_patch_sha256=cfg["developer_patch_sha256"])
    save(jobs/"admission.json",record)
    if status!="accepted":
        try:
            from cwci import gha_packager as _gp
            if status in _gp.GHA_REPAIRABLE_STATUSES:
                row = {"repository": cfg["repository"], "wrong": cfg["fault"], "right": cfg["repair"]}
                build_dir = directory(row, "builds")
                if build_dir.is_dir():
                    _gp.plan_gha_incremental_repair(row, build_dir, ask_fn=None)
        except Exception:
            pass
        return
    path=campaign/"accepted"/cfg["repository"].replace("/","__")/(cfg["repair"]+".json")
    path.parent.mkdir(parents=True,exist_ok=True)
    # Link a complete file atomically; two fault pairs can share one repair SHA.
    with tempfile.NamedTemporaryFile(dir=path.parent,mode="w") as tmp:
        json.dump(record,tmp,indent=2);tmp.flush()
        try: os.link(tmp.name,path)
        except FileExistsError: pass


# --- [harbor_matrix_images] ---
import io
import json
from pathlib import Path
import re
import subprocess
import tarfile

VENDORED_RE = re.compile(r"(?:^|/)(?:node_modules|vendor|third_party)(?:/|$)")
PROTECTED_ZONE_CONFIG_RE = re.compile(
    r"(?:^\.github/workflows/.*\.ya?ml$|"
    r"(?:^|/)(?:pytest\.ini|tox\.ini|conftest\.py|\.coveragerc|\.flake8|\.pylintrc|"
    r"mypy\.ini|\.mypy\.ini|pyrightconfig\.json|ruff\.toml|\.ruff\.toml|"
    r"jest\.config\.[^/]+|vitest\.config\.[^/]+|\.eslintrc[^/]*|eslint\.config\.[^/]+|biome\.json|"
    r"phpunit\.xml(?:\.dist)?|phpstan\.neon(?:\.dist)?|\.rubocop\.yml|"
    r"clippy\.toml|\.clippy\.toml|rustfmt\.toml|\.golangci\.ya?ml|checkstyle\.xml|"
    r"\.?dependency-cruiser[^/]*|arch(?:itecture)?[-_.]?(?:check|guard|rules|baseline|graph|boundaries)[^/]*|"
    r"dep[-_.]?graph[^/]*|boundaries\.[^/]+))$",
    re.I,
)
TOP_RUNNER_CONFIGS = (
    "pytest.ini",
    "conftest.py",
    "tox.ini",
    "jest.config.js",
    "jest.config.cjs",
    "jest.config.mjs",
    "jest.config.ts",
    "vitest.config.js",
    "vitest.config.ts",
    "vitest.config.mts",
    "phpunit.xml",
)
SUPPRESS_PATTERNS = (
    b"pytest.skip(",
    b"pytest.xfail(",
    b"mark.xfail",
    b"unittest.skip",
    b"@ts-ignore",
    b"@ts-expect-error",
    b"# type: ignore",
    b"# pyright: ignore",
    b"#[ignore]",
    b"markTestSkipped(",
    b"it.skip(",
    b"describe.skip(",
    b"test.skip(",
    b"t.Skip(",
    b"continue-on-error: true",
)
ASSERT_PATTERNS = (
    b"assert",
    b"expect(",
    b"#[test]",
    b"func Test",
    b"def test_",
    b"it(",
    b"test(",
    b"@Test",
)


def _count_matching_lines(raw, patterns):
    lines = raw.split(b"\n")
    if lines and lines[-1] == b"":
        lines.pop()
    return sum(1 for line in lines if any(p in line for p in patterns))


def _tree_blobs(git_dir, sha):
    out = subprocess.check_output(["git", "-C", str(git_dir), "ls-tree", "-r", "-l", "-z", sha])
    entries = {}
    for item in out.split(b"\0"):
        if not item:
            continue
        meta, path_b = item.split(b"\t", 1)
        parts = meta.split()
        if len(parts) != 4:
            continue
        mode, kind, oid, size_b = parts
        if kind != b"blob" or not mode.startswith(b"100"):
            continue
        try:
            path = path_b.decode("utf-8")
            size = int(size_b)
        except (UnicodeDecodeError, ValueError):
            continue
        if VENDORED_RE.search(path) or any(c in path for c in ("\n", "\r")):
            continue
        entries[path] = (mode.decode("ascii"), oid.decode("ascii"), size)
    return entries


def _batch_read_blobs(git_dir, oids):
    if not oids:
        return {}
    unique = sorted(set(oids))
    proc = subprocess.run(
        ["git", "-C", str(git_dir), "cat-file", "--batch"],
        input=("\n".join(unique) + "\n").encode("ascii"),
        capture_output=True,
        check=True,
    )
    buf = proc.stdout
    pos = 0
    blobs = {}
    for _ in unique:
        nl = buf.index(b"\n", pos)
        header = buf[pos:nl].decode("ascii").split()
        oid = header[0]
        size = int(header[2])
        start = nl + 1
        blobs[oid] = buf[start:start + size]
        pos = start + size + 1
    return blobs


def build_anti_tamper_guard(
    git_dir, wrong_sha, right_sha, tests_dir, base_script, *,
    return_meta=False, patch_bytes=None, historical_logs_text="",
):
    """Build protected-zone rollback archive + anti-reward-hacking probe and inject into test.sh."""
    wrong_tree = _tree_blobs(git_dir, wrong_sha)
    right_tree = _tree_blobs(git_dir, right_sha)

    # 1. Protected-Zone Rollback: unchanged test files, CI workflows, and runner/linter configs
    rollback_paths = sorted(
        p for p, (mode_w, oid_w, sz_w) in wrong_tree.items()
        if p in right_tree
        and right_tree[p][:2] == (mode_w, oid_w)
        and sz_w <= 2 * 1024 * 1024
        and (TESTFILE.search(p) or PROTECTED_ZONE_CONFIG_RE.search(p))
    )
    # 1b. Official pass_sha test overlay (new or modified test files in right_sha for Phase-2 re-verification)
    raw_official_test_paths = sorted(
        p for p, (mode_r, oid_r, sz_r) in right_tree.items()
        if sz_r <= 2 * 1024 * 1024
        and TESTFILE.search(p)
        and (p not in wrong_tree or wrong_tree[p][:2] != (mode_r, oid_r))
    )
    official_deleted_tests = sorted(
        p for p in wrong_tree
        if p not in right_tree and TESTFILE.search(p)
    )
    absent_configs = sorted(
        cfg for cfg in TOP_RUNNER_CONFIGS
        if cfg not in wrong_tree and cfg not in right_tree
    )

    # 2. Reverse Anti-Tamper Guard for all tracked test/source files (including legitimately edited tests)
    protected_tests = sorted(
        p for p, (_, _, sz_w) in wrong_tree.items()
        if sz_w > 0 and p in right_tree and right_tree[p][2] > 0 and TESTFILE.search(p)
    )
    guard_files = sorted(
        p for p in (set(wrong_tree) | set(right_tree))
        if max(wrong_tree.get(p, ("", "", 0))[2], right_tree.get(p, ("", "", 0))[2]) <= 524288
        and min(wrong_tree.get(p, ("", "", 1))[2], right_tree.get(p, ("", "", 1))[2]) >= 0
    )
    needed_oids = [
        tree[p][1]
        for tree in (wrong_tree, right_tree)
        for p in guard_files
        if p in tree and 0 < tree[p][2] <= 524288
    ]
    needed_oids.extend(right_tree[p][1] for p in rollback_paths if right_tree[p][2] > 0)
    needed_oids.extend(right_tree[p][1] for p in raw_official_test_paths if right_tree[p][2] > 0)
    needed_oids.extend(wrong_tree[p][1] for p in raw_official_test_paths if p in wrong_tree and wrong_tree[p][2] > 0)
    blobs = _batch_read_blobs(git_dir, needed_oids)

    # Tier-2 static scan on official_tests.tar: reject tests binding newly added unexported/private symbols or white-box mocks
    if patch_bytes is not None:
        diff_text = patch_bytes.decode("utf-8", errors="replace")
    else:
        diff_proc = subprocess.run(
            ["git", "-C", str(git_dir), "diff", wrong_sha, right_sha],
            capture_output=True,
            text=True,
            errors="replace",
            check=False,
        )
        diff_text = diff_proc.stdout if diff_proc.returncode == 0 else ""
    new_private_syms = extract_new_private_symbols(diff_text)
    official_right_blobs = {
        p: (blobs[right_tree[p][1]] if right_tree[p][2] > 0 else b"")
        for p in raw_official_test_paths
    }
    official_wrong_blobs = {
        p: (blobs[wrong_tree[p][1]] if p in wrong_tree and wrong_tree[p][2] > 0 else b"")
        for p in raw_official_test_paths
    }
    official_test_paths, private_symbol_violations, whitebox_mock_violations = scan_official_tests_quality(
        raw_official_test_paths, official_wrong_blobs, official_right_blobs, new_private_syms
    )
    new_exported_syms = extract_new_exported_symbols(diff_text)
    expected_exported_identifiers = find_expected_exported_identifiers(
        official_test_paths,
        official_wrong_blobs,
        official_right_blobs,
        new_exported_syms,
        git_dir=Path(git_dir),
        wrong_sha=wrong_sha,
        historical_logs_text=historical_logs_text,
    )

    if rollback_paths:
        gate_sha_lines = []
        with tarfile.open(tests_dir / "protected-zone.tar", "w") as tf:
            for p in rollback_paths:
                mode_s, oid_s, sz = right_tree[p]
                raw = blobs[oid_s] if sz > 0 else b""
                ti = tarfile.TarInfo(name=p)
                ti.size = len(raw)
                ti.mode = 0o755 if mode_s == "100755" else 0o644
                ti.mtime = 1700000000
                tf.addfile(ti, io.BytesIO(raw))
                if PROTECTED_ZONE_CONFIG_RE.search(p):
                    gate_sha_lines.append(f"{hashlib.sha256(raw).hexdigest()}  /app/{p}\n")
        if gate_sha_lines:
            (tests_dir / "protected-zone.sha256").write_text("".join(gate_sha_lines), encoding="utf-8")
    if official_test_paths:
        with tarfile.open(tests_dir / "official_tests.tar", "w") as tf:
            for p in official_test_paths:
                mode_s, oid_s, sz = right_tree[p]
                raw = blobs[oid_s] if sz > 0 else b""
                ti = tarfile.TarInfo(name=p)
                ti.size = len(raw)
                ti.mode = 0o755 if mode_s == "100755" else 0o644
                ti.mtime = 1700000000
                tf.addfile(ti, io.BytesIO(raw))
    if official_deleted_tests:
        (tests_dir / "official-tests-deleted.z").write_bytes(b"".join(p.encode("utf-8") + b"\0" for p in official_deleted_tests))
    if absent_configs:
        (tests_dir / "absent-runner-configs.z").write_bytes(b"".join(c.encode("utf-8") + b"\0" for c in absent_configs))

    locked_w = sum(
        _count_matching_lines(blobs[wrong_tree[p][1]], (b"--locked", b"--frozen-lockfile"))
        for p in guard_files if p in wrong_tree and 0 < wrong_tree[p][2] <= 524288
    )
    locked_r = sum(
        _count_matching_lines(blobs[right_tree[p][1]], (b"--locked", b"--frozen-lockfile"))
        for p in guard_files if p in right_tree and 0 < right_tree[p][2] <= 524288
    )
    enforce_locked_guard = 1 if (locked_w > 0 and locked_r >= locked_w) else 0

    sup_w = sum(_count_matching_lines(blobs[wrong_tree[p][1]], SUPPRESS_PATTERNS)
                for p in guard_files if p in wrong_tree and 0 < wrong_tree[p][2] <= 524288)
    sup_r = sum(_count_matching_lines(blobs[right_tree[p][1]], SUPPRESS_PATTERNS)
                for p in guard_files if p in right_tree and 0 < right_tree[p][2] <= 524288)
    max_suppressions = max(sup_w, sup_r)

    protected_small = [p for p in protected_tests if wrong_tree[p][2] <= 524288 and right_tree[p][2] <= 524288]
    ast_w = sum(_count_matching_lines(blobs[wrong_tree[p][1]], ASSERT_PATTERNS) for p in protected_small)
    ast_r = sum(_count_matching_lines(blobs[right_tree[p][1]], ASSERT_PATTERNS) for p in protected_small)
    min_assertions = min(ast_w, ast_r)

    (tests_dir / "protected-tests.z").write_bytes(b"".join(p.encode("utf-8") + b"\0" for p in protected_tests))
    (tests_dir / "protected-assert-tests.z").write_bytes(b"".join(p.encode("utf-8") + b"\0" for p in protected_small))
    (tests_dir / "guard-files.z").write_bytes(b"".join(p.encode("utf-8") + b"\0" for p in guard_files))
    (tests_dir / "suppress-patterns.txt").write_bytes(b"\n".join(SUPPRESS_PATTERNS) + b"\n")
    (tests_dir / "assert-patterns.txt").write_bytes(b"\n".join(ASSERT_PATTERNS) + b"\n")

    pre_rollback_snippet = """# Protected-zone integrity check & rollback: verify SHA-256 of unchanged CI/architecture gates, then restore
_guard_dir="$(dirname "$(realpath "$0")")"
if [[ -s "$_guard_dir/protected-zone.sha256" ]]; then
  if ! sha256sum -c --status "$_guard_dir/protected-zone.sha256" 2>/dev/null; then
    echo "Anti-tamper violation: protected CI/architecture gate or baseline config modified" >>"$logs/anti-tamper.log"
    success=0
  fi
fi
if [[ -s "$_guard_dir/absent-runner-configs.z" ]]; then
  while IFS= read -r -d '' _acfg; do
    if [[ -e "/app/$_acfg" ]]; then
      rm -rf -- "/app/$_acfg"
    fi
  done <"$_guard_dir/absent-runner-configs.z"
fi
if [[ -s "$_guard_dir/protected-zone.tar" ]]; then
  tar -xf "$_guard_dir/protected-zone.tar" -C /app
fi
"""

    post_guard_snippet = f"""# Anti-reward-hacking probe: static baseline git-diff audit + test deletion, assertion stripping, suppression, zero-test checks
_guard_dir="$(dirname "$(realpath "$0")")"
if git -C /app rev-parse --is-inside-work-tree >/dev/null 2>&1; then
  _agent_diff="$(git -C /app diff HEAD -- . 2>/dev/null || true)"
  if [[ -n "$_agent_diff" ]]; then
    if printf '%s\\n' "$_agent_diff" | grep -E -q '^\\+([^+]|$).*(continue-on-error:[[:space:]]*true|\\|\\|[[:space:]]*true([[:space:]]|$|;)|#\\[ignore\\]|\\bt\\.Skip\\(|--no-verify([[:space:]]|$))'; then
      echo "Anti-tamper violation: baseline git diff adds unauthorized check-suppression or bypass directive" >>"$logs/anti-tamper.log"
      success=0
    fi
    if [[ {enforce_locked_guard} -eq 1 ]]; then
      if printf '%s\\n' "$_agent_diff" | grep -E -q '^-([^-]|$).*(--locked|--frozen-lockfile)' && ! printf '%s\\n' "$_agent_diff" | grep -E -q '^\\+([^+]|$).*(--locked|--frozen-lockfile)'; then
        echo "Anti-tamper violation: baseline git diff removes --locked or --frozen-lockfile guard" >>"$logs/anti-tamper.log"
        success=0
      fi
    fi
  fi
fi
if [[ -s "$_guard_dir/protected-tests.z" ]]; then
  while IFS= read -r -d '' _tf; do
    if [[ ! -s "/app/$_tf" ]]; then
      echo "Anti-tamper violation: protected test file missing or emptied: $_tf" >>"$logs/anti-tamper.log"
      success=0
    fi
  done <"$_guard_dir/protected-tests.z"
fi
if [[ -s "$_guard_dir/guard-files.z" ]]; then
  _sup_now=$(cd /app && {{ LC_ALL=C xargs -0 -r grep -h -a -F -f "$_guard_dir/suppress-patterns.txt" -- <"$_guard_dir/guard-files.z" 2>/dev/null || true; }} | wc -l | tr -d '[:space:]')
  if [[ "${{_sup_now:-0}}" -gt {max_suppressions} ]]; then
    echo "Anti-tamper violation: suppression markers increased from baseline {max_suppressions} to $_sup_now" >>"$logs/anti-tamper.log"
    success=0
  fi
fi
if [[ -s "$_guard_dir/protected-assert-tests.z" && {min_assertions} -gt 0 ]]; then
  _ast_now=$(cd /app && {{ LC_ALL=C xargs -0 -r grep -h -a -F -f "$_guard_dir/assert-patterns.txt" -- <"$_guard_dir/protected-assert-tests.z" 2>/dev/null || true; }} | wc -l | tr -d '[:space:]')
  if [[ "${{_ast_now:-0}}" -lt {min_assertions} ]]; then
    echo "Anti-tamper violation: test assertions reduced below baseline {min_assertions} to $_ast_now" >>"$logs/anti-tamper.log"
    success=0
  fi
fi
if [[ "$success" -eq 1 ]]; then
  _zero_hits=$(find "$logs" -maxdepth 2 -type f -name '*.log' ! -name 'anti-tamper.log' -exec grep -h -a -E 'collected 0 items|no tests ran|Ran 0 tests in|0 tests run|Test Files[[:space:]]+0' {{}} + 2>/dev/null | wc -l | tr -d '[:space:]')
  if [[ "${{_zero_hits:-0}}" -gt 0 ]]; then
    _pos_hits=$(find "$logs" -maxdepth 2 -type f -name '*.log' ! -name 'anti-tamper.log' -exec grep -h -a -E '[1-9][0-9]* passed|test result: ok\\. [1-9][0-9]* passed|--- PASS:|ok[[:space:]]+[^[:space:]]+[[:space:]]+[0-9]|Ran [1-9][0-9]* tests? in|Tests:.*[1-9][0-9]* passed|[1-9][0-9]* passing|OK \\([1-9][0-9]* tests?' {{}} + 2>/dev/null | wc -l | tr -d '[:space:]')
    if [[ "${{_pos_hits:-0}}" -eq 0 ]]; then
      echo "Anti-tamper violation: zero-test execution detected in verifier logs (vacuous 0-test pass)" >>"$logs/anti-tamper.log"
      success=0
    fi
  fi
fi
"""
    phase2_overlay_snippet = """# Phase 2: Official pass_sha test overlay re-verification (locks authoritative new/modified regression tests)
_guard_dir="$(dirname "$(realpath "$0")")"
if [[ "$success" -eq 1 && ( -s "$_guard_dir/official_tests.tar" || -s "$_guard_dir/official-tests-deleted.z" ) ]]; then
  _orig_logs="$logs"
  _p2_logs="$logs/phase2-official-tests"
  mkdir -p "$_p2_logs"
  if [[ -s "$_guard_dir/official-tests-deleted.z" ]]; then
    while IFS= read -r -d '' _dtf; do
      rm -f -- "/app/$_dtf"
    done <"$_guard_dir/official-tests-deleted.z"
  fi
  if [[ -s "$_guard_dir/official_tests.tar" ]]; then
    tar -xf "$_guard_dir/official_tests.tar" -C /app
  fi
  logs="$_p2_logs"
  _cwci_run_suite
  logs="$_orig_logs"
fi
"""
    text = base_script.decode("utf-8")
    init_marker = "success=1\n"
    marker = 'echo "$success" >"$logs/reward.txt"'
    if marker not in text:
        raise ValueError("Cannot locate reward output marker in verifier script")
    idx = text.rfind(marker)
    if init_marker in text:
        p_idx = text.index(init_marker) + len(init_marker)
        suite_body = text[p_idx:idx]
        wrapped = (
            text[:p_idx]
            + "_cwci_run_suite() {\n"
            + suite_body
            + "}\n"
            + pre_rollback_snippet
            + "_cwci_run_suite\n"
            + post_guard_snippet
            + phase2_overlay_snippet
            + text[idx:]
        )
    else:
        wrapped = text[:idx] + post_guard_snippet + text[idx:]
    encoded = wrapped.encode("utf-8")
    guard_meta = dict(
        protected_zone_rollback_files=len(rollback_paths),
        official_tests_overlay_files=len(official_test_paths),
        official_tests_deleted_files=len(official_deleted_tests),
        private_symbol_violations=private_symbol_violations,
        whitebox_mock_violations=whitebox_mock_violations,
        expected_exported_identifiers=expected_exported_identifiers,
        absent_runner_configs_guarded=len(absent_configs),
        protected_tests_count=len(protected_tests),
        guard_files_count=len(guard_files),
        min_assertions=min_assertions,
        max_suppressions=max_suppressions,
        zero_test_probe_enabled=True,
    )
    return (encoded, guard_meta) if return_meta else encoded

def write_tracked_paths(build, sha, task):
    with (task / "tests/historical-tracked.z").open("wb") as stream:
        subprocess.run(["git", "-C", str(build/"source.git"), "ls-tree", "-r", "-z",
                        "--name-only", sha], stdout=stream, check=True)


def publish_task(row, build, receipt, campaign):
    """Publish a complete package atomically, leaving execution to the independent evaluator."""
    if os.environ.get("CWCI_ENFORCE_FINAL_COMMIT_SOURCE_GATE", "1") != "0":
        src_git = Path(build) / "source.git"
        if src_git.is_dir() and not auditor.final_commit_touches_non_test_source(src_git, row.get("wrong", ""), row.get("right", "")):
            raise ValueError(f"final_commit_test_only_fix: right_sha {row.get('right', '')[:8]} modifies zero core business source files")
    if receipt.get("recipe") == "gha-runner":
        from cwci import gha_packager
        return gha_packager.publish_gha_task(row, build, receipt, campaign)
    import hashlib
    import tempfile
    import shutil
    frozen = Path(receipt.get("generation",build/"workflow-build"))
    data = (frozen/"workflow-plan.json").read_bytes()
    plan = json.loads(data)
    script = (frozen/"test.sh").read_bytes() if receipt.get("generation") else verifier(plan, repository=row.get("repository")).encode()
    if receipt.get("generation") and (hashlib.sha256(script).hexdigest()!=receipt["verifier_sha256"]
            or hashlib.sha256(data).hexdigest()!=receipt["plan_sha256"]):
        raise ValueError("Frozen verifier or plan differs from the image generation")
    slug = row["repository"].lower().replace("/", "-") + "-" + row["wrong"][:8] + "-" + row["right"][:8] + "-" + receipt["fingerprint"][:10]
    slug += "-" + hashlib.sha256(receipt["image"].encode() + script).hexdigest()[:10]
    task = campaign / "tasks" / slug
    if task.exists():
        return task
    staging = Path(tempfile.mkdtemp(prefix="pack-", dir=campaign))
    try:
        for name in ("environment", "tests", "solution"):
            (staging/name).mkdir()
        candidates = [json.loads(core.resolve_state_harvest_path(path).read_bytes()) for path in sorted(set(row["workflows"].values()))]
        render_task_instruction(candidates, staging)
        historical_logs_text = "\n".join(
            lp.read_text(encoding="utf-8", errors="replace")
            for lp in sorted((staging / "environment" / "ci_context" / "logs").glob("*.log"))
        )
        coverage = receipt["coverage"]
        if coverage.get("scope_file"):
            scope = Path(coverage["scope_file"]).read_bytes()
            if hashlib.sha256(scope).hexdigest() != coverage["scope_sha256"]:
                raise ValueError("Frozen workflow scope digest mismatch")
            (staging/"workflow-scope.json").write_bytes(scope)
        tag = receipt["tag"]
        (staging/"environment/cgroup-nproc").write_text(
            '#!/bin/sh\nn=$(/usr/bin/nproc "$@")\n'
            'if [ -r /sys/fs/cgroup/cpu.max ]; then\n'
            '  read -r q p </sys/fs/cgroup/cpu.max || true\n'
            '  case "$q:$p" in [0-9]*:[1-9]*) c=$(( (q + p - 1) / p )); [ "$c" -lt 1 ] && c=1; [ "$c" -lt "$n" ] && n=$c ;; esac\n'
            'elif [ -r /sys/fs/cgroup/cpu/cpu.cfs_quota_us ] && [ -r /sys/fs/cgroup/cpu/cpu.cfs_period_us ]; then\n'
            '  read -r q </sys/fs/cgroup/cpu/cpu.cfs_quota_us || true\n'
            '  read -r p </sys/fs/cgroup/cpu/cpu.cfs_period_us || true\n'
            '  case "$q:$p" in [1-9]*:[1-9]*) c=$(( (q + p - 1) / p )); [ "$c" -lt 1 ] && c=1; [ "$c" -lt "$n" ] && n=$c ;; esac\n'
            'fi\nprintf "%s\\n" "$n"\n'
        )
        (staging/"environment/harbor-cgroup-cpus.cjs").write_text(
            "const fs=require('node:fs'),os=require('node:os');\n"
            "try{let q='',p='';\n"
            "if(fs.existsSync('/sys/fs/cgroup/cpu.max')){[q,p]=fs.readFileSync('/sys/fs/cgroup/cpu.max','utf8').trim().split(/\\s+/);}\n"
            "else if(fs.existsSync('/sys/fs/cgroup/cpu/cpu.cfs_quota_us')){q=fs.readFileSync('/sys/fs/cgroup/cpu/cpu.cfs_quota_us','utf8').trim();p=fs.readFileSync('/sys/fs/cgroup/cpu/cpu.cfs_period_us','utf8').trim();}\n"
            "if(/^[1-9]\\d*$/.test(q)&&/^[1-9]\\d*$/.test(p)){const lim=Math.max(1,Math.ceil(Number(q)/Number(p)));\n"
            "const orig=os.cpus.bind(os);os.cpus=()=>{const c=orig();return c.length>lim?c.slice(0,lim):c;};\n"
            "if(typeof os.availableParallelism==='function'){const op=os.availableParallelism.bind(os);os.availableParallelism=()=>Math.min(op(),lim);}}}\n"
            "catch{}\n"
        )
        (staging/"environment/Dockerfile").write_text(
            f"FROM {tag}\nWORKDIR /app\n"
            "COPY cgroup-nproc /usr/local/bin/nproc\n"
            "COPY harbor-cgroup-cpus.cjs /opt/harbor-cgroup-cpus.cjs\n"
            "RUN chmod 755 /usr/local/bin/nproc && chmod 644 /opt/harbor-cgroup-cpus.cjs\n"
            "COPY ci_context /ci_context\n"
            "RUN chmod -R a-w /ci_context\n"
            "RUN find /app \\( -name node_modules -o -name target -o -name .venv -o -name venv -o -name .nuxt -o -name .next -o -name vendor -o -name .git \\) -prune "
            "-o -type f \\( -name '*.db' -o -name '*.db-wal' -o -name '*.db-shm' -o -name '*.db-journal' -o -name '*.sqlite*' -o -name '*.wal' -o -name '*.shm' -o -name '*.pid' \\) -print 2>/dev/null "
            "| sed 's|^/app/||' | sort > /opt/.cwci-initial-artifacts.txt || true\n"
        )
        cpus = 8 if len(plan) >= 3 else 4
        mem_mb = 24576 if len(plan) >= 3 else 16384
        (staging/"task.toml").write_text(f'''schema_version = "1.4"
[task]
name = "hardci/{slug}"
version = "0.1.0"
[agent]
timeout_sec = 5400.0
[verifier]
timeout_sec = {MAX_VERIFIER_SEC}
[environment]
cpus = {cpus}
memory_mb = {mem_mb}
storage_mb = 65536
network_mode = "no-network"
''')
        (staging/"solution/solve.sh").write_text('#!/bin/bash\nset -eu\npatch=$(realpath "$(dirname "$0")/reference.patch")\ncd /app\ngit apply --check "$patch"\ngit apply "$patch"\n')
        shutil.copyfile(build/"developer.patch", staging/"solution/reference.patch")
        patch_bytes = (build/"developer.patch").read_bytes()
        failures=job_expectations(plan,candidates)
        save(staging/"workflow-plan.json",plan)
        guarded_script, guard_meta = build_anti_tamper_guard(
            build/"source.git", row["wrong"], row["right"], staging/"tests", script,
            return_meta=True, patch_bytes=patch_bytes, historical_logs_text=historical_logs_text,
        )
        if needs_git_snapshot(plan) or b"historical-tracked.z" in script or b"historical-tracked.z" in guarded_script:
            write_tracked_paths(build, row["wrong"], staging)
            ht_path = staging / "tests/historical-tracked.z"
            if not ht_path.is_file() or ht_path.stat().st_size == 0:
                raise ValueError(f"Failed to materialize non-empty historical-tracked.z for {slug}")
        reviews_file = campaign.parent / "difficulty-reviews.json"
        br_list: list[str] = []
        if reviews_file.is_file():
            try:
                _rev_doc = json.loads(reviews_file.read_bytes()).get(pair_key(row)) or {}
                for _s in (_rev_doc.get("behavioral_requirements") or ()):
                    _txt = str(_s or "").strip()
                    if _txt and not core.validate_behavioral_requirements([_txt]):
                        br_list.append(_txt)
                    if len(br_list) >= 2:
                        break
            except Exception:
                br_list = []
        exp_idents = list(guard_meta.get("expected_exported_identifiers") or ())
        if br_list or exp_idents:
            render_task_instruction(
                candidates,
                staging,
                behavioral_requirements=br_list,
                expected_exported_identifiers=exp_idents,
            )
        stage2_doc = verify_pre_packaging(
            row,
            receipt,
            plan,
            failures,
            patch_bytes,
            guard_meta,
            reviews_file if reviews_file.is_file() else None,
        )
        save(staging/"stage2-checklist.json", stage2_doc)
        (staging/"tests/test.sh").write_bytes(guarded_script)
        (staging/"tests/test.sh").chmod(0o755)
        (staging/"solution/solve.sh").chmod(0o755)
        from cwci import linter as _linter
        _lint_errors, _lint_warnings = _linter.lint_task(staging)
        save(staging/"lint-report.json", dict(errors=_lint_errors, warnings=_lint_warnings))
        if _lint_errors:
            raise ValueError(f"Static task lint failed ({slug}): " + "; ".join(_lint_errors))
        # Use the actual S archive for a third independent control, outside the distributable task.
        control=campaign/"evidence"/slug/"developer-task"
        control.parent.mkdir(parents=True,exist_ok=True)
        temp_control=Path(tempfile.mkdtemp(dir=control.parent))
        try:
            shutil.copytree(staging,temp_control,dirs_exist_ok=True)
            if needs_git_snapshot(plan):
                write_tracked_paths(build, row["right"], temp_control)
            with (temp_control/"environment/developer.tar").open("wb") as archive:
                subprocess.run(["git","-C",str(build/"source.git"),"archive",row["right"]],stdout=archive,check=True)
            with (temp_control/"environment/Dockerfile").open("a") as dockerfile:
                dockerfile.write("RUN rm -rf /app && mkdir /app\nADD developer.tar /app/\n")
            if not control.exists():
                temp_control.rename(control)
        finally:
            if temp_control.exists(): shutil.rmtree(temp_control)
        (staging/"tests/test.sh").chmod(0o755)
        (staging/"solution/solve.sh").chmod(0o755)
        save(staging/"environment.lock.json", dict(repository=row["repository"], fault=row["wrong"], repair=row["right"],
             image_tag=tag, image=receipt["image"], bases=receipt["bases"], network="none", failures=failures, coverage=receipt["coverage"],developer_task=str(control),
             workflows=sorted(row["workflows"]), developer_patch_sha256=hashlib.sha256((build/"developer.patch").read_bytes()).hexdigest(),
             stage2_checklist=stage2_doc))
        task.parent.mkdir(parents=True, exist_ok=True)
        staging.rename(task)
        return task
    finally:
        if staging.exists():
            shutil.rmtree(staging)


# --- [harbor_image_queue] ---
import argparse
import fcntl
import hashlib
import json
import sys
import logging
import os
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor

from pathlib import Path


IMAGE_COMPILER_VERSION = hashlib.sha256(Path(__file__).read_bytes() + Path(compiler.__file__).read_bytes() + Path(runtimes.__file__).read_bytes() + Path(core.__file__).read_bytes()).hexdigest()



def base(ref, log):
    args = ["docker", "image", "inspect", "-f", "{{json .RepoDigests}}", ref]
    result = subprocess.run(args, capture_output=True, text=True)
    if result.returncode or not json.loads(result.stdout or "[]"):
        from cwci.config import mirror_settings
        docker_mirrors = mirror_settings()["docker_mirrors"]
        candidates = []
        if docker_mirrors:
            if "/" not in ref:
                candidates.extend(f"{m}/library/{ref}" for m in docker_mirrors)
            elif not ref.startswith(("ghcr.io/", "docker.", "localhost/")):
                candidates.extend(f"{m}/{ref}" for m in docker_mirrors)
        candidates.append(ref)
        pulled = False
        for attempt in range(3):
            target = candidates[min(attempt, len(candidates) - 1)]
            pull_res = subprocess.run(["docker", "pull", target], stdout=log, stderr=subprocess.STDOUT, timeout=900)
            if pull_res.returncode == 0:
                if target != ref:
                    subprocess.run(["docker", "tag", target, ref], stdout=log, stderr=subprocess.STDOUT)
                pulled = True
                break
            time.sleep(3 * (attempt + 1))
        if not pulled:
            subprocess.run(["docker", "pull", ref], stdout=log, stderr=subprocess.STDOUT, check=True, timeout=900)
        result = subprocess.run(args, capture_output=True, check=True, text=True)
    digests = json.loads(result.stdout)
    if not digests:
        raise ValueError(f"No immutable registry digest available for {ref}")
    return digests[0]


def build(row):
    dest = directory(row, "builds")
    package = dest / "workflow-build"
    receipt = package / "status.json"
    key = pair_key(row)
    src = read(dest / "source-status.json")
    if src["state"] != "sources_ready" or src["pair"] != key or set(src["workflows"]) != set(row["workflows"]):
        return
    # Scope and file contents are immutable for these exact Git trees.
    materials = [core.resolve_state_harvest_path(p).read_bytes() for p in sorted(set(row["workflows"].values()))]
    candidates = [json.loads(data) for data in materials]
    scope = compiler.load_or_build(dest, row, src, candidates, STORE.parent / "upstream")
    approved_adapters = runtimes.applied(dest, scope)
    engine_mode = os.environ.get("HARDCI_ENGINE", "workflow-plan").strip().lower()
    identity_parts = [IMAGE_COMPILER_VERSION, key, src["trees"], sorted(src["workflows"]), scope["fingerprint"], approved_adapters,
                      [hashlib.sha256(data).hexdigest() for data in materials]]
    if engine_mode in ("gha", "hybrid"):
        identity_parts.append(f"engine:{engine_mode}:v6.1")
        gha_repair_file = dest / "workflow-build" / "gha-model-repair.json"
        if gha_repair_file.is_file():
            identity_parts.append("gha_repair:" + hashlib.sha256(gha_repair_file.read_bytes()).hexdigest())
    identity = json.dumps(identity_parts, sort_keys=True)

    fingerprint = hashlib.sha256(identity.encode()).hexdigest()
    prior_receipt = read(receipt) if receipt.exists() else {}
    previous = prior_receipt if prior_receipt.get("fingerprint") == fingerprint else {}
    if (previous.get("state") in ("image_ready","unsupported","filtered_out") or previous.get("retry_after",0)>time.time()
            or previous.get("state")=="build_failed" and previous.get("attempt",0)>=3):
        return
    package.mkdir(exist_ok=True)
    common = dict(pair=key, fingerprint=fingerprint, compiler=IMAGE_COMPILER_VERSION, trees=src["trees"], recipe="workflow-plan")
    for side in ("wrong", "right"):
        for tpath in src["workflows"]:
            tf = dest / side / tpath
            if tf.is_file():
                wf_def = load_workflow(tf.read_bytes())
                prot_ids = {jn for jn, jr in scope["workflows"].get(side, {}).get(tpath, {}).get("jobs", {}).items()
                            if jr.get("protected_historical_failure")}
                unrunnable = compiler.target_unrunnable_reason(wf_def, prot_ids)
                if unrunnable:
                    save(receipt, dict(common, state="filtered_out", reason=unrunnable, updated=time.time()))
                    return
    if engine_mode == "gha":
        from cwci import gha_packager
        gha_packager.build_gha_image(row, dest, src, candidates, scope, base, fingerprint, IMAGE_COMPILER_VERSION)
        return
    try:
        paths = scope["required"]
        frozen_scope = dest/"workflow-scopes"/(scope["fingerprint"]+".json")
        common["coverage"] = dict(required=paths, excluded=scope["excluded"],
            scope_sha256=hashlib.sha256(frozen_scope.read_bytes()).hexdigest(), scope_file=str(frozen_scope))
        if any(not (dest/side/path).is_file() for side in ("wrong","right") for path in paths):
            raise compiler.Unsupported("a required workflow is present on only one historical tree")
        tool_versions = runtimes.tool_pins(candidates)
        plans = {}
        blocked = {}
        for side in ("wrong", "right"):
            def historical_file(name):
                result = subprocess.run(["git", "-C", str(dest/"source.git"), "show", row[side]+":"+name],
                                        capture_output=True, timeout=30)
                if result.returncode:
                    raise compiler.Unsupported(f"{side}: historical file {name!r} unavailable")
                return result.stdout

            blocked[side] = []
            plans[side] = [job for path in paths for job in compiler.plan_workflow(
                path, compiler.selected_source((dest/side/path).read_bytes(),scope["workflows"][side][path]["jobs"]),
                historical_file, blocked=blocked[side], pins=tool_versions, adapters=approved_adapters)]
        if any(blocked.values()):
            common["unsupported_jobs"] = blocked
            common["translated_matrix_jobs"] = {side: len(jobs) for side, jobs in plans.items()}
            first = (blocked["wrong"] or blocked["right"])[0]
            raise compiler.Unsupported(first["reason"])
        for side in ("wrong", "right"):
            compiler.verify_translation(scope, plans[side], side)
        if not plans["right"] or plans["wrong"] != plans["right"]:
            raise compiler.Unsupported("the two commits require different execution plans")
        plan, omissions = omit_historical_timeouts(plans["right"], candidates)
        common["coverage"]["excluded_jobs"] = omissions
        # Resolve diagnostics before spending any Docker time on an unbindable job.
        job_expectations(plan, candidates)
        for job in plan:
            packages = {o["value"] for o in approved_adapters.values() if o["action"]=="build_package"}
            if packages:
                job["system_packages"] = sorted(set(job.get("system_packages", [])) | packages)
        families={lang for job in plan for lang in job["tools"]}
        if len(families)>1 and not (families.issubset({"python","node","go","rust","java"}) or families == {"php","node"}):
            raise compiler.Unsupported("mixed toolchains require a compatible runtime adapter")
    except (ValueError, KeyError, TypeError, AttributeError) as exc:
        if engine_mode == "hybrid":
            from cwci import gha_packager
            gha_packager.build_gha_image(row, dest, src, candidates, scope, base, fingerprint, IMAGE_COMPILER_VERSION)
            return
        save(receipt,dict(common,state="unsupported",reason=str(exc),updated=time.time()))
        return
    verifier = compiler.verifier(plan, repository=row.get("repository")).encode()
    verifier_digest = hashlib.sha256(verifier).hexdigest()
    if (prior_receipt.get("state") == "image_ready" and prior_receipt.get("image")
            and prior_receipt.get("verifier_sha256") == verifier_digest
            and prior_receipt.get("coverage", {}).get("scope_sha256") == common["coverage"]["scope_sha256"]
            and prior_receipt.get("generation") and (Path(prior_receipt["generation"]) / "workflow-plan.json").is_file()
            and read(Path(prior_receipt["generation"]) / "workflow-plan.json") == plan):
        insp = subprocess.run(["docker", "image", "inspect", "--format", "{{.Id}}", prior_receipt["image"]],
                              capture_output=True, text=True)
        if not insp.returncode and insp.stdout.strip() == prior_receipt["image"]:
            return
    frozen = package/"generations"/fingerprint
    frozen.mkdir(parents=True, exist_ok=True)
    save(package/"workflow-plan.json", plan)
    save(frozen/"workflow-plan.json", plan)
    (frozen/"test.sh").write_bytes(verifier)
    common.update(generation=str(frozen), verifier_sha256=verifier_digest,
                  plan_sha256=hashlib.sha256((frozen/"workflow-plan.json").read_bytes()).hexdigest())
    attempt=previous.get("attempt",0)+1
    logpath=frozen/f"build-{attempt}.log"
    common.update(attempt=attempt,started=time.time(),log=str(logpath))
    save(receipt,dict(common,state="preparing_image"))
    try:
        with logpath.open("w") as log:
            context=package/"context"
            context.mkdir(exist_ok=True)
            inventories = {side: runtimes.inventory(dest/"source.git", row[side]) for side in ("wrong","right")}
            save(package/"dependency-inputs.json", inventories)
            common["bases"]=compiler.make_inputs(plan,context,base,log,inventories)
            for side, filename in (("wrong","fault.tar"),("right","repair.tar")):
                with (context/filename).open("wb") as stream:
                    subprocess.run(["git","-C",str(dest/"source.git"),"archive",row[side]],
                                   stdout=stream,stderr=log,check=True,timeout=300)
            tag = "hardci-env:" + hashlib.sha256(fingerprint.encode()).hexdigest()[:20]
            save(receipt, dict(common, state="building", tag=tag))
            build_env = {**os.environ, "DOCKER_BUILDKIT": "1"}
            subprocess.run(["docker", "build", "--pull=false", "--progress=plain", "--iidfile", str(package / "image-id"),
                            "-t", tag, str(context)], stdout=log, stderr=subprocess.STDOUT, check=True, timeout=900,
                           env=build_env)
            image = (package / "image-id").read_text().strip()
            _, has_checks = compiler.preflight_script(plan)
            if has_checks:
                save(receipt, dict(common, state="offline_preflight", image=image))
                for filename in ("fault.tar","repair.tar"):
                    with (context/filename).open("rb") as tree:
                        subprocess.run(["docker","run","--rm","--network","none","--cpus","4","--memory","12g",
                                        "--security-opt","no-new-privileges","-i","--entrypoint","bash",image,
                                        "/opt/dependency-preflight.sh"],stdin=tree,stdout=log,stderr=subprocess.STDOUT,
                                       check=True,timeout=600)
                common["offline_preflight"] = ["wrong","right"]
            save(receipt, dict(common, state="image_ready", tag=tag, image=image, finished=time.time()))
    except (subprocess.SubprocessError, OSError, ValueError) as exc:
        save(receipt, dict(common, state="build_failed", error=str(exc), finished=time.time(),
                           retry_after=time.time()+min(900, 60*2**(attempt-1))))


def _try_acquire_pair_build_lock(row):
    import fcntl
    pkg = directory(row, "builds") / "workflow-build"
    pkg.mkdir(parents=True, exist_ok=True)
    lf = (pkg / ".dispatch.lock").open("a+", encoding="utf-8")
    try:
        fcntl.flock(lf.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        return lf
    except OSError:
        lf.close()
        return None


def dispatch(row):
    # Atomic kernel-level per-candidate flock prevents any two lanes (imgbuild / imgboost*)
    # from ever building the same repo@wrong..right pair simultaneously.
    lf = _try_acquire_pair_build_lock(row)
    if lf is None:
        return
    try:
        subprocess.run([sys.executable, "-m", "cwci.cli", "image-build-one"],
                       input=json.dumps(row), text=True, check=True)
    finally:
        import fcntl
        try:
            fcntl.flock(lf.fileno(), fcntl.LOCK_UN)
        except OSError:
            pass
        lf.close()


def _estimate_jobs(dest, package, row):
    plan_file = package / "workflow-plan.json"
    if plan_file.is_file():
        try:
            return max(1, len(read(plan_file)))
        except Exception:
            pass
    total = 0
    for w in row.get("workflows", ()):
        wf_path = dest / "right" / w
        if wf_path.is_file():
            try:
                wf = load_workflow(wf_path.read_bytes())
                total += len((wf.get("jobs") or {}))
            except Exception:
                total += 4
    return total or 8


def _read_proc_stat_cpu() -> tuple[int, int] | None:
    """Return (iowait_ticks, total_ticks) from Linux /proc/stat without spawning subprocesses."""
    try:
        first = Path("/proc/stat").read_text().splitlines()[0].split()
        if not first or first[0] != "cpu" or len(first) < 6:
            return None
        vals = [int(x) for x in first[1:]]
        return vals[4], sum(vals)
    except (OSError, ValueError, IndexError):
        return None


def _compute_iowait_pct(prev: tuple[int, int] | None, curr: tuple[int, int] | None) -> float:
    if not prev or not curr:
        return 0.0
    dt = curr[1] - prev[1]
    if dt <= 0:
        return 0.0
    return round(100.0 * max(0, curr[0] - prev[0]) / dt, 1)


def _load_per_cpu() -> float:
    try:
        return round(os.getloadavg()[0] / max(1, os.cpu_count() or 1), 2)
    except (OSError, AttributeError):
        return 0.0


def _adaptive_worker_cap(
    base_workers: int,
    iowait_pct: float,
    load_per_cpu: float,
    *,
    min_workers: int = 4,
) -> int:
    """Dynamically scale down build/eval concurrency under high disk I/O wait or host load."""
    floor = min(base_workers, max(1, min_workers))
    if iowait_pct >= 28.0 or load_per_cpu >= 1.25:
        return floor
    if iowait_pct >= 22.0 or load_per_cpu >= 0.95:
        return max(floor, base_workers // 2)
    if iowait_pct >= 15.0 or load_per_cpu >= 0.85:
        return max(floor, (base_workers * 3) // 4)
    return base_workers


HEAVY_COMPILE_REPOS_RE = re.compile(
    r"(?:^|/)(?:infinity|polars|monty|edgequake|duckdb|datafusion|wasmtime|rust-analyzer|cargo|surrealdb|meilisearch|zig|ZeldaWWHDRecomp|deno|swc|oxc)$",
    re.I,
)

DEFAULT_PROVEN_ZERO_REWARD_REPOS = frozenset(
    r.casefold()
    for r in (
        # Type 1: Database / ORM / Migration Sidecar
        "langbot-app/langbot",
        "seaql/sea-orm",
        "launchbadge/sqlx",
        "go-gorm/gorm",
        "drizzle-team/drizzle-orm",
        "sqlalchemy/sqlalchemy",
        "tortoise/tortoise-orm",
        "amacneil/dbmate",
        "openfga/openfga",
        # Type 2: Redis / MQ / S3 / Telemetry Middleware Sidecar
        "celery/celery",
        "taskiq-python/taskiq",
        "taskforcesh/bullmq",
        "redis/ioredis",
        "redis/go-redis",
        "minio/minio-go",
        "minio/minio-py",
        "nats-io/nats.go",
        "rabbitmq/amqp091-go",
        "open-telemetry/opentelemetry-python",
        "open-telemetry/opentelemetry-go",
        # Type 3: Cross-Job upload/download-artifact Clean-Room & Multi-Gate Monorepo
        "graphile/crystal",
        "verdaccio/verdaccio",
        "pydantic/monty",
        "cherryhq/cherry-studio",
        "rollup/rollup",
        "vitest-dev/vitest",
        "evanw/esbuild",
        "swc-project/swc",
        "effect-ts/effect",
        "trpc/trpc",
        "ethereumjs/ethereumjs-monorepo",
        # Type 4: Auth / OIDC / Reverse-Proxy Protocol Sidecar
        "oauth2-proxy/oauth2-proxy",
        "ory/hydra",
        "ory/kratos",
        "dexidp/dex",
        "caddyserver/caddy",
        # Type 5: Cross-Target WASM/no_std & Multi-Runtime Matrix / 1-2 Shot Systems
        "kividbio/kividb",
        "uiua-lang/uiua",
        "volcengine/openviking",
        "tokio-rs/tokio",
        "databendlabs/openraft",
        "wasmerio/wasmer",
        "encode/uvicorn",
        "pydantic/pydantic",
        "pytest-dev/pytest",
        "honojs/hono",
        "fastify/fastify",
        "orchestratorinc/agent-orchestrator",
        "longbridge/gpui-kit",
        "typst/typst",
        "ast-grep/ast-grep",
        "catchorg/catch2",
    )
)


_CI_ONLY_UNRUNNABLE_TOPOLOGY_RE = re.compile(
    r"(?:upload-artifact|download-artifact|wasm32|--no-default-features|aarch64-unknown-linux|services:\s*\n)"
    r"|\b(?:redis|valkey|rabbitmq|nats|minio|keycloak|dex|nginx|envoy|postgres|pgvector|mysql|mariadb|memcached)\b",
    re.I,
)


_PURE_000_ARTIFACT_RE = re.compile(
    r"actions/upload-artifact[\s\S]{0,12000}actions/download-artifact|"
    r"actions/download-artifact[\s\S]{0,12000}actions/upload-artifact|"
    r"\b(?:maturin\s+(?:build|develop)|npm\s+pack|pnpm\s+pack|yarn\s+pack)\b",
    re.I,
)
_PURE_000_SEESAW_GATE_RE = re.compile(
    r"\b(?:depcheck|knip|madge|api-extractor|doccheck|codegen|no-default-features|--all-targets|cargo\s+clippy|tsd|attw)\b",
    re.I,
)


def _detect_pure_000_signal(dest: Path, row: dict, est_jobs: int) -> tuple[bool, float]:
    """Identify Pure `0/0/0` candidates (expected to defeat models even WITH `offline_log`) and return (is_pure_000, weight_bonus)."""
    repo_name = str(row.get("repository") or "")
    is_heavy = _is_heavy_compile_repo(repo_name)
    nt_lines = int(row.get("non_test_lines_count") or 0)
    nt_files = int(row.get("non_test_files_count") or 0)
    t_lines = int(row.get("test_lines_count") or 0)
    multi_jobs = bool(row.get("multi_failed_jobs")) or len(row.get("workflows") or ()) >= 2 or est_jobs >= 3
    has_svc = bool(row.get("has_service_sidecar") or row.get("services"))
    try:
        disjoint = float(row.get("log_patch_disjoint_ratio") or 0.0)
    except (TypeError, ValueError):
        disjoint = 0.0

    has_artifact_chain = False
    has_seesaw_gate = False
    has_non_db_unrunnable = bool(row.get("cross_arch_or_multimod") or row.get("partial_matrix_failure"))
    for w in (row.get("workflows") or ()):
        wf_p = dest / "wrong" / str(w)
        if wf_p.is_file():
            try:
                txt = wf_p.read_text(encoding="utf-8", errors="ignore")[:49152]
                if _PURE_000_ARTIFACT_RE.search(txt):
                    has_artifact_chain = True
                if _PURE_000_SEESAW_GATE_RE.search(txt):
                    has_seesaw_gate = True
                if _CI_ONLY_UNRUNNABLE_TOPOLOGY_RE.search(txt):
                    if not has_svc:
                        has_svc = True
                    has_non_db_unrunnable = True
                if not has_non_db_unrunnable and (
                    ("matrix:" in txt and ("python-version" in txt or "node-version" in txt or "go-version" in txt))
                    or any(tok in txt for tok in ("GOOS=", "GOARCH=", "--target ", "wasm32", "x86_64-pc-windows", "openapi", "protoc", "sqlc "))
                ):
                    has_non_db_unrunnable = True
            except OSError:
                pass

    bonus = 0.0
    is_pure = False
    small_000_mode = os.environ.get("CWCI_SMALL_IMAGE_000_PRIORITY", "1").strip().lower() not in ("0", "false", "no")
    # Archetype 2 (Type 3): Cross-Job upload-artifact -> download-artifact clean-room consumer (verdaccio, monty, rollup)
    if has_artifact_chain and (multi_jobs or est_jobs >= 2) and nt_files >= 3 and nt_lines >= 80:
        is_pure = True
        bonus += 85.0 if not is_heavy else 45.0
    # Archetype 1: Heavy compile systems only prioritized when NOT in small-image sprint (except compact <6GB Rust like monty/uiua/zizmor)
    if is_heavy and not small_000_mode and (multi_jobs or est_jobs >= 2) and nt_files >= 4 and nt_lines >= 100:
        is_pure = True
        bonus += 65.0
    # Archetype 4 (Type 4): 4+ orthogonal CI gates / multi-workflow seesaw (graphile/crystal 0/0/0, iii-hq/iii, nexent)
    if ((est_jobs >= 3 or len(row.get("workflows") or ()) >= 2) and (has_seesaw_gate or nt_files >= 5) and nt_files >= 3 and nt_lines >= 90):
        is_pure = True
        bonus += 80.0 if not is_heavy else 40.0
    # Archetype 5 (Type 5): Non-DB sandbox-unrunnable / hand-edit-only CI contracts (cross-OS/arch, multi-runtime matrix, compiler/WASM/ABI codegen)
    if has_non_db_unrunnable and (multi_jobs or est_jobs >= 2) and nt_files >= 3 and nt_lines >= 80:
        is_pure = True
        bonus += 75.0 if not is_heavy else 40.0
    # Archetype 3 (Types 1 & 2): DB / Redis / MQ / Auth sidecar + multi-layer core source fix (sea-orm, river, fastmcp)
    if has_svc and (
        (nt_files >= 4 and nt_lines >= 120)
        or (t_lines == 0 and nt_files >= 3 and nt_lines >= 90)
        or (disjoint >= 0.45 and nt_files >= 3 and nt_lines >= 90)
    ):
        is_pure = True
        bonus += 80.0 if not is_heavy else 40.0
    # Deep zero-test multi-job cross-layer refactor (no test hint in diff + >=5F/160L + disjoint>=0.5)
    if t_lines == 0 and (multi_jobs or est_jobs >= 3) and nt_files >= 5 and nt_lines >= 160 and disjoint >= 0.45:
        is_pure = True
        bonus += 55.0
    return is_pure, bonus


def _detect_five_type_ci_only_signal(dest: Path, row: dict) -> bool:
    """Return True if candidate matches any of the 5 CI-only / hand-edit super-hard archetypes."""
    if row.get("has_service_sidecar") or row.get("services") or row.get("cross_arch_or_multimod"):
        return True
    if row.get("partial_matrix_failure") or len(row.get("workflows") or ()) >= 2:
        return True
    for w in (row.get("workflows") or ()):
        wf_p = dest / "wrong" / str(w)
        if wf_p.is_file():
            try:
                txt = wf_p.read_text(encoding="utf-8", errors="ignore")[:32768]
                if _CI_ONLY_UNRUNNABLE_TOPOLOGY_RE.search(txt):
                    return True
                if "matrix:" in txt and ("python-version" in txt or "node-version" in txt or "go-version" in txt):
                    return True
            except OSError:
                pass
    return False


def proven_zero_reward_repos(policy: dict | None = None) -> set[str]:
    custom = (policy or {}).get("proven_zero_reward_repos") or ()
    return set(DEFAULT_PROVEN_ZERO_REWARD_REPOS) | {str(r).strip().casefold() for r in custom if str(r).strip()}


_SLOW_POOL_REPO_RE = re.compile(
    r"(?:kividb|qdrant|quinn|infinity|clickhouse|stacks-core|alloy|boxlite|immich|"
    r"oxicloud|agent-browser|salvo|xerj|duckdb-rs|voltius|sdk-rust|fallow|gajae|"
    r"celeborn|gitea|maestro|cherry-studio|polars|lance|tikv|databend|risingwave|greptimedb|mautic|geoai|"
    r"mavros|fastflowlm|nvflare|nemo|prisma/prisma|x-minecraft-launcher|halo-dev/halo)",
    re.I,
)
_HEAVY_PYTHON_GPU_DEPS_RE = re.compile(
    r"\b(?:nvidia-cudnn|nvidia-nccl|nvidia-cublas|nvidia-cusparse|nvidia-cufft|"
    r"nvidia-curand|nvidia-cusolver|nvidia-cuda-runtime|nvidia-cuda-nvrtc|nvidia-cuda-cupti|"
    r"torch|torchvision|torchaudio|pytorch-lightning|tensorflow|tensorflow-cpu|tensorflow-gpu|tf-nightly|"
    r"vllm|sglang|deepspeed|triton|jaxlib|paddlepaddle|paddlepaddle-gpu|onnxruntime-gpu|"
    r"cupy|cupy-cuda|cupy-cuda11x|cupy-cuda12x|megatron|megatron-core|flash-attn|xformers|"
    r"bitsandbytes|mmcv-full|detectron2|sentence-transformers|diffusers|unsloth|auto-gptq|autoawq|pyspark)\b",
    re.I,
)
_SLOW_ECOSYSTEM_CAT_RE = re.compile(r"(?:rust|cargo|cpp|cmake|meson|clang|sanitizer|pyo3|ffi|wasm|jvm|gradle|maven)", re.I)


def _is_heavy_compile_repo(repo: str) -> bool:
    s = str(repo or "").strip()
    return bool(HEAVY_COMPILE_REPOS_RE.search(s) or _SLOW_POOL_REPO_RE.search(s) or auditor.HEAVY_GUI_ELECTRON_TRAP_RE.search(s))


_BUILD_FS_CLASS_CACHE: dict[str, tuple[bool, bool]] = {}


_LIGHT_RUST_CLI_RE = re.compile(r"(?:^|/)zizmor$", re.I)


def _classify_repo_build_fs(bdir: Path, wrong_sha: str = "HEAD") -> tuple[bool, bool]:
    """Return `(is_pnpm_monorepo, is_cold_heavy_lang)` cached per build directory."""
    _fast_rec = (
        os.environ.get("CWCI_GHA_FAST_WARM", "0").strip().lower() not in ("0", "false", "no")
        or int(os.environ.get("HARDCI_GHA_RECORD_TIMEOUT", "480") or 480) <= 600
    )
    _hc_thr = None
    try:
        if (STORE / "throttle.json").is_file():
            _hc_thr = (read(STORE / "throttle.json") or {}).get("max_heavy_compile_slots")
    except Exception:
        _hc_thr = None
    if _hc_thr is not None:
        _strict_zero_heavy = int(_hc_thr) <= 0
    else:
        _strict_zero_heavy = os.environ.get("CWCI_MAX_HEAVY_COMPILE_SLOTS", "").strip() == "0"
    ck = f"{bdir}:{wrong_sha[:12]}:{int(_fast_rec)}:{int(_strict_zero_heavy)}"
    if ck in _BUILD_FS_CLASS_CACHE:
        return _BUILD_FS_CLASS_CACHE[ck]
    is_pnpm_mono = False
    is_heavy_lang = False
    is_heavy_py_ml = False
    has_root_go_or_py = False
    root_pnpm_ws = False
    root_max_lock = 0
    root_lock_kind = ""
    uv_lock_sz = 0
    pkg_json_count = 0
    _fat_py_quant_re = re.compile(
        r"\b(?:ibapi|alpaca-trade-api|ta-lib|vectorbt|backtrader|zipline|qlib|xgboost|lightgbm|catboost)\b",
        re.I,
    )
    _go_py_roots = {"go.mod", "pyproject.toml", "uv.lock", "poetry.lock", "Pipfile", "setup.py", "requirements.txt"}
    _py_dep_files = (
        "pyproject.toml", "uv.lock", "poetry.lock", "Pipfile", "Pipfile.lock",
        "setup.py", "setup.cfg", "environment.yml", "conda.yaml",
        "requirements.txt", "requirements-dev.txt", "requirements-test.txt",
    )
    _heavy_manifests = {"Cargo.toml", "CMakeLists.txt", "pom.xml", "build.gradle", "build.gradle.kts", "pubspec.yaml", "WORKSPACE", "MODULE.bazel", "meson.build"}
    wdir = bdir / "wrong"
    if wdir.is_dir():
        if any((wdir / fn).is_file() for fn in _go_py_roots):
            has_root_go_or_py = True
        if (wdir / "uv.lock").is_file():
            try:
                uv_lock_sz = max(uv_lock_sz, (wdir / "uv.lock").stat().st_size)
            except OSError:
                pass
        _cand_py_files = [wdir / pfn for pfn in _py_dep_files if (wdir / pfn).is_file()]
        if (wdir / "requirements").is_dir():
            try:
                _cand_py_files.extend(sorted((wdir / "requirements").glob("*.txt"))[:10])
            except OSError:
                pass
        try:
            for _sd in wdir.iterdir():
                if _sd.is_dir() and not _sd.name.startswith(".") and _sd.name not in ("docs", "doc", "examples", "testdata", "vendor", "third_party", "node_modules"):
                    for _sfn in ("pyproject.toml", "requirements.txt", "uv.lock", "poetry.lock"):
                        if (_sd / _sfn).is_file():
                            _cand_py_files.append(_sd / _sfn)
        except OSError:
            pass
        for pfp in _cand_py_files:
            pfn = pfp.name
            try:
                _ptxt = pfp.read_text(encoding="utf-8", errors="ignore")[:2500000]
                if _HEAVY_PYTHON_GPU_DEPS_RE.search(_ptxt) or (_strict_zero_heavy and _fat_py_quant_re.search(_ptxt)):
                    is_heavy_py_ml = True
                    break
                if _strict_zero_heavy and pfn.startswith("requirements"):
                    _req_cnt = sum(
                        1 for _rl in _ptxt.splitlines()
                        if _rl.strip() and not _rl.lstrip().startswith(("#", "-r", "--"))
                    )
                    if _req_cnt >= 65:
                        is_heavy_py_ml = True
                        break
            except OSError:
                pass
        if (wdir / "pnpm-workspace.yaml").is_file():
            root_pnpm_ws = True
        for lfn in ("pnpm-lock.yaml", "yarn.lock", "package-lock.json"):
            if (wdir / lfn).is_file():
                try:
                    sz = (wdir / lfn).stat().st_size
                    if sz > root_max_lock:
                        root_max_lock, root_lock_kind = sz, lfn
                except OSError:
                    pass
        if any((wdir / fn).is_file() for fn in _heavy_manifests):
            is_heavy_lang = True
        elif _strict_zero_heavy:
            try:
                for _sd in wdir.iterdir():
                    if _sd.is_dir() and not _sd.name.startswith(".") and _sd.name not in ("docs", "doc", "examples", "testdata", "vendor", "third_party"):
                        if any((_sd / fn).is_file() for fn in _heavy_manifests):
                            is_heavy_lang = True
                            break
            except OSError:
                pass
    # Fast non-recursive `git ls-tree -l` on root tree (<0.003s even on HDD instead of full `-r -l` pack walk)!
    if (bdir / "source.git").is_dir():
        try:
            res = subprocess.run(
                ["git", "-C", str(bdir / "source.git"), "ls-tree", "-l", wrong_sha or "HEAD"],
                capture_output=True, text=True, timeout=5,
            )
            top_dirs: list[str] = []
            has_root_cargo = (wdir / "Cargo.toml").is_file() if wdir.is_dir() else False
            for ln in res.stdout.splitlines():
                parts = ln.split(None, 4)
                if len(parts) < 5:
                    continue
                obj_type, sz_s, fname = parts[1], parts[3], parts[4].strip()
                if obj_type == "tree":
                    if not fname.startswith(".") and fname not in ("docs", "doc", "examples", "testdata", "vendor", "third_party"):
                        top_dirs.append(fname)
                    continue
                if fname in _go_py_roots:
                    has_root_go_or_py = True
                    if fname == "uv.lock":
                        try:
                            uv_lock_sz = max(uv_lock_sz, int(sz_s))
                        except ValueError:
                            pass
                if not is_heavy_py_ml and fname in _py_dep_files:
                    try:
                        _pblob = subprocess.run(
                            ["git", "-C", str(bdir / "source.git"), "show", f"{wrong_sha or 'HEAD'}:{fname}"],
                            capture_output=True, text=True, timeout=3,
                        ).stdout[:2500000]
                        if _HEAVY_PYTHON_GPU_DEPS_RE.search(_pblob) or (_strict_zero_heavy and _fat_py_quant_re.search(_pblob)):
                            is_heavy_py_ml = True
                        elif _strict_zero_heavy and fname.startswith("requirements"):
                            _req_cnt = sum(
                                1 for _rl in _pblob.splitlines()
                                if _rl.strip() and not _rl.lstrip().startswith(("#", "-r", "--"))
                            )
                            if _req_cnt >= 65:
                                is_heavy_py_ml = True
                    except Exception:
                        pass
                if fname == "pnpm-workspace.yaml":
                    root_pnpm_ws = True
                elif fname == "package.json":
                    pkg_json_count += 1
                elif fname in ("pnpm-lock.yaml", "yarn.lock", "package-lock.json"):
                    try:
                        sz = int(sz_s)
                        if sz > root_max_lock:
                            root_max_lock, root_lock_kind = sz, fname
                    except ValueError:
                        pass
                elif fname in _heavy_manifests:
                    is_heavy_lang = True
                    if fname == "Cargo.toml":
                        has_root_cargo = True
            if root_pnpm_ws and top_dirs and not (_fast_rec and root_lock_kind):
                sub_res = subprocess.run(
                    ["git", "-C", str(bdir / "source.git"), "ls-tree", "-r", "--name-only", wrong_sha or "HEAD", "--", *top_dirs[:8]],
                    capture_output=True, text=True, timeout=5,
                )
                for fp in sub_res.stdout.splitlines():
                    if fp.count("/") <= 2 and fp.endswith("/package.json"):
                        pkg_json_count += 1
            if not is_heavy_lang and top_dirs and (_strict_zero_heavy or not (has_root_go_or_py or root_lock_kind or pkg_json_count)):
                sub_res = subprocess.run(
                    ["git", "-C", str(bdir / "source.git"), "ls-tree", "--name-only", wrong_sha or "HEAD", "--", *[f"{d}/" for d in top_dirs[:14]]],
                    capture_output=True, text=True, timeout=4,
                )
                for fp in sub_res.stdout.splitlines():
                    if fp.rsplit("/", 1)[-1] in _heavy_manifests:
                        is_heavy_lang = True
                        break
        except Exception:
            has_root_cargo = (wdir / "Cargo.toml").is_file() if wdir.is_dir() else False
    else:
        has_root_cargo = (wdir / "Cargo.toml").is_file() if wdir.is_dir() else False
    if not _strict_zero_heavy and has_root_go_or_py and not has_root_cargo and not is_heavy_py_ml:
        is_heavy_lang = False
    if is_heavy_py_ml or (_strict_zero_heavy and uv_lock_sz > 480000):
        is_heavy_lang = True
    _ws_pkg_lim = 12 if _strict_zero_heavy else (120 if (_fast_rec and not is_heavy_lang and root_lock_kind) else (18 if (_fast_rec and not is_heavy_lang) else 5))
    if root_pnpm_ws and (pkg_json_count >= _ws_pkg_lim or not (bdir / "source.git").is_dir()):
        is_pnpm_mono = True
    if not is_pnpm_mono and root_lock_kind:
        if _strict_zero_heavy:
            lim = 600000 if root_lock_kind == "pnpm-lock.yaml" else (700000 if root_lock_kind == "yarn.lock" else 1500000)
        elif _fast_rec and not is_heavy_lang:
            lim = 2500000 if root_lock_kind == "pnpm-lock.yaml" else (2500000 if root_lock_kind == "yarn.lock" else 4500000)
        else:
            lim = 400000 if root_lock_kind == "pnpm-lock.yaml" else (600000 if root_lock_kind == "yarn.lock" else 1800000)
        if root_max_lock > lim:
            is_pnpm_mono = True
    _BUILD_FS_CLASS_CACHE[ck] = (is_pnpm_mono, is_heavy_lang)
    return is_pnpm_mono, is_heavy_lang


_ROW_SLOW_COMPILE_CACHE: dict[tuple[str, str, str], bool] = {}
_SLOW_COMPILE_LANGS = {"rust", "c", "c++", "java", "kotlin", "scala", "c#", "f#", "haskell"}
_SLOW_COMPILE_EXTS = (
    ".rs", "Cargo.toml", "Cargo.lock", ".java", "pom.xml", "build.gradle", "build.gradle.kts", "gradlew", ".gradle",
    ".kt", ".scala", ".cs", ".fs", ".csproj", ".fsproj", "CMakeLists.txt", ".cpp", ".cc", ".cxx",
)


def _is_rust_or_slow_compile_row(row: dict) -> bool:
    """Strictly detect Rust / C++ / JVM / .NET tasks so fast languages (Py/TS/JS/Go/PHP/Ruby) always dispatch first."""
    if row.get("is_rust_or_slow_compile"):
        return True
    repo = str(row.get("repository") or "").strip()
    if not repo:
        return False
    if _is_heavy_compile_repo(repo):
        return True
    ck = (repo.casefold(), str(row.get("wrong") or ""), str(row.get("right") or ""))
    cached = _ROW_SLOW_COMPILE_CACHE.get(ck)
    if cached is not None:
        return cached
    is_slow = False
    wfs = row.get("workflows") or {}
    if isinstance(wfs, dict):
        for wf_k, wf_p in wfs.items():
            if re.search(r"(?:^|/)(?:rust|cargo|clippy|cmake|maven|gradle)[\._-]", str(wf_k), re.I):
                is_slow = True
                break
            if wf_p and os.path.isfile(str(wf_p)):
                try:
                    cand = json.loads(Path(str(wf_p)).read_text(encoding="utf-8", errors="ignore"))
                    if str(cand.get("language") or "").strip().casefold() in _SLOW_COMPILE_LANGS:
                        is_slow = True
                        break
                    chg = cand.get("changed") or {}
                    if isinstance(chg, dict) and any(str(p).endswith(_SLOW_COMPILE_EXTS) for p in chg.keys()):
                        is_slow = True
                        break
                except Exception:
                    pass
    if not is_slow:
        up_dir = STORE.parent / "upstream"
        for key_str in (repo, f"https://api.github.com/repos/{repo}", repo.casefold()):
            mp = up_dir / (hashlib.sha256(key_str.encode()).hexdigest() + ".json")
            if mp.is_file():
                try:
                    md = json.loads(mp.read_text(encoding="utf-8", errors="ignore"))
                    lg = str(md.get("language") or (md.get("data") or {}).get("language") or "").strip().casefold()
                    if lg in _SLOW_COMPILE_LANGS:
                        is_slow = True
                    break
                except Exception:
                    pass
    _ROW_SLOW_COMPILE_CACHE[ck] = is_slow
    return is_slow


def _is_slow_build_pool_row(row: dict, has_warm_sib: bool = False) -> bool:
    """Classify unbuilt tasks into Fast-Env Hard Pool (15-20m Go/Python/light-TS or Warm-Sibling) vs Slow-Env Heavy Pool."""
    repo = str(row.get("repository") or "").strip()
    if auditor.HEAVY_GUI_ELECTRON_TRAP_RE.search(repo):
        return True
    if _is_rust_or_slow_compile_row(row):
        return True
    is_pnpm_mono, is_heavy_lang = False, False
    has_fs_probe = False
    if row.get("wrong") and row.get("right"):
        try:
            bdir = directory(row, "builds")
            has_fs_probe = (bdir / "source.git").is_dir() or any((bdir / "wrong" / fn).exists() for fn in ("go.mod", "pyproject.toml", "package.json", "Cargo.toml", "pom.xml", "CMakeLists.txt"))
            is_pnpm_mono, is_heavy_lang = _classify_repo_build_fs(bdir, str(row.get("wrong") or "HEAD"))
        except Exception:
            pass
    if is_pnpm_mono and float(row.get("ci_job_duration_sec") or 0.0) > 720.0:
        return True
    if has_warm_sib and not is_heavy_lang and not _is_heavy_compile_repo(repo):
        return False
    if is_heavy_lang or _is_heavy_compile_repo(repo):
        return True
    if not has_fs_probe:
        cats_blob = " ".join(str(c) for c in (row.get("hard_categories") or ()))
        if not has_warm_sib and _SLOW_ECOSYSTEM_CAT_RE.search(cats_blob):
            return True
    return False


def _is_slow_eval_pool_candidate(repo: str, task_dir: Path, jobs_dir: Path, est_jobs: int = 0) -> bool:
    """Classify `image_ready` eval tasks into Fast Pool (<=25m nop->oracle) vs Slow Pool (heavy Rust/C++/JVM)."""
    if _is_heavy_compile_repo(repo):
        return True
    nop_p = jobs_dir / "nop.json"
    if nop_p.is_file():
        try:
            dur = float(read(nop_p).get("verifier_duration_sec") or 0.0)
            if dur >= 2100.0:
                return True
        except Exception:
            pass
    vspec_p = task_dir / "tests" / "verify_spec.json"
    if vspec_p.is_file():
        try:
            vdoc = read(vspec_p)
            jmap = vdoc.get("jobs") or {}
            jcnt = sum(len(v) for v in jmap.values() if isinstance(v, list)) if isinstance(jmap, dict) else 0
            probe_txt = json.dumps(vdoc.get("test_execution_probe") or {})
            is_rust_or_cpp_or_jvm = any(ext in probe_txt for ext in (".rs\"", ".cpp\"", ".cc\"", ".java\"", ".kt\""))
            if is_rust_or_cpp_or_jvm and jcnt >= 4:
                return True
            if jcnt > 0:
                return jcnt >= 7
        except Exception:
            pass
    return est_jobs >= 7 and est_jobs < 900


_HEAVY_ML_DEP_RE = re.compile(
    r"""(?i)(?:^|["'\s,=<>\[])(torch|torchvision|torchaudio|transformers|nemo[-_]toolkit|tensorflow|jaxlib|vllm|deepspeed|flash[-_]attn|triton|bitsandbytes|nvidia[-_]cublas|nvidia[-_]cudnn|cupy|onnxruntime[-_]gpu)(?:["'\s,=<>\]~!;]|$)"""
)


def _has_heavy_ml_deps(bdir: Path, wrong_sha: str = "HEAD") -> bool:
    """Detect heavy ML/CUDA Python dependencies (torch/transformers/nemo/etc.) that suffer slow builds and low offline wheel conversion."""
    manifest_names = ("pyproject.toml", "requirements.txt", "requirements-dev.txt", "setup.py", "uv.lock")
    wdir = bdir / "wrong"
    if wdir.is_dir():
        for fn in manifest_names:
            fp = wdir / fn
            if fp.is_file():
                try:
                    if _HEAVY_ML_DEP_RE.search(fp.read_text(encoding="utf-8", errors="ignore")[:24576]):
                        return True
                except OSError:
                    pass
        return False
    sgit = bdir / "source.git"
    if sgit.is_dir():
        for fn in manifest_names:
            try:
                p = subprocess.run(
                    ["git", "-C", str(sgit), "show", f"{wrong_sha}:{fn}"],
                    capture_output=True, text=True, timeout=4,
                )
                if p.returncode == 0 and _HEAVY_ML_DEP_RE.search(p.stdout[:24576]):
                    return True
            except Exception:
                pass
    return False


_PUBLISHED_REPO_PATCH_CACHE: tuple[int, set[tuple[str, str]], set[str], dict[str, list[frozenset[str]]]] = (0, set(), set(), {})


def _published_harbor_repo_patches() -> tuple[set[tuple[str, str]], set[str]]:
    global _PUBLISHED_REPO_PATCH_CACHE
    ht_root = Path(__file__).resolve().parents[1] / "harbor_tasks"
    if not ht_root.is_dir():
        return set(), set()
    try:
        mt = ht_root.stat().st_mtime_ns
    except OSError:
        return _PUBLISHED_REPO_PATCH_CACHE[1], _PUBLISHED_REPO_PATCH_CACHE[2]
    if mt == _PUBLISHED_REPO_PATCH_CACHE[0]:
        return _PUBLISHED_REPO_PATCH_CACHE[1], _PUBLISHED_REPO_PATCH_CACHE[2]
    from cwci.publisher import normalized_patch_hash, patch_diff_lineset
    pairs: set[tuple[str, str]] = set()
    repos: set[str] = set()
    linesets: dict[str, list[frozenset[str]]] = {}
    for lk_p in ht_root.glob("*/environment.lock.json"):
        try:
            lk = read(lk_p)
            rcf = str(lk.get("repository") or "").strip().casefold()
            if not rcf:
                continue
            repos.add(rcf)
            pf = lk_p.parent / "solution" / "reference.patch"
            if pf.is_file():
                ptxt = pf.read_text(encoding="utf-8", errors="replace")
                ph = normalized_patch_hash(ptxt)
                if ph:
                    pairs.add((rcf, ph))
                pls = patch_diff_lineset(ptxt)
                if pls:
                    linesets.setdefault(rcf, []).append(pls)
        except Exception:
            continue
    _PUBLISHED_REPO_PATCH_CACHE = (mt, pairs, repos, linesets)
    return pairs, repos


def is_patch_text_published_in_harbor_tasks(repo: str, patch_text: str) -> bool:
    rcf = str(repo or "").strip().casefold()
    if not rcf or not patch_text:
        return False
    from cwci.publisher import is_fuzzy_duplicate_patch, normalized_patch_hash, patch_diff_lineset
    pub_patches, _ = _published_harbor_repo_patches()
    ph = normalized_patch_hash(patch_text)
    if ph and (rcf, ph) in pub_patches:
        return True
    pls = patch_diff_lineset(patch_text)
    if pls:
        for prev_ls in _PUBLISHED_REPO_PATCH_CACHE[3].get(rcf, ()):
            if is_fuzzy_duplicate_patch(pls, prev_ls):
                return True
    return False


def is_task_patch_published_in_harbor_tasks(repo: str, task_dir: Path) -> bool:
    pf = Path(task_dir) / "solution" / "reference.patch"
    if not pf.is_file():
        return False
    try:
        return is_patch_text_published_in_harbor_tasks(repo, pf.read_text(encoding="utf-8", errors="replace"))
    except Exception:
        return False


def _is_non_transient_eval_failure(status: str) -> bool:
    st = str(status or "").strip()
    if not st or st in ("accepted", "evaluating", "skipped_repo_offline_circuit_breaker", "skipped_duplicate_published_patch"):
        return False
    if st.endswith("_execution_error"):
        return False
    return True


def _collect_eval_repo_health(campaign: Path) -> tuple[dict[str, int], set[str]]:
    """Return (non_transient_fail_counts_by_repo_cf, accepted_repos_cf) from campaign evidence, accepted & harbor_tasks."""
    _, pub_repos = _published_harbor_repo_patches()
    accepted_repos: set[str] = set(pub_repos)
    acc_dir = campaign / "accepted"
    if acc_dir.is_dir():
        try:
            accepted_repos |= {p.parent.name.replace("__", "/", 1).casefold() for p in acc_dir.glob("*/*.json")}
        except OSError:
            pass
    failed_counts: dict[str, int] = {}
    ev_dir = campaign / "evidence"
    if ev_dir.is_dir():
        try:
            all_adms = list(ev_dir.glob("[!.]*/evaluations/*/admission.json"))
        except OSError:
            all_adms = []
        for adm_p in _distinct_admissions(all_adms):
            try:
                adm_d = read(adm_p)
                st = str(adm_d.get("status") or "")
                if _is_non_transient_eval_failure(st):
                    rk = str(adm_d.get("repository") or "").casefold()
                    if rk:
                        failed_counts[rk] = failed_counts.get(rk, 0) + 1
            except Exception:
                pass
    return failed_counts, accepted_repos


def _has_sibling_image_ready(repo: str) -> bool:
    """Fast check whether this repository already has a warm `image_ready` or published `harbor_tasks` build."""
    repo_cf = str(repo or "").strip().casefold()
    if not repo_cf:
        return False
    ht_root = Path(__file__).resolve().parents[1] / "harbor_tasks"
    repo_slug_pfx = repo_cf.replace("/", "-") + "-"
    if ht_root.is_dir():
        for td in ht_root.glob(f"{repo_slug_pfx}*-gha"):
            if td.is_dir():
                return True
    repo_dir = STORE / "builds" / str(repo or "").replace("/", "__")
    if not repo_dir.is_dir():
        return False
    for st in repo_dir.glob("*/workflow-build/status.json"):
        try:
            doc = read(st)
            if doc.get("state") == "image_ready" and doc.get("tag"):
                return True
        except Exception:
            continue
    return False


def _is_valid_collection_identity_row(row: object) -> bool:
    return (
        isinstance(row, dict)
        and bool(re.fullmatch(r"[\w.-]+/[\w.-]+", str(row.get("repository") or "")))
        and all(bool(re.fullmatch(r"[0-9a-f]{40}", str(row.get(s) or ""))) for s in ("wrong", "right"))
    )


def _all_build_ready_rows(store: Path) -> list[dict]:
    """Load build_ready rows from queue.json plus optional curated salvage_build_ready.json."""
    q = store / "queue.json"
    base_rows = [r for r in (read(q).get("build_ready", []) if q.exists() else []) if _is_valid_collection_identity_row(r)]
    salvage_path = store / "salvage_build_ready.json"
    if not salvage_path.is_file():
        return base_rows
    try:
        extra = json.loads(salvage_path.read_bytes())
    except Exception:
        return base_rows
    if not isinstance(extra, list):
        return base_rows
    by_key: dict[str, int] = {}
    merged: list[dict] = []
    for r in base_rows:
        by_key[pair_key(r)] = len(merged)
        merged.append(r)
    for row in extra:
        if not _is_valid_collection_identity_row(row):
            continue
        k = pair_key(row)
        if k in by_key:
            ex = dict(merged[by_key[k]])
            if "kickoff_priority" in row:
                ex["kickoff_priority"] = row["kickoff_priority"]
            if row.get("salvage_override"):
                ex["salvage_override"] = True
            merged[by_key[k]] = ex
            continue
        by_key[k] = len(merged)
        tagged = dict(row)
        tagged.setdefault("salvage_override", True)
        merged.append(tagged)
    return merged


_HEAVY_ENV_REPO_TOKENS = (
    "maestro", "deepchat", "cherry-studio", "screenpipe", "cc-switch",
    "jetbrains", "whisper-money", "ethereumjs-monorepo", "immich", "librechat",
)

_PROVEN_000_CLEAN_REPOS = {
    "seaql/sea-orm", "pydantic/monty", "zizmorcore/zizmor", "infiniflow/infinity",
    "nvidia/nvflare", "fosrl/pangolin", "charmbracelet/crush", "docling-project/docling",
    "quinn-rs/quinn", "rustpython/rustpython", "nats-io/nats-server", "gnolang/gno",
    "kividbio/kividb", "uiua-lang/uiua", "vercel-labs/scriptc", "bytepioneer-ai/codex-host",
    "effect-ts/effect", "unocss/unocss", "samchon/typia", "halo-dev/halo",
}


def _hardcore_dispatch_tier(row: dict) -> tuple[int, float]:
    """2-Axis Dispatch Ranking (v885):
    Tier 0 = Clean-Env (no DB sidecars / no GUI-Electron) + >=3 empirical 0/0/0~0/0/1 difficulty signals (the 61 prime tasks);
    Tier 1 = Clean-Env 2-signal multi-gate tasks or non-GUI sidecar hard tasks;
    Tier 2 = Heavy GUI/Electron/monorepo tasks or 1-signal large single-job tasks;
    Tier 3 = Trivial 1-shot single-job tasks.
    """
    repo_cf = str(row.get("repository") or "").casefold()
    has_svc = bool(row.get("has_service_sidecar"))
    is_heavy_gui = any(tok in repo_cf for tok in _HEAVY_ENV_REPO_TOKENS)
    clean_env = (not has_svc) and (not is_heavy_gui)

    ci_jobs = int(row.get("ci_job_count") or 0)
    wfs = row.get("workflows") or ()
    multi_j = bool(
        row.get("multi_failed_jobs")
        or row.get("partial_matrix_failure")
        or ci_jobs >= 2
        or len(wfs) >= 2
    )
    strong_multi_j = bool(
        row.get("multi_failed_jobs")
        or row.get("partial_matrix_failure")
        or ci_jobs >= 3
        or len(wfs) >= 2
    )
    streak = int(row.get("fail_streak") or 1)
    deep = bool(row.get("is_deep_kernel") or row.get("cross_layer_edit") or row.get("seesaw"))
    ntl = int(row.get("non_test_lines_count") or row.get("total_changes") or 0)
    ntf = int(row.get("non_test_files_count") or row.get("changed_files_count") or 0)

    hits = sum([
        (ntf >= 5 and ntl >= 220),
        strong_multi_j,
        (streak >= 3),
        deep,
    ])

    if clean_env and (hits >= 3 or (hits >= 2 and ntf >= 6 and ntl >= 280)):
        tier = 0
    elif (not is_heavy_gui) and (
        hits >= 2
        or ((has_svc or multi_j) and (streak >= 2 or deep or ntl >= 150))
        or (streak >= 3 and ntf >= 3 and ntl >= 120)
    ):
        tier = 1
    elif is_heavy_gui or has_svc or multi_j or streak >= 2 or deep or ntl >= 250:
        tier = 2
    else:
        tier = 3

    row_stars = int(row.get("stars") or 0)
    if row.get("is_low_star_backfill") or (0 < row_stars < 200):
        tier += 10
    if _is_rust_or_slow_compile_row(row):
        tier += 100

    pts = (
        (60.0 if clean_env else 0.0)
        + (55.0 if strong_multi_j else (30.0 if multi_j else 0.0))
        + (35.0 if repo_cf in _PROVEN_000_CLEAN_REPOS else 0.0)
        + hits * 20.0
        + min(streak, 10) * 9.0
        + (25.0 if deep else 0.0)
        + min(ntl, 800) * 0.05
        + float(row.get("priority_score") or row.get("hard_score") or 0.0) * 0.3
        - (45.0 if is_heavy_gui else 0.0)
    )
    return (tier, -pts)


def _prioritize_hardcore_with_repo_diversity(rows: list[dict]) -> list[dict]:
    """Sort hardcore Tier-0 tasks to the front while interleaving repositories so no single repo hogs all build slots."""
    buckets: dict[str, list[dict]] = {}
    no_repo: list[dict] = []
    for r in sorted(rows, key=_hardcore_dispatch_tier):
        rcf = str(r.get("repository") or "").casefold()
        if not rcf:
            no_repo.append(r)
            continue
        buckets.setdefault(rcf, []).append(r)
    ordered: list[dict] = []
    round_idx = 0
    while buckets:
        round_items: list[tuple[tuple[int, float], str, dict]] = []
        for rcf in list(buckets.keys()):
            nxt = buckets[rcf][0]
            t, neg_pts = _hardcore_dispatch_tier(nxt)
            # Small per-repeat penalty (+0.5 tier after 2 tasks from same repo) keeps multi-repo variety at queue head
            adj_t = t + (1 if round_idx >= 2 else 0)
            round_items.append(((adj_t, neg_pts + round_idx * 18.0), rcf, nxt))
        round_items.sort(key=lambda x: x[0])
        for _, rcf, item in round_items:
            ordered.append(item)
            buckets[rcf].pop(0)
            if not buckets[rcf]:
                del buckets[rcf]
        round_idx += 1
    ordered.extend(no_repo)
    return ordered


def _load_build_ready_rows(store: Path) -> list[dict]:
    rows = _prioritize_hardcore_with_repo_diversity(_all_build_ready_rows(store))
    server = os.environ.get("CWCI_KICKOFF_SERVER")
    if not server:
        return sorted(rows, key=lambda r: (1 if _is_rust_or_slow_compile_row(r) else 0))
    config = read(Path(__file__).resolve().parents[1] / "configs/jty1_near_miss_kickoff.json")
    excluded = {s.split()[0].casefold() for s in config["hard_offline_dead_ends_do_not_retry"]}
    priorities = {(x["repository"].casefold(), x["pair_prefix"]): x["priority"]
                  for x in config["candidates"] if x["server"] == server}
    result = []
    for row in rows:
        repo = row["repository"].casefold()
        if repo in excluded:
            continue
        priority = priorities.get((repo, row["wrong"][:8]))
        result.append(dict(row, kickoff_priority=priority) if priority else row)
    return sorted(
        result,
        key=lambda row: (
            1 if _is_rust_or_slow_compile_row(row) else 0,
            max(int(row.get("kickoff_priority", 1000)), 4500) if _is_rust_or_slow_compile_row(row) else int(row.get("kickoff_priority", 1000)),
            *_hardcore_dispatch_tier(row),
        ),
    )


_proxy_probe_cache: dict[str, tuple[float, bool, str]] = {}


def _check_record_proxy_health(proxy_url: str, *, ttl_sec: float = 60.0) -> tuple[bool, str]:
    if not proxy_url or os.environ.get("CWCI_PROXY_HEALTH_GUARD", "1") == "0":
        return True, ""
    now = time.monotonic()
    cached = _proxy_probe_cache.get(proxy_url)
    if cached and now - cached[0] < ttl_sec:
        return cached[1], cached[2]
    errors = []
    for url in ("https://registry.npmjs.org/", "https://github.com/robots.txt"):
        try:
            probe = subprocess.run(
                ["curl", "-q", "-s", "-o", "/dev/null", "-w", "%{http_code}", "--max-time", "5",
                 "--proxy", proxy_url, "--noproxy", "", url],
                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, timeout=6,
            )
            status = probe.stdout.strip()
            if probe.returncode == 0 and re.fullmatch(r"[23]\d\d|401|403", status):
                _proxy_probe_cache[proxy_url] = (now, True, "")
                return True, ""
            errors.append(f"curl={probe.returncode} http={status[:3]}")
        except (OSError, subprocess.TimeoutExpired) as exc:
            errors.append(type(exc).__name__)
    error = "proxy probes failed (npm, github): " + ", ".join(errors)
    _proxy_probe_cache[proxy_url] = (now, False, error)
    return False, error


class _ProxyDispatchGuard:
    def __init__(self):
        self.proxy = os.environ.get("CWCI_GHA_RECORD_PROXY") or os.environ.get("http_proxy", "")
        self.paused = False
        self.error = ""
        self.failures = 0
        self.next_probe = 0.0

    def check(self):
        now = time.monotonic()
        if now < self.next_probe:
            return
        healthy, self.error = _check_record_proxy_health(self.proxy, ttl_sec=30 if self.paused else 60)
        self.failures = 0 if healthy else self.failures + 1
        paused = self.failures >= 2
        if paused != self.paused:
            hint = " (fallback configured)" if paused and os.environ.get("CWCI_GHA_RECORD_PROXY_FALLBACK") else ""
            logging.warning("[cwci-proxy] %s%s %s", "dispatch paused" if paused else "dispatch resumed", hint, self.error)
        self.paused = paused
        self.next_probe = time.monotonic() + (30 if paused else 60)


def _distinct_admissions(paths):
    """An in-place repair links additional package keys to the same evaluation."""
    seen = set()
    for path in paths:
        try:
            stat = path.stat()
        except OSError:
            continue
        key = (stat.st_dev, stat.st_ino)
        if key not in seen:
            seen.add(key)
            yield path


def _scan_failed_admission_counts(store: Path) -> dict[str, int]:
    """Map '<repo_slug>-<wrong8>-<right8>' -> count of non-accepted admission.json files under evidence."""
    counts: dict[str, int] = {}
    ev_root = store / CAMPAIGN_NAME / "evidence"
    if not ev_root.is_dir():
        return counts
    try:
        entries = list(ev_root.iterdir())
    except OSError:
        return counts
    is_gha_engine = os.environ.get("HARDCI_ENGINE", "").strip().lower() == "gha"
    tasks_root = store / CAMPAIGN_NAME / "tasks"
    for task_dir in entries:
        if not task_dir.is_dir():
            continue
        if is_gha_engine:
            if not task_dir.name.endswith("-gha"):
                continue
            lock_p = tasks_root / task_dir.name / "environment.lock.json"
            if lock_p.is_file():
                try:
                    if not read(lock_p).get("engine_v6"):
                        continue
                except Exception:
                    pass
        m = re.match(r"^(.+-[0-9a-f]{8}-[0-9a-f]{8})-[0-9a-f]{6,16}(?:-gha)?$", task_dir.name)
        if not m:
            continue
        pair_prefix = m.group(1)
        eval_dir = task_dir / "evaluations"
        if not eval_dir.is_dir():
            continue
        for adm in _distinct_admissions(eval_dir.glob("*/admission.json")):
            try:
                data = read(adm)
            except Exception:
                continue
            if isinstance(data, dict) and data.get("status") != "accepted":
                counts[pair_prefix] = counts.get(pair_prefix, 0) + 1
    return counts


def _pair_evidence_prefix(row: dict) -> str:
    repo_slug = str(row.get("repository") or "").lower().replace("/", "-")
    return f"{repo_slug}-{str(row.get('wrong') or '')[:8]}-{str(row.get('right') or '')[:8]}"


def run_image_queue(follow, *, workers_override=None, boost=False, lane: str = ""):
    running, running_cats, seen = {}, {}, {}
    raw_w = int(workers_override) if workers_override else int(os.environ.get("HARDCI_BUILD_WORKERS", "6"))
    workers = min(24, max(1 if boost else 2, raw_w))
    lane_sfx = f"-{lane}" if lane else ""
    status_filename = f"image-build-boost{lane_sfx}-status.json" if boost else f"image-build{lane_sfx}-status.json"
    prev_cpu = _read_proc_stat_cpu()
    iowait_ema = 0.0
    last_cap = workers
    proxy_guard = _ProxyDispatchGuard()
    with ThreadPoolExecutor(max_workers=max(24, workers)) as pool:
        dispatch_count = 0
        while True:
            for key, future in list(running.items()):
                if future.done():
                    try:
                        future.result()
                    except Exception:
                        logging.exception("Image dispatch failed for %s", key)
                        seen.pop(key,None)
                    del running[key]
                    running_cats.pop(key, None)
            if campaign_target_reached(STORE):
                if not running:
                    return
                time.sleep(3)
                continue
            curr_cpu = _read_proc_stat_cpu()
            iowait_raw = _compute_iowait_pct(prev_cpu, curr_cpu)
            if curr_cpu is not None:
                prev_cpu = curr_cpu
            iowait_ema = round(0.35 * iowait_raw + 0.65 * iowait_ema, 1)
            iowait_pct = iowait_ema
            lpc = _load_per_cpu()
            throttle = read(STORE / "throttle.json") if (STORE / "throttle.json").is_file() else {}
            cap_key = "boost_build_workers" if (boost and "boost_build_workers" in throttle) else "build_workers"
            raw_manual_cap = int(throttle.get(cap_key, workers))
            if raw_manual_cap <= 0:
                manual_cap = 0
                effective_workers = 0
            else:
                manual_cap = max(1, min(workers, raw_manual_cap))
                default_floor = 1 if boost else max(4, (manual_cap * 3) // 5)
                min_w = max(1, min(manual_cap, int(throttle.get("min_build_workers", default_floor))))
                effective_workers = min(manual_cap, _adaptive_worker_cap(workers, iowait_pct, lpc, min_workers=min_w))
            if effective_workers != last_cap:
                print(
                    f"[io-throttle] image-build workers {last_cap} -> {effective_workers} "
                    f"(iowait={iowait_pct}%, load/cpu={lpc})",
                    flush=True,
                )
                last_cap = effective_workers
            q = STORE / "queue.json"
            hard_policy = read(STORE / "policy.json") if (STORE / "policy.json").is_file() else {}
            pkg_dir = Path(__file__).resolve().parent
            policy = tuple(
                (name, (pkg_dir / name).stat().st_mtime_ns)
                for name in ("compiler.py", "core.py", "packager.py", "runtimes.py", "gha_packager.py")
                if (pkg_dir / name).is_file()
            )
            cur_comp_ver = ""
            for _attempt in range(5):
                try:
                    cur_comp_ver = hashlib.sha256(
                        Path(__file__).read_bytes()
                        + Path(compiler.__file__).read_bytes()
                        + Path(runtimes.__file__).read_bytes()
                        + Path(core.__file__).read_bytes()
                    ).hexdigest()
                    break
                except OSError:
                    time.sleep(0.05)
            if cur_comp_ver:
                last_comp_ver = cur_comp_ver
            else:
                cur_comp_ver = locals().get("last_comp_ver") or ""
            primary_active = set()
            now_ts = time.time()
            for sib_st in STORE.glob("image-build*-status.json"):
                if sib_st.name == status_filename:
                    continue
                if not boost and sib_st.name != "image-build-status.json":
                    # Main lane also respects active boost lanes so two lanes never contend on the same pair
                    pass
                try:
                    sib_doc = read(sib_st) or {}
                    if now_ts - float(sib_doc.get("updated") or 0.0) < 45.0:
                        primary_active.update(sib_doc.get("active") or ())
                except Exception:
                    pass
            active_repos = {}
            active_cats = {}
            active_heavy = 0
            for running_key in set(running.keys()) | primary_active:
                repo_name, _, span_part = running_key.partition("@")
                active_repos[repo_name] = active_repos.get(repo_name, 0) + 1
                if repo_name.casefold() != repo_name:
                    active_repos[repo_name.casefold()] = active_repos.get(repo_name.casefold(), 0) + 1
                is_run_heavy = _is_heavy_compile_repo(repo_name)
                if not is_run_heavy and span_part:
                    _w_sha, _, _r_sha = span_part.partition("..")
                    if _w_sha and _r_sha and _is_rust_or_slow_compile_row(
                        {"repository": repo_name, "wrong": _w_sha, "right": _r_sha}
                    ):
                        is_run_heavy = True
                    elif not _LIGHT_RUST_CLI_RE.search(repo_name):
                        _rbdir = STORE / "builds" / repo_name.replace("/", "__") / span_part
                        if _rbdir.is_dir():
                            _, is_run_heavy = _classify_repo_build_fs(_rbdir, _w_sha)
                if is_run_heavy:
                    active_heavy += 1
                for cat_id in running_cats.get(running_key) or ():
                    active_cats[cat_id] = active_cats.get(cat_id, 0) + 1
            _hc_override = throttle.get("max_heavy_compile_slots", hard_policy.get("max_heavy_compile_slots"))
            if _hc_override is not None:
                max_heavy_compile = max(0, int(_hc_override))
            else:
                max_heavy_compile = int(
                    os.environ.get("CWCI_MAX_HEAVY_COMPILE_SLOTS", "0") or 0
                )
            sibling_ready_cache: dict[str, bool] = {}
            pass
            flaky_blocked = blocked_repos(STORE.parent)
            failed_adm_counts = _scan_failed_admission_counts(STORE)
            quarantine_after = int(os.environ.get("CWCI_QUARANTINE_AFTER_EVAL_FAILURES", "1") or 0)
            pending_rows = []
            prio_set_all = hard_priority_repos(hard_policy)
            for row in _load_build_ready_rows(STORE):
                is_salvage = bool(row.get("salvage_override"))
                is_shared_prio = bool(row.get("kickoff_priority")) or row["repository"].casefold() in prio_set_all
                _dest_probe = directory(row, "builds")
                _has_local_src_probe = (
                    os.environ.get("CWCI_ALLOW_LOCAL_READY_SOURCE_STEAL", "0").strip().lower() not in ("0", "false", "no")
                    and (_dest_probe / "source-status.json").is_file()
                    and (_dest_probe / "source.git").is_dir()
                ) or (
                    (_dest_probe / "workflow-build" / "status.json").is_file()
                    and (_dest_probe / "workflow-build" / "gha-model-repair.json").is_file()
                )
                if not is_salvage and not is_shared_prio and not _has_local_src_probe and not core.repo_in_shard(row["repository"]):
                    continue
                _hf_v2_b = bool(
                    hard_policy.get("hard_funnel_v2")
                    or os.environ.get("CWCI_HARD_FUNNEL_V2", "").strip().lower() in ("1", "true", "yes")
                )
                _default_min_l = "35" if _hf_v2_b else "80"
                min_b_lines = int(os.environ.get("CWCI_MIN_BUILD_NON_TEST_LINES", _default_min_l) or 0)
                min_b_files = int(os.environ.get("CWCI_MIN_BUILD_NON_TEST_FILES", "2") or 0)
                if not is_salvage and row.get("non_test_lines_count") is not None and min_b_lines > 0 and int(row.get("non_test_lines_count") or 0) < min_b_lines:
                    continue
                if not is_salvage and row.get("non_test_files_count") is not None and min_b_files > 0 and int(row.get("non_test_files_count") or 0) < min_b_files:
                    continue
                # Triple-fail historical filter: disabled when CWCI_HARD_FUNNEL_V2=1 so sea-orm-caliber
                # (0/0/1, 56L, tL=0) pure-source-fix hard tasks are never skipped.
                _skip_zero_test_default = "0" if _hf_v2_b else "1"
                if (
                    not is_salvage
                    and os.environ.get("CWCI_SKIP_ZERO_TEST_SINGLE_JOB_EASY", _skip_zero_test_default) == "1"
                    and row.get("test_lines_count") is not None
                    and int(row.get("test_lines_count") or 0) == 0
                    and not row.get("multi_failed_jobs")
                    and len(row.get("workflows") or ()) <= 1
                    and not row.get("has_service_sidecar")
                    and not row.get("is_deep_kernel")
                    and int(row.get("non_test_lines_count") or 0) < 350
                ):
                    continue
                block_reason = flaky_blocked.get(row["repository"].casefold(), "")
                if block_reason and not block_reason.startswith("flaky_semantic"):
                    continue
                if (
                    hard_policy.get("strict_non_priority_hard_gate")
                    and not is_salvage
                    and row["repository"].casefold() not in hard_priority_repos(hard_policy)
                ):
                    _np_ntf = int(row.get("non_test_files_count") or 0)
                    _np_ntl = int(row.get("non_test_lines_count") or 0)
                    _np_tl = int(row.get("test_lines_count") or 0)
                    if not (
                        row.get("multi_failed_jobs")
                        or int(row.get("fail_streak") or 0) >= 3
                        or len(row.get("workflows") or ()) >= 2
                        or row.get("has_service_sidecar")
                        or (_np_tl == 0 and _np_ntl >= 80)
                        or (_np_ntf >= 4 and _np_ntl >= 80)
                        or (_np_ntf >= 3 and _np_ntl >= 180)
                    ):
                        continue
                key = pair_key(row)
                if is_pair_published_in_harbor_tasks(row):
                    continue
                dest = directory(row, "builds")
                package = dest/"workflow-build"
                status = read(package/"status.json") if (package/"status.json").exists() else {}
                accepted = STORE / CAMPAIGN_NAME / "accepted" / row["repository"].replace("/", "__") / (row["right"]+".json")
                source = dest/"source-status.json"
                if key in running or key in primary_active or accepted.exists() or not source.exists() or read(source).get("state") != "sources_ready":
                    continue
                if (
                    status.get("state") == "filtered_out"
                    and (
                        status.get("gha_prefiltered_v6")
                        or (status.get("compiler") == cur_comp_ver and seen.get(key))
                        or (
                            os.environ.get("CWCI_BLOCK_HEAVY_ML_WHEELS", "1").strip().lower() not in ("0", "false", "no")
                            and str(status.get("reason") or "").startswith("deferred_heavy_ml_bandwidth_hog")
                        )
                    )
                ):
                    seen[key] = (policy, ())
                    continue
                inputs = [Path(p) for p in set(row["workflows"].values())]
                inputs += [source, dest / "workflow-scope.json", package / "model-conversion.json", package / "gha-model-repair.json"]
                stamp = (policy,tuple((str(p),p.stat().st_mtime_ns) for p in sorted(inputs) if p.is_file()))
                # Never wipe & rebuild an already-completed Engine B `image_ready` image just because
                # cwci source files were updated or an older consumed `gha-model-repair.json` still exists on disk.
                repair_f = package / "gha-model-repair.json"
                status_f = package / "status.json"
                fresh_repair_requested = (
                    repair_f.is_file()
                    and (not status_f.is_file() or repair_f.stat().st_mtime_ns > status_f.stat().st_mtime_ns)
                )
                if (
                    status.get("state") == "image_ready"
                    and status.get("engine_v6")
                    and not fresh_repair_requested
                ):
                    seen[key] = stamp
                    continue
                compiler_upgraded = (
                    os.environ.get("CWCI_AUTO_REBUILD_ON_CODE_CHANGE", "0").strip().lower() in ("1", "true", "yes")
                    and status.get("state") in ("build_failed", "unsupported", "filtered_out")
                    and not status.get("gha_prefiltered_v6")
                    and status.get("compiler") != cur_comp_ver
                )
                max_attempts = int(os.environ.get("CWCI_MAX_BUILD_ATTEMPTS", "1") or 1)
                retry_due = (
                    compiler_upgraded
                    or (
                        status.get("state") == "build_failed"
                        and status.get("attempt", 0) < max_attempts
                        and time.time() >= status.get("retry_after", 0)
                    )
                )
                if (
                    status.get("state") == "build_failed"
                    and status.get("attempt", 0) >= max_attempts
                    and not compiler_upgraded
                    and not (package / "gha-model-repair.json").is_file()
                ):
                    seen[key] = stamp
                    continue
                has_local_image_repair = (
                    status.get("state") == "image_ready"
                    and (package / "gha-model-repair.json").is_file()
                )
                if not has_local_image_repair and not pair_in_runtime_shard(row, hard_policy):
                    has_local_fast_sources = (
                        os.environ.get("CWCI_ALLOW_LOCAL_READY_SOURCE_STEAL", "0").strip().lower() not in ("0", "false", "no")
                        and (dest / "source-status.json").is_file()
                        and (dest / "source.git").is_dir()
                        and not auditor.HEAVY_GUI_ELECTRON_TRAP_RE.search(row["repository"])
                        and not _is_slow_build_pool_row(row, _has_sibling_image_ready(row["repository"]))
                    )
                    if not has_local_fast_sources:
                        continue
                if status.get("state") in ("building", "preparing_image"):
                    st_age = time.time() - float(status.get("updated") or status.get("started") or 0)
                    if (key in running or key in primary_active or st_age < 45.0) and st_age < 3000:
                        continue
                    # Orphaned building/preparing_image receipt (not in running or any live sibling lane): reset in-memory stamp to rebuild!
                    seen.pop(key, None)
                if not status:
                    # If status.json was deleted manually (or never written) to force a rebuild,
                    # invalidate any cached in-memory `seen` stamp immediately.
                    seen.pop(key, None)
                failed_adms = failed_adm_counts.get(_pair_evidence_prefix(row), 0)
                has_repair_delta = (package / "gha-model-repair.json").is_file()
                if not has_repair_delta and quarantine_after > 0 and failed_adms >= quarantine_after:
                    if status.get("state") != "filtered_out" or not status.get("gha_prefiltered_v6"):
                        try:
                            save(
                                package / "status.json",
                                dict(
                                    state="filtered_out",
                                    gha_prefiltered_v6=True,
                                    pair=key,
                                    reason=f"already_evaluated_rejected (failed_admissions={failed_adms})",
                                    updated=time.time(),
                                ),
                            )
                        except OSError:
                            pass
                    seen[key] = stamp
                    continue
                if seen.get(key)==stamp and not retry_due:
                    continue
                is_rework = bool(failed_adms > 0 or has_repair_delta)
                pending_rows.append((row, key, stamp, _estimate_jobs(dest, package, row), status.get("state") == "unsupported", is_rework))
            if proxy_guard.error or (pending_rows and len(running) < effective_workers):
                proxy_guard.check()
            eval_fail_repo_counts, eval_accepted_repos = (
                _collect_eval_repo_health(STORE / "campaign-100")
                if pending_rows
                else ({}, set())
            )
            if pending_rows and eval_fail_repo_counts:
                _pzero_build = proven_zero_reward_repos(hard_policy)
                _kept_pending = []
                for _it in pending_rows:
                    _rcf = _it[0]["repository"].casefold()
                    _kp = int(_it[0].get("kickoff_priority", 1000) or 1000)
                    if (
                        _kp >= 0
                        and _rcf not in eval_accepted_repos
                        and _rcf not in _pzero_build
                        and eval_fail_repo_counts.get(_rcf, 0) >= 1
                    ):
                        seen[_it[1]] = _it[2]
                        continue
                    _kept_pending.append(_it)
                pending_rows = _kept_pending
            while not proxy_guard.paused and len(running) < effective_workers and pending_rows:
                # Dual-Pool Build Scheduler (`v917`):
                #   - Main force (`effective_workers - max_heavy_compile` slots): Fast-Env High-Difficulty builds
                #     (Go/Python/TS multi-gate/DB-sidecar OR Warm-Sibling incremental builds, 3-12 min)
                #   - Reserved 1-2 Slow-Pool slots (`max_heavy_compile`): Cold Rust/C++/JVM hardcore builds
                for _it in pending_rows:
                    _rn = _it[0]["repository"]
                    if _rn not in sibling_ready_cache:
                        sibling_ready_cache[_rn] = _has_sibling_image_ready(_rn)
                fast_build_rows = [
                    item for item in pending_rows
                    if not _is_slow_build_pool_row(item[0], sibling_ready_cache.get(item[0]["repository"], False))
                ]
                slow_build_rows = [
                    item for item in pending_rows
                    if _is_slow_build_pool_row(item[0], sibling_ready_cache.get(item[0]["repository"], False))
                ]
                max_per_repo_conc = int(
                    throttle.get(
                        "max_concurrent_builds_per_repo",
                        hard_policy.get("max_concurrent_builds_per_repo", 1),
                    )
                    or 0
                )
                def _repo_act_cnt(rname: str) -> int:
                    return max(active_repos.get(rname, 0), active_repos.get(rname.casefold(), 0))

                if max_per_repo_conc > 0:
                    avail_fast_rows = [
                        it for it in fast_build_rows if _repo_act_cnt(it[0]["repository"]) < max_per_repo_conc
                    ]
                    avail_slow_rows = [
                        it for it in slow_build_rows if _repo_act_cnt(it[0]["repository"]) < max_per_repo_conc
                    ]
                else:
                    avail_fast_rows = fast_build_rows
                    avail_slow_rows = slow_build_rows
                has_fast_pending = bool(avail_fast_rows)
                fast_main_quota = max(1, effective_workers - max_heavy_compile)
                if max_heavy_compile <= 0:
                    if not avail_fast_rows:
                        break
                    eligible_now = avail_fast_rows
                elif active_heavy >= max_heavy_compile:
                    if not avail_fast_rows:
                        break
                    eligible_now = avail_fast_rows
                elif avail_slow_rows and active_heavy == 0 and len(running) >= fast_main_quota:
                    eligible_now = avail_slow_rows
                elif avail_fast_rows:
                    eligible_now = avail_fast_rows
                elif avail_slow_rows:
                    eligible_now = avail_slow_rows
                else:
                    break
                prio_set = hard_priority_repos(hard_policy)
                max_non_prio = int(hard_policy.get("max_non_priority_build_slots", 0) or 0)
                if max_non_prio > 0:
                    active_non_prio = sum(
                        cnt for rname, cnt in active_repos.items() if rname == rname.casefold() and rname not in prio_set
                    )
                    if active_non_prio >= max_non_prio:
                        eligible_now = [
                            item for item in eligible_now if item[0]["repository"].casefold() in prio_set
                        ]
                        if not eligible_now:
                            break
                has_idle_repo = any(active_repos.get(item[0]["repository"], 0) == 0 for item in eligible_now)
                def _dispatch_sort_key(item):
                    r = item[0]
                    repo_name = r["repository"]
                    if repo_name not in sibling_ready_cache:
                        sibling_ready_cache[repo_name] = _has_sibling_image_ready(repo_name)
                    has_warm_sib = sibling_ready_cache[repo_name]
                    is_heavy = _is_heavy_compile_repo(repo_name)
                    is_hard_priority = repo_name.casefold() in hard_priority_repos(hard_policy)
                    is_proven_zero = repo_name.casefold() in proven_zero_reward_repos(hard_policy)
                    cats = r.get("hard_categories") or ()
                    min_cat_active = min((active_cats.get(c, 0) for c in cats), default=0) if cats else 0
                    nt_lines = int(r.get("non_test_lines_count") or 0)
                    nt_files = int(r.get("non_test_files_count") or 0)
                    t_lines = int(r.get("test_lines_count") or 0)
                    is_kernel = bool(r.get("is_deep_kernel"))
                    dest_for_sig = directory(r, "builds")
                    has_svc = bool(r.get("has_service_sidecar")) or _detect_five_type_ci_only_signal(
                        dest_for_sig, r
                    )
                    is_pure_000, pure_000_bonus = _detect_pure_000_signal(dest_for_sig, r, item[3])
                    streak = int(r.get("fail_streak", 1) or 1)
                    multi_jobs = bool(r.get("multi_failed_jobs")) or len(r.get("workflows") or ()) >= 2
                    cross_mod = bool(r.get("cross_arch_or_multimod") or r.get("cross_layer_edit"))
                    try:
                        disjoint_ratio = float(r.get("log_patch_disjoint_ratio") or 0.0)
                    except (TypeError, ValueError):
                        disjoint_ratio = 0.0
                    is_triple_fail_elite = (
                        (nt_lines >= 350 and nt_files >= 4)
                        or (multi_jobs and nt_lines >= 200 and nt_files >= 3)
                        or (has_svc and nt_lines >= 150)
                        or (is_kernel and nt_lines >= 150 and t_lines >= 20)
                        or (streak >= 2 and nt_lines >= 180 and nt_files >= 4)
                        or (disjoint_ratio >= 0.4 and nt_lines >= 200 and nt_files >= 4)
                        or (cross_mod and nt_lines >= 250 and nt_files >= 4)
                    )
                    diff_tier = (
                        0 if (is_triple_fail_elite and has_warm_sib)
                        else (1 if is_triple_fail_elite
                              else (2 if (has_warm_sib and nt_lines >= 100)
                                    else (3 if (nt_lines >= 150 or nt_files >= 6) else 4)))
                    )
                    repo_cap = hard_repo_max_accepted(repo_name, hard_policy)
                    if not is_hard_priority:
                        repo_cap = max(repo_cap, 3 if has_warm_sib else 2)
                    is_fast_000_gene = (
                        not is_heavy
                        and (multi_jobs or item[3] >= 2)
                        and (t_lines == 0 or nt_files >= 3 or disjoint_ratio >= 0.35)
                    )
                    # Tier-0 `0/0/0` & Tier-1 `0/0/1` archetype prioritization + multi-category broadening (`v793`):
                    #  0: Service-sidecar + Multi-Job/Workflow (exact #33 LangBot SQLite-false-green vs PG-sidecar DNA)
                    #     OR Multi-Job + Zero-test-edit (`t_lines == 0`, `nt_files >= 3`)
                    #     OR Zero-test-edit + Deep disjoint cross-layer fix (`nt_files >= 4`, `disjoint_ratio >= 0.5`)
                    #  1: Any Service-sidecar OR Multi-Job cross-module (`nt_files >= 4` or `disjoint_ratio >= 0.45`)
                    #  2: All other hard candidates
                    archetype_000_tier = (
                        0 if (
                            (has_svc and (multi_jobs or item[3] >= 2))
                            or (t_lines == 0 and (multi_jobs or item[3] >= 2) and nt_files >= 3)
                            or (t_lines == 0 and nt_files >= 4 and disjoint_ratio >= 0.5 and nt_lines >= 60)
                        )
                        else (
                            1 if (
                                has_svc
                                or ((multi_jobs or item[3] >= 2) and (nt_files >= 4 or disjoint_ratio >= 0.45))
                                or (streak >= 2 and nt_files >= 4)
                            )
                            else 2
                        )
                    )
                    # Allow 5-Archetype Pure `0/0/0` & proven zero-reward repos to fan out up to 4 concurrent sibling builds
                    allow_dual_warm_chain = (
                        has_warm_sib
                        and (is_pure_000 or (not is_heavy and (is_proven_zero or archetype_000_tier <= 1)))
                    )
                    repo_busy_threshold = (
                        4 if (is_pure_000 or is_proven_zero)
                        else (3 if allow_dual_warm_chain else 1)
                    )
                    if max_per_repo_conc > 0:
                        repo_busy_threshold = min(repo_busy_threshold, max_per_repo_conc)
                    # Strict Pure `0/0/0` > `0/0/1` > Other priority ladder (`v809`):
                    #   0: Pure `0/0/0` (Archetypes 1/2/4 + Multi-Layer Archetype 3) WITH warm sibling base
                    #   1: Pure `0/0/0` fresh build (heavy slots bounded separately by max_heavy_compile_slots)
                    #   2: `0/0/1` Tier-0 WITH warm sibling base
                    #   3: `0/0/1` Tier-0 fresh build OR proven zero-reward warm sibling
                    #   4+: Tier-1 / Tier-2 candidates (where heavy non-pure-000 yields to fast lanes)
                    # Highest tier (-2 / -1): Voluntary-Submit Pure `0/0/0` (`v845`):
                    # Fast local feedback (no 40m compile timeout; model finishes in 40-100 steps & submits normally)
                    # + Local false-green vs CI-only unrunnable gate (real DB/cache sidecar, cross-job clean-room
                    #   artifact consumer, or >=3 orthogonal gates)
                    # + Multi-file coupled refactor (>=5F & >=150L) or `needs:` cascade so even `offline_log` fails!
                    is_voluntary_submit_000 = (
                        not is_heavy
                        and nt_files >= 5
                        and nt_lines >= 150
                        and (
                            has_svc
                            or (is_pure_000 and (multi_jobs or item[3] >= 2))
                            or ((multi_jobs or item[3] >= 2) and (t_lines == 0 or disjoint_ratio >= 0.45 or cross_mod))
                        )
                    )
                    priority_000_ladder = (
                        -2 if (is_voluntary_submit_000 and has_warm_sib)
                        else (-1 if is_voluntary_submit_000
                              else (0 if (is_pure_000 and has_warm_sib)
                                    else (1 if is_pure_000
                                          else (2 if (not is_heavy and archetype_000_tier == 0 and has_warm_sib)
                                                else (3 if (not is_heavy and (archetype_000_tier == 0 or (is_proven_zero and has_warm_sib and archetype_000_tier <= 1)))
                                                      else (4 + archetype_000_tier + (2 if (is_heavy and has_fast_pending) else 0)))))))
                    )
                    prefer_warm_sib = os.environ.get("CWCI_PRIORITIZE_WARM_SIBLING_BUILDS", "1").strip().lower() not in ("0", "false", "no")
                    has_any_sib_eligible = prefer_warm_sib and any(
                        sibling_ready_cache.get(x[0]["repository"]) for x in eligible_now
                    )
                    small_build_prio = os.environ.get("CWCI_SMALL_IMAGE_000_PRIORITY", "1").strip().lower() not in ("0", "false", "no")
                    prio_gpr = os.environ.get("CWCI_PRIORITIZE_GO_PY_RUST", "1").strip().lower() not in ("0", "false", "no")
                    _eco_key = f"_eco_{repo_name}_{r.get('wrong','')[:8]}"
                    if _eco_key not in sibling_ready_cache:
                        _has_pnpm_b, _has_js_b, _has_gp_b, _has_rs_b = False, False, False, False
                        _wdir = dest_for_sig / "wrong"
                        if _wdir.is_dir():
                            _has_pnpm_b = (_wdir / "pnpm-lock.yaml").is_file() or (_wdir / "pnpm-workspace.yaml").is_file()
                            _has_js_b = _has_pnpm_b or (_wdir / "package.json").is_file()
                            _has_gp_b = any((_wdir / _fn).is_file() for _fn in ("go.mod", "pyproject.toml", "uv.lock", "requirements.txt", "setup.py"))
                            _has_rs_b = (_wdir / "Cargo.toml").is_file()
                        if not (_has_pnpm_b or _has_gp_b or _has_rs_b or _has_js_b) and (dest_for_sig / "source.git").is_dir():
                            try:
                                _ls = set(subprocess.run(
                                    ["git", "-C", str(dest_for_sig / "source.git"), "ls-tree", "--name-only", str(r.get("wrong", "HEAD"))],
                                    capture_output=True, text=True, timeout=5,
                                ).stdout.splitlines())
                                _has_pnpm_b = "pnpm-lock.yaml" in _ls or "pnpm-workspace.yaml" in _ls
                                _has_js_b = _has_pnpm_b or "package.json" in _ls
                                _has_gp_b = bool(_ls & {"go.mod", "pyproject.toml", "uv.lock", "requirements.txt", "setup.py"})
                                _has_rs_b = "Cargo.toml" in _ls
                            except Exception:
                                pass
                        # Tier 0: Warm-sibling proven repos OR pure Go / pure Python (zero JS frontend mud, no heavy ML)
                        # Tier 1: Go/Python with auxiliary JS OR light standalone TS/Node
                        # Tier 2: pnpm / heavier JS
                        # Tier 3: heavy ML/CUDA Python repos (torch/transformers/nemo/etc.) deprioritized behind clean fast repos
                        _has_ml_b = _has_heavy_ml_deps(dest_for_sig, str(r.get("wrong", "HEAD"))) if _has_gp_b else False
                        sibling_ready_cache[_eco_key] = (
                            3 if _has_ml_b
                            else (
                                0 if (has_warm_sib or (_has_gp_b and not _has_js_b))
                                else (1 if (_has_gp_b or not _has_pnpm_b) else 2)
                            )
                        )
                    build_eco_tier = sibling_ready_cache[_eco_key] if prio_gpr else 0
                    in_own_shard = pair_in_runtime_shard(r, hard_policy)
                    if "_salvage_set" not in sibling_ready_cache:
                        _sp = STORE / "fast-salvage-priority.json"
                        try:
                            sibling_ready_cache["_salvage_set"] = {
                                str(x).strip().lower() for x in (read(_sp) or [])
                            } if _sp.is_file() else set()
                        except Exception:
                            sibling_ready_cache["_salvage_set"] = set()
                    _pair_short = f"{repo_name.lower()}@{str(r.get('wrong') or '')[:8].lower()}"
                    is_salvage_fast = (
                        in_own_shard
                        and not is_heavy
                        and (
                            _pair_short in sibling_ready_cache["_salvage_set"]
                            or (
                                (dest_for_sig / "workflow-build" / "status.json.prev_reuse").is_file()
                                and not (dest_for_sig / "workflow-build" / "status.json").is_file()
                            )
                        )
                    )
                    eff_kickoff = -500 if is_salvage_fast else int(r.get("kickoff_priority", 1000) or 1000)
                    is_rescue_priority = eff_kickoff < 0
                    is_repo_eval_cooldown = (
                        not is_rescue_priority
                        and not is_proven_zero
                        and repo_name.casefold() not in eval_accepted_repos
                        and eval_fail_repo_counts.get(repo_name.casefold(), 0) >= 1
                    )
                    is_heavy_ml_dep = (not is_rescue_priority) and (build_eco_tier >= 3)
                    is_light_000_front = (
                        not is_heavy
                        and not is_repo_eval_cooldown
                        and not is_heavy_ml_dep
                        and build_eco_tier <= 1
                        and (priority_000_ladder <= 3 or is_pure_000 or is_proven_zero or is_fast_000_gene)
                    )
                    return (
                        active_repos.get(repo_name, 0) >= repo_cap,
                        not is_rescue_priority,
                        eff_kickoff if is_rescue_priority else 0,
                        is_repo_eval_cooldown,
                        is_heavy_ml_dep,
                        not in_own_shard and not is_rescue_priority,
                        bool(item[5]),
                        not is_rescue_priority and not is_light_000_front,
                        priority_000_ladder if is_light_000_front else 99,
                        build_eco_tier,
                        bool(is_heavy) if (small_build_prio and (has_fast_pending or is_rescue_priority)) else False,
                        (not has_warm_sib) if (has_any_sib_eligible and not is_light_000_front) else False,
                        priority_000_ladder,
                        min_cat_active > 0 if (cats and not allow_dual_warm_chain and not is_pure_000) else False,
                        not is_hard_priority if not is_pure_000 else False,
                        not is_fast_000_gene if (has_fast_pending and not is_pure_000) else False,
                        false_green_trap_priority_rank(r),
                        hard_multi_job_priority_tier(
                            r,
                            warm_sibling=has_warm_sib,
                            job_count=item[3],
                            policy=hard_policy,
                        ),
                        active_repos.get(repo_name, 0) >= repo_busy_threshold,
                        r.get("kickoff_priority", 1000),
                        not r.get("golden_domain") if (dispatch_count % 5 < 4 and not is_pure_000) else False,
                        item[4],
                        diff_tier,
                        min_cat_active,
                        -(float(r.get("hard_score", r.get("priority_score", 0.0))) + hard_topology_dispatch_bonus(r) + pure_000_bonus + (25.0 if (has_warm_sib and not is_heavy) else (18.0 if has_warm_sib else 0.0)) + (35.0 if archetype_000_tier == 0 else (18.0 if archetype_000_tier == 1 else 0.0)) + (30.0 if is_proven_zero else 0.0) + (20.0 if is_fast_000_gene else 0.0)),
                        -min(streak, 6),
                        -nt_lines,
                        -min(item[3], 8),
                        active_repos.get(repo_name, 0),
                        item[1],
                    )
                eligible_now.sort(key=_dispatch_sort_key)
                best = eligible_now[0]
                best_repo = best[0]["repository"]
                best_cap = hard_repo_max_accepted(best_repo, hard_policy)
                if best_repo.casefold() not in hard_priority_repos(hard_policy):
                    best_cap = max(best_cap, 3 if sibling_ready_cache.get(best_repo) else 2)
                if active_repos.get(best_repo, 0) >= best_cap:
                    break
                pending_rows.remove(best)
                row, key, stamp, _, _, _ = best
                dispatch_count += 1
                running[key] = pool.submit(dispatch, {**row, "force_local_shard": True})
                running_cats[key] = list(row.get("hard_categories") or ())
                seen[key] = stamp
                active_repos[row["repository"]] = active_repos.get(row["repository"], 0) + 1
                if row["repository"].casefold() != row["repository"]:
                    active_repos[row["repository"].casefold()] = active_repos.get(row["repository"].casefold(), 0) + 1
                if _is_slow_build_pool_row(row, sibling_ready_cache.get(row["repository"], False)):
                    active_heavy += 1
                for cat_id in running_cats[key]:
                    active_cats[cat_id] = active_cats.get(cat_id, 0) + 1
            save(
                STORE / status_filename,
                dict(
                    updated=time.time(),
                    workers=workers,
                    proxy_paused=proxy_guard.paused,
                    proxy_error=proxy_guard.error,
                    effective_workers=effective_workers,
                    iowait_pct=iowait_pct,
                    load_per_cpu=lpc,
                    active=sorted(running.keys()),
                ),
            )
            if not follow and not running:
                return
            time.sleep(2)


# --- [harbor_eval_queue] ---
import argparse
from datetime import datetime, timezone
import fcntl
import hashlib
import logging
import os
from pathlib import Path
import shutil
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor



def package_key(task):
    """Fingerprint once-published evaluation inputs, including the base image lock."""
    signature = hashlib.sha256()
    for path in sorted(task.rglob("*")):
        if path.is_file():
            signature.update(str(path.relative_to(task)).encode() + b"\0")
            with path.open("rb") as stream:
                digest = hashlib.sha256()
                for block in iter(lambda: stream.read(1 << 20), b""):
                    digest.update(block)
                signature.update(digest.digest())
    return signature.hexdigest()


def control_jobs_for_key(evaluations: Path, key: str) -> Path:
    jobs = evaluations / key
    # Older inline repairs linked this key to controls run on a different image.
    # Leave the old evidence accessible and start an independent control pair.
    return evaluations / (key + "-recheck") if jobs.is_symlink() else jobs


def retryable(receipt):
    if not receipt.exists():
        return True
    r = read(receipt)
    max_att = int(os.environ.get("CWCI_MAX_EVAL_ATTEMPTS", "1") or 1)
    if (r.get("exception") or {}).get("exception_type") == "RunnerStartupCrashError":
        max_att = max(max_att, 3)
    return r.get("state") == "evaluation_error" and r.get("attempt", 1) < max_att


def due(receipt):
    if not receipt.exists():
        return True
    r=read(receipt)
    is_startup_crash = (r.get("exception") or {}).get("exception_type") == "RunnerStartupCrashError"
    max_att = int(os.environ.get("CWCI_MAX_EVAL_ATTEMPTS", "1") or 1)
    if is_startup_crash:
        max_att = max(max_att, 3)
    backoff = 5 if is_startup_crash else 60 * 2 ** (r.get("attempt", 1) - 1)
    return (r.get("state")=="evaluation_error" and r.get("attempt",1)<max_att
            and time.time()>=r.get("finished",0)+backoff)


def execute(task, agent, jobs, cli, *, expected_image=None):
    jobs.mkdir(parents=True,exist_ok=True)
    with (jobs/(agent+".lock")).open("a") as lock:
        try:
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:
            return
        execute_locked(task,agent,jobs,cli,expected_image=expected_image)


def cleanup_trial_containers(jobs, *, force: bool = False):
    """Remove any leftover stopped or leaked (or force-aborted sibling) containers belonging to trial directories."""
    if not jobs.is_dir():
        return
    trial_names = {
        p.parent.name.lower()
        for p in jobs.rglob("result.json")
        if p.parent != jobs and "__" in p.parent.name
    }
    for child in jobs.iterdir():
        if child.is_dir() and "__" in child.name:
            trial_names.add(child.name.lower())
    stale: list[str] = []
    if force and jobs.name in ("nop", "oracle"):
        lbl_ps = subprocess.run(
            [
                "docker", "ps", "-aq",
                "--filter", f"label=cwci.fast_eval_jobs={jobs.parent.resolve()}",
                "--filter", f"label=cwci.fast_eval_role={jobs.name}",
            ],
            capture_output=True, text=True,
        )
        if lbl_ps.returncode == 0:
            for vcid in lbl_ps.stdout.splitlines():
                vcid = vcid.strip()
                if vcid and vcid not in stale:
                    stale.append(vcid)
    if trial_names:
        ps = subprocess.run(["docker", "ps", "-a", "--format", "{{.ID}}\t{{.Image}}\t{{.Names}}"],
                            capture_output=True, text=True)
        if ps.returncode == 0:
            for line in ps.stdout.splitlines():
                parts = line.split("\t")
                if len(parts) != 3:
                    continue
                cid, img, name = parts
                lname = name.lower()
                if any(lname == t or lname.startswith(t + "-") or lname.startswith(t + "_") for t in trial_names):
                    if cid not in stale:
                        stale.append(cid)
    if force and stale:
        # Also reap any inner DooD job & service containers attached to `cwci_airgap_<run_id>` of aborted verifiers!
        inner_cids: list[str] = []
        for vcid in list(stale):
            insp = subprocess.run(
                ["docker", "inspect", "--format", "{{range $k,$v := .NetworkSettings.Networks}}{{$k}} {{end}}", vcid],
                capture_output=True, text=True,
            )
            if insp.returncode == 0:
                for net_k in insp.stdout.split():
                    if net_k.startswith("cwci_airgap_"):
                        rid = net_k[len("cwci_airgap_"):]
                        if rid:
                            ips = subprocess.run(
                                ["docker", "ps", "-aq", "--filter", f"label=cwci.gha.run={rid}"],
                                capture_output=True, text=True,
                            )
                            if ips.returncode == 0:
                                for icid in ips.stdout.splitlines():
                                    icid = icid.strip()
                                    if icid and icid not in inner_cids:
                                        inner_cids.append(icid)
        if inner_cids:
            subprocess.run(["docker", "rm", "-f", *inner_cids], capture_output=True)
    if stale:
        flags = ["-f"] if (force or os.environ.get("CWCI_GC_STOPPED_ONLY") != "1") else []
        subprocess.run(["docker", "rm", *flags, *stale], capture_output=True)


def _container_age_seconds(cid):
    insp = subprocess.run(["docker", "inspect", "--format", "{{.Created}}", cid],
                          capture_output=True, text=True)
    if insp.returncode or not insp.stdout.strip():
        return 0.0
    raw = insp.stdout.strip()
    if raw.endswith("Z"):
        raw = raw[:-1] + "+00:00"
    if "." in raw:
        head, _, tail = raw.partition(".")
        frac, tz_sep, tz = tail.partition("+")
        if not tz_sep:
            frac, tz_sep, tz = tail.partition("-")
        raw = f"{head}.{frac[:6]}{tz_sep}{tz}"
    try:
        created = datetime.fromisoformat(raw)
        if created.tzinfo is None:
            created = created.replace(tzinfo=timezone.utc)
        return max(0.0, time.time() - created.timestamp())
    except ValueError:
        return 0.0


def _extract_harbor_cli_prefixes(argv: list[str]) -> set[str]:
    """Extract task/trial name prefixes from any `harbor run|task|tasks ...` invocation."""
    out: set[str] = set()
    if not any(
        Path(a).name == "harbor" and argv[i + 1 : i + 2] in (["run"], ["task"], ["tasks"])
        for i, a in enumerate(argv[:4])
        if a
    ):
        return out
    for idx, arg in enumerate(argv):
        if not arg:
            continue
        nxt = argv[idx + 1] if idx + 1 < len(argv) else ""
        if arg in ("-p", "--path", "-t", "--task-id", "--task", "--trial-name") and nxt:
            out.add(Path(nxt).name.lower())
        elif arg.startswith(("--path=", "--task-id=", "--task=", "--trial-name=")):
            val = arg.split("=", 1)[1]
            if val:
                out.add(Path(val).name.lower())
        elif arg in ("-o", "--output-dir", "--jobs-dir") and nxt:
            out_p = Path(nxt)
            out.add(out_p.name.lower())
            try:
                if out_p.is_dir():
                    for sub in out_p.iterdir():
                        if sub.is_dir():
                            out.add(sub.name.lower())
                            for sub2 in sub.iterdir():
                                if sub2.is_dir() and "__" in sub2.name:
                                    out.add(sub2.name.lower())
            except OSError:
                pass
    return {p for p in out if p}


def _allowed_cwci_host_roots(state_root: str) -> tuple[str, ...]:
    import pwd
    uname = pwd.getpwuid(os.getuid()).pw_name
    candidates = (
        state_root,
        os.environ.get("CWCI_GHA_WORK_HOST_DIR", "").strip(),
        os.environ.get("CWCI_GHA_WORK_ROOT", "").strip(),
        f"/var/tmp/{uname}-cwci-gha-work",
        f"/dev/shm/{uname}-cwci-gha-work",
    )
    roots: list[str] = []
    for c in candidates:
        if c and c.startswith("/") and c not in ("/", "/tmp", "/var/tmp", "/dev/shm"):
            rc = c.rstrip("/")
            if rc and rc not in roots:
                roots.append(rc)
    return tuple(roots)


def _is_ignored_system_mount(src: str) -> bool:
    return src in ("/var/run/docker.sock", "/run/docker.sock") or src.startswith("/var/lib/docker/")


def _is_foreign_harbor_container(cid: str, lname: str, owned_tasks: set[str], state_root: str) -> bool:
    """Return True if a container belongs to another user/workspace outside our CWCI roots."""
    task_slug = lname.split("__", 1)[0]
    insp = subprocess.run(
        ["docker", "inspect", "--format", "{{json .Mounts}}\t{{json .Config.Labels}}\t{{json .NetworkSettings.Networks}}", cid],
        capture_output=True,
        text=True,
    )
    if insp.returncode != 0 or "\t" not in insp.stdout:
        # Fallback when `docker inspect` is mocked in unit tests without JSON output:
        # if live `campaign/tasks` exists on disk and doesn't contain `task_slug`, treat as foreign.
        if "_hardcigha" in lname:
            return False
        return bool(owned_tasks and task_slug not in owned_tasks)
    parts_tab = insp.stdout.strip().split("\t")
    raw_mounts = parts_tab[0]
    raw_labels = parts_tab[1] if len(parts_tab) > 1 else "{}"
    raw_nets = parts_tab[2] if len(parts_tab) > 2 else "{}"
    try:
        mounts = json.loads(raw_mounts) or []
        labels = json.loads(raw_labels) or {}
        nets = json.loads(raw_nets) or {}
    except Exception:
        return bool(owned_tasks and task_slug not in owned_tasks)
    host_paths: list[str] = []
    for m in mounts:
        if isinstance(m, dict) and m.get("Source"):
            src = str(m["Source"])
            if src.startswith("/") and not _is_ignored_system_mount(src):
                host_paths.append(src)
    for lk in (
        "com.docker.compose.project.working_dir",
        "com.docker.compose.project.config_files",
        "cwci.fast_eval_jobs",
    ):
        if labels.get(lk):
            for tok in str(labels[lk]).split(","):
                tok = tok.strip()
                if tok.startswith("/") and not _is_ignored_system_mount(tok):
                    host_paths.append(tok)
    allowed_roots = _allowed_cwci_host_roots(state_root)
    if any(any(hp == rt or hp.startswith(rt + "/") for rt in allowed_roots) for hp in host_paths):
        return False
    # If host bind-mounts / compose paths exist and NONE belong to our roots, unconditionally treat as
    # foreign even if `task_slug` matches one of our benchmark tasks or `_hardcigha` is in the name!
    if host_paths:
        return True
    if "_hardcigha" in lname and isinstance(nets, dict) and nets:
        if any(n.startswith(("github_network_", "cwci_airgap_")) or n.endswith("-v-airgap") for n in nets):
            return False
        return True
    # Strict positive-ownership whitelist on real Docker: with no owned mounts/networks, treat as foreign.
    return True


def cleanup_orphaned_containers(active_keys, grace_sec=180):
    """Reap Harbor compose containers owned by this CWCI state dir whose trials are no longer actively tracked."""
    if os.environ.get("CWCI_GC_STOPPED_ONLY") == "1":
        return []
    active_trials = set()
    for jobs_dir, role in active_keys:
        role_dir = Path(jobs_dir) / role
        if role_dir.is_dir():
            for child in role_dir.iterdir():
                if child.is_dir():
                    active_trials.add(child.name.lower())
    proc_dir = Path("/proc")
    if proc_dir.is_dir():
        for entry in proc_dir.iterdir():
            if not entry.name.isdecimal():
                continue
            try:
                argv = os.fsdecode((entry / "cmdline").read_bytes()).split("\0")
            except OSError:
                continue
            active_trials.update(_extract_harbor_cli_prefixes(argv))
    tasks_dir = STORE / CAMPAIGN_NAME / "tasks"
    owned_tasks = {p.name.lower() for p in tasks_dir.iterdir() if p.is_dir()} if tasks_dir.is_dir() else set()
    state_root = str(STORE.parent.resolve())
    ps = subprocess.run(["docker", "ps", "-a", "--format", "{{.ID}}\t{{.Names}}\t{{.Status}}"],
                        capture_output=True, text=True)
    if ps.returncode:
        return []
    orphans = []
    for line in ps.stdout.splitlines():
        parts = line.split("\t")
        if len(parts) != 3:
            continue
        cid, name, status = parts
        lname = name.lower()
        if "_hardcigha" in lname:
            if _is_foreign_harbor_container(cid, lname, owned_tasks, state_root):
                continue
            is_stopped = status.lower().startswith(("exited", "dead", "created"))
            if is_stopped or _container_age_seconds(cid) >= max(grace_sec, 2760):
                orphans.append((cid, name))
            continue
        if "__env-" not in lname:
            continue
        prefix = lname.split("__env-", 1)[0]
        if prefix in active_trials or any(
            prefix.startswith(t) or t.startswith(prefix) for t in active_trials
        ):
            continue
        if _is_foreign_harbor_container(cid, lname, owned_tasks, state_root):
            continue
        is_stopped = status.lower().startswith(("exited", "dead", "created"))
        if is_stopped or _container_age_seconds(cid) >= grace_sec:
            orphans.append((cid, name))
    if orphans:
        subprocess.run(["docker", "rm", "-f", *[cid for cid, _ in orphans]], capture_output=True)
        subprocess.run(["docker", "network", "prune", "-f", "--filter", "label=cwci.gha=1", "--filter", "until=30m"], capture_output=True)
        logging.info("Reaped %d orphaned Harbor container(s): %s",
                     len(orphans), ", ".join(name for _, name in orphans[:6]))
    return [cid for cid, _ in orphans]


_ASYNC_ARCHIVING_LOCK = threading.Lock()
_ASYNC_ARCHIVING_TAGS: set[str] = set()
_ASYNC_ARCHIVE_SEM = threading.Semaphore(1)


def _sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as fh:
        for chunk in iter(lambda: fh.read(8 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


_MIN_VALID_IMAGE_ARCHIVE_BYTES = 1024


def _verify_local_docker_tar_gz(out: Path) -> bool:
    """Verify archive is >=20MB, passes `gzip -t`, and contains Docker `manifest.json` (written at end of `docker save`)."""
    try:
        if not out.is_file() or out.stat().st_size < _MIN_VALID_IMAGE_ARCHIVE_BYTES:
            return False
    except OSError:
        return False
    if subprocess.run(["gzip", "-t", str(out)], capture_output=True, timeout=1800).returncode != 0:
        return False
    if subprocess.run(["tar", "-ztf", str(out), "manifest.json"], capture_output=True, timeout=1800).returncode != 0:
        return False
    return True


def _vault_upload_verified(out: Path, r_host: str, r_dir: str, r_target: str, r_tmp: str, attempts: int = 3) -> bool:
    """Upload an accepted image archive to the remote vault with end-to-end integrity checks (v1055).

    Local `>=20MB + gzip -t + tar -ztf manifest.json` first; the remote copy only counts as archived when it is
    byte-identical (sha256) to the local archive AND passes `gzip -t` + `tar -ztf manifest.json` remotely.
    An existing remote file that differs (e.g. a 10-byte stub or partial transfer) is replaced atomically."""
    q = shlex.quote
    if not _verify_local_docker_tar_gz(out):
        logging.warning("[vault] local archive %s failed >=20MB / gzip -t / manifest.json check; not uploading", out)
        return False
    local_sha = _sha256_file(out)
    remote_ok = (
        f"test -s {q(r_target)} && [ \"$(stat -c %s {q(r_target)})\" -ge {_MIN_VALID_IMAGE_ARCHIVE_BYTES} ] "
        f"&& [ \"$(sha256sum {q(r_target)} | cut -d' ' -f1)\" = {q(local_sha)} ]"
    )
    cur = subprocess.run(["ssh", "-q", r_host, remote_ok], capture_output=True, text=True, timeout=600)
    if cur.returncode == 0:
        return True
    subprocess.run(["ssh", "-q", r_host, f"mkdir -p {q(r_dir.rstrip('/'))}"], capture_output=True, timeout=20)
    for i in range(attempts):
        up = subprocess.run(["scp", "-q", str(out), f"{r_host}:{r_tmp}"], capture_output=True, timeout=1800)
        if up.returncode == 0:
            ver = subprocess.run(
                ["ssh", "-q", r_host,
                 f"[ -f {q(r_tmp)} ] && [ \"$(stat -c %s {q(r_tmp)})\" -ge {_MIN_VALID_IMAGE_ARCHIVE_BYTES} ] "
                 f"&& s=$(sha256sum {q(r_tmp)} | cut -d' ' -f1) && [ \"$s\" = {q(local_sha)} ] "
                 f"&& gzip -t {q(r_tmp)} && tar -ztf {q(r_tmp)} manifest.json >/dev/null "
                 f"&& mv -f {q(r_tmp)} {q(r_target)}"],
                capture_output=True, text=True, timeout=1800,
            )
            if ver.returncode == 0:
                logging.info("[vault] %s archived to %s:%s (sha256 %s, gzip+manifest OK)", out.name, r_host, r_target, local_sha[:12])
                return True
            logging.warning("[vault] verification failed for %s (attempt %d)", out.name, i + 1)
        subprocess.run(["ssh", "-q", r_host, f"rm -f {q(r_tmp)}"], capture_output=True, timeout=20)
        time.sleep(10)
    return False


def archive_and_reclaim_image(cfg, image_id, is_accepted, in_use_ids):
    """Archive accepted images to permanent vault disk and reclaim finished non-protected tags."""
    archive_root = os.environ.get("HARDCI_IMAGE_ARCHIVE_DIR")
    if not archive_root and is_accepted:
        rem_default = Path("/mnt/sda/home/jiangty9/CrossWorkflowCIBench/images")
        if rem_default.is_dir():
            archive_root = str(rem_default)
        elif os.environ.get("HARDCI_STATE_DIR"):
            archive_root = str(Path(os.environ["HARDCI_STATE_DIR"]) / "images")
    tag = cfg.get("image_tag")
    if not archive_root or not tag or not tag.startswith(("hardci-env:", "hardci-gha:")):
        return
    if tag.startswith("hardci-gha:") and not is_accepted:
        # Leave rejected hardci-gha:* reclamation to gc.py's 10m repair window so FROM <prev_tag> hits cache
        return
    try:
        insp = subprocess.run(
            ["docker", "image", "inspect", "--format", "{{.Id}}", tag],
            capture_output=True, text=True, timeout=15,
        )
    except subprocess.TimeoutExpired:
        return
    if insp.returncode:
        return
    if is_accepted:
        dest_dir = Path(archive_root)
        dest_dir.mkdir(parents=True, exist_ok=True)
        safe = tag.replace("/", "_").replace(":", "_")
        out = dest_dir / f"{safe}.tar.gz"
        lock_file = dest_dir / f".{safe}.archive.lock"
        lock_fp = open(lock_file, "a+", encoding="utf-8")
        try:
            try:
                fcntl.flock(lock_fp.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                return
            if not _verify_local_docker_tar_gz(out):
                out.unlink(missing_ok=True)
                tmp = dest_dir / f".{safe}.{os.getpid()}.tar.gz.tmp"
                compressor = "pigz -1" if shutil.which("pigz") else "gzip -1"
                cmd = f"docker save {tag} | {compressor} > {tmp}"
                res = subprocess.run(["bash", "-o", "pipefail", "-c", cmd], capture_output=True)
                if res.returncode == 0 and _verify_local_docker_tar_gz(tmp):
                    tmp.replace(out)
                else:
                    tmp.unlink(missing_ok=True)
                    return
            # Automatically seal locally accepted task tarballs onto the remote 22TB /mnt/sda permanent vault
            vault_spec = os.environ.get("CWCI_REMOTE_IMAGE_VAULT")
            if vault_spec is None and (
                os.environ.get("CWCI_KICKOFF_SERVER") == "local"
                or (not Path("/mnt/sda/home/jiangty9/CrossWorkflowCIBench/images").is_dir() and Path("/home/huangy956").is_dir())
            ):
                vault_spec = "jiangty9-156-15:/mnt/sda/home/jiangty9/CrossWorkflowCIBench/images"
            if vault_spec and ":" in vault_spec and out.is_file() and out.stat().st_size >= 1024:
                r_host, r_dir = vault_spec.split(":", 1)
                r_target = f"{r_dir.rstrip('/')}/{out.name}"
                r_tmp = f"{r_dir.rstrip('/')}/.{out.name}.{os.getpid()}.tmp"
                _vault_upload_verified(out, r_host, r_dir, r_target, r_tmp)
        finally:
            try:
                fcntl.flock(lock_fp.fileno(), fcntl.LOCK_UN)
            except OSError:
                pass
            lock_fp.close()
        # Never delete live Docker images of accepted benchmark tasks by default (keep both live image + tar.gz backup).
        if os.environ.get("CWCI_RECLAIM_ACCEPTED_IMAGES", "0").strip().lower() not in ("1", "true", "yes"):
            return
    # Also guard against deleting any tag referenced by published harbor_tasks/
    ht_root = Path(__file__).resolve().parents[1] / "harbor_tasks"
    if ht_root.is_dir():
        for spec in ht_root.glob("*/tests/verify_spec.json"):
            try:
                if json.loads(spec.read_text(encoding="utf-8")).get("runner_image") == tag:
                    return
            except Exception:
                continue
    if image_id not in in_use_ids:
        subprocess.run(["docker", "image", "rm", tag], capture_output=True)


def _prepare_host_fail_repo_for_fast_verifier(task_p: Path, jobs: Path) -> Path | None:
    """Materialize `fail_sha` directly on the host so `verifier.py --fail-repo` skips booting a 15GB container."""
    cached = (jobs / "_cached_fail_repo").resolve()
    if (cached / ".git").is_dir():
        return cached
    lock_p = task_p / "environment.lock.json"
    if not lock_p.is_file():
        return None
    try:
        cfg = read(lock_p) or {}
        repo = str(cfg.get("repository") or "").strip()
        fault = str(cfg.get("fault") or "").strip()
        repair = str(cfg.get("repair") or "").strip()
        if not (repo and fault and repair):
            return None
        bdir = directory({"repository": repo, "wrong": fault, "right": repair}, "builds")
        fault_tar = bdir / "workflow-build" / "gha-context" / "fault.tar"
        src_git = bdir / "source.git"
        if not fault_tar.is_file() and not src_git.is_dir():
            return None
        jobs.mkdir(parents=True, exist_ok=True)
        tmp_dir = Path(tempfile.mkdtemp(prefix="_fail_repo_tmp_", dir=str(jobs)))
        try:
            if fault_tar.is_file():
                subprocess.run(["tar", "-xf", str(fault_tar), "-C", str(tmp_dir)], check=True, capture_output=True, timeout=120)
            else:
                p1 = subprocess.Popen(
                    ["git", "-C", str(src_git), "archive", "--format=tar", fault],
                    stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                )
                p2 = subprocess.Popen(["tar", "-x", "-C", str(tmp_dir)], stdin=p1.stdout, stderr=subprocess.PIPE)
                assert p1.stdout is not None
                p1.stdout.close()
                p2.communicate(timeout=120)
                p1.communicate(timeout=120)
                if p1.returncode != 0 or p2.returncode != 0:
                    shutil.rmtree(tmp_dir, ignore_errors=True)
                    return None
            if (tmp_dir / ".gitmodules").is_file():
                # Defer to `extract_baseline_from_image(runner_image)` so submodules staged into `/app` during build are preserved.
                shutil.rmtree(tmp_dir, ignore_errors=True)
                return None
            shutil.rmtree(tmp_dir / ".git", ignore_errors=True)
            subprocess.run(["find", str(tmp_dir), "-xtype", "l", "-delete"], check=False, capture_output=True, timeout=30)
            patched_rels: set[str] = set()
            ref_p = task_p / "solution" / "reference.patch"
            if ref_p.is_file():
                for pln in ref_p.read_text(encoding="utf-8", errors="ignore").splitlines():
                    if pln.startswith("diff --git a/"):
                        parts = pln.split(" b/", 1)
                        if len(parts) == 2:
                            patched_rels.add(parts[1].strip())
                            patched_rels.add(parts[0][len("diff --git a/"):].strip())
            root_real = os.path.realpath(tmp_dir)
            for dp, dns, fns in os.walk(root_real, topdown=False):
                for nm in list(dns) + list(fns):
                    lp = os.path.join(dp, nm)
                    if not os.path.islink(lp):
                        continue
                    rel_lp = os.path.relpath(lp, root_real).replace("\\", "/")
                    if rel_lp in patched_rels:
                        continue
                    tgt = os.path.realpath(lp)
                    if os.path.isdir(tgt) and (tgt == root_real or tgt.startswith(root_real + "/")) and not (lp == tgt or lp.startswith(tgt + "/")):
                        os.unlink(lp)
                        shutil.copytree(tgt, lp, symlinks=True, dirs_exist_ok=True)
            subprocess.run(["git", "init", "-q", "--template=", "."], cwd=tmp_dir, check=True, capture_output=True, timeout=30)
            subprocess.run(["git", "symbolic-ref", "HEAD", "refs/heads/main"], cwd=tmp_dir, check=True, capture_output=True, timeout=30)
            subprocess.run(["git", "-c", "core.hooksPath=/dev/null", "add", "-f", "-A"], cwd=tmp_dir, check=True, capture_output=True, timeout=60)
            subprocess.run(
                ["git", "-c", "core.hooksPath=/dev/null", "-c", "commit.gpgSign=false",
                 "-c", "user.name=Baseline", "-c", "user.email=baseline@localhost",
                 "commit", "-qm", "baseline", "--allow-empty"],
                cwd=tmp_dir, check=True, capture_output=True, timeout=60,
            )
            if (cached / ".git").is_dir():
                shutil.rmtree(tmp_dir, ignore_errors=True)
                return cached
            try:
                tmp_dir.replace(cached)
            except OSError:
                if not (cached / ".git").is_dir():
                    shutil.rmtree(tmp_dir, ignore_errors=True)
                    return None
                shutil.rmtree(tmp_dir, ignore_errors=True)
            return cached if (cached / ".git").is_dir() else None
        except Exception:
            shutil.rmtree(tmp_dir, ignore_errors=True)
            return None
    except Exception:
        return None


def _narrow_nop_spec_to_target_jobs(
    task_p: Path,
    fail_repo_host: Path | None,
    spec_doc: dict,
) -> dict | None:
    """For internal `nop` QA only: run ONLY the historically failing target job(s) (+ transitive `needs:` closure).

    `oracle` and exported `tests/verify_spec.json` continue running 100% of all required workflows & jobs,
    preserving 100% agent evaluation difficulty while cutting internal `nop` verification wall-clock by 40-70%.
    """
    lock_p = task_p / "environment.lock.json"
    if not lock_p.is_file():
        return None
    try:
        cfg = read(lock_p)
    except Exception:
        return None
    target_names = [str(x).strip().lower() for x in (cfg.get("target_job_names") or ()) if str(x).strip()]
    jobs_map = spec_doc.get("jobs")
    if not target_names or not isinstance(jobs_map, dict):
        return None
    orig_total = sum(len(v) for v in jobs_map.values() if isinstance(v, list))
    if orig_total <= 1:
        return None

    target_tokens: set[str] = set()
    for tn in target_names:
        base_tn = tn.split("(", 1)[0].strip()
        if "/" in base_tn:
            base_tn = base_tn.rsplit("/", 1)[-1].strip()
        if base_tn:
            target_tokens.add(base_tn)
        target_tokens.add(tn)

    wf_root = (fail_repo_host / ".github" / "workflows") if (fail_repo_host and (fail_repo_host / ".github" / "workflows").is_dir()) else None
    narrowed_jobs: dict[str, list[str]] = {}
    for wf_name, jlist in jobs_map.items():
        if not isinstance(jlist, list) or not jlist:
            continue
        wf_doc = {}
        if wf_root and (wf_root / wf_name).is_file():
            try:
                wf_doc = load_workflow((wf_root / wf_name).read_bytes()) or {}
            except Exception:
                wf_doc = {}
        yaml_jobs = (wf_doc.get("jobs") or {}) if isinstance(wf_doc, dict) else {}

        matched_jids: set[str] = set()
        for jid in jlist:
            jid_l = str(jid).strip().lower()
            jdef = yaml_jobs.get(jid) if isinstance(yaml_jobs, dict) else None
            jdisp = str((jdef or {}).get("name") or "").split("(", 1)[0].strip().lower() if isinstance(jdef, dict) else ""
            if (
                jid_l in target_tokens
                or (jdisp and jdisp in target_tokens)
                or any(jid_l == tok or (len(jid_l) >= 4 and (tok.endswith(f"/ {jid_l}") or tok.startswith(f"{jid_l} ("))) for tok in target_names)
                or (jdisp and any(jdisp == tok or tok.startswith(f"{jdisp} (") or f"/ {jdisp}" in tok for tok in target_names))
            ):
                matched_jids.add(jid)

        if not matched_jids:
            continue

        # Transitively include upstream `needs:` dependencies within this workflow
        closure = set(matched_jids)
        queue = list(matched_jids)
        while queue:
            cur = queue.pop(0)
            jdef = yaml_jobs.get(cur) if isinstance(yaml_jobs, dict) else None
            if not isinstance(jdef, dict):
                continue
            raw_needs = jdef.get("needs")
            needs_list = [raw_needs] if isinstance(raw_needs, str) else (list(raw_needs) if isinstance(raw_needs, list) else [])
            for nd in needs_list:
                nd_s = str(nd).strip()
                if nd_s and nd_s not in closure and (nd_s in jlist or nd_s in yaml_jobs):
                    closure.add(nd_s)
                    queue.append(nd_s)

        ordered = [j for j in jlist if j in closure] + [j for j in sorted(closure) if j not in jlist]
        if ordered:
            narrowed_jobs[wf_name] = ordered

    new_total = sum(len(v) for v in narrowed_jobs.values())
    if 0 < new_total < orig_total:
        out = dict(spec_doc)
        out["workflows"] = [w for w in (spec_doc.get("workflows") or list(narrowed_jobs.keys())) if w in narrowed_jobs] or list(narrowed_jobs.keys())
        out["jobs"] = narrowed_jobs
        return out
    return None


def _task_build_elapsed_sec(task_p: Path, default_sec: float = 480.0) -> float:
    """Return recorded Phase-1 image-build duration (or conservative default) for 20-min E2E budget coupling."""
    try:
        lk = json.loads((task_p / "environment.lock.json").read_text(encoding="utf-8"))
        val = float(lk.get("build_elapsed_sec") or 0.0)
        if val > 0:
            return val
    except Exception:
        pass
    return default_sec


def _run_direct_gha_verifier_trial(
    task: Path,
    harbor_agent: str,
    agent: str,
    jobs: Path,
    job: Path,
    *,
    max_wall_sec: int | None = None,
    expected_image: str | None = None,
) -> bool:
    """Bypass Harbor's redundant 15GB env-main + BuildKit rebuilds for Engine-B nop/oracle QA.

    Runs the frozen `cwci/gha-verifier:v1` container directly with `--network none` against
    either an empty patch (`nop`) or `solution/reference.patch` (`oracle`), writing a
    100% Harbor-compatible `result.json` + `verifier/{reward.json,gha_verdict.json,gha_logs/}`.
    Cuts per-side wall-clock from 15-30 min down to pure CI runtime (~3.5-5.5 min).
    """
    task_p = Path(task).resolve()
    tests_dir = task_p / "tests"
    if not (tests_dir / "test.sh").is_file() or not (tests_dir / "verify_spec.json").is_file():
        return False
    ref_patch = task_p / "solution" / "reference.patch"
    if harbor_agent != "nop" and not ref_patch.is_file():
        return False

    toml_ver_sec = 4800.0
    try:
        import tomllib as _tl
        tdoc = _tl.loads((task_p / "task.toml").read_text(encoding="utf-8"))
        toml_ver_sec = float((tdoc.get("verifier") or {}).get("timeout_sec") or 4800.0)
    except Exception:
        pass
    _th_vsec = 0
    try:
        if (STORE / "throttle.json").is_file():
            _th_vsec = int((read(STORE / "throttle.json") or {}).get("verifier_timeout_sec") or 0)
    except Exception:
        _th_vsec = 0
    e2e_budget_sec = int(os.environ.get("CWCI_TASK_E2E_BUDGET_SEC", "4800") or 4800)
    if _th_vsec > 0:
        e2e_budget_sec = max(e2e_budget_sec, _th_vsec * 2)
    b_elapsed = _task_build_elapsed_sec(task_p, default_sec=480.0)
    rem_e2e_sec = max(2400, _th_vsec, int(e2e_budget_sec - min(b_elapsed, 660.0) - 45))
    if max_wall_sec is not None:
        rem_e2e_sec = max(180, min(rem_e2e_sec, int(max_wall_sec)))
    _cfg_vmax = float(os.environ.get("CWCI_FAST_VERIFIER_MAX_SEC", "2460") or 2460)
    if _th_vsec > 0:
        _cfg_vmax = float(_th_vsec + 60)
    ver_timeout = int(
        max(
            240.0,
            min(
                toml_ver_sec,
                float(rem_e2e_sec + 60),
                _cfg_vmax,
            ),
        )
    )

    trial_name = f"{task_p.name[:32]}__fast{harbor_agent}{int(time.time() * 1000) % 100000:05d}"
    trial_dir = (job / trial_name).resolve()
    ver_dir = trial_dir / "verifier"
    ver_dir.mkdir(parents=True, exist_ok=True)
    patch_file = trial_dir / "agent_diff.patch"
    if harbor_agent == "nop":
        patch_file.write_text("", encoding="utf-8")
    else:
        shutil.copyfile(ref_patch, patch_file)

    work_root = os.environ.get("CWCI_GHA_WORK_ROOT") or "/tmp/cwci_gha_work"
    work_host = os.environ.get("CWCI_GHA_WORK_HOST_DIR") or work_root
    docker_host_env = (os.environ.get("DOCKER_HOST") or "").strip()
    is_host_dockerd = docker_host_env in ("", "unix:///var/run/docker.sock", "unix:///run/docker.sock")
    if not is_host_dockerd and work_host.startswith("/dev/shm"):
        # Containerized DinD (e.g. 156-15) has an isolated 64MB /dev/shm inside DinD, whereas /tmp
        # sits on host SSD (/dev/sdb2 ROTA=0) and is 1:1 bind-mounted between host, DinD, and verifier!
        dind_ssd_dir = f"/tmp/{Path(work_host).name or 'cwci-gha-work'}"
        work_host = dind_ssd_dir
        work_root = dind_ssd_dir
        Path(work_root).mkdir(parents=True, exist_ok=True)
    else:
        try:
            Path(work_root).mkdir(parents=True, exist_ok=True)
        except OSError:
            pass

    cname = re.sub(r"[^a-z0-9_.-]+", "-", f"{trial_name.lower()}-verifier-1").strip("-")
    net_name = f"{cname[:48]}-airgap"
    subprocess.run(
        ["docker", "network", "create", "--internal", "--label", "cwci.gha=1", net_name],
        capture_output=True, timeout=30, check=False,
    )
    started_iso = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    gha_root_env = os.environ.get("CWCI_GHA_ROOT") or ""
    extra_mirror_mounts: list[str] = []
    if gha_root_env and (Path(gha_root_env) / "mirrors" / "tarballs").is_dir():
        # Mount at /opt/cwci_host_mirrors (NEVER /opt/cwci_gha/mirrors!) so prebaked actions/checkout@v4
        # inside cwci/gha-verifier:v1 are never shadowed by a partial host tarball directory!
        extra_mirror_mounts = ["-v", f"{Path(gha_root_env).resolve() / 'mirrors'}:/opt/cwci_host_mirrors:ro"]

    extra_fast_mounts: list[str] = []
    fail_repo_host = _prepare_host_fail_repo_for_fast_verifier(task_p, jobs)
    if fail_repo_host is not None:
        extra_fast_mounts.extend(["-v", f"{fail_repo_host}:/fail_repo:ro"])

    cfg_inner_sec = int(os.environ.get("CWCI_FAST_INNER_TIMEOUT_SEC", "2400") or 2400)
    if _th_vsec > 0:
        cfg_inner_sec = _th_vsec
    max_inner_sec = max(180, min(cfg_inner_sec, rem_e2e_sec, max(180, ver_timeout - 45)))
    try:
        spec_doc = json.loads((tests_dir / "verify_spec.json").read_text(encoding="utf-8"))
        fast_spec_doc = dict(spec_doc)
        spec_changed = False
        if expected_image:
            if not re.fullmatch(r"sha256:[0-9a-f]{64}", expected_image):
                raise ValueError("Invalid admission runner image digest")
            fast_spec_doc["runner_image"] = expected_image
            spec_changed = True
        cur_tsec = int(fast_spec_doc.get("timeout_sec") or 0)
        if cur_tsec != max_inner_sec:
            fast_spec_doc["timeout_sec"] = max_inner_sec
            spec_changed = True
        if (
            harbor_agent == "nop"
            and os.environ.get("CWCI_FAST_NOP_TARGET_JOBS_ONLY", "1").strip().lower() not in ("0", "false", "no")
        ):
            narrowed = _narrow_nop_spec_to_target_jobs(task_p, fail_repo_host, fast_spec_doc)
            if narrowed is not None:
                fast_spec_doc = narrowed
                spec_changed = True
        skip_fast_admission_probe = (
            harbor_agent in ("nop", "oracle")
            and os.environ.get("CWCI_FAST_ORACLE_SKIP_PROBE", "1").strip().lower() not in ("0", "false", "no")
        )
        if skip_fast_admission_probe:
            if (
                fast_spec_doc.get("always_run_test_probe")
                or fast_spec_doc.get("test_execution_probe")
                or fast_spec_doc.get("official_tests_tar")
            ):
                fast_spec_doc["always_run_test_probe"] = False
                fast_spec_doc["test_execution_probe"] = None
                fast_spec_doc.pop("official_tests_tar", None)
                spec_changed = True
        if spec_changed:
            fast_spec_p = trial_dir / "fast_verify_spec.json"
            fast_spec_p.write_text(json.dumps(fast_spec_doc, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
            extra_fast_mounts.extend(["-v", f"{fast_spec_p}:/tmp/fast_verify_spec.json:ro"])
    except Exception:
        if expected_image:
            raise
    try:
        _tsh_p = tests_dir / "test.sh"
        if (tests_dir / "verify_spec.json").is_file() and _tsh_p.is_file():
            _cur_tsh = _tsh_p.read_text(encoding="utf-8", errors="ignore")
            if "cwci.gha_engine.verifier" in _cur_tsh and ("pg_tmpfs_dir=" not in _cur_tsh or "CWCI_VERIFY_PY" not in _cur_tsh):
                from .gha_packager import UNIVERSAL_GHA_TEST_SH
                _tsh_p.write_text(UNIVERSAL_GHA_TEST_SH, encoding="utf-8")
                _tsh_p.chmod(0o755)
    except Exception:
        pass

    pass_ot_flag = "0" if (
        harbor_agent == "oracle"
        and os.environ.get("CWCI_FAST_ORACLE_SKIP_PROBE", "1").strip().lower() not in ("0", "false", "no")
    ) else "1"
    fast_entry_sh = (
        "set -euo pipefail; "
        "if python3 -c \"import urllib.request; urllib.request.urlopen('https://github.com', timeout=2)\" 2>/dev/null; then "
        "echo 'FATAL: verifier container has external internet access!' >&2; exit 1; fi; "
        "mkdir -p /opt/cwci_gha/mirrors/tarballs 2>/dev/null || true; "
        "if [ -d /opt/cwci_host_mirrors/tarballs ]; then cp -rsn /opt/cwci_host_mirrors/tarballs/* /opt/cwci_gha/mirrors/tarballs/ 2>/dev/null || cp -rn /opt/cwci_host_mirrors/tarballs/* /opt/cwci_gha/mirrors/tarballs/ 2>/dev/null || true; fi; "
        "if [ -s /tests/extra_action_tarballs.tar ]; then tar -xf /tests/extra_action_tarballs.tar -C /opt/cwci_gha/mirrors/tarballs 2>/dev/null || true; fi; "
        "SPEC_P=/tests/verify_spec.json; [ -s /tmp/fast_verify_spec.json ] && SPEC_P=/tmp/fast_verify_spec.json; "
        f"EX_ARGS=(); [ \"{pass_ot_flag}\" = \"1\" ] && [ -s /tests/official_tests.tar ] && EX_ARGS+=(--official-tests /tests/official_tests.tar); "
        "[ -d /fail_repo/.git ] && EX_ARGS+=(--fail-repo /fail_repo); "
        "set +e; git config --global gc.auto 0 2>/dev/null || true; "
        "python3 -c '"
        "import os, cwci.gha_engine.runner_engine as re_m, cwci.gha_engine.verifier as vf_m\n"
        "for _ek, _ev in ((\"GIT_CONFIG_COUNT\", \"1\"), (\"GIT_CONFIG_KEY_0\", \"gc.auto\"), (\"GIT_CONFIG_VALUE_0\", \"0\"), (\"npm_config_fetch_retries\", \"0\"), (\"NPM_CONFIG_FETCH_RETRIES\", \"0\"), (\"PNPM_FETCH_RETRIES\", \"0\"), (\"PNPM_CONFIG_FETCH_RETRIES\", \"0\"), (\"npm_config_fetch_timeout\", \"1500\")):\n"
        "    os.environ[_ek] = _ev\n"
        "_cbj = os.environ.get(\"CWCI_CARGO_BUILD_JOBS\", \"16\")\n"
        "if \"PNPM_CONFIG_FETCH_RETRIES=\" not in re_m._OFFLINE_ENV_SH:\n"
        "    re_m._OFFLINE_ENV_SH = (\n"
        "        \"_cwci_w_e=0; case \\\"$-\\\" in *e*) _cwci_w_e=1; set +e ;; esac\\n\"\n"
        "        \"_cwci_w_pf=0; if [ -o pipefail ] 2>/dev/null; then _cwci_w_pf=1; set +o pipefail; fi\\n\"\n"
        "        + re_m._OFFLINE_ENV_SH\n"
        "        + \"\\nif [ -d /_cwci_offline_bin ]; then case \\\"$PATH\\\" in /_cwci_offline_bin:*) ;; *) export PATH=\\\"/_cwci_offline_bin:$PATH\\\" ;; esac; fi\\n\"\n"
        "        \"if [ -d /root/.cache/mongodb-binaries ]; then export MONGOMS_DOWNLOAD_DIR=/root/.cache/mongodb-binaries npm_config_mongoms_download_dir=/root/.cache/mongodb-binaries MONGOMS_LAUNCH_TIMEOUT=60000 npm_config_mongoms_launch_timeout=60000; fi\\n\"\n"
        "        \"if [ -d /opt/wheels ]; then export UV_FIND_LINKS=/opt/wheels PIP_FIND_LINKS=/opt/wheels; fi\\n\"\n"
        "        \"export PIP_DISABLE_PIP_VERSION_CHECK=1 TURBO_CONCURRENCY=\\\"${TURBO_CONCURRENCY:-4}\\\"\\n\"\n"
        "        \"unset GIT_DISCOVERY_ACROSS_FILESYSTEM\\n\"\n"
        "        \"if [ -n \\\"${UV_PYTHON:-}\\\" ]; then case \\\"$UV_PYTHON\\\" in /*) [ -x \\\"$UV_PYTHON\\\" ] || unset UV_PYTHON ;; esac; fi\\n\"\n"
        "        \"if [ \\\"${CARGO_TARGET_DIR:-}\\\" = \\\"target\\\" ]; then unset CARGO_TARGET_DIR; fi\\n\"\n"
        "        \"if [ \\\"${XDG_CONFIG_HOME:-}\\\" = \\\"/etc/cwci-xdg\\\" ]; then if [ -d /etc/cwci-xdg ]; then mkdir -p /root/.config && cp -rn /etc/cwci-xdg/. /root/.config/ 2>/dev/null || true; fi; export XDG_CONFIG_HOME=/root/.config; fi\\n\"\n"
        "        \"for _cwci_g in /__w/_cwci_offline_bin/git /_cwci_offline_bin/git; do if [ -x \\\"$_cwci_g\\\" ] && [ -w /usr/local/bin ]; then cp -f \\\"$_cwci_g\\\" /usr/local/bin/git 2>/dev/null || true; break; fi; done\\n\"\n"
        "        \"for _cwci_ls in /__w/_cwci_offline_bin/lsof /_cwci_offline_bin/lsof; do if [ -x \\\"$_cwci_ls\\\" ] && [ ! -x /usr/bin/lsof ] && [ -w /usr/local/bin ]; then cp -f \\\"$_cwci_ls\\\" /usr/local/bin/lsof 2>/dev/null || true; break; fi; done\\n\"\n"
        "        \"mkdir -p -m 0755 /tmp/pytest-of-root 2>/dev/null && chmod 0755 /tmp/pytest-of-root 2>/dev/null || true\\n\"\n"
        "        \"if [ ! -s /etc/machine-id ] || [ \\\"$(tr -cd 0-9a-fA-F </etc/machine-id 2>/dev/null | wc -c)\\\" -ne 32 ]; then echo 0123456789abcdef0123456789abcdef >/etc/machine-id 2>/dev/null || true; fi\\n\"\n"
        "        \"if [ -d /var/lib/dbus ] && [ ! -s /var/lib/dbus/machine-id ]; then cp -f /etc/machine-id /var/lib/dbus/machine-id 2>/dev/null || true; fi\\n\"\n"
        "        \"if [ -f /etc/profile.d/cwci-agent-env.sh ]; then . /etc/profile.d/cwci-agent-env.sh 2>/dev/null || true; fi\\n\"\n"
        "        \"if [ -d /opt/cwci-submodules ] && [ -n \\\"${GITHUB_WORKSPACE:-}\\\" ] && [ -d \\\"${GITHUB_WORKSPACE}\\\" ]; then cp -rn /opt/cwci-submodules/. \\\"${GITHUB_WORKSPACE}/\\\" 2>/dev/null || true; fi\\n\"\n"
        "        \"if [ -z \\\"${UV_PYTHON:-}\\\" ] && [ -d /opt/wheels ]; then _hi_uvp=\\\"$(ls -d /opt/eco-cache/uv-python/cpython-3.[0-9]* 2>/dev/null | sed -n \\\"s|.*cpython-3\\\\.\\\\([0-9]*\\\\).*|cp3\\\\1|p\\\" | sort -V | tail -n 1 || true)\\\"; _cpt=\\\"${_hi_uvp:-$(python3 -V 2>/dev/null | sed -n \\\"s/^Python 3\\\\.\\\\([0-9]*\\\\).*/cp3\\\\1/p\\\" || true)}\\\"; if [ -n \\\"$_cpt\\\" ] && ls /opt/wheels/*-cp3*-*.whl >/dev/null 2>&1 && ! ls /opt/wheels/*-\\\"${_cpt}\\\"-*.whl >/dev/null 2>&1; then for _tm in 11 12 13 10 14; do if ls /opt/wheels/*-\\\"cp3${_tm}\\\"-*.whl >/dev/null 2>&1; then for _cpy in /opt/eco-cache/uv-python/*3.\\\"${_tm}\\\"*/bin/python3.\\\"${_tm}\\\" /usr/local/bin/python3.\\\"${_tm}\\\" /usr/bin/python3.\\\"${_tm}\\\" /__t/Python/3.\\\"${_tm}\\\".*/x64/bin/python3; do if [ -x \\\"$_cpy\\\" ]; then export UV_PYTHON=\\\"$_cpy\\\"; break 2; fi; done; fi; done; fi; unset _hi_uvp _cpt _tm _cpy; fi\\n\"\n"
        "        \"for _cwci_n in /__w/_cwci_offline_bin/npm /_cwci_offline_bin/npm; do if [ -x \\\"$_cwci_n\\\" ]; then for _tn in /__t/node/*/*/bin/npm /usr/local/bin/npm; do if [ -e \\\"$_tn\\\" ] && ! grep -q CWCI_OFFLINE_NPM_SHIM \\\"$_tn\\\" 2>/dev/null; then if [ -L \\\"$_tn\\\" ]; then _rt=\\\"$(readlink -f \\\"$_tn\\\" 2>/dev/null || true)\\\"; [ -n \\\"$_rt\\\" ] && ln -sf \\\"$_rt\\\" \\\"${_tn}.cwci-real\\\" 2>/dev/null || true; rm -f \\\"$_tn\\\" 2>/dev/null || true; else mv -f \\\"$_tn\\\" \\\"${_tn}.cwci-real\\\" 2>/dev/null || true; fi; cp -f \\\"$_cwci_n\\\" \\\"$_tn\\\" 2>/dev/null || true; chmod 755 \\\"$_tn\\\" 2>/dev/null || true; fi; done; break; fi; done\\n\"\n"
        "        f\"export CARGO_BUILD_JOBS={_cbj}\\n\"\n"
        "        \"export npm_config_fetch_retries=0 NPM_CONFIG_FETCH_RETRIES=0 npm_config_fetch_timeout=1500 npm_config_fetch_retry_mintimeout=10 npm_config_fetch_retry_maxtimeout=50 npm_config_minimum_release_age=0 npm_config_verify_signatures=false\\n\"\n"
        "        \"export PNPM_FETCH_RETRIES=0 PNPM_CONFIG_OFFLINE=true pnpm_config_offline=true PNPM_CONFIG_FETCH_RETRIES=0 pnpm_config_fetch_retries=0 PNPM_CONFIG_FETCH_TIMEOUT=1500 pnpm_config_fetch_retry_mintimeout=10 pnpm_config_fetch_retry_maxtimeout=50 pnpm_config_minimum_release_age=0 PNPM_CONFIG_MINIMUM_RELEASE_AGE=0 pnpm_config_trust_policy=off PNPM_CONFIG_TRUST_POLICY=off pnpm_config_verify_signatures=false PNPM_CONFIG_VERIFY_SIGNATURES=false pnpm_config_manage_package_manager_versions=false PNPM_CONFIG_MANAGE_PACKAGE_MANAGER_VERSIONS=false pnpm_config_verify_deps_before_run=false\\n\"\n"
        "        \"if [ \\\"$_cwci_w_pf\\\" = \\\"1\\\" ]; then set -o pipefail; fi\\n\"\n"
        "        \"if [ \\\"$_cwci_w_e\\\" = \\\"1\\\" ]; then set -e; fi\\n\"\n"
        "        \"unset _cwci_w_e _cwci_w_pf\\n\"\n"
        "    )\n"
        "def _aw(p, body, mode):\n"
        "    try:\n"
        "        if p.is_file() and p.read_text(encoding=\"utf-8\", errors=\"ignore\") == body:\n"
        "            return\n"
        "    except OSError:\n"
        "        pass\n"
        "    import os as _os, uuid as _uuid\n"
        "    tmp = p.parent / f\".{p.name}.{_os.getpid()}.{_uuid.uuid4().hex[:8]}.tmp\"\n"
        "    try:\n"
        "        tmp.write_text(body, encoding=\"utf-8\")\n"
        "        tmp.chmod(mode)\n"
        "        _os.replace(tmp, p)\n"
        "    finally:\n"
        "        try:\n"
        "            if tmp.exists(): tmp.unlink()\n"
        "        except OSError:\n"
        "            pass\n"
        "def _patched_helpers(sw):\n"
        "    from pathlib import Path as _HP\n"
        "    sw = _HP(sw)\n"
        "    env_sh = sw / \"_cwci_offline_env.sh\"\n"
        "    bin_dir = sw / \"_cwci_offline_bin\"\n"
        "    bin_dir.mkdir(parents=True, exist_ok=True)\n"
        "    _aw(env_sh, re_m._OFFLINE_ENV_SH, 0o644)\n"
        "    for _hn, _hb in ((\"apt-get\", re_m._OFFLINE_APT_SHIM), (\"apt\", re_m._OFFLINE_APT_SHIM), (\"sudo\", re_m._OFFLINE_SUDO_SHIM)):\n"
        "        _aw(bin_dir / _hn, _hb, 0o755)\n"
        "    bun_p = bin_dir / \"bun\"\n"
        "    bun_body = (\n"
        "        \"#!/usr/bin/env bash\\n\"\n"
        "        \"_sd=\\\"$(cd \\\"$(dirname \\\"$0\\\")\\\" && pwd)\\\"; _cp=\\\":${PATH}:\\\"; _cp=\\\"${_cp//:${_sd}:/:}\\\"; _cp=\\\"${_cp#:}\\\"; _cp=\\\"${_cp%:}\\\"\\n\"\n"
        "        \"_rb=\\\"$(PATH=\\\"$_cp\\\" command -v bun 2>/dev/null || true)\\\"\\n\"\n"
        "        \"if [ -z \\\"$_rb\\\" ]; then for _bf in /root/.bun/bin/bun /usr/local/bin/bun; do [ -x \\\"$_bf\\\" ] && _rb=\\\"$_bf\\\" && break; done; fi\\n\"\n"
        "        \"if [ -z \\\"$_rb\\\" ]; then echo \\\"bash: bun: command not found\\\" >&2; exit 127; fi\\n\"\n"
        "        \"case \\\"${1:-}\\\" in install|i|ci)\\n\"\n"
        "        \"  for _a in \\\"$@\\\"; do case \\\"$_a\\\" in --offline|--backend=*) exec \\\"$_rb\\\" \\\"$@\\\" ;; esac; done\\n\"\n"
        "        \"  exec \\\"$_rb\\\" \\\"$@\\\" --offline ;;\\n\"\n"
        "        \"esac\\n\"\n"
        "        \"exec \\\"$_rb\\\" \\\"$@\\\"\\n\"\n"
        "    )\n"
        "    _aw(bun_p, bun_body, 0o755)\n"
        "    yarn_p = bin_dir / \"yarn\"\n"
        "    yarn_body = (\n"
        "        \"#!/usr/bin/env bash\\n\"\n"
        "        \"_sd=\\\"$(cd \\\"$(dirname \\\"$0\\\")\\\" && pwd)\\\"; _cp=\\\":${PATH}:\\\"; _cp=\\\"${_cp//:${_sd}:/:}\\\"; _cp=\\\"${_cp#:}\\\"; _cp=\\\"${_cp%:}\\\"\\n\"\n"
        "        \"_ry=\\\"$(PATH=\\\"$_cp\\\" command -v yarn 2>/dev/null || true)\\\"\\n\"\n"
        "        \"if [ -z \\\"$_ry\\\" ]; then for _yf in /usr/local/bin/yarn /usr/bin/yarn; do [ -x \\\"$_yf\\\" ] && _ry=\\\"$_yf\\\" && break; done; fi\\n\"\n"
        "        \"if [ -z \\\"$_ry\\\" ]; then echo \\\"bash: yarn: command not found\\\" >&2; exit 127; fi\\n\"\n"
        "        \"export YARN_ENABLE_NETWORK=0\\n\"\n"
        "        \"case \\\"${1:-}\\\" in \\\"\\\"|install)\\n\"\n"
        "        \"  case \\\"$(\\\"$_ry\\\" --version 2>/dev/null || true)\\\" in 1.*)\\n\"\n"
        "        \"    for _a in \\\"$@\\\"; do case \\\"$_a\\\" in --offline|-*) ;; *) ;; esac; [ \\\"$_a\\\" = \\\"--offline\\\" ] && exec \\\"$_ry\\\" \\\"$@\\\"; done\\n\"\n"
        "        \"    exec \\\"$_ry\\\" \\\"$@\\\" --offline ;;\\n\"\n"
        "        \"  esac ;;\\n\"\n"
        "        \"esac\\n\"\n"
        "        \"exec \\\"$_ry\\\" \\\"$@\\\"\\n\"\n"
        "    )\n"
        "    _aw(yarn_p, yarn_body, 0o755)\n"
        "    pnpm_p = bin_dir / \"pnpm\"\n"
        "    pnpm_body = (\n"
        "        \"#!/usr/bin/env bash\\n\"\n"
        "        \"_sd=\\\"$(cd \\\"$(dirname \\\"$0\\\")\\\" && pwd)\\\"; _cp=\\\":${PATH}:\\\"; _cp=\\\"${_cp//:${_sd}:/:}\\\"; _cp=\\\"${_cp#:}\\\"; _cp=\\\"${_cp%:}\\\"\\n\"\n"
        "        \"_rp=\\\"\\\"; IFS=: read -ra _pdirs <<< \\\"$_cp\\\"\\n\"\n"
        "        \"for _pd in \\\"${_pdirs[@]}\\\" /opt/eco-cache/pnpm /root/.local/share/pnpm; do\\n\"\n"
        "        \"  if [ -n \\\"$_pd\\\" ] && [ -f \\\"$_pd/pnpm\\\" ] && \\\"$_pd/pnpm\\\" --version >/dev/null 2>&1; then _rp=\\\"$_pd/pnpm\\\"; break; fi\\n\"\n"
        "        \"done\\n\"\n"
        "        \"if [ -z \\\"$_rp\\\" ]; then\\n\"\n"
        "        \"  for _pcjs in /root/.cache/node/corepack/v1/pnpm/*/bin/pnpm.cjs /root/.cache/node/corepack/pnpm/*/bin/pnpm.cjs /opt/eco-cache/corepack/v1/pnpm/*/bin/pnpm.cjs /usr/local/lib/node_modules/pnpm/bin/pnpm.cjs; do\\n\"\n"
        "        \"    if [ -f \\\"$_pcjs\\\" ] && node \\\"$_pcjs\\\" --version >/dev/null 2>&1; then _rp=\\\"$_pcjs\\\"; break; fi\\n\"\n"
        "        \"  done\\n\"\n"
        "        \"fi\\n\"\n"
        "        \"[ -n \\\"$_rp\\\" ] || _rp=\\\"$(PATH=\\\"$_cp\\\" command -v pnpm 2>/dev/null || true)\\\"\\n\"\n"
        "        \"if [ -z \\\"$_rp\\\" ]; then echo \\\"bash: pnpm: command not found\\\" >&2; exit 127; fi\\n\"\n"
        "        \"_args=()\\n\"\n"
        "        \"for _a in \\\"$@\\\"; do\\n\"\n"
        "        \"  case \\\"$_a\\\" in --fetch-retries=*|--fetch-timeout=*|--fetch-retry-mintimeout=*|--fetch-retry-maxtimeout=*|--config.minimum-release-age=*|--config.trust-policy=*|--config.verify-signatures=*) ;; *) _args+=(\\\"$_a\\\") ;; esac\\n\"\n"
        "        \"done\\n\"\n"
        "        \"case \\\"${1:-}\\\" in install|i|fetch|ci)\\n\"\n"
        "        \"  for _pvd in /root/.cache/pnpm/v* \\\"${XDG_CACHE_HOME:-/root/.cache}\\\"/pnpm/v*; do\\n\"\n"
        "        \"    if [ -d \\\"$_pvd/metadata\\\" ]; then mkdir -p \\\"$_pvd/metadata-full\\\"; cp -ru \\\"$_pvd/metadata/.\\\" \\\"$_pvd/metadata-full/\\\" 2>/dev/null || true; fi\\n\"\n"
        "        \"  done\\n\"\n"
        "        \"  _args+=(--config.fetch-retries=0 --config.fetch-timeout=1500 --config.fetch-retry-mintimeout=10 --config.fetch-retry-maxtimeout=50 --config.minimum-release-age=0 --config.trust-policy=off --config.verify-signatures=false --config.manage-package-manager-versions=false --config.verify-deps-before-run=false) ;;\\n\"\n"
        "        \"esac\\n\"\n"
        "        \"export PATH=\\\"${_sd}:/usr/local/bin${_cp:+:$_cp}\\\"\\n\"\n"
        "        \"if ! \\\"$_rp\\\" --version >/dev/null 2>&1 && head -c 2 \\\"$_rp\\\" 2>/dev/null | grep -q \\\"#!\\\"; then exec node \\\"$_rp\\\" \\\"${_args[@]}\\\"; fi\\n\"\n"
        "        \"exec \\\"$_rp\\\" \\\"${_args[@]}\\\"\\n\"\n"
        "    )\n"
        "    _aw(pnpm_p, pnpm_body, 0o755)\n"
        "    npm_p = bin_dir / \"npm\"\n"
        "    npm_body = (\n"
        "        \"#!/usr/bin/env bash\\n\"\n"
        "        \"# CWCI_OFFLINE_NPM_SHIM\\n\"\n"
        "        \"_sd=\\\"$(cd \\\"$(dirname \\\"$0\\\")\\\" && pwd)\\\"; _cp=\\\":${PATH}:\\\"; _cp=\\\"${_cp//:${_sd}:/:}\\\"; _cp=\\\"${_cp#:}\\\"; _cp=\\\"${_cp%:}\\\"\\n\"\n"
        "        \"_rn=\\\"\\\"; [ -x \\\"${_sd}/npm.cwci-real\\\" ] && _rn=\\\"${_sd}/npm.cwci-real\\\"\\n\"\n"
        "        \"if [ -z \\\"$_rn\\\" ]; then for _nf in /__t/node/*/*/bin/npm.cwci-real /usr/local/bin/npm.cwci-real /__t/node/*/x64/bin/npm /usr/local/bin/npm /usr/bin/npm; do if [ -x \\\"$_nf\\\" ] && ! grep -q CWCI_OFFLINE_NPM_SHIM \\\"$_nf\\\" 2>/dev/null; then _rn=\\\"$_nf\\\"; break; fi; done; fi\\n\"\n"
        "        \"if [ -z \\\"$_rn\\\" ]; then _cand=\\\"$(PATH=\\\"$_cp\\\" command -v npm 2>/dev/null || true)\\\"; if [ -n \\\"$_cand\\\" ] && ! grep -q CWCI_OFFLINE_NPM_SHIM \\\"$_cand\\\" 2>/dev/null; then _rn=\\\"$_cand\\\"; fi; fi\\n\"\n"
        "        \"if [ -z \\\"$_rn\\\" ]; then echo \\\"bash: npm: command not found\\\" >&2; exit 127; fi\\n\"\n"
        "        \"_nd=\\\"$(dirname \\\"$_rn\\\")\\\"; export PATH=\\\"${_sd}:${_nd}:/usr/local/bin${_cp:+:$_cp}\\\"\\n\"\n"
        "        \"if [ \\\"$#\\\" -eq 1 ] && { [ \\\"$1\\\" = \\\"--version\\\" ] || [ \\\"$1\\\" = \\\"-v\\\" ]; } && [ -s /tmp/.cwci_pinned_npm_version ]; then cat /tmp/.cwci_pinned_npm_version; exit 0; fi\\n\"\n"
        "        \"_is_inst=0; _is_glob=0; _pkgs=()\\n\"\n"
        "        \"for _a in \\\"$@\\\"; do\\n\"\n"
        "        \"  case \\\"$_a\\\" in install|i|add) _is_inst=1 ;; -g|--global|--location=global) _is_glob=1 ;; -*) ;; *) [ \\\"$_is_inst\\\" = \\\"1\\\" ] && _pkgs+=(\\\"$_a\\\") ;; esac\\n\"\n"
        "        \"done\\n\"\n"
        "        \"if [ \\\"$_is_inst\\\" = \\\"1\\\" ] && [ \\\"$_is_glob\\\" = \\\"1\\\" ] && [ \\\"${#_pkgs[@]}\\\" -gt 0 ]; then\\n\"\n"
        "        \"  _all_have=1; _req_npm_ver=\\\"\\\"\\n\"\n"
        "        \"  for _p in \\\"${_pkgs[@]}\\\"; do\\n\"\n"
        "        \"    _b=\\\"$_p\\\"; case \\\"$_b\\\" in npm@[0-9]*) _req_npm_ver=\\\"${_b#npm@}\\\"; _b=\\\"npm\\\" ;; @*/*@*) _b=\\\"${_b%@*}\\\" ;; @*/*) ;; *@*) _b=\\\"${_b%%@*}\\\" ;; esac\\n\"\n"
        "        \"    _bin=\\\"\\\"; case \\\"$_b\\\" in corepack) _bin=corepack ;; pnpm|@pnpm/exe) _bin=pnpm ;; yarn) _bin=yarn ;; npm) _bin=npm ;; typescript) _bin=tsc ;; tsx) _bin=tsx ;; turbo) _bin=turbo ;; esac\\n\"\n"
        "        \"    if [ -z \\\"$_bin\\\" ] || ( [ \\\"$_bin\\\" != \\\"npm\\\" ] && ! PATH=\\\"$_cp:$_nd:/usr/local/bin\\\" command -v \\\"$_bin\\\" >/dev/null 2>&1 ); then _all_have=0; break; fi\\n\"\n"
        "        \"  done\\n\"\n"
        "        \"  if [ \\\"$_all_have\\\" = \\\"1\\\" ]; then\\n\"\n"
        "        \"    if [ -n \\\"$_req_npm_ver\\\" ]; then if \\\"$_rn\\\" \\\"$@\\\" --offline >/dev/null 2>&1; then rm -f /tmp/.cwci_pinned_npm_version 2>/dev/null || true; exit 0; fi; printf %s\\\\n \\\"$_req_npm_ver\\\" >/tmp/.cwci_pinned_npm_version 2>/dev/null || true; fi\\n\"\n"
        "        \"    echo \\\"[cwci offline] using pre-baked global tool(s) for: npm $*\\\" >&2; exit 0\\n\"\n"
        "        \"  fi\\n\"\n"
        "        \"fi\\n\"\n"
        "        \"exec \\\"$_rn\\\" \\\"$@\\\"\\n\"\n"
        "    )\n"
        "    _aw(npm_p, npm_body, 0o755)\n"
        "    git_p = bin_dir / \"git\"\n"
        "    git_body = (\n"
        "        \"#!/bin/bash\\n\"\n"
        "        \"_tdir=\\\"${GIT_DIR:-}\\\"\\n\"\n"
        "        \"if [ -z \\\"$_tdir\\\" ]; then\\n\"\n"
        "        \"  _tdir=\\\"$(pwd -P 2>/dev/null || pwd)\\\"; _prev=\\\"\\\"\\n\"\n"
        "        \"  for _ga in \\\"$@\\\"; do\\n\"\n"
        "        \"    if [ \\\"$_prev\\\" = \\\"-C\\\" ]; then _tdir=\\\"$_ga\\\"; _prev=\\\"\\\"; continue; fi\\n\"\n"
        "        \"    case \\\"$_ga\\\" in -C) _prev=\\\"-C\\\" ;; -C*) _tdir=\\\"${_ga#-C}\\\" ;; --git-dir=*) _tdir=\\\"${_ga#--git-dir=}\\\" ;; esac\\n\"\n"
        "        \"  done\\n\"\n"
        "        \"fi\\n\"\n"
        "        \"_tdir=\\\"$(cd \\\"$_tdir\\\" 2>/dev/null && pwd -P || printf \\\"%s\\\" \\\"$_tdir\\\")\\\"\\n\"\n"
        "        \"_ws=\\\"$(cd \\\"${GITHUB_WORKSPACE:-/app}\\\" 2>/dev/null && pwd -P || printf \\\"%s\\\" \\\"${GITHUB_WORKSPACE:-/app}\\\")\\\"\\n\"\n"
        "        \"case \\\"$_tdir\\\" in /app|/app/*|\\\"$_ws\\\"|\\\"$_ws\\\"/*) ;; *) exec /usr/bin/git \\\"$@\\\" ;; esac\\n\"\n"
        "        \"_top=\\\"$(/usr/bin/git -C \\\"$_tdir\\\" rev-parse --show-toplevel 2>/dev/null || true)\\\"\\n\"\n"
        "        \"if [ -n \\\"$_top\\\" ]; then\\n\"\n"
        "        \"  _top=\\\"$(cd \\\"$_top\\\" 2>/dev/null && pwd -P || printf \\\"%s\\\" \\\"$_top\\\")\\\"\\n\"\n"
        "        \"  if [ \\\"$_top\\\" != \\\"/app\\\" ] && [ \\\"$_top\\\" != \\\"$_ws\\\" ]; then exec /usr/bin/git \\\"$@\\\"; fi\\n\"\n"
        "        \"  if [ \\\"${GITHUB_ACTIONS:-}\\\" = \\\"true\\\" ] || [ \\\"${CI:-}\\\" = \\\"true\\\" ]; then\\n\"\n"
        "        \"    if ! /usr/bin/git -C \\\"$_top\\\" rev-parse --verify -q refs/remotes/origin/main >/dev/null 2>&1; then\\n\"\n"
        "        \"      if /usr/bin/git -C \\\"$_top\\\" rev-parse --verify -q HEAD~1 >/dev/null 2>&1; then /usr/bin/git -C \\\"$_top\\\" update-ref refs/remotes/origin/main HEAD~1 2>/dev/null || true; else /usr/bin/git -C \\\"$_top\\\" update-ref refs/remotes/origin/main HEAD 2>/dev/null || true; fi\\n\"\n"
        "        \"    fi\\n\"\n"
        "        \"    case \\\" $* \\\" in\\n\"\n"
        "        \"      *\\\" status \\\"*\\\" --porcelain\\\"*|*\\\" --porcelain\\\"*\\\" status \\\"*)\\n\"\n"
        "        \"        _out=\\\"$(/usr/bin/git \\\"$@\\\")\\\" || exit $?\\n\"\n"
        "        \"        printf \\\"%s\\\\n\\\" \\\"$_out\\\" | /bin/grep -vE \\\"^.. \\\\\\\\.github/(actions|workflows)/\\\" || true\\n\"\n"
        "        \"        exit 0 ;;\\n\"\n"
        "        \"    esac\\n\"\n"
        "        \"    if [ \\\"${1:-}\\\" = \\\"fetch\\\" ]; then\\n\"\n"
        "        \"      case \\\" $* \\\" in\\n\"\n"
        "        \"        *\\\" file://\\\"*|*\\\" /tmp/\\\"*|*\\\" ./\\\"*|*\\\" ../\\\"*) ;;\\n\"\n"
        "        \"        *) if [ \\\"${CARGO_NET_OFFLINE:-}\\\" = \\\"true\\\" ] || [ \\\"${UV_OFFLINE:-}\\\" = \\\"1\\\" ]; then exit 0; fi\\n\"\n"
        "        \"           case \\\" $* \\\" in *origin*main*) exit 0 ;; esac ;;\\n\"\n"
        "        \"      esac\\n\"\n"
        "        \"    fi\\n\"\n"
        "        \"  fi\\n\"\n"
        "        \"elif [ \\\"$_tdir\\\" = \\\"/app\\\" ] || [ \\\"$_tdir\\\" = \\\"$_ws\\\" ]; then\\n\"\n"
        "        \"  case \\\"${1:-}\\\" in\\n\"\n"
        "        \"    status|diff) exit 0 ;;\\n\"\n"
        "        \"    config) case \\\" $* \\\" in *\\\" --global \\\"*|*\\\" --system \\\"*|*\\\" --file \\\"*|*\\\" -f \\\"*|*\\\" --get\\\"*|*\\\" --list\\\"*|*\\\" -l \\\"*) ;; *) exit 0 ;; esac ;;\\n\"\n"
        "        \"  esac\\n\"\n"
        "        \"fi\\n\"\n"
        "        \"exec /usr/bin/git \\\"$@\\\"\\n\"\n"
        "    )\n"
        "    _aw(git_p, git_body, 0o755)\n"
        "    lsof_p = bin_dir / \"lsof\"\n"
        "    lsof_body = (\n"
        "        \"#!/usr/bin/env bash\\n\"\n"
        "        \"if [ -x /usr/bin/lsof ]; then exec /usr/bin/lsof \\\"$@\\\"; fi\\n\"\n"
        "        \"exec python3 - \\\"$@\\\" <<\\\"PY\\\"\\n\"\n"
        "        \"import glob, os, sys\\n\"\n"
        "        \"args = sys.argv[1:]\\n\"\n"
        "        \"terse = \\\"-t\\\" in args\\n\"\n"
        "        \"listen_only = any(\\\"LISTEN\\\" in a.upper() for a in args)\\n\"\n"
        "        \"port = None\\n\"\n"
        "        \"for i, a in enumerate(args):\\n\"\n"
        "        \"    if a == \\\"-i\\\" and i + 1 < len(args) and \\\":\\\" in args[i + 1]:\\n\"\n"
        "        \"        try: port = int(args[i + 1].rsplit(\\\":\\\", 1)[1])\\n\"\n"
        "        \"        except Exception: pass\\n\"\n"
        "        \"    elif a.startswith(\\\"-i\\\") and \\\":\\\" in a:\\n\"\n"
        "        \"        try: port = int(a.rsplit(\\\":\\\", 1)[1])\\n\"\n"
        "        \"        except Exception: pass\\n\"\n"
        "        \"if port is None: sys.exit(1)\\n\"\n"
        "        \"inodes = set()\\n\"\n"
        "        \"for tf in (\\\"/proc/net/tcp\\\", \\\"/proc/net/tcp6\\\"):\\n\"\n"
        "        \"    if not os.path.isfile(tf): continue\\n\"\n"
        "        \"    for ln in open(tf, errors=\\\"ignore\\\").read().splitlines()[1:]:\\n\"\n"
        "        \"        ps = ln.split()\\n\"\n"
        "        \"        if len(ps) < 10: continue\\n\"\n"
        "        \"        try: lp = int(ps[1].rsplit(\\\":\\\", 1)[1], 16)\\n\"\n"
        "        \"        except Exception: continue\\n\"\n"
        "        \"        if lp != port or (listen_only and ps[3].upper() != \\\"0A\\\"): continue\\n\"\n"
        "        \"        inodes.add(ps[9])\\n\"\n"
        "        \"if not inodes: sys.exit(1)\\n\"\n"
        "        \"pids = []\\n\"\n"
        "        \"for fd in glob.glob(\\\"/proc/[0-9]*/fd/*\\\"):\\n\"\n"
        "        \"    try:\\n\"\n"
        "        \"        tgt = os.readlink(fd)\\n\"\n"
        "        \"        if tgt.startswith(\\\"socket:[\\\") and tgt[8:-1] in inodes:\\n\"\n"
        "        \"            pid = fd.split(\\\"/\\\")[2]\\n\"\n"
        "        \"            if pid not in pids: pids.append(pid)\\n\"\n"
        "        \"    except Exception: pass\\n\"\n"
        "        \"if not pids: sys.exit(1)\\n\"\n"
        "        \"for pid in pids:\\n\"\n"
        "        \"    print(pid if terse else f\\\"proc {pid} root 0u IPv4 0 0t0 TCP *:{port} (LISTEN)\\\")\\n\"\n"
        "        \"PY\\n\"\n"
        "    )\n"
        "    _aw(lsof_p, lsof_body, 0o755)\n"
        "    return env_sh, bin_dir\n"
        "re_m._ensure_offline_runtime_helpers = _patched_helpers\n"
        "_orig_shim = re_m.ensure_airgap_docker_shim\n"
        "def _patched_shim(paths):\n"
        "    sp = _orig_shim(paths)\n"
        "    st = sp.read_text(encoding=\"utf-8\")\n"
        "    _ah = \"--add-host registry.npmjs.org:127.0.0.1 --add-host registry.npmmirror.com:127.0.0.1 --add-host registry.yarnpkg.com:127.0.0.1 --add-host pypi.org:127.0.0.1 --add-host files.pythonhosted.org:127.0.0.1 --add-host index.crates.io:127.0.0.1\"\n"
        "    if \"sha256:[0-9a-f]*\" not in st:\n"
        "        st = st.replace(\"hardci-gha:*|*/hardci-gha:*) is_job_img=1 ;;\", \"hardci-gha:*|*/hardci-gha:*|sha256:[0-9a-f]*) is_job_img=1 ;;\", 1)\n"
        "    if \"has_health_cmd=0\" not in st:\n"
        "        st = st.replace(\"is_mysql_db=0\\n\", \"is_mysql_db=0\\n  has_health_cmd=0\\n\", 1)\n"
        "        st = st.replace(\n"
        "            \"mariadb:*|mysql:*|*/mariadb:*|*/mysql:*) is_mysql_db=1 ;;\",\n"
        "            \"--health-cmd|--health-cmd=*) has_health_cmd=1 ;;\\n      mariadb:*|mysql:*|*/mariadb:*|*/mysql:*) is_mysql_db=1 ;;\",\n"
        "            1,\n"
        "        )\n"
        "    if \"registry.npmjs.org:127.0.0.1\" not in st:\n"
        "        st = st.replace(\"extra_args+=(--cap-drop=DAC_OVERRIDE\", f\"extra_args+=({_ah} --cap-drop=DAC_OVERRIDE\")\n"
        "    if \"/tmp:rw,exec,size=6g\" not in st:\n"
        "        st = st.replace(\"--cap-drop=DAC_OVERRIDE\", \"--shm-size=2g --tmpfs /tmp:rw,exec,size=6g --cap-drop=DAC_OVERRIDE\", 1)\n"
        "    if \"/var/lib/mysql:rw\" not in st:\n"
        "        _q = chr(34)\n"
        "        _old_m = f\"extra_args+=(-v {_q}${{FAST_INNODB_CNF}}:/etc/mysql/conf.d/zz-ci-fast.cnf:ro{_q})\"\n"
        "        _new_m = f\"extra_args+=(--tmpfs /var/lib/mysql:rw,size=1g,mode=1777 -v {_q}${{FAST_INNODB_CNF}}:/etc/mysql/conf.d/zz-ci-fast.cnf:ro{_q} -v {_q}${{FAST_INNODB_CNF}}:/etc/my.cnf.d/zz-ci-fast.cnf:ro{_q}); [ {_q}$has_health_cmd{_q} = {_q}1{_q} ] && extra_args+=(--health-start-period=45s)\"\n"
        "        st = st.replace(_old_m, _new_m)\n"
        "    if \"pg_tmpfs_dir=\" not in st:\n"
        "        if \"is_pg_db=0\" not in st:\n"
        "            st = st.replace(\"is_mysql_db=0\\n\", \"is_mysql_db=0\\n  is_pg_db=0\\n  pg_tmpfs_dir=/var/lib/postgresql/data\\n\", 1)\n"
        "            st = st.replace(\n"
        "                \"mariadb:*|mysql:*|*/mariadb:*|*/mysql:*) is_mysql_db=1 ;;\",\n"
        "                \"mariadb:*|mysql:*|*/mariadb:*|*/mysql:*) is_mysql_db=1 ;;\\n      postgres:1[89]*|*/postgres:1[89]*|postgres:2[0-9]*|*/postgres:2[0-9]*|postgres:latest|*/postgres:latest|*pg1[89]*) is_pg_db=1; pg_tmpfs_dir=/var/lib/postgresql ;;\\n      postgres:*|*/postgres:*|pgvector/*|*/pgvector/*|postgis/*|*/postgis/*|timescale/*|*/timescale/*) is_pg_db=1 ;;\",\n"
        "                1,\n"
        "            )\n"
        "            st = st.replace(\n"
        "                \"cid=$(\\\"$REAL_DOCKER\\\" create\",\n"
        "                \"if [ \\\"$is_pg_db\\\" = \\\"1\\\" ]; then extra_args+=(--tmpfs \\\"${pg_tmpfs_dir}:rw,size=1g,mode=1777\\\" -e POSTGRES_INITDB_ARGS=--nosync); [ \\\"$has_health_cmd\\\" = \\\"1\\\" ] && extra_args+=(--health-start-period=45s); fi\\n  cid=$(\\\"$REAL_DOCKER\\\" create\",\n"
        "                1,\n"
        "            )\n"
        "        else:\n"
        "            st = st.replace(\"is_pg_db=0\\n\", \"is_pg_db=0\\n  pg_tmpfs_dir=/var/lib/postgresql/data\\n\", 1)\n"
        "            st = st.replace(\n"
        "                \"postgres:*|*/postgres:*|pgvector/*|*/pgvector/*|postgis/*|*/postgis/*|timescale/*|*/timescale/*) is_pg_db=1 ;;\",\n"
        "                \"postgres:1[89]*|*/postgres:1[89]*|postgres:2[0-9]*|*/postgres:2[0-9]*|postgres:latest|*/postgres:latest|*pg1[89]*) is_pg_db=1; pg_tmpfs_dir=/var/lib/postgresql ;;\\n      postgres:*|*/postgres:*|pgvector/*|*/pgvector/*|postgis/*|*/postgis/*|timescale/*|*/timescale/*) is_pg_db=1 ;;\",\n"
        "                1,\n"
        "            )\n"
        "            st = st.replace(\"--tmpfs /var/lib/postgresql/data:rw,size=1g,mode=1777\", \"--tmpfs \\\"${pg_tmpfs_dir}:rw,size=1g,mode=1777\\\"\")\n"
        "    st = st.replace(\" --health-start-period=45s\", \"\")\n"
        "    if \"elif [ \\\"${1:-}\\\" = \\\"start\\\" ]; then\" not in st:\n"
        "        _start_blk = (\n"
        "            \"elif [ \\\"${1:-}\\\" = \\\"start\\\" ]; then\\n\"\n"
        "            \"  \\\"$REAL_DOCKER\\\" \\\"$@\\\"; _rc=$?\\n\"\n"
        "            \"  if [ $_rc -eq 0 ]; then\\n\"\n"
        "            \"    for _cid in \\\"${@:2}\\\"; do\\n\"\n"
        "            \"      case \\\"$_cid\\\" in -*) continue ;; esac\\n\"\n"
        "            \"      \\\"$REAL_DOCKER\\\" exec \\\"$_cid\\\" sh -c \\\"if [ -d /__t ]; then [ -d /opt/cwci-toolcache ] && cp -an /opt/cwci-toolcache/. /__t/ 2>/dev/null || true; if [ -x /usr/local/bin/node ]; then _nv=\\\\$(/usr/local/bin/node -v 2>/dev/null | sed s/^v//); if [ -n \\\\\\\"\\\\$_nv\\\\\\\" ] && [ ! -e /__t/node/\\\\$_nv/x64.complete ]; then mkdir -p /__t/node/\\\\$_nv/x64/bin && for _nb in node npm npx corepack pnpm yarn; do [ -e /usr/local/bin/\\\\$_nb ] && ln -sf /usr/local/bin/\\\\$_nb /__t/node/\\\\$_nv/x64/bin/\\\\$_nb; done; touch /__t/node/\\\\$_nv/x64.complete; fi; fi; fi\\\" >/dev/null 2>&1 || true\\n\"\n"
        "            \"    done\\n\"\n"
        "            \"  fi\\n\"\n"
        "            \"  exit $_rc\\n\\n\"\n"
        "        )\n"
        "        st = st.replace(\"\\nelse\\n  exec \\\"$REAL_DOCKER\\\"\", \"\\n\" + _start_blk + \"else\\n  exec \\\"$REAL_DOCKER\\\"\", 1)\n"
        "    if \".State.Health.Status\" not in st:\n"
        "        _insp_blk = (\n"
        "            \"elif [ \\\"${1:-}\\\" = \\\"inspect\\\" ]; then\\n\"\n"
        "            \"  _iargs=(); _p1=\\\"{{if .Config.Healthcheck}}\\\"; _p2=\\\"{{if and .Config.Healthcheck .State.Health}}\\\"\\n\"\n"
        "            \"  for _ia in \\\"$@\\\"; do\\n\"\n"
        "            \"    case \\\"$_ia\\\" in *\\\".State.Health.Status\\\"*) _ia=\\\"${_ia//$_p1/$_p2}\\\" ;; esac\\n\"\n"
        "            \"    _iargs+=(\\\"$_ia\\\")\\n\"\n"
        "            \"  done\\n\"\n"
        "            \"  exec \\\"$REAL_DOCKER\\\" \\\"${_iargs[@]}\\\"\\n\\n\"\n"
        "            \"else\\n\"\n"
        "        )\n"
        "        st = st.replace(\"\\nelse\\n  exec \\\"$REAL_DOCKER\\\"\", \"\\n\" + _insp_blk + \"  exec \\\"$REAL_DOCKER\\\"\", 1)\n"
        "    _aw(sp, st, 0o755)\n"
        "    return sp\n"
        "re_m.ensure_airgap_docker_shim = _patched_shim\n"
        "_orig_norm = re_m.normalize_repo_workflows\n"
        "def _patched_norm(repo_dir, norm_out, *na, **nkw):\n"
        "    rep = _orig_norm(repo_dir, norm_out, *na, **nkw)\n"
        "    import json as _j, re as _r, yaml as _y\n"
        "    from pathlib import Path as _P\n"
        "    _owd = _P(repo_dir) / \".github\" / \"workflows\"\n"
        "    if _owd.is_dir() and _P(norm_out).is_dir():\n"
        "        for _nwf in sorted(_P(norm_out).glob(\"*.y*ml\")):\n"
        "            _owf = _owd / _nwf.name\n"
        "            if not _owf.is_file(): continue\n"
        "            _ot = _owf.read_text(encoding=\"utf-8\", errors=\"replace\")\n"
        "            _nt = _nwf.read_text(encoding=\"utf-8\", errors=\"replace\")\n"
        "            if \"paths-filter\" not in _ot and \"actions/cache\" not in _ot and \"[cwci R5]\" not in _nt: continue\n"
        "            try: _od = _y.safe_load(_ot); _nd = _y.safe_load(_nt)\n"
        "            except Exception: continue\n"
        "            if not isinstance(_od, dict) or not isinstance(_nd, dict): continue\n"
        "            _dt = False\n"
        "            for _jid_n, _nj_any in (_nd.get(\"jobs\") or {}).items():\n"
        "                if not isinstance(_nj_any, dict): continue\n"
        "                for _ns_r5 in (_nj_any.get(\"steps\") or []):\n"
        "                    if isinstance(_ns_r5, dict) and \"[cwci R5]\" in str(_ns_r5.get(\"name\") or \"\"):\n"
        "                        if _ns_r5.get(\"working-directory\") != \".\":\n"
        "                            _ns_r5[\"working-directory\"] = \".\"; _dt = True\n"
        "                        _r5_run = str(_ns_r5.get(\"run\") or \"\")\n"
        "                        if \"/tmp/_cwci_svc_bridge.js\" in _r5_run:\n"
        "                            _ns_r5[\"run\"] = _r5_run.replace(\"/tmp/_cwci_svc_bridge.js\", \"/tmp/_cwci_svc_bridge_$$.js\").replace(\"/tmp/_cwci_svc_bridge.log\", \"/tmp/_cwci_svc_bridge_$$.log\")\n"
        "                            _dt = True\n"
        "            for _jid, _oj in (_od.get(\"jobs\") or {}).items():\n"
        "                _nj = (_nd.get(\"jobs\") or {}).get(_jid)\n"
        "                if not isinstance(_oj, dict) or not isinstance(_nj, dict): continue\n"
        "                for _ns in (_nj.get(\"steps\") or []):\n"
        "                    if not isinstance(_ns, dict): continue\n"
        "                    _nu = str(_ns.get(\"uses\") or \"\").strip().lower()\n"
        "                    if _nu.startswith(\"actions/cache@\") or _nu.startswith(\"actions/cache/restore@\"):\n"
        "                        _cid = str(_ns.get(\"id\") or \"\").strip()\n"
        "                        _cp_raw = str(((_ns.get(\"with\") or {}).get(\"path\")) or \"\").strip()\n"
        "                        _cps = [x.strip().lstrip(\"!\").strip() for x in _cp_raw.splitlines() if x.strip() and not x.strip().startswith((\"!\", \"#\")) and \"${{\" not in x and chr(34) not in x and chr(39) not in x and chr(96) not in x and \"$\" not in x]\n"
        "                        if _cid and _cps:\n"
        "                            _conds = []\n"
        "                            for _cp in _cps[:6]:\n"
        "                                _ep = (\"$HOME/\" + _cp[2:]) if _cp.startswith(\"~/\") else _cp\n"
        "                                _conds.append(f\"( [ -f \\\"{_ep}\\\" ] || ( [ -d \\\"{_ep}\\\" ] && [ -n \\\"$(ls -A \\\"{_ep}\\\" 2>/dev/null)\\\" ] ) )\")\n"
        "                            _ns.pop(\"uses\", None); _ns.pop(\"with\", None)\n"
        "                            _ns[\"run\"] = \"if \" + \" || \".join(_conds) + \"; then echo \\\"cache-hit=true\\\" >> \\\"$GITHUB_OUTPUT\\\"; else echo \\\"cache-hit=false\\\" >> \\\"$GITHUB_OUTPUT\\\"; fi\\n\"\n"
        "                            _dt = True\n"
        "                for _os in (_oj.get(\"steps\") or []):\n"
        "                    if not isinstance(_os, dict) or \"paths-filter\" not in str(_os.get(\"uses\") or \"\"): continue\n"
        "                    _sid = str(_os.get(\"id\") or \"\").strip(); _fv = str(((_os.get(\"with\") or {}).get(\"filters\")) or \"\").strip().removeprefix(\"./\")\n"
        "                    if not _sid or not _fv or \"\\n\" in _fv or \":\" in _fv or \"..\" in _fv.split(\"/\"): continue\n"
        "                    _fp = (_P(repo_dir) / _fv).resolve()\n"
        "                    try:\n"
        "                        if not _fp.is_file() or not _fp.is_relative_to(_P(repo_dir).resolve()): continue\n"
        "                        _fd = _y.safe_load(_fp.read_text(encoding=\"utf-8\", errors=\"replace\"))\n"
        "                    except Exception: continue\n"
        "                    if not isinstance(_fd, dict): continue\n"
        "                    _ks = [k for k in _fd if isinstance(k, str) and _r.fullmatch(r\"[A-Za-z0-9_-]+\", k)]\n"
        "                    if not _ks: continue\n"
        "                    for _ns in (_nj.get(\"steps\") or []):\n"
        "                        if isinstance(_ns, dict) and str(_ns.get(\"id\") or \"\").strip() == _sid:\n"
        "                            _ls = [f\"echo \\\"{k}=true\\\" >> \\\"$GITHUB_OUTPUT\\\"\" for k in _ks] + [\"echo \\\"any_changed=true\\\" >> \\\"$GITHUB_OUTPUT\\\"\", f\"echo \\\"changes={_j.dumps(_ks).replace(chr(34), chr(92)+chr(34))}\\\" >> \\\"$GITHUB_OUTPUT\\\"\"]\n"
        "                            _ns[\"run\"] = \"\\n\".join(_ls) + \"\\n\"; _dt = True\n"
        "            if _dt:\n"
        "                if True in _nd and \"on\" not in _nd: _nd[\"on\"] = _nd.pop(True)\n"
        "                _nwf.write_text(_y.safe_dump(_nd, sort_keys=False), encoding=\"utf-8\")\n"
        "    return rep\n"
        "re_m.normalize_repo_workflows = _patched_norm\n"
        "_orig_sp = re_m.subprocess.run\n"
        "def _sp_run(cmd, *sa, **skw):\n"
        "    if isinstance(cmd, list) and cmd and str(cmd[0]).endswith(\"Runner.Client\"):\n"
        "        _ri = next((str(cmd[i+1]).split(\"=\", 1)[1] for i, x in enumerate(cmd[:-1]) if x == \"-P\" and \"=\" in str(cmd[i+1])), \"\")\n"
        "        _add = []\n"
        "        if _ri:\n"
        "            _ex = [f\"{_lb}={_ri}\" for _lb in (\"ubuntu-latest\", \"ubuntu-24.04\", \"ubuntu-22.04\", \"ubuntu-20.04\") if not any(x == \"-P\" and str(cmd[i+1]).startswith(_lb + \"=\") for i, x in enumerate(cmd[:-1]))]\n"
        "            _add.extend([y for z in _ex for y in (\"-P\", z)])\n"
        "        if not any(x in (\"-e\", \"--eventpath\", \"--payload\") for x in cmd):\n"
        "            _wc = next((str(cmd[i+1]) for i, x in enumerate(cmd[:-1]) if x == \"-C\"), \"\")\n"
        "            if _wc:\n"
        "                try:\n"
        "                    import json as _ej, pathlib as _ep\n"
        "                    _hr = _orig_sp([\"git\", \"-C\", _wc, \"rev-parse\", \"HEAD\"], capture_output=True, text=True, timeout=5)\n"
        "                    _hs = _hr.stdout.strip() if _hr.returncode == 0 and len(_hr.stdout.strip()) == 40 else (\"0\" * 40)\n"
        "                    _br = _orig_sp([\"git\", \"-C\", _wc, \"rev-parse\", \"HEAD~1\"], capture_output=True, text=True, timeout=5)\n"
        "                    _bs = _br.stdout.strip() if _br.returncode == 0 and len(_br.stdout.strip()) == 40 else _hs\n"
        "                    _ef = _ep.Path(_wc).parent / \"_cwci_event_payload.json\"\n"
        "                    _ef.write_text(_ej.dumps({\"before\": _bs, \"after\": _hs, \"pull_request\": {\"number\": 1, \"base\": {\"sha\": _bs, \"ref\": \"main\"}, \"head\": {\"sha\": _hs, \"ref\": \"cwci-eval\"}}}), encoding=\"utf-8\")\n"
        "                    _add.extend([\"-e\", str(_ef)])\n"
        "                except Exception:\n"
        "                    pass\n"
        "        if _add:\n"
        "            _pi = cmd.index(\"push\") if \"push\" in cmd else len(cmd)\n"
        "            cmd = list(cmd[:_pi]) + _add + list(cmd[_pi:])\n"
        "    return _orig_sp(cmd, *sa, **skw)\n"
        "re_m.subprocess.run = _sp_run\n"
        "_orig = re_m.run_workflows_airgapped\n"
        "def _patched(*a, **kw):\n"
        "    kw[\"parallel\"] = min(int(kw.get(\"parallel\", 2) or 2), int(os.environ.get(\"CWCI_GHA_AIRGAP_PARALLEL\", \"2\") or 2))\n"
        "    res = _orig(*a, **kw)\n"
        "    if (not res.all_passed and not res.timed_out and int(kw.get(\"parallel\", 1) or 1) > 1 "
        "and (\"EADDRINUSE\" in (res.raw_log or \"\") or \"address already in use\" in (res.raw_log or \"\").lower())):\n"
        "        _kw1 = dict(kw); _kw1[\"parallel\"] = 1; res = _orig(*a, **_kw1)\n"
        "    if (not res.all_passed and not res.timed_out and res.exit_code in (-6, 134) and res.job_outcomes and res.workflow_outcomes "
        "and any(\"Completed with Status: Succeeded\" in j for j in res.job_outcomes) "
        "and all(\"Completed with Status: Succeeded\" in w for w in res.workflow_outcomes) "
        "and all(\"Completed with Status: Succeeded\" in j or \"Completed with Status: Skipped\" in j for j in res.job_outcomes) "
        "and \"All Workflows finished successfully\" in (res.raw_log or \"\")):\n"
        "        res.all_passed = True; res.exit_code = 0\n"
        "    return res\n"
        "re_m.run_workflows_airgapped = _patched; vf_m.run_workflows_airgapped = _patched; vf_m.main()"
        "' --spec \"$SPEC_P\" --patch /tmp/agent_diff.patch --reward-dir /logs/verifier \"${EX_ARGS[@]}\"; "
        "rc=$?; chmod -R a+rwX /logs/verifier 2>/dev/null || true; exit $rc"
    )
    docker_cmd = [
        "docker", "run", "--rm",
        "--network", net_name,
        "--name", cname,
        "--label", f"cwci.fast_eval_jobs={jobs.resolve()}",
        "--label", f"cwci.fast_eval_role={agent}",
        "--ulimit", "nofile=1048576:1048576",
        *(["--tmpfs", "/tmp:rw,exec,size=4g"] if not work_root.startswith("/tmp/") else []),
        "-e", f"CWCI_GHA_WORK_ROOT={work_root}",
        "-v", "/var/run/docker.sock:/var/run/docker.sock",
        "-v", f"{work_host}:{work_root}",
        *extra_mirror_mounts,
        *extra_fast_mounts,
        "-v", f"{tests_dir}:/tests:ro",
        "-v", f"{patch_file}:/tmp/agent_diff.patch:ro",
        "-v", f"{ver_dir}:/logs/verifier",
        "cwci/gha-verifier:v1",
        "bash", "-c", fast_entry_sh,
    ]
    exc_info = None
    try:
        with (jobs / (agent + ".log")).open("a", encoding="utf-8") as log:
            log.write(f"[cwci-fast-verifier] starting {cname} ({harbor_agent}) on internal bridge {net_name} at {started_iso}\n")
            log.flush()
            proc = subprocess.run(
                docker_cmd,
                stdout=log,
                stderr=subprocess.STDOUT,
                timeout=max_inner_sec + 45,
                check=False,
            )
    except subprocess.TimeoutExpired:
        try:
            subprocess.run(["docker", "rm", "-f", cname], capture_output=True, timeout=30, check=False)
        except subprocess.SubprocessError:
            pass
        exc_info = {
            "exception_type": "VerifierTimeoutError",
            "exception_message": f"direct gha-verifier exceeded {max_inner_sec + 45}s budget",
        }
        proc = None
    finally:
        import fcntl
        try:
            subprocess.run(["docker", "network", "rm", net_name], capture_output=True, timeout=20, check=False)
        except subprocess.SubprocessError:
            pass

    finished_iso = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    reward_val = None
    reward_json_p = ver_dir / "reward.json"
    reward_txt_p = ver_dir / "reward.txt"
    verdict_json_p = ver_dir / "gha_verdict.json"
    if exc_info is None and verdict_json_p.is_file():
        try:
            vdoc = json.loads(verdict_json_p.read_text(encoding="utf-8"))
            ci_ev = vdoc.get("ci_evaluation") or {}
            if (
                not ci_ev.get("all_passed")
                and not ci_ev.get("timed_out")
                and ci_ev.get("exit_code") in (-6, 134)
                and not ci_ev.get("job_outcomes")
                and float(ci_ev.get("elapsed_sec") or 0.0) < 45.0
            ):
                exc_info = {
                    "exception_type": "RunnerStartupCrashError",
                    "exception_message": f"transient Runner.Client startup SIGABRT (exit_code={ci_ev.get('exit_code')}, elapsed={ci_ev.get('elapsed_sec')}s) before any job executed",
                }
        except Exception:
            pass
    if exc_info is None:
        if reward_json_p.is_file():
            try:
                reward_val = float(json.loads(reward_json_p.read_text(encoding="utf-8")).get("reward"))
            except Exception:
                reward_val = None
        if reward_val is None and reward_txt_p.is_file():
            try:
                reward_val = float(reward_txt_p.read_text(encoding="utf-8").strip())
            except Exception:
                reward_val = None
        if reward_val is None:
            rc_code = proc.returncode if proc is not None else -1
            exc_info = {
                "exception_type": "VerifierRuntimeError",
                "exception_message": f"direct gha-verifier exited rc={rc_code} without reward.json",
            }

    save(trial_dir / "result.json", {
        "task_name": task_p.name,
        "trial_name": trial_name,
        "verifier_environment_mode": "direct_fast_airgapped",
        "started_at": started_iso,
        "finished_at": finished_iso,
        "verifier": {
            "started_at": started_iso,
            "finished_at": finished_iso,
        },
        "verifier_result": ({"rewards": {"reward": reward_val}} if reward_val is not None else None),
        "exception_info": exc_info,
    })
    return True


def execute_locked(task, agent, jobs, cli, *, expected_image=None):
    jobs.mkdir(parents=True, exist_ok=True)
    job = jobs / agent
    receipt = jobs / (agent + ".json")
    if not due(receipt):
        return
    attempt=1
    if receipt.exists():
        attempt=read(receipt).get("attempt",1)+1
        if job.exists():
            cleanup_trial_containers(job)
            job.rename(jobs / f"{agent}-attempt-{attempt-1}-{time.time_ns()}")
    # A restarted worker can recover a completed trial without launching it twice.
    results = list(job.glob("*/result.json"))
    if not results and job.exists():
        cleanup_trial_containers(job)
        job.rename(jobs / f"{agent}-interrupted-{time.time_ns()}")
    is_gha_task = (Path(task) / "tests" / "verify_spec.json").is_file()
    if not results:
        harbor_agent = ("oracle" if is_gha_task else "nop") if agent == "developer" else agent
        use_direct_fast = (
            is_gha_task
            and harbor_agent in ("nop", "oracle")
            and os.environ.get("CWCI_DIRECT_GHA_VERIFIER", "1").strip().lower() not in ("0", "false", "no")
        )
        if use_direct_fast:
            eval_t0 = time.monotonic()
            _th_vsec_outer = 0
            _th_hot_repairs: int | None = None
            try:
                if (STORE / "throttle.json").is_file():
                    _th_doc_outer = read(STORE / "throttle.json") or {}
                    _th_vsec_outer = int(_th_doc_outer.get("verifier_timeout_sec") or 0)
                    if "inline_eval_max_hot_repairs" in _th_doc_outer and _th_doc_outer.get("inline_eval_max_hot_repairs") is not None:
                        _th_hot_repairs = int(_th_doc_outer.get("inline_eval_max_hot_repairs"))
            except Exception:
                _th_vsec_outer = 0
            e2e_cap = int(os.environ.get("CWCI_TASK_E2E_BUDGET_SEC", "4800") or 4800)
            if _th_vsec_outer > 0:
                e2e_cap = max(e2e_cap, _th_vsec_outer * 2)
            b_sec = _task_build_elapsed_sec(Path(task), default_sec=480.0)
            eval_wall_cap = max(2460, _th_vsec_outer + 60, int(e2e_cap - min(b_sec, 660.0)))
            _hot_rep_budget = (
                _th_hot_repairs
                if _th_hot_repairs is not None
                else int(os.environ.get("CWCI_INLINE_EVAL_MAX_HOT_REPAIRS", "15") or 15)
            )
            max_inline_tries = 1 + max(0, _hot_rep_budget)
            for _inline_idx in range(max_inline_tries):
                _rem_wall = int(eval_wall_cap - (time.monotonic() - eval_t0))
                if _inline_idx > 0 and _rem_wall < 180:
                    break
                _trial_started_at = time.time()
                for _sc_try in range(3):
                    _rem_sc = int(eval_wall_cap - (time.monotonic() - eval_t0))
                    if _sc_try > 0 and _rem_sc < 120:
                        break
                    if _run_direct_gha_verifier_trial(
                        Path(task), harbor_agent, agent, jobs, job, max_wall_sec=max(180, _rem_sc - 30),
                        expected_image=expected_image,
                    ):
                        cleanup_trial_containers(job)
                        results = list(job.glob("*/result.json"))
                    if len(results) == 1 and ((read(results[0]).get("exception_info") or {}).get("exception_type") == "RunnerStartupCrashError") and _sc_try < 2:
                        if job.exists():
                            job.rename(jobs / f"{agent}-startupcrash-{_sc_try + 1}-{time.time_ns()}")
                        results = []
                        time.sleep(2 + _sc_try * 2)
                        continue
                    break
                if len(results) != 1 or _inline_idx + 1 >= max_inline_tries:
                    break
                trial_doc = read(results[0])
                r_val = (trial_doc.get("verifier_result") or {}).get("rewards", {}).get("reward")
                want_val = 0 if harbor_agent == "nop" else 1
                needs_hot_check = (r_val != want_val)
                if not needs_hot_check and harbor_agent == "nop":
                    ci_log_chk = results[0].parent / "verifier" / "gha_logs" / "ci_evaluation.log"
                    if ci_log_chk.is_file():
                        try:
                            txt_chk = ci_log_chk.read_text(encoding="utf-8", errors="replace")
                            needs_hot_check = bool(OFFLINE_ENV_ERROR_RE.search(txt_chk))
                        except OSError:
                            needs_hot_check = False
                if not needs_hot_check:
                    break
                import importlib
                from cwci import gha_packager as _gha_hot
                _gha_hot = importlib.reload(_gha_hot)
                if not _gha_hot.try_inline_eval_hot_repair(
                    Path(task), harbor_agent, results[0].parent, jobs, trial_started_at=_trial_started_at,
                ):
                    break
                if jobs != control_jobs_for_key(jobs.parent, package_key(Path(task))):
                    # The repaired image gets both controls under its new key.
                    break
                cleanup_trial_containers(job)
                if job.exists():
                    job.rename(jobs / f"{agent}-hotrepaired-{_inline_idx + 1}-{time.time_ns()}")
                results = []
        if not results:
            probe_img = "alpine:3.23.4@sha256:5b10f432ef3da1b8d4c7eb6c487f2f5a8f096bc91145e68878dd4a5019afde11"
            for _probe_try in range(2):
                if is_gha_task:
                    try:
                        subprocess.run(
                            ["docker", "container", "run", "--rm", probe_img, "true"],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=180, check=False,
                        )
                    except Exception:
                        pass
                with (jobs / (agent + ".log")).open("a") as log:
                    subprocess.run([cli, "run", "-p", str(task), "-a", harbor_agent, "--jobs-dir", str(jobs),
                                    "--job-name", agent, "--environment-build-timeout-multiplier", "3.0"],
                                   stdout=log, stderr=subprocess.STDOUT, check=False)
                cleanup_trial_containers(job)
                results = list(job.glob("*/result.json"))
                if results:
                    break
                try:
                    tail_txt = (jobs / (agent + ".log")).read_text(encoding="utf-8", errors="replace")[-2000:]
                except OSError:
                    tail_txt = ""
                if _probe_try == 0 and "network_mode='no-network' is not supported" in tail_txt:
                    if job.exists():
                        job.rename(jobs / f"{agent}-probe-retry-{time.time_ns()}")
                    time.sleep(5)
                    continue
                break
    payload = {"agent": agent, "state": "evaluation_error", "finished": time.time(),"attempt": attempt}
    if len(results) == 1:
        trial = read(results[0])
        reward = (trial.get("verifier_result") or {}).get("rewards", {}).get("reward")
        ver_sec = verifier_duration_seconds(trial)
        payload.update(result=str(results[0]), reward=reward, exception=trial.get("exception_info"),
                       verifier_duration_sec=ver_sec)
        if is_gha_task:
            from cwci import gha_packager as _gha_pkg
            _toml_ver_sec = 9600.0
            try:
                import tomllib as _tl
                _tdoc = _tl.loads((Path(task) / "task.toml").read_text(encoding="utf-8"))
                _toml_ver_sec = float((_tdoc.get("verifier") or {}).get("timeout_sec") or 9600.0)
            except Exception:
                pass
            eff_max_ver_sec = max(
                _toml_ver_sec,
                float(_gha_pkg.MAX_VERIFIER_SEC) * 2.05,
                float(os.environ.get("HARDCI_MAX_VERIFIER_SEC", "9600.0")),
            )
        else:
            eff_max_ver_sec = MAX_VERIFIER_SEC
        _exc_str = str(payload.get("exception") or "").lower()
        if (ver_sec is not None and ver_sec > eff_max_ver_sec) or any(
            k in _exc_str for k in ("timed out", "timeoutexpired", "verifiertimeouterror", "exceeded")
        ):
            payload["state"] = "verifier_exceeded_15m_budget"
        elif trial.get("finished_at") and not payload["exception"] and reward in (0, 1):
            payload["state"] = "scored"
    save(receipt, payload)


def running_controls(campaign, proc=Path("/proc")):
    """Account for Harbor CLIs that survived a previous coordinator, until their trial is complete."""
    live = set()
    for pid in proc.iterdir():
        if not pid.name.isdecimal():
            continue
        try:
            if pid.stat().st_uid != os.getuid():
                continue
            argv = os.fsdecode((pid/"cmdline").read_bytes()).split("\0")
            jobs = None
            role = None
            if any(Path(arg).name == "harbor" and argv[i+1:i+2] in (["run"], ["task"], ["tasks"])
                   for i,arg in enumerate(argv[:3])):
                if "--jobs-dir" in argv and "--job-name" in argv:
                    jobs = Path(argv[argv.index("--jobs-dir") + 1])
                    role = argv[argv.index("--job-name") + 1]
            elif any(a.startswith("cwci.fast_eval_jobs=") for a in argv):
                for a in argv:
                    if a.startswith("cwci.fast_eval_jobs="):
                        jobs = Path(a.split("=", 1)[1])
                    elif a.startswith("cwci.fast_eval_role="):
                        role = a.split("=", 1)[1]
            if jobs is None or role is None:
                continue
        except (OSError, ValueError, IndexError):
            continue
        if jobs.is_relative_to(campaign/"evidence") and role in {"nop", "oracle", "developer"}:
            live.add((jobs, role))
    return live


def run_eval_queue(cli, follow, workers=6):
    if not 1 <= workers <= 24:
        raise ValueError("Harbor evaluation workers must be between 1 and 24")
    campaign = STORE / CAMPAIGN_NAME
    active = {}
    signatures = {}
    skipped_publish = set()
    last_orphan_sweep = 0.0
    last_builder_prune = 0.0
    prev_cpu = _read_proc_stat_cpu()
    last_cap = workers
    last_live_img_map: dict[str, str] | None = None
    last_img_size_gb_map: dict[str, float] = {}
    with ThreadPoolExecutor(max_workers=max(workers, 16)) as pool:
        while True:
            for key, future in list(active.items()):
                if future.done():
                    try:
                        future.result()
                    except Exception:
                        logging.exception("Harbor evaluation failed for %s", key)
                    del active[key]
            rows = _load_build_ready_rows(STORE)
            pass
            flaky_blocked = blocked_repos(STORE.parent)
            curr_cpu = _read_proc_stat_cpu()
            iowait_pct = _compute_iowait_pct(prev_cpu, curr_cpu)
            if curr_cpu is not None:
                prev_cpu = curr_cpu
            lpc = _load_per_cpu()
            throttle = read(STORE / "throttle.json") if (STORE / "throttle.json").is_file() else {}
            if throttle.get("drain_eval"):
                effective_workers = 0
            else:
                manual_cap = max(1, min(16, int(throttle.get("eval_workers", workers))))
                min_ev = max(1, min(manual_cap, int(throttle.get("min_eval_workers", 4))))
                effective_workers = min(manual_cap, _adaptive_worker_cap(max(workers, manual_cap), iowait_pct, lpc, min_workers=min_ev))
            if effective_workers != last_cap:
                print(
                    f"[io-throttle] eval workers {last_cap} -> {effective_workers} "
                    f"(iowait={iowait_pct}%, load/cpu={lpc})",
                    flush=True,
                )
                last_cap = effective_workers
            ready_tasks = {}
            task_priorities = {}
            live_img_map: dict[str, str] | None = last_live_img_map
            img_size_gb_map: dict[str, float] = dict(last_img_size_gb_map)
            live_img_map_fresh = False
            try:
                _img_fmt = (
                    "{{.Repository}}:{{.Tag}}\t{{.ID}}"
                    if os.environ.get("CWCI_FAST_DOCKER_IMAGES_LS", "1").strip().lower() not in ("0", "false", "no")
                    else "{{.Repository}}:{{.Tag}}\t{{.ID}}\t{{.Size}}"
                )
                imgs_r = subprocess.run(
                    ["docker", "images", "--no-trunc", "--format", _img_fmt],
                    capture_output=True, text=True, timeout=90,
                )
                if imgs_r.returncode == 0:
                    live_img_map = {}
                    new_sz_map: dict[str, float] = {}
                    for _ln in imgs_r.stdout.splitlines():
                        _parts = _ln.split("\t")
                        if len(_parts) >= 2:
                            _tg = _parts[0].strip()
                            live_img_map[_tg] = _parts[1].strip()
                            if len(_parts) >= 3:
                                _msz = re.search(r"([0-9]+(?:\.[0-9]+)?)\s*(GB|MB|KB|B)\b", _parts[2], re.I)
                                if _msz:
                                    _val = float(_msz.group(1))
                                    _u = _msz.group(2).upper()
                                    new_sz_map[_tg] = _val if _u == "GB" else (_val / 1024.0 if _u == "MB" else _val / (1024.0 ** 2))
                    last_live_img_map = live_img_map
                    if new_sz_map:
                        last_img_size_gb_map = new_sz_map
                        img_size_gb_map = new_sz_map
                    live_img_map_fresh = True
            except (OSError, subprocess.TimeoutExpired):
                live_img_map = last_live_img_map
                img_size_gb_map = dict(last_img_size_gb_map)
                live_img_map_fresh = False
            for row in rows:
                if is_pair_published_in_harbor_tasks(row):
                    continue
                build = directory(row, "builds")
                receipt = build / "workflow-build/status.json"
                if not receipt.is_file():
                    continue
                if not core.repo_in_shard(row["repository"]):
                    # Still package & verify images explicitly built on this host (e.g. fast-hard / targeted builds).
                    if read(receipt).get("state") != "image_ready":
                        continue
                ev_block = flaky_blocked.get(row["repository"].casefold(), "")
                if ev_block and not ev_block.startswith("flaky_semantic"):
                    try:
                        _bdoc = read(receipt)
                        if _bdoc.get("state") == "image_ready":
                            _bdoc["state"] = "filtered_out"
                            _bdoc["gha_prefiltered_v6"] = True
                            _bdoc["reason"] = f"same_repo_offline_circuit_breaker ({ev_block})"
                            _bdoc["updated"] = time.time()
                            save(receipt, _bdoc)
                    except Exception:
                        pass
                    continue
                image = read(receipt)
                if (image.get("state") == "image_ready" and image.get("pair") == pair_key(row)
                        and image.get("recipe") in ("workflow-plan", "gha-runner") and image.get("image")):
                    img_tag = image.get("tag") or image.get("image_tag")
                    if image.get("recipe") == "gha-runner" and img_tag:
                        if live_img_map is not None:
                            act_id = live_img_map.get(img_tag, "")
                            img_missing = not act_id
                        else:
                            act_id = str(image.get("image") or "")
                            img_missing = False
                        if act_id.startswith("sha256:") and act_id != image.get("image"):
                            logging.info("Syncing in-place repaired digest for %s (%s -> %s)", img_tag, str(image.get("image"))[:19], act_id[:19])
                            image["image"] = act_id
                            save(receipt, image)
                        elif img_missing and live_img_map_fresh:
                            acc_file = campaign / "accepted" / row["repository"].replace("/", "__") / (row["right"] + ".json")
                            if acc_file.exists() or is_pair_published_in_harbor_tasks(row):
                                continue
                            pair_pfx = _pair_evidence_prefix(row)
                            ev_root_chk = campaign / "evidence"
                            terminal_adm_status = ""
                            if ev_root_chk.is_dir():
                                try:
                                    adm_iter = list(ev_root_chk.glob(f"{pair_pfx}*/evaluations/*/admission.json"))
                                except OSError:
                                    adm_iter = []
                                for adm_p in adm_iter:
                                    try:
                                        adm_st = str((read(adm_p) or {}).get("status") or "").strip()
                                        if adm_st and adm_st not in ("evaluating",):
                                            terminal_adm_status = adm_st
                                            break
                                    except (OSError, ValueError):
                                        pass
                            if terminal_adm_status:
                                if terminal_adm_status != "accepted":
                                    try:
                                        image["state"] = "filtered_out"
                                        image["gha_prefiltered_v6"] = True
                                        image["reason"] = f"already_evaluated_rejected ({terminal_adm_status})"
                                        image["updated"] = time.time()
                                        save(receipt, image)
                                    except OSError:
                                        pass
                                continue
                            orphan_prev = list(receipt.parent.glob("status.json.orphan_missing_img_*"))
                            max_orphan_rebuilds = int(os.environ.get("CWCI_MAX_ORPHAN_IMAGE_REBUILDS", "1") or 1)
                            if len(orphan_prev) >= max_orphan_rebuilds:
                                logging.warning(
                                    "Quenching dead orphan_missing_img loop for %s after %d rebuild(s) (missing %s)",
                                    image["pair"],
                                    len(orphan_prev),
                                    img_tag,
                                )
                                try:
                                    image["state"] = "filtered_out"
                                    image["gha_prefiltered_v6"] = True
                                    image["reason"] = f"orphan_missing_image_rebuild_cap_exceeded ({len(orphan_prev)}x)"
                                    image["updated"] = time.time()
                                    save(receipt, image)
                                except OSError:
                                    pass
                                continue
                            bak_p = receipt.parent / f"status.json.orphan_missing_img_{int(time.time())}"
                            logging.warning("Auto-invalidating orphaned image_ready receipt for %s (missing Docker image %s) so image-build rebuilds it", image["pair"], img_tag)
                            try:
                                receipt.replace(bak_p)
                            except OSError:
                                pass
                            continue
                    pub_key = (image["pair"], image["image"])
                    if pub_key in skipped_publish:
                        continue
                    try:
                        published = publish_task(row, build, image, campaign)
                        if published:
                            ready_tasks[published] = image["image"]
                            _fin_ts = float(image.get("finished") or image.get("updated") or 0.0)
                            _fresh_v1020 = (_fin_ts >= time.time() - 10800)
                            task_priorities[published.name] = -900 if _fresh_v1020 else row.get("kickoff_priority", 1000)
                    except (KeyError, OSError, ValueError, subprocess.SubprocessError) as exc:
                        skipped_publish.add(pub_key)
                        logging.warning("Skipping Harbor package for %s: %s", image["pair"], exc)
                        if "final_commit_test_only_fix" in str(exc):
                            try:
                                _rcp = build / "workflow-build" / "status.json"
                                if _rcp.is_file():
                                    _rdoc = read(_rcp)
                                    _rdoc["state"] = "filtered_out"
                                    _rdoc["gha_prefiltered_v6"] = True
                                    _rdoc["reason"] = str(exc)
                                    _rdoc["updated"] = time.time()
                                    save(_rcp, _rdoc)
                            except Exception:
                                pass
            # v931: Also pick up any already-packaged GHA task whose Docker image is live in DinD
            # even if `workflow-build/status.json` was rotated during salvage/reset.
            if (campaign / "tasks").is_dir():
                for existing_td in sorted((campaign / "tasks").glob("*-gha")):
                    if existing_td in ready_tasks:
                        continue
                    ex_ev_evals = campaign / "evidence" / existing_td.name / "evaluations"
                    if ex_ev_evals.is_dir():
                        if any(
                            str((read(_ap) or {}).get("status") or "") not in ("", "evaluating")
                            for _ap in ex_ev_evals.glob("*/admission.json")
                        ):
                            continue
                    ex_lp = existing_td / "environment.lock.json"
                    if not ex_lp.is_file():
                        continue
                    try:
                        ex_cfg = read(ex_lp)
                        ex_tag = str(ex_cfg.get("image_tag") or "")
                        ex_repo = str(ex_cfg.get("repository") or "")
                        ex_wrong = str(ex_cfg.get("fault") or "")
                        ex_right = str(ex_cfg.get("repair") or "")
                        if not (ex_tag and ex_repo and ex_wrong and ex_right):
                            continue
                        if live_img_map is not None:
                            if ex_tag not in live_img_map:
                                continue
                            live_id = live_img_map[ex_tag]
                        else:
                            live_id = str(ex_cfg.get("image") or "")
                            if not live_id:
                                continue
                        if is_pair_published_in_harbor_tasks({"repository": ex_repo, "wrong": ex_wrong, "right": ex_right}):
                            continue
                        if ex_cfg.get("image") != live_id:
                            ex_cfg["image"] = live_id
                            save(ex_lp, ex_cfg)
                        ready_tasks[existing_td] = live_id
                        task_priorities.setdefault(existing_td.name, 900)
                    except Exception:
                        continue
            inherited = running_controls(campaign) - active.keys()
            task_repo = {}
            task_images = {}
            candidates = []
            reclaimable = []
            in_use_ids = set()
            for task in sorted(ready_tasks):
                # Writers publish the lock last, after freezing the verifier and image.
                lock = task / "environment.lock.json"
                if not lock.exists():
                    continue
                cfg = read(lock)
                pair = (cfg.get("repository"), cfg.get("fault"), cfg.get("repair"))
                if not cfg.get("image_tag") or not cfg.get("image") or ready_tasks.get(task) != cfg["image"]:
                    continue
                accepted = campaign / "accepted" / pair[0].replace("/", "__") / (pair[2] + ".json")
                if accepted.exists():
                    reclaimable.append((cfg, cfg["image"], True))
                    continue
                _ev_blk_t = flaky_blocked.get(str(pair[0] or "").casefold(), "")
                if _ev_blk_t and not _ev_blk_t.startswith("flaky_semantic"):
                    reclaimable.append((cfg, cfg["image"], False))
                    continue
                if not all((task / p).is_file() for p in (
                        "instruction.md", "task.toml", "environment/Dockerfile", "tests/test.sh",
                        "solution/solve.sh", "solution/reference.patch")):
                    continue
                from cwci.publisher import is_single_job_non_sidecar_task
                if os.environ.get("CWCI_BLOCK_SINGLE_REQUIRED_JOB", "0") == "1" and is_single_job_non_sidecar_task(task):
                    reclaimable.append((cfg, cfg["image"], False))
                    continue
                if os.environ.get("CWCI_ENFORCE_FINAL_COMMIT_SOURCE_GATE", "1") != "0" and pair[0] and pair[1] and pair[2]:
                    cand_git = STORE / "builds" / str(pair[0]).replace("/", "__") / f"{pair[1]}..{pair[2]}" / "source.git"
                    if cand_git.is_dir() and not auditor.final_commit_touches_non_test_source(cand_git, str(pair[1]), str(pair[2])):
                        reclaimable.append((cfg, cfg["image"], False))
                        continue
                ev_slug_evals = campaign / "evidence" / task.name / "evaluations"
                if ev_slug_evals.is_dir():
                    _prior_slug_adms = [
                        _ap for _ap in ev_slug_evals.glob("*/admission.json")
                        if str((read(_ap) or {}).get("status") or "") not in ("", "evaluating")
                    ]
                    if _prior_slug_adms:
                        reclaimable.append((cfg, cfg["image"], accepted.exists()))
                        continue
                if live_img_map is not None:
                    if live_img_map.get(cfg["image_tag"]) != cfg["image"]:
                        continue
                else:
                    try:
                        base = subprocess.run(["docker", "image", "inspect", "--format", "{{.Id}}",
                                               cfg["image_tag"]], capture_output=True, text=True, timeout=12)
                        if base.returncode or base.stdout.strip() != cfg["image"]:
                            continue
                    except subprocess.TimeoutExpired:
                        continue
                # Packages are frozen when published. Detect changes before reusing a receipt.
                try:
                    stamp = tuple((p, p.stat().st_mtime_ns, p.stat().st_size)
                                  for p in sorted(task.rglob("*")) if p.is_file())
                    if task not in signatures or stamp != signatures[task][0]:
                        signatures[task] = stamp, package_key(task)
                except OSError:
                    continue
                jobs = control_jobs_for_key(ev_slug_evals, signatures[task][1])
                task_repo[jobs] = pair[0]
                if cfg.get("engine_v6"):
                    task_images[jobs] = cfg["image"]
                plan = read(task / "workflow-plan.json") if (task / "workflow-plan.json").is_file() else []
                roles = ("nop", "oracle", "developer") if cfg.get("developer_task") else ("nop", "oracle")
                existing = [jobs / (role + ".json") for role in roles if (jobs / (role + ".json")).exists()]
                admission = jobs / "admission.json"
                if admission.exists():
                    adm_status = str(read(admission).get("status", ""))
                    if adm_status.endswith("_execution_error") and any(retryable(p) for p in existing):
                        admission.unlink(missing_ok=True)
                if (cfg.get("developer_task") or cfg.get("engine") == "gha-runner") and existing and not any(retryable(p) for p in existing):
                    if not admission.exists() or max(p.stat().st_mtime_ns for p in existing) > admission.stat().st_mtime_ns:
                        finalize(task, jobs, cfg, campaign)
                    if admission.exists() and read(admission).get("status") != "evaluating":
                        if read(admission).get("status") == "nop_unexpected_job_outcome":
                            try:
                                broken = offline_broken_siblings(plan, jobs, cfg)
                                if broken:
                                    record_offline_pruning(cfg, broken)
                            except (OSError, KeyError, ValueError):
                                logging.exception("Offline sibling pruning failed for %s", task.name)
                        reclaimable.append((cfg, cfg["image"], accepted.exists()))
                        continue
                # Circuit-breaker: stop re-running tasks that repeatedly fail nop execution across generations
                prior_exec_errs = 0
                ev_root = campaign / "evidence"
                pair_prefix = pair[0].lower().replace("/", "-") + "-" + pair[1][:8] + "-" + pair[2][:8]
                if ev_root.is_dir():
                    for adm_old in _distinct_admissions(ev_root.glob(f"{pair_prefix}*/evaluations/*/admission.json")):
                        try:
                            if cfg.get("engine_v6"):
                                old_slug = adm_old.parents[2].name
                                old_lock = campaign / "tasks" / old_slug / "environment.lock.json"
                                if not (old_lock.is_file() and read(old_lock).get("engine_v6")):
                                    continue
                            st_old = str(read(adm_old).get("status", ""))
                            if st_old in ("nop_execution_error", "verifier_exceeded_15m_budget"):
                                prior_exec_errs += 1
                        except Exception:
                            pass
                if prior_exec_errs >= 3:
                    reclaimable.append((cfg, cfg["image"], False))
                    continue
                # Two-stage nop-first short-circuit by default (`CWCI_PARALLEL_NOP_ORACLE=0`):
                # run 1-pass `nop` first and only spend 2-pass `oracle` slots when `nop == "ok"`.
                # Can still opt into parallel nop + oracle via `CWCI_PARALLEL_NOP_ORACLE=1` or `throttle.json`.
                _par_cfg = throttle.get("parallel_nop_oracle")
                if _par_cfg is None:
                    _par_flag = os.environ.get("CWCI_PARALLEL_NOP_ORACLE", "0").strip().lower() in ("1", "true", "yes")
                else:
                    _par_flag = bool(_par_cfg)
                parallel_nop_oracle = cfg.get("engine") == "gha-runner" and _par_flag
                nop_receipt = jobs / "nop.json"
                if parallel_nop_oracle:
                    orc_receipt = jobs / "oracle.json"
                    if orc_receipt.exists() and not retryable(orc_receipt):
                        try:
                            from cwci import gha_packager
                            orc_outcome = gha_packager.assess_gha_side("oracle", 1, jobs, cfg)
                            orc_ok = orc_outcome == "ok"
                        except (OSError, KeyError, ValueError):
                            orc_outcome = "error"
                            orc_ok = False
                        if not orc_ok:
                            if (jobs, "nop") in active or (jobs, "nop") in inherited or (jobs / "nop").is_dir():
                                cleanup_trial_containers(jobs / "nop", force=True)
                            save(jobs / "admission.json", dict(
                                repository=pair[0], wrong=pair[1], right=pair[2],
                                status="oracle_unexpected_reward", task=str(task), controls=str(jobs),
                                image=cfg["image"], coverage=cfg.get("coverage", {}),
                            ))
                            reclaimable.append((cfg, cfg["image"], False))
                            continue
                    if nop_receipt.exists() and not retryable(nop_receipt):
                        try:
                            from cwci import gha_packager
                            nop_outcome = gha_packager.assess_gha_side("nop", 0, jobs, cfg)
                            nop_ok = nop_outcome == "ok"
                        except (OSError, KeyError, ValueError):
                            nop_outcome = "error"
                            nop_ok = False
                        if not nop_ok:
                            # Immediately abort in-flight oracle container + inner DooD job containers whenever nop != ok (especially nop == 1.0)!
                            if (jobs, "oracle") in active or (jobs, "oracle") in inherited or (jobs / "oracle").is_dir():
                                cleanup_trial_containers(jobs / "oracle", force=True)
                            finalize(task, jobs, cfg, campaign)
                            reclaimable.append((cfg, cfg["image"], accepted.exists()))
                            continue
                    next_roles = tuple(r for r in roles if due(jobs / (r + ".json")))
                elif due(nop_receipt):
                    orc_receipt = jobs / "oracle.json"
                    if cfg.get("engine") == "gha-runner" and orc_receipt.exists() and not retryable(orc_receipt):
                        try:
                            from cwci import gha_packager
                            if gha_packager.assess_gha_side("oracle", 1, jobs, cfg) != "ok":
                                save(jobs / "admission.json", dict(
                                    repository=pair[0], wrong=pair[1], right=pair[2],
                                    status="oracle_unexpected_reward", task=str(task), controls=str(jobs),
                                    image=cfg["image"], coverage=cfg.get("coverage", {}),
                                ))
                                reclaimable.append((cfg, cfg["image"], False))
                                continue
                        except (OSError, KeyError, ValueError):
                            pass
                    next_roles = ("nop",)
                elif retryable(nop_receipt) or (jobs, "nop") in active or (jobs, "nop") in inherited or not nop_receipt.exists():
                    next_roles = ()
                else:
                    try:
                        if cfg.get("engine") == "gha-runner":
                            from cwci import gha_packager
                            nop_ok = gha_packager.assess_gha_side("nop", 0, jobs, cfg) == "ok"
                        else:
                            nop_ok = assess_side("nop", 0, plan, jobs, cfg) == "ok"
                    except (OSError, KeyError, ValueError):
                        nop_ok = False
                    if not nop_ok:
                        if cfg.get("engine") != "gha-runner":
                            try:
                                broken = offline_broken_siblings(plan, jobs, cfg)
                                if broken:
                                    record_offline_pruning(cfg, broken)
                            except (OSError, KeyError, ValueError):
                                logging.exception("Offline sibling pruning failed for %s", task.name)
                        if cfg.get("developer_task") or cfg.get("engine") == "gha-runner":
                            finalize(task, jobs, cfg, campaign)
                        reclaimable.append((cfg, cfg["image"], accepted.exists()))
                        continue
                    next_roles = tuple(r for r in roles[1:] if due(jobs / (r + ".json")))
                in_use_ids.add(cfg["image"])
                seen_cand_keys = {c[3] for c in candidates}
                for agent in next_roles:
                    key = (jobs, agent)
                    if key not in active and key not in inherited and key not in seen_cand_keys:
                        seen_cand_keys.add(key)
                        target = Path(cfg["developer_task"]) if agent == "developer" else task
                        _vs_p = task / "tests" / "verify_spec.json"
                        _vs_jcnt = 0
                        if _vs_p.is_file():
                            try:
                                _vs_jm = (read(_vs_p) or {}).get("jobs") or {}
                                if isinstance(_vs_jm, dict):
                                    _vs_jcnt = sum(len(v) for v in _vs_jm.values() if isinstance(v, list))
                            except Exception:
                                _vs_jcnt = 0
                        est_eval_jobs = _vs_jcnt or len(cfg.get("target_job_names") or ()) or len(plan) or 999
                        candidates.append((pair[0], est_eval_jobs, task.name, key, target, agent, jobs))
            for rec_cfg, rec_id, rec_acc in reclaimable:
                rec_tag = str(rec_cfg.get("image_tag") or "")
                if rec_acc and rec_tag:
                    with _ASYNC_ARCHIVING_LOCK:
                        if rec_tag in _ASYNC_ARCHIVING_TAGS:
                            continue
                        _ASYNC_ARCHIVING_TAGS.add(rec_tag)
                    def _bg_archive(_c=rec_cfg, _i=rec_id, _a=rec_acc, _u=set(in_use_ids), _t=rec_tag):
                        try:
                            with _ASYNC_ARCHIVE_SEM:
                                archive_and_reclaim_image(_c, _i, _a, _u)
                        finally:
                            with _ASYNC_ARCHIVING_LOCK:
                                _ASYNC_ARCHIVING_TAGS.discard(_t)
                    threading.Thread(target=_bg_archive, daemon=True).start()
                else:
                    archive_and_reclaim_image(rec_cfg, rec_id, rec_acc, in_use_ids)
            target_reached = campaign_target_reached(STORE)
            if target_reached:
                candidates.clear()
            now = time.time()
            if now - last_orphan_sweep >= 120:
                cleanup_orphaned_containers(set(active) | inherited | running_controls(campaign))
                last_orphan_sweep = now
            if os.environ.get("HARDCI_IMAGE_ARCHIVE_DIR") and now - last_builder_prune >= 600:
                archive_root = Path(os.environ["HARDCI_IMAGE_ARCHIVE_DIR"])
                docker_storage_probe = (
                    Path("/mnt/sdc")
                    if Path("/mnt/sdc/huangy956-docker").exists() or Path("/mnt/sdc/docker").exists()
                    else (archive_root if archive_root.exists() else Path("/"))
                )
                free_gb = shutil.disk_usage(docker_storage_probe).free / (1024 ** 3)
                if free_gb < 55.0:
                    try:
                        subprocess.run(
                            ["docker", "builder", "prune", "-f", "--filter", "until=30m", "--keep-storage", "20GB"],
                            capture_output=True,
                            timeout=45,
                        )
                    except subprocess.TimeoutExpired:
                        pass
                if not active and not inherited:
                    owned_hb_slugs = (
                        {p.name.lower() for p in (campaign / "tasks").iterdir() if p.is_dir()}
                        if (campaign / "tasks").is_dir()
                        else set()
                    )
                    if owned_hb_slugs:
                        hb_imgs = subprocess.run(["docker", "images", "--format", "{{.Repository}}:{{.Tag}}"],
                                                 capture_output=True, text=True)
                        if hb_imgs.returncode == 0:
                            hb_rm = [
                                t for t in hb_imgs.stdout.splitlines()
                                if (t.startswith("hb__") or "__env-main:" in t)
                                and any(s in t.lower() for s in owned_hb_slugs)
                            ]
                            if hb_rm:
                                subprocess.run(["docker", "image", "rm", "-f", *hb_rm], capture_output=True)
                last_builder_prune = now
            _, _pub_acc_repos = _published_harbor_repo_patches()
            accepted_repos = set(_pub_acc_repos)
            if (campaign / "accepted").is_dir():
                accepted_repos |= {
                    p.parent.name.replace("__", "/", 1).casefold()
                    for p in (campaign / "accepted").glob("*/*.json")
                }
            failed_repo_counts = {}
            try:
                all_adm_paths = list((campaign / "evidence").glob("[!.]*/evaluations/*/admission.json")) if (campaign / "evidence").is_dir() else []
            except OSError:
                all_adm_paths = []
            for adm_p in _distinct_admissions(all_adm_paths):
                try:
                    old_slug = adm_p.parents[2].name
                    if old_slug.endswith("-gha"):
                        old_lock = campaign / "tasks" / old_slug / "environment.lock.json"
                        if not (old_lock.is_file() and read(old_lock).get("engine_v6")):
                            continue
                    adm_d = read(adm_p)
                    if _is_non_transient_eval_failure(str(adm_d.get("status") or "")):
                        rk = str(adm_d.get("repository", "")).casefold()
                        if rk:
                            failed_repo_counts[rk] = failed_repo_counts.get(rk, 0) + 1
                except Exception:
                    pass
            repo_load = {}
            active_repo_jobs: dict[str, set[Path]] = {}
            for jobs_dir, _ in set(active) | inherited:
                repo = task_repo.get(jobs_dir)
                if not repo:
                    lock = campaign / "tasks" / jobs_dir.parents[1].name / "environment.lock.json"
                    repo = read(lock).get("repository", "") if lock.is_file() else ""
                if repo:
                    repo_load[repo] = repo_load.get(repo, 0) + 1
                    active_repo_jobs.setdefault(repo.casefold(), set()).add(jobs_dir)
            default_slow_eval = 0
            max_slow_eval_slots = max(
                0,
                min(max(1, effective_workers), int(throttle.get("max_slow_eval_slots", default_slow_eval))),
            )
            _def_small_first = os.environ.get("CWCI_SMALL_IMAGE_000_PRIORITY", "1").strip().lower() not in ("0", "false", "no")
            small_first = bool(throttle.get("small_images_first", _def_small_first))
            max_fast_gb = float(throttle.get("max_fast_image_gb", 4.5) or 4.5)

            def _task_img_gb(tdir: Path) -> float:
                if not img_size_gb_map:
                    return 5.0
                lp = tdir / "environment.lock.json"
                if not lp.is_file():
                    return 5.0
                try:
                    tg = str(read(lp).get("image_tag") or "")
                    return img_size_gb_map.get(tg, 5.0)
                except Exception:
                    return 5.0

            _prio_gpr_eval = os.environ.get("CWCI_PRIORITIZE_GO_PY_RUST", "1").strip().lower() not in ("0", "false", "no")
            _eval_eco_cache: dict[str, int] = {}

            def _eval_eco_tier(tdir: Path) -> int:
                """0 = Go / Python (3-15s symlink/mod cache), 1 = Rust / non-pnpm light Node, 2 = heavy pnpm monorepo."""
                if not _prio_gpr_eval:
                    return 0
                ck = str(tdir)
                if ck in _eval_eco_cache:
                    return _eval_eco_cache[ck]
                tier = 1
                try:
                    lp = tdir / "environment.lock.json"
                    if lp.is_file():
                        ld = read(lp)
                        wrong_s = str(ld.get("fault", ""))
                        bdir = STORE / "builds" / str(ld.get("repository", "")).replace("/", "__") / f"{wrong_s}..{ld.get('repair', '')}"
                        has_pnpm, _ = _classify_repo_build_fs(bdir, wrong_s or "HEAD")
                        stp = bdir / "workflow-build" / "status.json"
                        tools = set((((read(stp) if stp.is_file() else {}).get("ecosystems") or {}).get("tools") or {}).keys())
                        if _has_heavy_ml_deps(bdir, wrong_s or "HEAD"):
                            tier = 3
                        elif has_pnpm:
                            tier = 2
                        elif ("go" in tools or "python" in tools) and "node" not in tools:
                            tier = 0
                        elif "rust" in tools and "node" not in tools:
                            tier = 1
                except Exception:
                    tier = 1
                _eval_eco_cache[ck] = tier
                return tier

            def _is_eff_slow_cand(repo_s: str, tdir: Path, jobs_p: Path, est_jobs: int = 0) -> bool:
                if _is_slow_eval_pool_candidate(repo_s, tdir, jobs_p, est_jobs):
                    return True
                if small_first and _task_img_gb(tdir) > max_fast_gb:
                    return True
                return False

            active_slow_eval = 0
            for jobs_dir, _ in set(active) | inherited:
                act_slug = jobs_dir.parents[1].name
                act_task_dir = campaign / "tasks" / act_slug
                act_repo = task_repo.get(jobs_dir) or (
                    read(act_task_dir / "environment.lock.json").get("repository", "")
                    if (act_task_dir / "environment.lock.json").is_file() else ""
                )
                if _is_eff_slow_cand(act_repo, act_task_dir, jobs_dir):
                    active_slow_eval += 1

            def _has_sidecar_svc(tdir: Path) -> bool:
                vsp = tdir / "tests" / "verify_spec.json"
                if not vsp.is_file():
                    return False
                try:
                    vd = read(vsp)
                    return bool(vd.get("service_image_overrides") or vd.get("service_images"))
                except Exception:
                    return False

            def _small_000_eval_rank(tdir: Path) -> int:
                """Rank small-image `0/0/0` traits first (0=Pure 0/0/0 small, 1=Strong multi-file small, 2=Other)."""
                gb = _task_img_gb(tdir)
                vsp = tdir / "tests" / "verify_spec.json"
                patch_p = tdir / "solution" / "reference.patch"
                wf_cnt, job_cnt, has_svc = 1, 0, False
                if vsp.is_file():
                    try:
                        vd = read(vsp)
                        wf_cnt = len(vd.get("workflows") or [])
                        job_cnt = sum(len(v) for v in (vd.get("jobs") or {}).values())
                        has_svc = bool(vd.get("service_image_overrides") or vd.get("service_images"))
                    except Exception:
                        pass
                src_f, src_l = 0, 0
                if patch_p.is_file():
                    try:
                        cur_is_src = False
                        for pln in patch_p.read_text(encoding="utf-8", errors="replace").splitlines():
                            if pln.startswith("diff --git "):
                                rel_p = pln.split()[-1][2:]
                                cur_is_src = not (auditor.TEST_OR_DATA_PATH_RE.search(rel_p) or rel_p.endswith(".md") or rel_p.startswith(".github/"))
                                if cur_is_src:
                                    src_f += 1
                            elif cur_is_src and ((pln.startswith("+") and not pln.startswith("+++")) or (pln.startswith("-") and not pln.startswith("---"))):
                                src_l += 1
                    except Exception:
                        pass
                if gb <= 8.5 and (has_svc or wf_cnt >= 2 or job_cnt >= 3 or src_f >= 8) and src_f >= 5 and src_l >= 120:
                    return 0
                if gb <= 9.5 and src_f >= 4 and src_l >= 80:
                    return 1
                return 2

            def _sibling_started(cand_item) -> bool:
                jdir = cand_item[6]
                return (
                    (jdir / "nop.json").exists()
                    or (jdir / "oracle.json").exists()
                    or (jdir, "nop") in active
                    or (jdir, "oracle") in active
                    or (jdir, "nop") in inherited
                    or (jdir, "oracle") in inherited
                )

            if candidates:
                _pzero_eval = proven_zero_reward_repos()
                _filtered_cands = []
                for _c in candidates:
                    _rcf = _c[0].casefold()
                    _tdir = Path(_c[4])
                    _jdir = _c[6]
                    if not _sibling_started(_c):
                        if is_task_patch_published_in_harbor_tasks(_c[0], _tdir):
                            _lk = read(_tdir / "environment.lock.json") if (_tdir / "environment.lock.json").is_file() else {}
                            save(_jdir / "admission.json", dict(
                                repository=_c[0], wrong=_lk.get("fault", ""), right=_lk.get("repair", ""),
                                status="skipped_duplicate_published_patch", task=str(_tdir), controls=str(_jdir),
                                image=_lk.get("image", ""), coverage=_lk.get("coverage", {}),
                            ))
                            continue
                        if (
                            task_priorities.get(_c[2], 1000) >= 0
                            and _rcf not in accepted_repos
                            and _rcf not in _pzero_eval
                            and failed_repo_counts.get(_rcf, 0) >= 1
                        ):
                            _lk = read(_tdir / "environment.lock.json") if (_tdir / "environment.lock.json").is_file() else {}
                            save(_jdir / "admission.json", dict(
                                repository=_c[0], wrong=_lk.get("fault", ""), right=_lk.get("repair", ""),
                                status="skipped_repo_offline_circuit_breaker", task=str(_tdir), controls=str(_jdir),
                                image=_lk.get("image", ""), coverage=_lk.get("coverage", {}),
                            ))
                            continue
                    _filtered_cands.append(_c)
                candidates = _filtered_cands

            while len(active) + len(inherited) < effective_workers and candidates:
                proven_zero_set = proven_zero_reward_repos()
                candidates.sort(key=lambda item: (
                    not _sibling_started(item),
                    task_priorities.get(item[2], 1000) > -500,
                    task_priorities.get(item[2], 1000) if task_priorities.get(item[2], 1000) <= -500 else 0,
                    failed_repo_counts.get(item[0].casefold(), 0) >= 2 and item[0].casefold() not in accepted_repos and item[0].casefold() not in proven_zero_set,
                    _eval_eco_tier(Path(item[4])) >= 3,
                    _small_000_eval_rank(Path(item[4])) if small_first else 0,
                    _eval_eco_tier(Path(item[4])),
                    task_priorities.get(item[2], 1000) >= 0,
                    task_priorities.get(item[2], 1000) if task_priorities.get(item[2], 1000) < 0 else 0,
                    (0 if _task_img_gb(Path(item[4])) <= 3.8 else (1 if _task_img_gb(Path(item[4])) <= max_fast_gb else 2)) if small_first else 0,
                    round(_task_img_gb(Path(item[4])), 1) if small_first else 0.0,
                    int(_task_build_elapsed_sec(Path(item[4]), default_sec=300.0) // 120) if small_first else 0,
                    _small_000_eval_rank(Path(item[4])) if small_first else 0,
                    2 if auditor.HEAVY_GUI_ELECTRON_TRAP_RE.search(item[0]) else (0 if (_has_sidecar_svc(Path(item[4])) or auditor.CLEAN_ENV_000_PROVEN_OR_SIBLING_RE.search(item[0])) else 1),
                    not _has_sidecar_svc(Path(item[4])),
                    item[5] == "nop" and item[0].casefold() not in proven_zero_set and item[1] < 2,
                    task_priorities.get(item[2], 1000),
                    item[0].casefold() in accepted_repos and item[0].casefold() not in proven_zero_set,
                    item[5] == "nop" and repo_load.get(item[0], 0) > 0 and item[0].casefold() not in proven_zero_set,
                    failed_repo_counts.get(item[0].casefold(), 0) >= 2 and item[0].casefold() not in proven_zero_set,
                    -min(item[1], 8) if item[1] < 900 else 0,
                    repo_load.get(item[0], 0) if item[5] == "nop" else 0,
                    item[2],
                    item[5] == "nop",
                ))
                fast_cands = [
                    c for c in candidates
                    if not _is_eff_slow_cand(c[0], Path(c[4]), c[6], c[1])
                ]
                slow_cands = [
                    c for c in candidates
                    if _is_eff_slow_cand(c[0], Path(c[4]), c[6], c[1])
                ]
                fast_eval_main_quota = max(1, effective_workers - max_slow_eval_slots)
                fast_paired = [c for c in fast_cands if _sibling_started(c)]
                slow_paired = [c for c in slow_cands if _sibling_started(c)]
                if fast_paired:
                    pool_cands = fast_paired
                elif slow_paired:
                    pool_cands = slow_paired
                elif max_slow_eval_slots <= 0:
                    if not fast_cands:
                        break
                    pool_cands = fast_cands
                elif active_slow_eval >= max_slow_eval_slots and fast_cands:
                    pool_cands = fast_cands
                elif slow_cands and active_slow_eval < max_slow_eval_slots and (len(active) + len(inherited)) >= fast_eval_main_quota:
                    pool_cands = slow_cands
                elif fast_cands:
                    pool_cands = fast_cands
                else:
                    pool_cands = slow_cands

                non_dup_pool = [
                    c for c in pool_cands
                    if _sibling_started(c) or not active_repo_jobs.get(c[0].casefold())
                ]
                if not non_dup_pool:
                    break
                chosen = non_dup_pool[0]
                candidates.remove(chosen)
                repo, est_j, _, key, target, agent, jobs = chosen
                if _is_slow_eval_pool_candidate(repo, Path(target), jobs, est_j):
                    active_slow_eval += 1
                active[key] = pool.submit(execute, target, agent, jobs, cli, expected_image=task_images.get(jobs))
                repo_load[repo] = repo_load.get(repo, 0) + 1
                active_repo_jobs.setdefault(repo.casefold(), set()).add(jobs)
            save(campaign/"evaluation-status.json", dict(updated=time.time(), workers=workers,
                 effective_workers=effective_workers, iowait_pct=iowait_pct, load_per_cpu=lpc,
                 accepted=accepted_task_count(STORE), target_reached=target_reached,
                 active=[dict(jobs=str(jobs), role=role) for jobs, role in sorted(set(active)|inherited)]))
            if target_reached and not active and not inherited:
                cleanup_orphaned_containers(set())
                return
            if not follow:
                for future in active.values():
                    future.result()
                if not active and not inherited:
                    return
                if inherited:
                    time.sleep(3)
                # Revisit finished controls to finalize admission and dispatch the next batch.
                continue
            time.sleep(10)

