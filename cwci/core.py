"""Core utilities, GitHub API transport, commit/patch analyzers, failure signatures, and repo health."""
from __future__ import annotations

import base64
from collections import Counter
from datetime import datetime
import fcntl
import gzip
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shlex
import subprocess
import sys
from tempfile import NamedTemporaryFile
import threading
import time
import yaml


class Unsupported(ValueError):
    """Raised when a workflow construct cannot be deterministically compiled into an offline Linux plan."""


def repo_in_shard(repo_slug: str) -> bool:
    """Deterministic multi-host repository sharding via HARDCI_SHARD_INDEX / HARDCI_SHARD_TOTAL."""
    total = int(os.environ.get("HARDCI_SHARD_TOTAL", "1") or "1")
    if total <= 1:
        return True
    idx = int(os.environ.get("HARDCI_SHARD_INDEX", "0") or "0") % total
    digest = hashlib.sha256(str(repo_slug or "").strip().casefold().encode("utf-8")).hexdigest()[:8]
    return (int(digest, 16) % total) == idx


_SAFE_ENV_VARS_RE = re.compile(r"(\$GITHUB_WORKSPACE|\$RUNNER_TEMP)")


def _quote_env_value(value: str) -> str:
    if _SAFE_ENV_VARS_RE.search(value):
        tokens = _SAFE_ENV_VARS_RE.split(value)
        return "".join(f'"{t}"' if _SAFE_ENV_VARS_RE.fullmatch(t) else (shlex.quote(t) if t else "") for t in tokens)
    return shlex.quote(value)


def step_shell(step: dict) -> str:
    opts = " -eo pipefail" if step["shell"] == "bash" and step["explicit_shell"] else " -e"
    cmd = step["shell"] + opts + " -c " + shlex.quote(step["command"])
    if step.get("timeout_minutes"):
        cmd = "timeout --kill-after=10s " + str(step["timeout_minutes"] * 60) + "s " + cmd
    exports = ["export " + k + "=" + _quote_env_value(v) for k, v in step["env"].items()]
    if step.get("private_cache_output"):
        exports.append('export GITHUB_OUTPUT="$(mktemp)"')
    return "\n".join(["(", "set -e", "cd -- " + shlex.quote(step["workdir"]), *exports, cmd, ")"])


# --- [workflow_yaml] ---
import yaml


class _Yaml12BaseLoader(yaml.BaseLoader):
    """Allow YAML 1.2 anchor redefinition used in real GitHub Actions workflows."""

    def compose_node(self, parent, index):
        if not self.check_event(yaml.AliasEvent):
            anchor = getattr(self.peek_event(), "anchor", None)
            if anchor is not None and anchor in self.anchors:
                del self.anchors[anchor]
        return super().compose_node(parent, index)


def load_workflow(source):
    loader = getattr(yaml, "CBaseLoader", None)
    if loader:
        try:
            doc = yaml.load(source, Loader=loader)
            return doc if isinstance(doc, dict) else {}
        except yaml.YAMLError:
            pass
    try:
        doc = yaml.load(source, Loader=_Yaml12BaseLoader)
        return doc if isinstance(doc, dict) else {}
    except yaml.YAMLError:
        return {}


from cwci.config import FILTERS, MINING_CONFIG

# --- [commit_range] ---
_DIFF_LIMITS = (MINING_CONFIG.get("mining") or {}).get("diff_limits") or {}
MAX_FILES = int(_DIFF_LIMITS.get("max_files", 30))
MERGE_FILE_LIMIT = int(_DIFF_LIMITS.get("max_merge_files", 8))
MIN_TOTAL_CHANGES = int(_DIFF_LIMITS.get("min_changes", 3))
MAX_TOTAL_CHANGES = int(_DIFF_LIMITS.get("max_changes", 1500))
MAX_COMMITS_DEFAULT = int(_DIFF_LIMITS.get("max_commits", 8))
MAX_COMMITS_STREAK = int(_DIFF_LIMITS.get("max_commits_streak", 8))
POLICY = f"linear-{MAX_FILES}-merge-{MERGE_FILE_LIMIT}-commits-{MAX_COMMITS_DEFAULT}-changes-{MAX_TOTAL_CHANGES}"
OLD_RANGE_REASON = "unrelated or oversized diff"


def file_reason(files, has_merge, *, total_changes=None, total_commits=None, max_commits=MAX_COMMITS_DEFAULT):
    if not 1 <= files <= MAX_FILES:
        return f"commit range changes zero or more than {MAX_FILES} files"
    if has_merge and files > MERGE_FILE_LIMIT:
        return "commit range exceeds merge file limit"
    if total_commits is not None and not 1 <= total_commits <= max_commits:
        return f"commit range exceeds {max_commits} commits"
    if total_changes is not None and not MIN_TOTAL_CHANGES <= total_changes <= MAX_TOTAL_CHANGES:
        return f"commit range total line changes outside [{MIN_TOTAL_CHANGES}, {MAX_TOTAL_CHANGES}]"
    return None


def compare_reason(compare, fetch_page, *, max_commits=MAX_COMMITS_DEFAULT):
    if compare["status"] != "ahead":
        return "wrong commit is not an ancestor"
    files_list = compare["files"]
    files = len(files_list)
    total_changes = sum(int(f.get("changes", int(f.get("additions", 0)) + int(f.get("deletions", 0)))) for f in files_list)
    total = compare["total_commits"]
    if total < 1:
        raise ValueError("missing compared commits")
    reason = file_reason(files, False, total_changes=total_changes, total_commits=total, max_commits=max_commits)
    if reason or files <= MERGE_FILE_LIMIT:
        return reason
    commits = compare["commits"]
    if len(commits) != total:
        commits = []
        for page in range(1, (total + 99) // 100 + 1):
            commits.extend(fetch_page(page)["commits"])
        if len({c["sha"] for c in commits}) != total:
            raise ValueError("incomplete comparison history")
    if any(not c.get("parents") for c in commits):
        raise ValueError("missing compared commit parents")
    return file_reason(files, any(len(c["parents"]) > 1 for c in commits),
                       total_changes=total_changes, total_commits=total, max_commits=max_commits)


# --- [patch_size] ---
import ast
from collections import defaultdict
import os
import re

MIN_EFFECTIVE_LINES = 8
EXTRA_GENERATED = re.compile(r"(?:^|/)(?:zz_generated[^/]*|[^/]+\.g\.cs|[^/]+\.pb\.go|[^/]+(?:_pb2|_pb2_grpc)\.py)$", re.I)


def collected_before_change(repository, wrong, right, prior_pairs):
    return repository.casefold() + "@" + wrong + ".." + right in prior_pairs


def line_minimum(repository, wrong, right, prior_pairs):
    return 3 if collected_before_change(repository, wrong, right, prior_pairs) else MIN_EFFECTIVE_LINES


def effective_lines(changed):
    return sum(count for path, count in changed.items() if not EXTRA_GENERATED.search(path))

CODE = re.compile(r"\.(pyi?|pyx|rs|go|java|kt|scala|php|rb|[cm]?[jt]sx?|cs|[ch](?:pp|xx)?|cc|swift|sql|sh|cmake|proto|vue|r|exs?)$",re.I)
GENERATED = re.compile(r"(?:^|/)(?:vendor|dist|node_modules|snapshots?|__snapshots__|fixtures?|testdata|generated|migrations)/|\.gen\.|\.pb\.go$|\.snap$",re.I)
MEANING = re.compile(r"[a-zA-Z_]{3,}")
SKIP = re.compile(r"^\+[^+].*(?:continue-on-error:\s*true|pytest\.mark\.skip\b|\bt\.Skip\(|#\[ignore\]|@Disabled\b|\|\| true\s*$)",re.M)


HUNK = re.compile(r"^@@ -\d+(?:,(\d+))? \+\d+(?:,(\d+))? @@")


def header_path(line):
    # GNU diff can append a tab and a timestamp. Git can C-quote path bytes.
    path = line[4:].partition("\t")[0]
    if path.startswith('"') and path.endswith('"'):
        if path.isascii():
            return os.fsdecode(ast.literal_eval("b" + path))
        return ast.literal_eval(path)
    return path


def patch_summary(text):
    bodies = defaultdict(list)
    lines = text.splitlines()
    file = None
    remaining = 0
    for i, line in enumerate(lines):
        if line.startswith("diff --git "):
            # The GitHub compare API supplies hunks without --- / +++ headers.
            file = line.partition(" b/")[2]
            remaining = 0
        elif remaining == 0 and line.startswith("--- ") and i + 1 < len(lines) and lines[i + 1].startswith("+++ "):
            old = header_path(line)
            new = header_path(lines[i + 1])
            if (old.startswith("a/") or old == "/dev/null") and (new.startswith("b/") or new == "/dev/null"):
                old, new = old.removeprefix("a/"), new.removeprefix("b/")
            file = old if new == "/dev/null" else new
        elif line.startswith("@@ "):
            hunk = HUNK.match(line)
            if hunk:
                remaining = sum(int(n) if n is not None else 1 for n in hunk.groups())
        elif remaining and line.startswith(" "):
            remaining -= 2
        elif remaining and line.startswith(("+", "-")):
            remaining -= 1
            if file and CODE.search(file) and not GENERATED.search(file):
                s = line[1:].strip()
                if MEANING.search(s) and not s.startswith(("# ", "//", "* ", "/*", "import ", "from ")):
                    bodies[file].append(line)
    # Pure moves, formatting changes and reordered lines do not constitute complexity.
    changed={}
    for f,lines in bodies.items():
        plus={re.sub(r"\s+","",s[1:]) for s in lines if s.startswith("+")}
        minus={re.sub(r"\s+","",s[1:]) for s in lines if s.startswith("-")}
        if plus ^ minus:
            changed[f]=len(plus ^ minus)
    return changed


def patch_line_ceiling(changed, files=None):
    """Allow for lines omitted from GitHub's per-file patch excerpts."""
    total = effective_lines(changed)
    for entry in files or ():
        path = entry["filename"]
        if not CODE.search(path) or GENERATED.search(path) or EXTRA_GENERATED.search(path):
            continue
        if "additions" not in entry or "deletions" not in entry:
            return None
        visible = sum(line.startswith(("+", "-")) for line in (entry.get("patch") or "").splitlines())
        total += max(0, entry["additions"] + entry["deletions"] - visible)
    return total


CI_BUILD_CONFIG = FILTERS["ci_build"]


def is_substantive_path(path: str) -> bool:
    """True for production/test source code OR CI/Docker/build/dependency configuration files."""
    if not path or GENERATED.search(path) or EXTRA_GENERATED.search(path):
        return False
    return bool(CODE.search(path) or CI_BUILD_CONFIG.search(path))


def substantive_patch_summary(text: str) -> dict[str, int]:
    """Count effective non-comment changed lines across BOTH code files AND CI/Docker/build configs."""
    bodies = defaultdict(list)
    lines = text.splitlines()
    file = None
    remaining = 0
    for i, line in enumerate(lines):
        if line.startswith("diff --git "):
            file = line.partition(" b/")[2]
            remaining = 0
        elif remaining == 0 and line.startswith("--- ") and i + 1 < len(lines) and lines[i + 1].startswith("+++ "):
            old = header_path(line)
            new = header_path(lines[i + 1])
            if (old.startswith("a/") or old == "/dev/null") and (new.startswith("b/") or new == "/dev/null"):
                old, new = old.removeprefix("a/"), new.removeprefix("b/")
            file = old if new == "/dev/null" else new
        elif line.startswith("@@ "):
            hunk = HUNK.match(line)
            if hunk:
                remaining = sum(int(n) if n is not None else 1 for n in hunk.groups())
        elif remaining and line.startswith(" "):
            remaining -= 2
        elif remaining and line.startswith(("+", "-")):
            remaining -= 1
            if file and is_substantive_path(file):
                s = line[1:].strip()
                if MEANING.search(s) and not s.startswith(("# ", "//", "* ", "/*", "import ", "from ")):
                    bodies[file].append(line)
    changed = {}
    for f, flines in bodies.items():
        plus = {re.sub(r"\s+", "", s[1:]) for s in flines if s.startswith("+")}
        minus = {re.sub(r"\s+", "", s[1:]) for s in flines if s.startswith("-")}
        if plus ^ minus:
            changed[f] = len(plus ^ minus)
    return changed


def substantive_line_ceiling(changed: dict[str, int], files=None) -> int | None:
    """Upper bound on effective lines across both code and CI/Docker/build configuration files."""
    total = effective_lines(changed)
    for entry in files or ():
        path = entry["filename"]
        if not is_substantive_path(path):
            continue
        if "additions" not in entry or "deletions" not in entry:
            return None
        visible = sum(line.startswith(("+", "-")) for line in (entry.get("patch") or "").splitlines())
        total += max(0, entry["additions"] + entry["deletions"] - visible)
    return total


GATE_ONLY_JOB_RE = re.compile(
    r"(?:ci[-_ ]?ok|ci[-_ ]?pass|required|summary|gate|aggregate|all[-_ ]?pass|alls[-_ ]?green|check[-_ ]?status|completed)",
    re.IGNORECASE,
)
GATE_ONLY_STEP_RE = re.compile(
    r"(?:check|fail if|exit|status|required|report|gate|summary|verify\s+all)",
    re.IGNORECASE,
)


def classify_runner_labels(
    labels: list[str] | tuple[str, ...] | None,
    self_hosted_patterns: list[str] | None = None,
    allowed_ubuntu: re.Pattern[str] | None = None,
) -> str:
    """Classify GitHub Actions job runner labels into hosted_ubuntu / macos / windows / self_hosted."""
    if not labels:
        return "unknown"
    pats = FILTERS["self_hosted"] if self_hosted_patterns is None else [p.lower() for p in self_hosted_patterns]
    ubuntu_re = FILTERS["allowed_ubuntu"] if allowed_ubuntu is None else allowed_ubuntu
    lower = [str(l).lower().strip() for l in labels if str(l).strip()]
    if not lower:
        return "unknown"
    if any(any(p in lbl for p in pats) for lbl in lower):
        return "self_hosted_or_custom"
    if any(ubuntu_re.match(lbl) for lbl in lower):
        return "hosted_ubuntu"
    if any(lbl.startswith("macos") for lbl in lower):
        return "hosted_macos"
    if any(lbl.startswith("windows") for lbl in lower):
        return "hosted_windows"
    return "custom:" + ",".join(lower[:2])


def is_gate_only_job(job_name: str, failed_steps: list[str] | tuple[str, ...] | None) -> bool:
    """True for aggregator/summary gate jobs that only fail because an upstream job failed."""
    if not GATE_ONLY_JOB_RE.search(job_name or ""):
        return False
    steps = [s for s in (failed_steps or ()) if s]
    return not steps or all(GATE_ONLY_STEP_RE.search(s) for s in steps)


# --- [job_matching] ---
import hashlib
import itertools
import json
import math
import re


def unique(items):
    items = list(items)
    return items[0] if len(items) == 1 else None


def fingerprint(workflow, job):
    body = {key: value for key, value in job.items() if key != "name"}
    body["steps"] = [{k: v for k, v in step.items() if k != "name"} for step in job["steps"]]
    context = {k: workflow[k] for k in ("env", "defaults", "permissions", "concurrency") if k in workflow}
    return hashlib.sha256(json.dumps([context, body], sort_keys=True).encode()).hexdigest()


def matrix_cells(job):
    matrix = job.get("strategy", {}).get("matrix", {})
    if not isinstance(matrix, dict):
        return []
    axes = {k: v for k, v in matrix.items() if k not in ("include", "exclude")}
    if any(not isinstance(v, list) or any(not isinstance(x, str) or "${{" in x for x in v) for v in axes.values()):
        return []
    if any(not isinstance(matrix.get(k, []), list) for k in ("include", "exclude")):
        return []
    if any(not isinstance(row, dict) for row in matrix.get("exclude", [])) or math.prod(map(len, axes.values())) > 256:
        return []
    original = []
    for vals in itertools.product(*axes.values()):
        cell = dict(zip(axes, vals))
        if not any(all(cell.get(k) == v for k, v in row.items()) for row in matrix.get("exclude", [])):
            original.append(cell)
        if len(original) > 256:
            return []
    cells = [dict(c) for c in original] if axes else []
    for row in matrix.get("include", []):
        if not isinstance(row, dict) or any(not isinstance(v, str) or "${{" in v for v in row.values()):
            return []
        targets = [i for i, c in enumerate(original) if axes and all(k not in c or c[k] == v for k, v in row.items())]
        if targets:
            for i in targets:
                cells[i].update(row)
        else:
            cells.append(dict(row))
    return cells if matrix else [{}]


def render(text, cell):
    return re.sub(r"\$\{\{\s*matrix\.([\w-]+)\s*\}\}", lambda m: cell.get(m[1], m[0]), text)


def descriptors(workflow):
    rows = []
    for key, job in workflow.get("jobs", {}).items():
        if not isinstance(job, dict) or not job.get("steps"):
            continue
        digest = fingerprint(workflow, job)
        for cell in matrix_cells(job):
            name = render(job.get("name", key), cell)
            if cell and "name" not in job:
                name += " (" + ", ".join(cell.values()) + ")"
            steps = []
            for step in job["steps"]:
                default = str(step.get("run", step.get("uses", ""))).strip().splitlines()
                steps.append(render(step.get("name", "Run " + (default[0] if default else "")), cell))
            if "${{" not in name:
                labels = [name]
                if cell and "name" in job and "${{" not in job["name"]:
                    labels.append(name + " (" + ", ".join(cell.values()) + ")")
                rows.append(dict(key=key, name=name, labels=labels, steps=steps, digest=digest, cell=cell))
    return rows


def corresponding(descriptions, proof):
    matches = [d for d in descriptions if (d["digest"], d["cell"]) == (proof["digest"], proof["cell"])]
    # A stable YAML job ID distinguishes parallel jobs with identical commands.
    same_key = [d for d in matches if d["key"] in proof["keys"]]
    return unique(same_key or matches)


def pair_failed_job(old, failed_steps, success_jobs, definitions):
    def succeeded(job, step):
        check = unique(s for s in job["steps"] if s["name"] == step)
        return check is not None and check["conclusion"] == "success"

    if any(sum(s["name"] == name for s in old["steps"]) != 1 for name in failed_steps):
        return None
    exact = unique(j for j in success_jobs if j["name"] == old["name"])
    if exact and all(succeeded(exact, s) for s in failed_steps):
        return dict(name=old["name"], steps=failed_steps, wrong_job=old["id"], right_job=exact["id"])
    pair = definitions()
    if not pair:
        return None
    before, after = pair
    initial = unique(d for d in before if old["name"] in d["labels"])
    if not initial or any(initial["steps"].count(s) != 1 for s in failed_steps):
        return None
    proof = dict(digest=initial["digest"], cell=initial["cell"], keys=[initial["key"]],
                 positions=[initial["steps"].index(s) for s in failed_steps])
    final = corresponding(after, proof)
    if not final or (final["key"] != initial["key"] and corresponding(before, dict(proof, keys=[])) != initial):
        return None
    if final["key"] != initial["key"] and (any(d["key"] == initial["key"] for d in after)
                                          or any(d["key"] == final["key"] for d in before)):
        return None
    right = unique(j for j in success_jobs if j["name"] in final["labels"])
    if right and unique(d for d in after if right["name"] in d["labels"]) != final:
        return None
    mapped = [final["steps"][i] for i in proof["positions"]]
    if not right or any(final["steps"].count(s) != 1 or not succeeded(right, s) for s in mapped):
        return None
    proof["keys"] = list(dict.fromkeys([initial["key"], final["key"]]))
    return dict(name=old["name"], right_name=right["name"], steps=failed_steps, right_steps=mapped,
                wrong_job=old["id"], right_job=right["id"], rename_proof=proof)


def replay_target(target, descriptions, actual_jobs):
    proof = target.get("rename_proof")
    if not proof:
        return target
    desc = corresponding(descriptions, proof)
    if not desc:
        return None
    actual = unique(j for j in actual_jobs if j["name"] in desc["labels"])
    if not actual or unique(d for d in descriptions if actual["name"] in d["labels"]) != desc:
        return None
    steps = [desc["steps"][i] for i in proof["positions"]]
    if any(desc["steps"].count(s) != 1 for s in steps):
        return None
    return dict(target, name=actual["name"], steps=steps)


# --- [failure_signatures] ---
import re
from pathlib import Path


def signature(log,changed=()):
    lines=[ln[:3500] for ln in log.splitlines()]
    log="\n".join(lines)
    for line in reversed(lines):
        m=re.search(r"\bFAILED\s+(\S+::\S+)\s+-\s+((?:[\w.]+(?:Error|Warning|Exception): |assert |Failed: DID NOT RAISE ).+)",line)
        if m:
            message=m[2].strip()
            if re.search(r"(?:Connection|HTTP|URL|MaxRetry|ConnectTimeout|ReadTimeout|Fetch|Proxy|SSL)[\w]*Error.*https?://|timed out|Connection refused|^OSError: \[Errno 28|worker.*crashed",message,re.I):
                continue
            return [["FAILED",m[1],message[:145]]]
    # Compiler/type-checker output names the failing source artifact. Bind the
    # message to a changed file; do not grade an arbitrary nonzero compiler exit.
    stems={Path(f).name for f in changed}
    for i in reversed(range(len(lines))) if stems else []:
        line=lines[i]
        if len(line)>3500 or not re.search(r"error|mismatch|argument|incompatible|cannot|coercion|undefined|provides package|could not import|return values?|context",line,re.I):
            continue
        m=re.search(r"([\w./\\-]{1,350}\.(?:php|pyi?|[cm]?[jt]sx?|go|java|cs|cpp|cc|cxx|c|h|hpp|rs|proto))(?::\d+(?::\d+)?|\(\d+,\d+\)|:\[\d+,\d+\])[:, ]+\s*(.{12,350})",line)
        if not m:
            continue
        name=m[1].replace("\\","/").split("/")[-1]
        message=m[2].strip()
        if name in stems and message=="cannot find symbol":
            sig=[re.search(r"\b(symbol:\s+\S.*)",s) for s in lines[i+1:i+3]]
            symbol=next((x[1].strip() for x in sig if x),None)
            if symbol:
                return [[name,message],[symbol]]
            continue
        if (name in stems and re.search(r"ArgumentType|InvalidArgument|TypeMismatch|type .* assign|assignment mismatch|(?:multiple|single)-value .* in (?:single|multiple)-value context|invalid operation: .*mismatched types|no required module provides package|could not import|cannot (?:use|convert|resolve|find symbol|find module|find package)|(?:not enough|too many) (?:arguments|return values)|no matching|incompatible type|has no attribute|error TS\d+|does not implement|undefined reference|undefined:",message,re.I)
                and not re.search(r"Unused|unused import|formatting|baseline entr|could be marked",message,re.I)):
            return [[name,message[:150]]]
    # Minitest verbose progress also lists passing tests directly above incidental
    # exceptions. Only a numbered failure summary names the test that failed.
    for i,line in enumerate(lines[:-2]):
        if not re.search(r"(?:^|\s)\d+\)\s+(?:Error|Failure):\s*$",line):
            continue
        name=re.match(r"(?:\d{4}-\d\d-\d\dT\S+Z\s+)?\s*(.{1,300}#test_[^\n]{1,240}:)\s*$",lines[i+1])
        error=re.search(r"(?:^|\s)([\w:]+(?:Error|Exception):\s+.{8,220})",lines[i+2])
        if name and error:
            return [[name[1].strip()],[error[1].strip()]]
    # Pytest default output without -r short summary: header ___ test_name ___ + E   ...
    for m in re.finditer(r"(?m)^_{3,}\s+([\w.\[\]/:-]*test[\w.\[\]/:-]*)\s+_{3,}\s*$", log):
        window = log[m.end():m.end() + 3000]
        err = re.search(r"(?m)^(E\s+(?:[\w.]+(?:Error|Exception):|assert\s+|Failed:).{6,140})$", window)
        if not err:
            err = re.search(r"(?m)^([\w./\\-]+:\d+:\s+[\w.]+(?:Error|Exception))\s*$", window)
        if err and not re.search(r"(?:Connection|HTTP|URL|MaxRetry|ConnectTimeout|ReadTimeout|Fetch|Proxy|SSL)[\w]*Error.*https?://|0x[a-f\d]{7,}|timed out|connection refused|\x1b", err[1], re.I):
            return [[m[1].strip()], [err[1].strip()]]
    # Go, Rust, Java and PHP reports commonly put the test name and
    # the assertion on separate lines (in `go test -v`, t.Errorf prints BEFORE `--- FAIL:`).
    for m in re.finditer(r"--- FAIL: ((?:Test|Fuzz|Example)[\w/.-]+)", log):
        before = log[max(0, m.start() - 2400):m.start()]
        after = log[m.end():m.end() + 1800]
        # Prefer nearest diagnostic right above `--- FAIL:` (after `=== RUN <same test>` if present)
        run_pos = before.rfind(f"=== RUN   {m[1].split('/')[0]}")
        scoped_before = before[run_pos:] if run_pos != -1 else before[-1200:]
        for chunk in (scoped_before, after):
            err = re.search(r"((?:[\w.-]+_test\.go:\d+(?::\s*.{4,140}|\b)|Error:\s+.{6,140}|panic:\s+.{6,140}|(?:got |expected |want ).{6,140}))", chunk, re.I)
            if err and not re.search(r"(?:Connection|HTTP|URL|MaxRetry|ConnectTimeout|ReadTimeout|Fetch|Proxy|SSL)[\w]*Error.*https?://|0x[a-f\d]{7,}|timed out|connection refused|\x1b|\d\d:\d\d:\d\d", err[1], re.I):
                return [[f"--- FAIL: {m[1]}"], [err[1].strip()]]
    # Go test panic without `--- FAIL:` (testing.tRunner dumps goroutine stack)
    for m in re.finditer(r"(?m)^(panic:\s+[^\n]{6,140})$", log):
        window = log[m.end():m.end() + 2500]
        fn = re.search(r"\.((?:Test|Fuzz|Example)[\w]+)\(", window)
        loc = re.search(r"([\w.-]+_test\.go:\d+)", window)
        if fn or loc:
            pmsg = re.sub(r"\s*\[recovered.*$", "", m[1]).strip()
            anchor = f".{fn[1]}(" if fn else loc[1]
            if not re.search(r"0x[a-f\d]{7,}|timed out|connection refused|\x1b", pmsg, re.I):
                return [[pmsg[:120]], [anchor]]
    # Go custom test helper (e.g. ojg/tt) printing file_test.go:line + FAIL\t<pkg>\t
    for m in re.finditer(r"(?m)^(FAIL\t[\w./-]+)\t", log):
        before = log[max(0, m.start() - 2400):m.start()]
        loc = re.search(r"([\w.-]+_test\.go:\d+(?::\s*[^\n]{1,120})?)", before)
        if loc and not re.search(r"0x[a-f\d]{7,}|timed out|connection refused|\x1b|\d\d:\d\d:\d\d", loc[1], re.I):
            return [[m[1]], [loc[1].strip()]]
    # Rustc / Cargo structured compiler error: error[E0xxx]: ... --> path.rs:line:col
    for m in re.finditer(r"(?m)^(error\[E\d{4}\]:\s+[^\n]{8,140})\s*\n\s*-->\s*([\w./\\-]+\.rs:\d+)", log):
        fname = Path(m[2].split(":")[0].replace("\\", "/")).name
        if not stems or fname in stems:
            return [[m[1].strip()], [m[2].split(":")[0].replace("\\", "/")]]
    # Sanitizers: UBSan (`file.c:line:col: runtime error: ...`), ASan, TSan, and Go `-race` (`WARNING: DATA RACE`)
    for m in re.finditer(r"(?m)([\w./\\-]+\.(?:c|cc|cpp|cxx|h|hpp|rs):\d+):\d+:\s*(runtime error:\s+[^\n]{8,140})", log):
        clean_ub = re.sub(r"0x[0-9a-fA-F]+", "", m[2]).strip()
        if clean_ub:
            return [[m[1].replace("\\", "/").split("/")[-1]], [clean_ub[:120]]]
    for m in re.finditer(r"SUMMARY:\s+(AddressSanitizer|UndefinedBehaviorSanitizer|ThreadSanitizer):\s+([a-zA-Z0-9_-]+)\s+([^\n]{4,140})", log):
        loc = re.search(r"([\w.-]+\.(?:c|cc|cpp|cxx|h|hpp|rs):\d+)", m[3])
        if loc:
            return [[f"SUMMARY: {m[1]}: {m[2]}"], [loc[1]]]
    if "WARNING: DATA RACE" in log:
        idx = log.find("WARNING: DATA RACE")
        win = log[idx:idx + 3000]
        fn = re.search(r"((?:Test|Fuzz)[\w/.-]+|[\w.-]+\.go:\d+)", win)
        if fn:
            return [["WARNING: DATA RACE"], [fn[1]]]
    # GoogleTest (`[  FAILED  ] Suite.Test`) & CTest (`The following tests FAILED:`)
    for m in re.finditer(r"(?m)^\[\s*FAILED\s*\]\s+([A-Za-z0-9_./]+\.[A-Za-z0-9_]+)", log):
        before = log[max(0, m.start() - 2000):m.start()]
        err = re.search(r"((?:Expected equality|Value of:|Failure|[\w.-]+\.(?:cc|cpp|cxx|c|h):\d+:).{4,120})", before)
        if err and "0x" not in err[1]:
            return [[f"[  FAILED  ] {m[1]}"], [err[1].strip()]]
    if "The following tests FAILED:" in log:
        idx = log.rfind("The following tests FAILED:")
        win = log[idx:idx + 1500]
        ct = re.search(r"\b\d+\s+-\s+([\w./:-]+)\s+\((Failed|Subprocess aborted|SEGFAULT|BAD_COMMAND)\)", win)
        if ct:
            return [["The following tests FAILED:"], [f"- {ct[1]} ({ct[2]})"]]
    # Property-based & stateful testing (`Hypothesis`, `proptest`, `fast-check`)
    for m in re.finditer(r"Falsifying example:\s+(test_[\w]+)\(", log):
        after = log[m.end():m.end() + 2000]
        err = re.search(r"((?:[\w.]+(?:Error|Exception):|assert\s+).{6,130})", after)
        if err and "0x" not in err[1]:
            return [[f"Falsifying example: {m[1]}("], [err[1].strip()]]
    for m in re.finditer(r"(Property failed after \d+ tests)", log):
        after = log[m.end():m.end() + 1500]
        err = re.search(r"((?:Counterexample:|Error:|AssertionError:).{4,120})", after)
        if err:
            return [["Property failed after"], [err[1].split("\n")[0][:100].strip()]]
    # Cargo nextest (`FAIL [ 0.123s] crate::module::test_name`) & Cargo test (`test mod::fn ... FAILED`)
    for m in re.finditer(r"(?m)^[ \t]*FAIL[ \t]+\[[ \t]*[\d.]+s\][ \t]+([\w:./-]+(?:[ \t]+[\w:./-]+)?)", log):
        after = log[m.end():m.end() + 2000]
        err = re.search(r"(assertion [^\n]{6,130}|panicked at [^\n]{6,130}|Error:\s+[^\n]{6,130}|left:\s+[^\n]{4,120})", after, re.I)
        if err and not re.search(r"0x[a-f\d]{7,}|timed out|connection refused|\x1b", err[1], re.I):
            return [[m[1].strip()], [err[1].strip()]]
    for m in re.finditer(r"(?m)^test\s+([\w:./-]+)\s+\.\.\.\s+FAILED\s*$", log):
        tname = m[1].strip()
        idx = log.find(f"---- {tname} stdout ----")
        chunk = log[idx:idx + 2000] if idx != -1 else log[max(0, m.start() - 1200):m.end() + 1200]
        err = re.search(r"(assertion [^\n]{6,130}|panicked at [^\n]{6,130}|Error:\s+[^\n]{6,130}|left:\s+[^\n]{4,120})", chunk, re.I)
        if err and not re.search(r"0x[a-f\d]{7,}|timed out|connection refused|\x1b", err[1], re.I):
            return [[f"test {tname} ... FAILED"], [err[1].strip()]]
    # Redis / Valkey Tcl test runner (`[err]: <desc> in tests/<path>`)
    for m in re.finditer(r"\[err\]:\s+([^\n]{8,140})\s+in\s+(tests/[\w./-]+)", log):
        if not re.search(r"0x[a-f\d]{7,}|timed out|connection refused|\x1b", m[1], re.I):
            return [[m[2].strip()], [m[1].strip()]]
    patterns=[
        (r"thread '([^']+)' .*panicked",r"(assertion .{6,130}|left: .{4,120}|panicked at [^\n]{6,120})"),
        (r"(?:\d+\) |\[ERROR\] )([\w\\.$]+(?:::|\.)test[\w.$]+)",r"((?:[\w.]+(?:Error|Exception): |Failed asserting that ).{8,140})"),
        (r"(?:FAIL\s+|❯\s+)([^\n]{2,110}\.(?:test|spec)\.[cm]?[jt]sx?)(?:\s|$)",r"((?:AssertionError:|TypeError:|ReferenceError:|Error: expected|Expected:|Received:).{6,135})"),
        (r"\[ERROR\]\s+([\w.$]+\.[\w$]+)\s+.*?<<< (?:FAILURE|ERROR)",r"((?:[\w.]+(?:Error|Exception):|expected:|expected\s+<).{8,150})"),
        (r"(?:FAIL|ERROR): (test[\w]*) \([\w.<>]+\)",r"((?:[\w.]+(?:Error|Exception)):(?:[^\n]{4,140}|\s*\n[^\n]{6,140}))"),
    ]
    for namere,errre in patterns:
        for m in re.finditer(namere,log):
            err=re.search(errre,log[m.end():m.end()+1800],re.I)
            if err and not re.search(r'(?:Connection|HTTP|URL|MaxRetry|ConnectTimeout|ReadTimeout|Fetch|Proxy|SSL)[\w]*Error.*https?://|0x[a-f\d]{7,}|timed out|connection refused|\x1b|\d\d:\d\d:\d\d',err[1],re.I):
                return [[m[1]],[err[1].strip()]]
    return []


def silenced_type_error(log,sig,patch):
    if not sig or len(sig)!=1 or len(sig[0])!=2 or not sig[0][0].endswith((".py",".pyi")):
        return False
    filename,message=sig[0]
    marker=re.compile(r"#\s*(?:type:\s*ignore|pyright:\s*ignore)\b(?:\[([^\]]+)\])?")
    if not marker.search(patch):
        return False
    sites={}
    for line in log.splitlines():
        if filename not in line or message not in line:
            continue
        m=re.search(re.escape(filename)+r":(\d+)(?::\d+)?:",line)
        code=re.search(r"(?:\[([\w-]+)\]|\((report\w+)\))\s*$",line)
        if m and code:
            sites[int(m[1])]=code[1] or code[2]
    if not sites:
        return False
    chunks=[c for c in patch.split("diff --git ")[1:] if Path(c.splitlines()[0].partition(" b/")[2]).name==filename]
    if len(chunks)!=1:
        return False
    for hunk in re.split(r"(?m)^@@ ",chunks[0])[1:]:
        lines=hunk.splitlines()
        header=re.match(r"-(\d+)",lines[0])
        if not header:
            continue
        old=int(header[1])
        removed=[]
        additions=[]
        for line in lines[1:]:
            if line.startswith("-") and old in sites:
                removed.append((line[1:].strip(),sites[old]))
            if line.startswith("+") and (match:=marker.search(line)):
                additions.append((line[1:match.start()].strip(),match[1]))
            if line.startswith((" ","-")):
                old+=1
        for before,code in removed:
            if any(before==after and (codes is None or code in [s.strip() for s in codes.split(",")]) for after,codes in additions):
                return True
    return False


# --- [replay] ---
import os
import base64
import fcntl
import gzip
import hashlib
import json
import re
import subprocess
import time
from pathlib import Path


ROOT = Path(os.environ.get("HARDCI_STATE_DIR", Path(__file__).resolve().parents[1] / "state")).expanduser().resolve()
SOURCE = Path(os.environ.get("HARDCI_ARCHIVE_DIR", ROOT / "archive")).expanduser().resolve()
CAMPAIGN_NAME = (os.environ.get("HARDCI_CAMPAIGN_NAME") or "campaign-100").strip() or "campaign-100"
STATE = ROOT / "runs"
OWNER = os.environ.get("HARDCI_OWNER", "")
# Installed only by the hosted verifier; local evidence readers also import this module.
before_api_request = None
import threading as _threading
_ACTIVE_GH_TOKEN = _threading.local()


def set_active_gh_token(token: str | None) -> None:
    """Bind a per-thread GitHub token (None uses the ambient gh CLI login)."""
    _ACTIVE_GH_TOKEN.value = token


def get_active_gh_token() -> str | None:
    """Return the per-thread GitHub token selected by reserve_request(), or None."""
    return getattr(_ACTIVE_GH_TOKEN, "value", None)


def save(path, obj):
    from tempfile import NamedTemporaryFile
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile("w",dir=path.parent,prefix="."+path.name+"-",delete=False) as stream:
        tmp=Path(stream.name)
        try:
            json.dump(obj,stream,ensure_ascii=False,indent=2)
            stream.write("\n")
            stream.flush()
            tmp.replace(path)
        finally:
            tmp.unlink(missing_ok=True)


def record_backoff(delay):
    pause = ROOT / "api-backoff.json"
    eff_delay = min(max(12, delay), 20) if os.environ.get("HARDCI_GH_TOKENS_FILE") else max(60, delay)
    with (ROOT / "api-backoff.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        previous = json.loads(pause.read_bytes())["until"] if pause.exists() else 0
        save(pause, dict(until=max(previous, time.time() + eff_delay)))


_GH_HTTP_LOCK = threading.Lock()
_GH_HTTP_SESSION = None
_GH_ETAG_LOCK = threading.Lock()
_GH_GONE_CACHE: dict[str, float] = {}
_GH_GONE_TTL_SEC = 21600.0


def _etag_cache_path(endpoint: str) -> Path:
    d = ROOT / "upstream" / "etag_cache"
    d.mkdir(parents=True, exist_ok=True)
    return d / (hashlib.sha256(endpoint.encode("utf-8")).hexdigest() + ".json")


def _load_etag_entry(endpoint: str) -> dict | None:
    try:
        p = _etag_cache_path(endpoint)
        if p.is_file():
            return json.loads(p.read_bytes())
    except Exception:
        return None
    return None


def _save_etag_entry(endpoint: str, etag: str, body: object) -> None:
    try:
        raw = json.dumps({"etag": etag, "body": body}, separators=(",", ":")).encode("utf-8")
        if len(raw) > 2_000_000:
            return
        p = _etag_cache_path(endpoint)
        tmp = p.with_suffix(".tmp")
        with _GH_ETAG_LOCK:
            tmp.write_bytes(raw)
            tmp.replace(p)
    except Exception:
        pass


def _get_gh_http_session():
    global _GH_HTTP_SESSION
    if _GH_HTTP_SESSION is not None:
        return _GH_HTTP_SESSION
    with _GH_HTTP_LOCK:
        if _GH_HTTP_SESSION is None:
            import requests
            from requests.adapters import HTTPAdapter
            sess = requests.Session()
            adapter = HTTPAdapter(pool_connections=128, pool_maxsize=128)
            sess.mount("https://", adapter)
            sess.mount("http://", adapter)
            _GH_HTTP_SESSION = sess
    return _GH_HTTP_SESSION


def fast_gh_http_request(
    endpoint: str,
    *,
    token: str,
    method: str | None = None,
    data=None,
    accept: str | None = None,
    if_none_match: str | None = None,
    timeout: int = 60,
):
    """High-throughput HTTP/1.1 keep-alive GitHub REST request (zero `gh` subprocess fork)."""
    sess = _get_gh_http_session()
    url = endpoint if endpoint.startswith("http://") or endpoint.startswith("https://") else "https://api.github.com/" + endpoint.lstrip("/")
    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": accept or "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "CrossWorkFlowCI-Research-Collector/1.0",
    }
    if if_none_match:
        headers["If-None-Match"] = if_none_match
    http_method = (method or ("POST" if data is not None else "GET")).upper()
    return sess.request(http_method, url, json=data, headers=headers, timeout=timeout)


def api(endpoint, data=None, method=None, raw=False, missing=False, accept=None):
    pause=ROOT/"api-backoff.json"
    if pause.is_file():
        until=json.loads(pause.read_bytes())["until"]
        if until>time.time():
            raise RuntimeError(f"GitHub rate limit backoff until {int(until)}")
    use_fast_http = os.environ.get("CWCI_FAST_GH_HTTP") == "1"
    use_etag = (
        use_fast_http
        and os.environ.get("CWCI_GH_ETAG_CACHE", "1") == "1"
        and not raw
        and data is None
        and (method is None or str(method).upper() == "GET")
        and endpoint != "rate_limit"
        and not endpoint.startswith("search/")
    )
    now_ts = time.time()
    gone_until = _GH_GONE_CACHE.get(endpoint, 0.0)
    if gone_until > now_ts:
        if missing:
            return None
        raise RuntimeError(f"{endpoint}: HTTP 410 cached gone/missing")
    args = ["gh", "api", "--allow-escape-sequences", endpoint]
    if accept:
        args += ["-H", "Accept: " + accept]
    if method:
        args += ["-X", method]
    if data is not None:
        args += ["--input", "-"]
    error = ""
    etag_entry = _load_etag_entry(endpoint) if use_etag else None
    etag_val = etag_entry.get("etag") if isinstance(etag_entry, dict) else None
    for n in range(4):
        if before_api_request is not None:
            before_api_request(endpoint)
        tok = get_active_gh_token()
        if use_fast_http and tok:
            try:
                resp = fast_gh_http_request(
                    endpoint,
                    token=tok,
                    method=method,
                    data=data,
                    accept=accept,
                    if_none_match=etag_val,
                    timeout=60,
                )
            except Exception as exc:
                error = str(exc)
                time.sleep(min(8, 2**n))
                continue
            if resp.status_code == 304 and isinstance(etag_entry, dict) and "body" in etag_entry:
                return etag_entry["body"]
            if 200 <= resp.status_code < 300:
                if raw:
                    return resp.content
                parsed = resp.json() if resp.content else None
                if use_etag and parsed is not None:
                    resp_etag = resp.headers.get("ETag") or resp.headers.get("etag")
                    if resp_etag:
                        _save_etag_entry(endpoint, resp_etag, parsed)
                return parsed
            if resp.status_code in (404, 410):
                if resp.status_code == 410 or "/logs" in endpoint or missing:
                    _GH_GONE_CACHE[endpoint] = time.time() + _GH_GONE_TTL_SEC
                if missing and resp.status_code == 404:
                    return None
                error = f"HTTP {resp.status_code}: {resp.text[:300]}"
                break
            error = f"HTTP {resp.status_code}: {resp.text[:300]}"
            if resp.status_code == 429 or (resp.status_code == 403 and re.search(r"rate limit|abuse detection", resp.text, re.I)):
                if os.environ.get("HARDCI_GH_TOKENS_FILE") and n < 2:
                    time.sleep(2.0 * (n + 1))
                    continue
                ra = resp.headers.get("retry-after", "")
                delay = int(ra) if ra.isdigit() else 300
                record_backoff(delay)
                raise RuntimeError("GitHub rate limit backoff") from None
            if resp.status_code in (502, 503, 504):
                time.sleep(2**n)
                continue
            break
        env = dict(os.environ, GH_TOKEN=tok) if tok else None
        res = subprocess.run(args, input=json.dumps(data).encode() if data is not None else None,
                             capture_output=True, timeout=100, env=env)
        if res.returncode == 0:
            return res.stdout if raw else json.loads(res.stdout or b"null")
        error = res.stderr.decode(errors="replace")
        if re.search(r"rate limit|HTTP 429|abuse detection",error,re.I):
            retry=re.search(r"retry[- ]after[:\s]+(\d+)(?:\s*(minutes?|seconds?))?",error,re.I)
            delay=int(retry[1])*(60 if retry[2] and retry[2].lower().startswith("min") else 1) if retry else 300
            record_backoff(delay)
            raise RuntimeError("GitHub rate limit backoff") from None
        if missing and "HTTP 404" in error:
            return None
        if not re.search(r"EOF|connection reset|TLS handshake timeout|HTTP 50[234]", error):
            break
        time.sleep(2**n)
    raise RuntimeError(f"{endpoint}: {error.strip()[:260]}")


def next_submission(task, receipts, result):
    if "wrong" not in receipts:
        return "wrong"
    if "right" in receipts or result.get("status") in ("accepted","excluded"):
        return None
    wrong=result.get("sides",{}).get("wrong",{})
    if (result.get("wrong")==task["wrong"] and result.get("right")==task["right"]
            and wrong.get("state")=="completed" and wrong.get("matched") is True
            and wrong.get("head")==receipts["wrong"]["head"]):
        return "right"
    return None


def submission_recipe(task, recipe):
    if recipe["fork"].split("/")[0].casefold() == OWNER.casefold():
        return recipe
    upstream = task["repository"].lower().replace("/", "-")
    return dict(recipe, fork=f"{OWNER}/hardci-{upstream}")


def submit(task, recipe, folder, verified_fork=None):
    receipt_path=folder/"submission.json"
    result=json.loads(receipt_path.read_bytes()) if receipt_path.exists() else {}
    verdict_path=folder/"result.json"
    verdict=json.loads(verdict_path.read_bytes()) if verdict_path.exists() else {}
    side=next_submission(task,result,verdict)
    if side is None:
        return
    recipe = submission_recipe(task, recipe)
    repo, fork = task["repository"], recipe["fork"]
    if any(row["fork"].casefold() != fork.casefold() for row in result.values()):
        raise RuntimeError("Archive the partial replay before submitting under a new account")
    base = "repos/" + fork
    assert fork.split("/")[0] == OWNER and fork.split("/")[1].startswith(("cwci-","hardci-"))
    meta = verified_fork if verified_fork and "permissions" in verified_fork else api(base)
    assert meta["full_name"].lower() == fork.lower()
    assert meta["parent"]["full_name"].lower() == repo.lower() and meta["permissions"]["push"]
    if verified_fork is None:
        assert api(base + "/actions/permissions")["enabled"]
    assert api(base + "/actions/permissions/workflow")["default_workflow_permissions"] == "read"
    source = "repos/" + repo
    workflow = task["workflows"][0]["workflow"]
    local=folder/"upstream.yml"
    data=local.read_bytes() if local.is_file() else b""
    if not data:
        key=repo+recipe["snapshot"]+workflow
        blob_cache=ROOT/"upstream"/(hashlib.sha256(key.encode()).hexdigest()+".json")
        if blob_cache.is_file():
            stored=json.loads(blob_cache.read_bytes())
            if stored and stored.get("sha")==recipe["blob"] and stored.get("encoding")=="base64":
                data=base64.b64decode(stored["content"])
    if hashlib.sha1(f"blob {len(data)}\0".encode()+data).hexdigest()!=recipe["blob"]:
        current=api(f"{source}/contents/{workflow}?ref={recipe['snapshot']}")
        data=base64.b64decode(current["content"])
        assert current["sha"]==recipe["blob"]==hashlib.sha1(f"blob {len(data)}\0".encode()+data).hexdigest()
    yml=data.decode()
    # Replace only the event stanza. Both source trees run exactly the same jobs.
    new, count = re.subn(r"(?m)^on:[^\n]*\n(?:[ \t]+[^\n]*\n|\n)*",
                         'on:\n  push:\n    branches: ["hardci300-*"]\n\n', yml, count=1)
    parsed, actual = [load_workflow(t) for t in (yml,new)]
    assert count == 1 and {k:v for k,v in parsed.items() if k!="on"} == {k:v for k,v in actual.items() if k!="on"}
    assert actual["on"] == {"push":{"branches":["hardci300-*"]}}
    folder.mkdir(parents=True, exist_ok=True)
    (folder/"upstream.yml").write_text(yml)
    (folder/"replay.yml").write_text(new)
    entry={"path":Path(workflow).name,"mode":"100644","type":"blob","content":new}
    prepared=result.get("wrong",{})
    payload_sha=hashlib.sha256(new.encode()).hexdigest()
    suite=prepared.get("workflow_tree") if (
        prepared.get("fork")==fork and prepared.get("workflow")==workflow
        and prepared.get("workflow_sha256")==payload_sha) else None
    if not suite:
        suite=api(base+"/git/trees",{"tree":[entry]})["sha"]
    stamp={"name":"HardCI","email":"hardci@users.noreply.github.com","date":"2026-01-01T00:00:00Z"}
    original=task[side]
    commit=api(f"{source}/git/commits/{original}")
    item={"path":".github/workflows","mode":"040000","type":"tree","sha":suite}
    tree=api(base+"/git/trees",{"base_tree":commit["tree"]["sha"],"tree":[item]})["sha"]
    branch=f"hardci300-{task['wrong'][:10]}-{task['right'][:10]}-{recipe['blob'][:8]}-{side}"
    head=api(base+"/git/commits",dict(tree=tree,parents=[original],message=branch,
                                      author=stamp,committer=stamp))["sha"]
    ref=base+"/git/ref/heads/"+branch
    prior=api(ref,missing=True)
    if prior is None:
        api(base+"/git/refs",{"ref":"refs/heads/"+branch,"sha":head})
    else:
        assert prior["object"]["sha"]==head, "Existing branch has another tree"
    result[side]=dict(branch=branch,head=head,original=original,source_tree=commit["tree"]["sha"],
                      replay_tree=tree,workflow=workflow,fork=fork,snapshot=recipe["snapshot"],
                      workflow_tree=suite,workflow_sha256=payload_sha)
    save(receipt_path,result)


def clean(text):
    text=re.sub(r"\x1b\[[0-9;]*[a-zA-Z]", "", text)
    # Hosted checkouts use the evaluation fork's repository name in these two
    # segments. Keep the complete path within the checkout and the diagnostic.
    text=re.sub(r"/home/runner/work/([A-Za-z0-9_.-]+)/\1/", "<workspace>/",text)
    return re.sub(r"(?<= object at )0x[0-9a-fA-F]+","<address>",text)


def match_diagnostics(lines, needles):
    normalized=[[clean(part) for part in terms] for terms in needles]
    first=normalized[0]
    for i,line in enumerate(lines):
        if not all(s in line for s in first):
            continue
        if "#test_" in first[0] and len(normalized)==2:
            if (not i or i+1>=len(lines) or not re.search(r"(?:^|\s)\d+\)\s+(?:Error|Failure):\s*$",lines[i-1])
                    or not line.rstrip().endswith(first[0]) or not all(s in lines[i+1] for s in normalized[1])):
                continue
            return [line,lines[i+1]]
        # For a test heading followed by an exception require one local block.
        # A list of independent FAILED pytest lines may occur anywhere in the report.
        context=lines if all("FAILED" in terms for terms in normalized) else lines[i:i+24]
        hits=[next((other for other in context if all(s in other for s in terms)),None) for terms in normalized]
        if all(hits):
            return hits
    return []


def job_text(path,repo,job_id):
    if not path.exists():
        path.write_bytes(gzip.compress(api(f"repos/{repo}/actions/jobs/{job_id}/logs",raw=True),mtime=0))
    return clean(gzip.decompress(path.read_bytes()).decode(errors="replace"))


def alternative_pytest_failure(history,current,changed):
    # Require the full parameterized case, source assertion and traceback location
    # on both runs. A shared short summary by itself can hide different failures.
    strip_time=re.compile(r"^\d{4}-\d\d-\d\dT\S+Z\s?")
    def sections(lines):
        result={};section=None
        for raw in lines:
            line=strip_time.sub("",raw).strip()
            header=re.fullmatch(r"_{3,}\s+(.+?)\s+_{3,}",line)
            if header:
                section=result.setdefault(header[1],set())
            elif line.startswith(("===","FAILED ")):
                section=None
            elif section is not None and (line.startswith((">","E ")) or re.search(r"\.py:\d+: AssertionError$",line)):
                section.add(line)
        return result
    def key_difference(section):
        values={}
        for line in section:
            m=re.match(r"^E\s+([-+]) (\{.*\})$",line)
            if not m:
                continue
            try:
                value=json.loads(m[2])
            except ValueError:
                continue
            if m[1] in values or not isinstance(value,dict):
                return None
            values[m[1]]=value
        if len(values)==2 and values["-"].keys()!=values["+"].keys():
            return dict(missing=sorted(values["-"].keys()-values["+"].keys()),extra=sorted(values["+"].keys()-values["-"].keys()))
        return None
    old=sections(history);new=sections(current)
    summary=re.compile(r"\bFAILED\s+(\S+::\S+) - (.+)")
    observed={m[0] for line in current if (m:=summary.search(line))}
    for line in history:
        match=summary.search(line)
        if not match or match[0] not in observed:
            continue
        path,case=match[1].split("::",1)
        if not any(p==path or p.endswith("/"+path) for p in changed):
            continue
        keys=[case.replace("::","."),case.split("::")[-1]]
        for k in keys:
            shared=old.get(k,set()) & new.get(k,set())
            assertion=next((s for s in sorted(shared) if re.match(r">\s*assert\s",s)),None)
            location=next((s for s in sorted(shared) if s.startswith(path+":") and s.endswith(": AssertionError")),None)
            detail=next((s for s in sorted(shared) if s.startswith("E ") and len(s)>30 and "..." not in s[:90]),None)
            if assertion and location and detail:
                return dict(case=match[1],summary=match[0],assertion=assertion,location=location,detail=detail[:280])
            if assertion and location:
                delta=key_difference(old[k])
                if delta and delta==key_difference(new[k]):
                    return dict(case=match[1],summary=match[0],assertion=assertion,location=location,json_key_difference=delta)
    return None


def matrix_cause(workflow,failed,cancelled):
    for job_id,definition in workflow.get("jobs",{}).items():
        strategy=definition.get("strategy",{})
        matrix=strategy.get("matrix",{})
        if definition.get("name") or str(strategy.get("fail-fast","true")).lower()!="true" or len(matrix)!=1:
            continue
        dimension,values=next(iter(matrix.items()))
        if dimension in ("include","exclude") or not isinstance(values,list) or not all(re.fullmatch(r"[A-Za-z0-9_.-]+",str(v)) for v in values):
            continue
        names={f"{job_id} ({v})":str(v) for v in values}
        if failed not in names or cancelled not in names or failed==cancelled:
            continue
        labels={name:re.sub(r"^(?=\d)","_",re.sub(r"[^A-Za-z0-9_]","_",val)) for name,val in names.items()}
        if len(set(labels.values()))==len(names):
            return job_id+"."+labels[failed]
    return None


def other_failures(task,row,job,all_jobs,directory):
    pass
    workflow=task["workflows"][0]
    expected={j["name"]:j for j in workflow["jobs"]}
    if any(j["conclusion"]=="failure" and j["name"] not in expected for j in all_jobs):
        historical=directory/"historical-matrix.json"
        if not historical.exists():
            rid=workflow["wrong_run"].rstrip("/").split("/")[-1]
            ep=f"repos/{task['repository']}/actions/runs/{rid}"
            attempt=workflow.get("wrong_attempt")
            if not attempt:
                attempt=api(ep)["run_attempt"]
            save(historical,api(f"{ep}/attempts/{attempt}/jobs?per_page=100"))
        for j in json.loads(historical.read_text())["jobs"]:
            steps=[s["name"] for s in j["steps"] if s["conclusion"]=="failure"]
            if j["conclusion"]=="failure" and steps:
                expected.setdefault(j["name"],dict(wrong_job=j["id"],steps=steps))
    details=[]
    for current in all_jobs:
        if current["id"]==job["id"] or current["conclusion"]=="success":
            continue
        old=expected.get(current["name"])
        item=dict(job=current["name"],matched=False)
        details.append(item)
        if current["conclusion"]=="cancelled":
            workflow=load_workflow((directory.parents[1]/"replay.yml").read_text())
            cause=matrix_cause(workflow,job["name"],current["name"])
            if cause:
                annotations=directory/f"annotations-{current['id']}.json"
                if not annotations.exists():
                    data=api(f"repos/{row['fork']}/check-runs/{current['id']}/annotations?per_page=100",missing=True)
                    save(annotations,data or [])
                message=f'The strategy configuration was canceled because "{cause}" failed'
                if any(a.get("annotation_level")=="failure" and a.get("path")==".github" and a.get("start_line")==1 and a.get("message")==message for a in json.loads(annotations.read_bytes())):
                    item.update(matched=True,conclusion="cancelled",new_job=current["id"],cause_job=job["id"],
                                coverage="matrix_fail_fast",annotation=message)
            continue
        if (not old or current["conclusion"]!="failure" or
                not all(any(s["name"]==step and s["conclusion"]=="failure" for s in current["steps"]) for step in old["steps"])):
            continue
        history=job_text(directory/f"historical-{old['wrong_job']}.log.gz",task["repository"],old["wrong_job"])
        observed=job_text(directory/f"job-{current['id']}.log.gz",row["fork"],current["id"])
        sig=signature(history,task.get("changed",{}))
        hits=match_diagnostics(observed.splitlines(),sig) if sig else []
        if not hits:
            for line in history.splitlines():
                if "FAILED " in line and "::" in line:
                    alt=signature(line)
                    if alt:
                        hits=match_diagnostics(observed.splitlines(),alt)
                        if hits:
                            break
        item.update(historical_job=old["wrong_job"],new_job=current["id"],matched=bool(hits),diagnostics=hits)
    return details


def unittest_failure_block(text, needles):
    if not needles or not needles[0][0].startswith("test_"):
        return None
    lines=text.splitlines()
    hits=match_diagnostics(lines,needles)
    if len(hits)!=2:
        return None
    first,last=lines.index(hits[0]),lines.index(hits[1],lines.index(hits[0]))
    block=[re.sub(r"^\d{4}-\S+Z\s?", "", line).rstrip() for line in lines[first:last+1]]
    if not re.match(r"^(FAIL|ERROR): test_",block[0]) or not re.match(r"^\w*(?:Error|Exception): .+",block[-1]):
        return None
    if any(re.match(r"^(FAIL|ERROR): ",line) for line in block[1:]):
        return None
    trace=[(line.strip(),block[i+1].strip()) for i,line in enumerate(block[:-1])
           if re.search(r'File "<workspace>/tests/[^"]+", line \d+, in ',line) and i+1<len(block)-1]
    frames=[]
    for i,line in enumerate(block[:-1]):
        if not line.lstrip().startswith('File "'):
            continue
        frame=re.fullmatch(r'\s*File "<workspace>/([^"]+)", line (\d+), in (.+)',line)
        if not frame or i+1>=len(block)-1 or not block[i+1].startswith("    "):
            frames=[]
            break
        path,number,function=frame.groups()
        frames.append(dict(path=path,line=int(number),function=function,statement=block[i+1].strip()))
    return dict(test=block[0],trace=trace,error=block[-1],frames=frames) if trace else None


def same_unittest_failure(original,observed,changed):
    if not original or not observed or (original["test"],original["error"])!=(observed["test"],observed["error"]):
        return False
    if original["trace"]==observed["trace"]:
        return True
    # PR merge commits can shift a test line. Bind the entire call chain and the
    # exact throwing line in changed implementation code before allowing that shift.
    before,after=original["frames"],observed["frames"]
    if len(before)!=len(after) or sum(not f["path"].startswith("tests/") for f in before)<2:
        return False
    if before[-1]["path"] not in changed or before[-1]["path"].startswith("tests/"):
        return False
    for old,new in zip(before,after):
        if old["path"].startswith("tests/"):
            old=dict(old,line=new["line"])
        if old!=new:
            return False
    return True


def pytest_exception_evidence(text,changed):
    """Bind a concrete pytest exception to the test, source call and repository stack."""
    lines=[re.sub(r"^\d{4}-\S+Z ", "", line).rstrip() for line in text.splitlines()]
    summaries={}
    for line in lines:
        match=re.fullmatch(r"FAILED (\S+\.py)::(test_\S+) - (\w+(?:Error|Exception): .{12,600})",line)
        if match:
            summaries.setdefault(match[2],set()).add((match[1],match[3]))
    evidence={}
    for i,line in enumerate(lines):
        header=re.fullmatch(r"_+ (test_\S+) _+",line)
        if not header or len(summaries.get(header[1],()))!=1:
            continue
        path,error=next(iter(summaries[header[1]]))
        frames=[];call=None
        for detail in lines[i+1:i+251]:
            if detail.startswith(("____","====")):
                break
            if call is None and detail.startswith("> "):
                call=detail[1:].strip()
            frame=re.fullmatch(r"([\w./-]+\.py):(\d+):(?: in (\S+))?",detail)
            if frame and not frame[1].startswith("/"):
                frames.append(frame.groups())
            if re.fullmatch(r"E\s+"+re.escape(error),detail):
                if (call and len(frames)>=2 and frames[0][0]==path and
                        any(f[0] in changed and f[0]!=path for f in frames[1:])):
                    node=path+"::"+header[1]
                    evidence[node]=dict(test=node,call=call,trace=frames,error=error,
                                        summary=f"FAILED {node} - {error}")
                break
    return evidence


def inspect(task, recipe, folder, recent=None):
    receipts=json.loads((folder/"submission.json").read_text())
    if "target_job" in task:
        m={"wrong_job":task["target_job"]["wrong_job"],"steps":task["target_job"]["steps"]}
        log_path=Path(task["original_log"])
    else:
        m=json.loads((SOURCE/task["evidence"]/"material.json").read_text())
        log_path=SOURCE/task["evidence"]/"failed-job.log.gz"
    original=clean(gzip.decompress(log_path.read_bytes()).decode(errors="replace"))
    wf = task["workflows"][0]
    has_renames = any(j.get("rename_proof") for j in wf["jobs"])
    replay_jobs = wf["jobs"]
    if has_renames:
        frozen = load_workflow((folder/"replay.yml").read_bytes())
        definitions = descriptors(frozen)
    proof_version = 4 if has_renames else 3
    needles=recipe["diagnostics"][task["right"]]
    if (len(needles)==1 and needles[0][-1]=="cannot find symbol") or "#test_" in needles[0][0]:
        pass
        needles=signature(original,task["changed"])
        assert needles and not (len(needles)==1 and needles[0][-1]=="cannot find symbol"), "historical log lacks a specific failure diagnostic"
    assert match_diagnostics(original.splitlines(),needles), "historical signature does not bind a failure block"
    verdict={}
    prev_path=folder/"result.json"
    previous=json.loads(prev_path.read_bytes()).get("sides",{}) if prev_path.is_file() else {}
    for side in ("wrong","right"):
        if side not in receipts:
            continue
        row=receipts[side]
        base="repos/"+row["fork"]
        saved=previous.get(side,{})
        # Bind a completed verdict to this exact submitted head and pinned attempt.
        alternate=verdict.get("wrong",{}).get("matrix_reproduction") if side=="right" else None
        if (saved.get("state")=="completed" and saved.get("head")==row["head"] and saved.get("attempt")
                and saved.get("proof_version")==proof_version and (not alternate or saved.get("matrix_success_job")==alternate["job"])):
            verdict[side]=saved
            continue
        prior=(recent or {}).get(previous.get(side,{}).get("id"))
        if prior and (prior["head_sha"],prior["path"],prior["head_branch"],prior["event"])==(row["head"],row["workflow"],row["branch"],"push"):
            matches=[prior]
        else:
            runs=api(f"{base}/actions/runs?head_sha={row['head']}&event=push&per_page=100")["workflow_runs"]
            matches=[r for r in runs if r["path"]==row["workflow"] and r["head_branch"]==row["branch"] and r["head_sha"]==row["head"]]
        if len(matches)!=1:
            timeout=time.time()-(folder/"submission.json").stat().st_mtime>1800
            verdict[side]={"state":"completed" if timeout or matches else "awaiting_run",
                           "conclusion":"missing_or_ambiguous_run","matched":False}
            continue
        r=matches[0]
        info=dict(state=r["status"],conclusion=r["conclusion"],url=r["html_url"],id=r["id"],attempt=r["run_attempt"],head=row["head"],proof_version=proof_version)
        verdict[side]=info
        if r["status"]!="completed":
            continue
        d=folder/side/f"attempt-{r['run_attempt']}"
        save(d/"run.json",r)
        jobs_file=d/"jobs.json"
        js=json.loads(jobs_file.read_bytes()) if jobs_file.exists() else {}
        if not js.get("jobs") or not all(j.get("run_id")==r["id"] and j.get("run_attempt")==r["run_attempt"] for j in js["jobs"]):
            js=api(f"{base}/actions/runs/{r['id']}/attempts/{r['run_attempt']}/jobs?per_page=100")
        assert len(js["jobs"])==js["total_count"]
        save(d/"jobs.json",js)
        if has_renames:
            replay_jobs = [replay_target(j, definitions, js["jobs"]) for j in task["workflows"][0]["jobs"]]
        if any(j is None for j in replay_jobs) or len({j["name"] for j in replay_jobs}) != len(replay_jobs):
            info.update(matched=False, reason="target check has no unique definition in replay workflow")
            continue
        target=next(j for j in replay_jobs if j["wrong_job"]==m["wrong_job"])
        expected=[j for j in js["jobs"] if j["name"]==target["name"]]
        state="success" if side=="right" else "failure"
        info["matched"]=False
        if len(expected)!=1 or r["conclusion"]!=state:
            continue
        job=expected[0]
        if side=="wrong" and job["conclusion"]=="cancelled":
            wf=load_workflow((folder/"replay.yml").read_text())
            siblings=[j for j in js["jobs"] if j["conclusion"]=="failure" and matrix_cause(wf,j["name"],job["name"])]
            original_block=unittest_failure_block(original,needles)
            pytest_blocks=pytest_exception_evidence(original,task["changed"]) if needles[0][0]=="FAILED" else {}
            if (original_block or pytest_blocks) and len(siblings)==1:
                sibling=siblings[0]
                observed=job_text(d/f"job-{sibling['id']}.log.gz",row["fork"],sibling["id"])
                observed_block=unittest_failure_block(observed,needles)
                if pytest_blocks:
                    reproduced=pytest_exception_evidence(observed,task["changed"])
                    common=next((node for node in sorted(pytest_blocks) if reproduced.get(node)==pytest_blocks[node]),None)
                    if common:
                        original_block=observed_block=pytest_blocks[common]
                if ((original_block and original_block.get("summary") and original_block==observed_block) or
                        same_unittest_failure(original_block,observed_block,task.get("changed",{}))):
                    info["matrix_reproduction"]=dict(target=job["name"],job=sibling["name"],job_id=sibling["id"],
                                                     failure=original_block,replayed_failure=observed_block)
                    job=sibling
        if job["conclusion"]!=state or not all([s["conclusion"] for s in job["steps"] if s["name"]==step]==[state] for step in target["steps"]):
            continue
        log=d/(f"job-{job['id']}.log.gz" if "matrix_reproduction" in info else "job.log.gz")
        if not log.exists():
            log.write_bytes(gzip.compress(api(f"{base}/actions/jobs/{job['id']}/logs",raw=True),mtime=0))
        lines=clean(gzip.decompress(log.read_bytes()).decode(errors="replace")).splitlines()
        if side=="wrong":
            hits=match_diagnostics(lines,needles)
            matrix_failure=info.get("matrix_reproduction",{}).get("replayed_failure",{})
            if not hits and matrix_failure.get("summary"):
                hits=match_diagnostics(lines,[[matrix_failure["summary"]]])
            if not hits:
                other=alternative_pytest_failure(original.splitlines(),lines,task.get("changed",{}))
                if other:
                    hits=[other["summary"]]
                    info["alternative_failure"]=other
            info["diagnostics"]=hits
            mapped_task = dict(task, workflows=[dict(task["workflows"][0], jobs=replay_jobs)])
            peers=other_failures(mapped_task,row,job,js["jobs"],d) if hits else []
            info["other_failed_jobs"]=peers
            info["matched"]=bool(hits) and all(j["matched"] for j in peers)
        else:
            info["matched"]=all(j["conclusion"]=="success" for j in js["jobs"])
            for check in replay_jobs:
                actual = [j for j in js["jobs"] if j["name"] == check["name"]]
                if len(actual) != 1 or not all(
                    [s["conclusion"] for s in actual[0]["steps"] if s["name"] == step] == ["success"]
                    for step in check["steps"]
                ):
                    info["matched"] = False
            if alternate:
                peer=[j for j in js["jobs"] if j["name"]==alternate["job"]]
                info["matched"]=info["matched"] and len(peer)==1 and all(
                    any(s["name"]==step and s["conclusion"]=="success" for s in peer[0]["steps"]) for step in target["steps"])
                if info["matched"]:
                    info["matrix_success_job"]=alternate["job"]
    status="in_flight"
    if "right" not in receipts and verdict.get("wrong",{}).get("state")=="completed" and not verdict["wrong"].get("matched"):
        status="excluded"
        verdict["right"]=dict(state="not_submitted",reason="wrong commit did not reproduce the required failure")
    elif all(verdict.get(s,{}).get("state")=="completed" for s in ("wrong","right")):
        status="accepted" if all(verdict[s]["matched"] for s in ("wrong","right")) else "excluded"
    save(folder/"result.json",dict(status=status,repository=task["repository"],wrong=task["wrong"],right=task["right"],sides=verdict))
    return status


# --- [evidence] ---
import base64
import gzip
import hashlib
import json
import shutil
from pathlib import Path



def freeze(task,folder):
    dest=folder/"evidence"
    receipt=dest/"index.json"
    if receipt.exists():
        return
    dest.mkdir(parents=True,exist_ok=True)
    old=SOURCE/task["evidence"] if task.get("evidence") else None
    repo=task["repository"]
    log=Path(task["original_log"]) if task.get("original_log") else old/"failed-job.log.gz"
    shutil.copyfile(log,dest/"historical-failure.log.gz")
    wf=task["workflows"][0]
    verified={}
    for side in ("wrong","right"):
        if old:
            name="fault.yml" if side=="wrong" else "repair.yml"
            data=(old/name).read_bytes()
        else:
            cfg=api(f"repos/{repo}/contents/{wf['workflow']}?ref={task[side]}")
            data=base64.b64decode(cfg["content"])
            if hashlib.sha1(b"blob "+str(len(data)).encode()+b"\0"+data).hexdigest()!=cfg["sha"]:
                raise ValueError("workflow Git blob mismatch")
        (dest/f"historical-{side}.yml").write_bytes(data)
        run_id=wf[side+"_run"].split("/")[-1]
        meta=api(f"repos/{repo}/actions/runs/{run_id}")
        if meta["head_sha"]!=task[side] or meta["path"]!=wf["workflow"] or meta["repository"]["full_name"].lower()!=repo.lower():
            raise ValueError("historical run identity mismatch")
        attempt=wf.get(side+"_attempt",meta["run_attempt"])
        hist=api(f"repos/{repo}/actions/runs/{run_id}/attempts/{attempt}")
        if hist["conclusion"]!=("failure" if side=="wrong" else "success"):
            raise ValueError("historical attempt has another outcome")
        verified[side]=dict(run=hist["html_url"],attempt=attempt,sha=meta["head_sha"],workflow_id=meta["workflow_id"])
        save(dest/f"historical-{side}-run.json",hist)
    if old:
        patch=(old/"developer.diff").read_bytes()
    else:
        patch=api(f"repos/{repo}/compare/{task['wrong']}...{task['right']}",raw=True,
                  accept="application/vnd.github.diff")
    if not patch.startswith(b"diff --git "):
        raise ValueError("incomplete developer diff")
    (dest/"developer.diff").write_bytes(patch)
    save(receipt,dict(repository=repo,wrong=task["wrong"],right=task["right"],history=verified,
                      patch_sha256=hashlib.sha256(patch).hexdigest(),
                      original_log_sha256=hashlib.sha256(gzip.decompress(log.read_bytes())).hexdigest()))


# --- [difficulty] ---
import re
from pathlib import Path

# Paired concepts must occur in changed implementation lines. A test or
# diagnostic must also refer to a relevant mechanism. Unresolved cases stay open.
CONSTRAINTS=[
    ("并发与资源生命周期",r"lock|mutex|semaphore|atomic",r"cancel|release|shutdown|retry|timeout"),
    ("数值与时间语义",r"timezone|tzinfo|datetime|timestamp",r"fold|localiz|offset|ambiguous|nonexistent|utc"),
    ("跨后端数组语义",r"broadcast|shape|reshape|dtype",r"mask|null|scalar|axis|dimension|chunk"),
    ("类型系统与静态分析",r"infer|narrow|subtyp|generi[cs]|templ[a-z]*type",r"union|bound|variance|intersect|constraint|scope"),
    ("网络与流式协议",r"stream|socket|frame|decoder|encoder",r"flush|partial|truncat|chunk|buffer|eof|backpressure"),
    ("查询与数据模型",r"join|subquery|predicate|query.?plan",r"alias|aggregate|filter|project|nullable|bind"),
    ("事务与快照",r"commit|transaction|snapshot",r"rollback|conflict|isolation|visibility|recover"),
    ("编译器与代码生成",r"parser|token|syntax|astnode|bytecode",r"precedence|scope|bind|dispatch|annotation|lookahead"),
    ("序列化与存储格式",r"serializ|deserializ|marshal|parquet|encoding",r"schema|layout|endianness|metadata|nested|nullable"),
    ("构建与依赖解析",r"resolver|dependenc|lockfile",r"constraint|transitive|marker|override|workspace"),
]
TESTFILE=re.compile(r"(?:^|/)(?:tests?|specs?|__tests__)/|(?:_test|\.test|\.spec|Test)\.[\w]+$|(?:^|/)test_")
BRANCH = re.compile(r"\b(?:if|match|case|while)\b")
FROM_IMPORT = re.compile(r"from\s+([.\w]+)\s+import\s+(\w+)\s*(?:#.*)?$")
GENERIC = {"expected", "assertionerror", "runtimeerror", "typeerror", "valueerror", "exception",
           "assertion", "failed", "failure", "undefined", "function", "nullpointerexception"}


def assess(t):
    pass
    patch_path=Path(t["patch"]) if t.get("patch") else (SOURCE/t["evidence"]/"developer.diff" if t.get("evidence") else None)
    patch=patch_path.read_text(errors="replace") if patch_path and patch_path.exists() else ""
    if not t.get("suppression_review"):
        marker=r"pytest\.mark\.(?:xfail|skip)|pytest\.skip\(|type:\s*ignore|pyright:\s*ignore|@ts-(?:expect-error|ignore)|markTestSkipped\(|@Disabled\b"
        relevant=[]
        for chunk in re.split(r"(?m)^diff --git ",patch)[1:]:
            path=chunk.splitlines()[0].partition(" b/")[2]
            before={s[1:].strip() for s in chunk.splitlines() if s.startswith("-")}
            added=[s[1:].strip() for s in chunk.splitlines() if s.startswith("+") and not s.startswith("+++")]
            if any(s not in before and re.search(marker,s,re.I) for s in added):
                relevant.append(path)
        if relevant:
            return dict(t,level="suppression_review_required",suppression_paths=relevant)
    if t.get("level")=="reviewed" or not patch:
        return t
    impl={};tests=[];current=None
    imports = {}
    for line in patch.splitlines():
        if line.startswith("diff --git "):
            current=line.partition(" b/")[2]
            continue
        if current in t.get("changed", {}) and line.startswith((" ", "+", "-")):
            binding = FROM_IMPORT.fullmatch(line[1:].strip())
            if binding and not binding[1].startswith("."):
                imports.setdefault(current, set()).add(binding.groups())
        if current in t.get("changed",{}) and line.startswith(("+","-")) and not line.startswith(("+++","---")):
            s=line[1:].strip()
            if not s or s.startswith(("//","#","/*","*","import ","from ","use ")):
                continue
            if TESTFILE.search(current):
                tests.append(s)
            else:
                impl.setdefault(current,[]).append(s)
    diagnostics=" ".join(s for group in t["signatures"] for s in group)
    ids = {word for word in re.findall(r"\b[A-Za-z_]\w{6,}\b", diagnostics) if word.lower() not in GENERIC}
    def matches(lines):
        return sorted(ids.intersection(re.findall(r"\b[A-Za-z_]\w*\b", "\n".join(lines))), key=lambda s: (-len(s), s))

    has_assertion = any(re.search(r"\b(?:assert\w*|expect\w*|require\.\w+|t\.Fatal\w*)\b", s, re.I) for s in tests)
    test_anchors = matches(tests) if has_assertion else []
    implementation_anchors = {path: matches(lines) for path, lines in impl.items()}
    for cat,left,right in CONSTRAINTS:
        if not re.search(left+"|"+right, diagnostics, re.I):
            continue
        for path,lines in impl.items():
            if not (test_anchors or implementation_anchors[path]) or not any(BRANCH.search(s) for s in lines):
                continue
            l=next((s for s in lines if re.search(left,s,re.I)),None)
            r=next((s for s in lines if s!=l and re.search(right,s,re.I)),None)
            if l and r:
                return dict(t,level="evidence_rule_reviewed",category=cat,
                            difficulty_evidence=dict(implementation=path,changed_lines=[l[:240],r[:240]],
                                                     matching_regression_identifiers=test_anchors[:3],
                                                     implementation_identifiers=implementation_anchors[path][:3],
                                                     diagnostic=t["signatures"]))
        # Follow a named Python function from its changed definition to a changed caller.
        for path, lines in impl.items():
            if not path.endswith(".py"):
                continue
            for definition in lines:
                symbol = re.match(r"(?:async\s+)?def\s+(\w+)\s*\(", definition)
                if not symbol or symbol[1] not in ids:
                    continue
                call = re.compile(r"(?<![.\w])" + re.escape(symbol[1]) + r"\s*\(")
                for caller, changes in impl.items():
                    if caller == path or not caller.endswith(".py") or not any(BRANCH.search(s) for s in (*lines, *changes)):
                        continue
                    module_path = "/" + path.removesuffix(".py").removesuffix("/__init__")
                    if not any(name == symbol[1] and module_path.endswith("/" + module.replace(".", "/"))
                               for module, name in imports.get(caller, ())):
                        continue
                    for use in changes:
                        if not call.search(use) or re.match(r"(?:async\s+)?def\s+", use):
                            continue
                        if not any(re.search(a, definition, re.I) and re.search(b, use.replace(symbol[1], ""), re.I)
                                   for a, b in ((left, right), (right, left))):
                            continue
                        return dict(t, level="evidence_rule_reviewed", category=cat,
                                    difficulty_evidence=dict(implementation=path, caller=caller,
                                    changed_lines=[definition[:240], use[:240]], implementation_identifiers=[symbol[1]],
                                    matching_regression_identifiers=test_anchors[:3], diagnostic=t["signatures"]))
    return t


# --- [dependency_review] ---
from collections import defaultdict
from pathlib import PurePosixPath
import re


# Language syntax only. Every accepted edge must have a unique producer, a changed use,
# and evidence that identifies the changed consumer or contract in the historical failure.
DECL = re.compile(r"\b(?:def|fn|function|class|interface|struct|trait|enum|type|const|func)\s+(?:\([^)]*\)\s*)?([A-Za-z_$][\w$]*)")
METHOD = re.compile(r"^(?:(?:public|private|protected|static|abstract|final|async|override|virtual|suspend|readonly)\s+)+(?:[\w.<>?,\[\]]+\s+)?([A-Za-z_$][\w$]*)\s*\(")
SYMBOL = re.compile(r"[A-Za-z_$][\w$]*")
CHECK = re.compile(r"\b(?:assert\w*|expect|require\.(?:Equal|NoError)|t\.(?:Errorf|Fatalf))\s*[( ]")
GUARD = re.compile(r"\b(?:if|unless|match|case|throw|raise|except|return|switch)\b")
COMMON = {"data","value","result","update","create","render","handle","process","build","initialize",
          "default","setUp","setup","tearDown","constructor","String","error","Error","main","init",
          "index","select","Context","Config","Option","Client","Request","Response"}
COMMENT = ("//", "#", "/*", "*", '"""', "'''")
CODE_EXT = {".go",".rs",".py",".java",".kt",".js",".jsx",".ts",".tsx",".cs",".php",".rb",".cpp",".cc",".h",".hpp",".swift",".scala"}
TYPE_ERROR = re.compile(r"\b(?:TS\d{4}|cannot (?:find|convert|use)|incompatible types|mismatched types|undefined reference|no matching function|has no attribute|not assignable|not a member)\b", re.I)


def facts(diff):
    files = {}
    for chunk in re.split(r"(?m)^diff --git ", diff)[1:]:
        header, *lines = chunk.splitlines()
        name = header.partition(" b/")[2]
        if PurePosixPath(name).suffix not in CODE_EXT or GENERATED.search(name):
            continue
        changed, context, defs = [], [], set()
        for line in lines:
            if line.startswith("@@ "):
                scope = line.partition(" @@")[2].strip()
                defs.update(DECL.findall(scope))
                m = METHOD.match(scope)
                if m:
                    defs.add(m[1])
                continue
            if not line.startswith(("+"," ")) or line.startswith("+++"):
                continue
            body = line[1:].strip()
            if not body or body.startswith(COMMENT):
                continue
            context.append(body)
            defs.update(DECL.findall(body))
            m = METHOD.match(body)
            if m:
                defs.add(m[1])
            if line[0]=="+":
                changed.append(body)
        if changed:
            files[name] = (changed, context, defs)
    return files


def shared_contract(files, diagnostic):
    """Use identifiers reported by the compiler as links between implementations and consumers."""
    if not TYPE_ERROR.search(diagnostic):
        return None
    terms = {word for word in SYMBOL.findall(diagnostic) if len(word)>=4 and word not in COMMON}
    for symbol in sorted(terms):
        method = re.compile(r"^(?:(?:public|protected|private|override|async|static|def|fn|func|function)\s+)*"
                            +re.escape(symbol)+r"\s*\(")
        call = re.compile(r"(?:\.|->|::)"+re.escape(symbol)+r"\s*\(")
        providers=[]; consumers=[]; checks=[]
        for path,(added,_,_) in files.items():
            for idx,line in enumerate(added):
                if not TESTFILE.search(path):
                    if method.match(line):
                        providers.append((path,line))
                    elif call.search(line):
                        consumers.append((path,line))
                elif call.search(line):
                    # Require an assertion on this call or its assigned return value.
                    assignment=re.search(r"(?:^|\b(?:const|let|var|val|auto)\s+)(\w+)\s*(?::=|=)",line)
                    for statement in added[idx:idx+6]:
                        if CHECK.search(statement) and (call.search(statement) or
                                assignment and assignment[1] in SYMBOL.findall(statement)):
                            checks.append((path,statement)); break
        for path,line in providers:
            if PurePosixPath(path).name not in diagnostic and path not in diagnostic:
                continue
            peer=next(((p,l) for p,l in consumers if p!=path),None)
            if peer and checks:
                test,assertion=checks[0]
                return ([path+": "+line,peer[0]+": "+peer[1],test+": "+assertion],test+": "+assertion)
    return None


def review(diff, diagnostic):
    files = facts(diff)
    contract = shared_contract(files,diagnostic)
    if contract: return contract
    owners = defaultdict(set)
    for path, (_, _, defs) in files.items():
        for symbol in defs:
            if len(symbol) >= 4 and symbol not in COMMON:
                owners[symbol].add(path)
    names = {s for s in owners if len(owners[s]) == 1}
    diag_ids = set(SYMBOL.findall(diagnostic))
    basenames = [PurePosixPath(p).name for p in files]
    edges = defaultdict(list)
    for consumer, (added, _, _) in files.items():
        for line in added:
            if line.startswith(("import ", "from ", "using ", "use ", "package ", "namespace ")):
                continue
            # Ignore literals and comments; a diagnostic or snapshot string is not a call.
            body = re.sub(r"""(["'`])(?:\\.|(?!\1).)*\1""", "", line).split("//")[0]
            for symbol in names.intersection(SYMBOL.findall(body)):
                producer, = owners[symbol]
                if producer != consumer and re.search(r"\b"+re.escape(symbol)+r"\s*(?:\(|[.:<{]|\[)", body):
                    edges[consumer].append((producer,symbol,line[:320]))
    def anchored(path):
        name = PurePosixPath(path).name
        return path in diagnostic or (basenames.count(name)==1 and re.search(r"(?<![\w.-])"+re.escape(name)+r"(?![\w.-])", diagnostic))
    for caller in sorted(edges):
        for producer, symbol, use in edges[caller]:
            if TESTFILE.search(producer):
                continue
            changes, _, _ = files[producer]
            if not any(GUARD.search(line) and not DECL.match(line) for line in changes):
                continue
            # Link the observed failure to one endpoint; require another independent use
            # backed by an assertion or a second changed call boundary.
            if not (anchored(caller) or (anchored(producer) and symbol in diag_ids)):
                continue
            # A failing regression test and an independent production caller can both
            # depend on the same changed contract. Bind the assertion to that symbol.
            if TESTFILE.search(caller):
                assertion = next((l for l in files[caller][0] if CHECK.search(l) and
                                  re.search(r"\b"+re.escape(symbol)+r"\s*\(",l)),None)
                for other, uses in edges.items():
                    if not assertion or other == producer or TESTFILE.search(other):
                        continue
                    other_use = next((l for dst, sym, l in uses if dst==producer and sym==symbol),None)
                    declared = any(re.search(r"\b(?:def|func|fn|function|class)\s+"+re.escape(symbol)+r"\b",l)
                                   for l in files[producer][1])
                    if other_use and declared:
                        return ([caller+": "+assertion,producer+": "+symbol,other+": "+other_use],caller+": "+assertion)
            witnesses = []
            for other, uses in edges.items():
                if other != caller and TESTFILE.search(other):
                    for target, other_symbol, _ in uses:
                        if target==producer and other_symbol==symbol:
                            witnesses.extend(other+": "+l for l in files[other][0] if CHECK.search(l) and symbol in SYMBOL.findall(l))
            for downstream, name, second_use in edges.get(producer, []):
                if downstream not in (caller,producer) and not TESTFILE.search(downstream):
                    checks = [l for l in files[caller][1] if CHECK.search(l)]
                    if TESTFILE.search(caller) and checks:
                        return ([caller+": "+use,producer+": "+second_use,downstream+": "+name], caller+": "+checks[0])
            if witnesses and (TYPE_ERROR.search(diagnostic) or symbol in diag_ids):
                return ([caller+": "+use, producer+": "+symbol, witnesses[0]], witnesses[0])
    return None

review_dependency_chain = review


# --- [harbor_repo_health] ---
from collections import Counter, defaultdict
import json
from pathlib import Path
import time


_CACHE: dict[str, tuple[float, dict[str, str]]] = {}
CACHE_TTL_SEC = 10.0
OFFLINE_BROKEN_EVAL_STATUSES = frozenset({
    "oracle_unexpected_reward",
    "nop_offline_env_error",
    "nop_zero_jobs_executed",
    "nop_execution_error",
})


def _read_json(path: Path, default):
    if not path.is_file():
        return default
    try:
        return json.loads(path.read_text(errors="replace"))
    except (OSError, ValueError):
        return default


def evaluate_flaky_repos(root: Path | None = None) -> dict[str, str]:
    """Return {repo_lower: reason} for repositories tripped by empirical flaky/failure signals.

    A repository with at least one accepted Harbor task is never auto-tripped unless explicitly
    listed in ``harbor-intake/blocked-repos.json`` -> ``block``.
    """
    base = Path(root) if root is not None else ROOT
    hi = base / "harbor-intake"
    c100 = hi / CAMPAIGN_NAME

    override = _read_json(hi / "blocked-repos.json", {})
    if isinstance(override, list):
        manual_block = {str(r).strip().casefold() for r in override if str(r).strip()}
        manual_allow = set()
    elif isinstance(override, dict):
        auto_prev = {str(r).strip().casefold() for r in override.get("auto_synced", []) if str(r).strip()}
        manual_block = {str(r).strip().casefold() for r in override.get("block", []) if str(r).strip()} - auto_prev
        manual_allow = {str(r).strip().casefold() for r in override.get("allow", []) if str(r).strip()}
    else:
        manual_block, manual_allow = set(), set()

    accepted = set()
    acc_dir = c100 / "accepted"
    if acc_dir.is_dir():
        for p in acc_dir.glob("*/*.json"):
            accepted.add(p.parent.name.replace("__", "/", 1).casefold())
    ht_dirs = [base / "harbor_tasks"]
    if root is None or base.resolve() == ROOT.resolve():
        ht_dirs.append(Path(__file__).resolve().parent.parent / "harbor_tasks")
    for htd in ht_dirs:
        if htd.is_dir():
            for lp in htd.glob("*-gha/environment.lock.json"):
                rname = str(_read_json(lp, {}).get("repository") or "").strip().casefold()
                if rname:
                    accepted.add(rname)

    sem_counts: dict[str, Counter] = defaultdict(Counter)
    rp_dir = hi / "review-packets"
    if rp_dir.is_dir():
        for repo_dir in rp_dir.iterdir():
            if not repo_dir.is_dir():
                continue
            rkey = repo_dir.name.replace("__", "/", 1).casefold()
            for sem_p in repo_dir.glob("*/semantic.json"):
                st = _read_json(sem_p, {}).get("state")
                if st:
                    sem_counts[rkey][st] += 1

    latest_pair_outcome: dict[tuple[str, str, str], tuple[int, str]] = {}
    ev_dir = c100 / "evidence"
    if ev_dir.is_dir():
        for adm_p in ev_dir.glob("*/evaluations/*/admission.json"):
            try:
                mtime = adm_p.stat().st_mtime_ns
            except OSError:
                continue
            d = _read_json(adm_p, {})
            repo = str(d.get("repository") or "").casefold()
            wrong = str(d.get("wrong") or "")
            right = str(d.get("right") or "")
            status = str(d.get("status") or "")
            if not repo or not wrong or not right or not status or status == "evaluating":
                continue
            if status == "accepted":
                accepted.add(repo)
            pkey = (repo, wrong, right)
            if pkey not in latest_pair_outcome or mtime > latest_pair_outcome[pkey][0]:
                latest_pair_outcome[pkey] = (mtime, status)

    eval_fails: dict[str, int] = defaultdict(int)
    offline_fails: dict[str, int] = defaultdict(int)
    for (repo, _, _), (_, status) in latest_pair_outcome.items():
        if status != "accepted":
            eval_fails[repo] += 1
            if status in OFFLINE_BROKEN_EVAL_STATUSES:
                offline_fails[repo] += 1

    offline_strikes = max(1, int(os.environ.get("CWCI_OFFLINE_REPO_BREAKER_STRIKES", "1") or 1))
    tripped: dict[str, str] = {}
    for rkey in sorted(manual_block):
        if rkey not in manual_allow:
            tripped[rkey] = "manual_block"

    for rkey in sorted(set(sem_counts) | set(eval_fails)):
        if rkey in manual_allow or rkey in accepted or rkey in tripped:
            continue
        outside = sem_counts[rkey]["outside_scope"]
        hard = sem_counts[rkey]["hard"]
        efails = eval_fails[rkey]
        ofails = offline_fails[rkey]
        if outside >= 10 and hard == 0:
            tripped[rkey] = f"flaky_semantic(outside_scope={outside},hard=0)"
        elif outside >= 25 and outside >= 5 * hard:
            tripped[rkey] = f"flaky_semantic_ratio(outside_scope={outside},hard={hard})"
        elif ofails >= offline_strikes:
            tripped[rkey] = f"offline_eval_circuit_breaker(offline_fails={ofails},accepted=0)"
        elif efails >= 2:
            tripped[rkey] = f"repeated_eval_failures(failed_pairs={efails},accepted=0)"

    if hi.is_dir():
        snap = hi / "flaky-repo-breaker.json"
        prev = _read_json(snap, {})
        if prev.get("blocked") != tripped:
            try:
                save(snap, dict(updated=time.time(), count=len(tripped), blocked=tripped))
            except OSError:
                pass
    return tripped


def blocked_repos(root: Path | None = None, ttl: float = CACHE_TTL_SEC) -> dict[str, str]:
    key = str(Path(root).resolve()) if root is not None else str(ROOT.resolve())
    now = time.time()
    cached = _CACHE.get(key)
    if cached and now - cached[0] < ttl:
        return cached[1]
    result = evaluate_flaky_repos(root)
    _CACHE[key] = (now, result)
    return result


def is_blocked(repo: str, root: Path | None = None) -> bool:
    if not repo:
        return False
    return repo.casefold() in blocked_repos(root)


# --- [watch_accepted] ---
from collections import Counter
from datetime import datetime
import fcntl
import json
from pathlib import Path
import subprocess
import sys
import time


NOTIFY_STATE = ROOT / "harvest" / "accepted-notifications"


def change(before, after):
    if len(before) == len(after):
        return None
    details = []
    for label, accounts, keys in (("新增", after, after.keys() - before.keys()),
                                  ("移出", before, before.keys() - after.keys())):
        counts = Counter(accounts[k] for k in keys)
        if counts:
            details.append(label + " " + "、".join(
                name if n == 1 else f"{name}（{n} 题）" for name, n in sorted(counts.items())))
    return f"HardCI 正式验收 {len(before)} → {len(after)}/300 题，" + "；".join(details)


def deliver(session, message):
    if not session:
        return False
    clients = subprocess.run(["tmux", "list-clients", "-t", session, "-F", "#{client_name}"],
                             capture_output=True, text=True)
    if clients.returncode or not clients.stdout.strip():
        return False
    result = subprocess.run(["tmux", "display-message", "-t", session + ":", "-d", "15000",
                             message], capture_output=True)
    return result.returncode == 0


def watch_accepted_session(session):
    path = NOTIFY_STATE / "state.json"
    last_stamp = None
    state = json.loads(path.read_bytes()) if path.exists() else {"observed": None, "pending": []}
    source = ROOT / "accepted.json"
    while True:
        try:
            stamp = source.stat().st_mtime_ns
            if stamp != last_stamp:
                rows = json.loads(source.read_bytes())
                current = {t["right"]: t["repository"] for t in rows}
                before = state["observed"]
                message = change(before, current) if before is not None else None
                if message:
                    event = datetime.now().astimezone().isoformat(timespec="seconds") + " " + message
                    state["pending"].append(event)
                    print(event, flush=True)
                state["observed"] = current
                save(path, state)
                last_stamp = stamp
            if state["pending"] and deliver(session, state["pending"][0]):
                state["pending"].pop(0)
                save(path, state)
        except (OSError, ValueError, KeyError) as exc:
            print(datetime.now().isoformat(timespec="seconds"), type(exc).__name__, str(exc)[:150], flush=True)
        time.sleep(300)


# --- [harbor_jobs] ---
import argparse
import gzip
import hashlib
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile



def attempt_jobs(repo, run_id, attempt, fetch):
    endpoint = f"repos/{repo}/actions/runs/{run_id}/attempts/{attempt}/jobs?per_page=100"
    first = fetch(endpoint)
    rows = list(first["jobs"])
    for page in range(2, (first["total_count"] + 99) // 100 + 1):
        rows.extend(fetch(f"{endpoint}&page={page}")["jobs"])
    ids = {row["id"] for row in rows}
    if (len(ids) != len(rows) or len(ids) != first["total_count"] or
            any(row["run_id"] != run_id or row.get("run_attempt", attempt) != attempt for row in rows)):
        raise ValueError(f"Incomplete or mixed job inventory for {repo} run {run_id} attempt {attempt}")
    return rows


def archived_jobs(dest, repo, rows, fetch, previous=None):
    result = []
    for row in rows:
        item = {key: row.get(key) for key in ("id", "name", "conclusion", "status", "html_url", "steps")}
        if row["conclusion"] == "timed_out":
            item["replay_exclusion"] = "historical_timeout"
        if row["conclusion"] == "failure":
            path = dest / "job-logs" / f"{row['id']}.log.gz"
            if path.is_file():
                raw = gzip.decompress(path.read_bytes())
            else:
                if previous and previous[0] == row["id"] and previous[1].is_file():
                    raw = gzip.decompress(previous[1].read_bytes())
                else:
                    raw = fetch(f"repos/{repo}/actions/jobs/{row['id']}/logs", raw=True)
                if not raw.strip():
                    raise ValueError(f"Empty log for job {row['id']}")
                path.parent.mkdir(parents=True, exist_ok=True)
                with NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
                    try:
                        tmp.write(gzip.compress(raw, mtime=0))
                        tmp.flush()
                        os.replace(tmp.name, path)
                    finally:
                        Path(tmp.name).unlink(missing_ok=True)
            if not raw.strip():
                raise ValueError(f"Empty archive for job {row['id']}")
            item.update(log=str(path.resolve()), log_sha256=hashlib.sha256(raw).hexdigest())
        result.append(item)
    return result


def populate(path, fetch):
    task = json.loads(path.read_bytes())
    old = (task["target_job"]["wrong_job"], Path(task["original_log"])) if task.get("original_log") else None
    for wf in task["workflows"]:
        for side, key in (("wrong", "fault_jobs"), ("right", "repair_jobs")):
            run_id = int(wf[side + "_run"].rstrip("/").split("/")[-1])
            rows = attempt_jobs(task["repository"], run_id, wf[side + "_attempt"], fetch)
            wf[key] = archived_jobs(path.parent, task["repository"], rows, fetch, old)
        if not any(j["conclusion"] == "failure" for j in wf["fault_jobs"]):
            raise ValueError(f"No failed job for {wf['workflow']}")
    save(path, task)
    return task


BEHAVIORAL_SPOILER_PATH_RE = re.compile(
    r"(?:(?<!https:)(?<!http:)\b[\w.-]+/[\w./-]+|\b[\w.-]+\.(?:go|ts|tsx|js|jsx|py|rs|java|kt|cpp|cc|c|h|hpp|yml|yaml|json|toml|xml|sql|proto|php|rb)\b|"
    r"\b[a-zA-Z_][a-zA-Z0-9_]*\([^)]*\)|::|->)"
)
BEHAVIORAL_SPOILER_IMPL_RE = re.compile(
    r"\b(?:modify|edit|change\s+line|add\s+if|insert\s+if|call\s+|use\s+(?:redis|multi|pipeline|mutex|lock|channel|map|hashmap|slice)|"
    r"step\s+\d+|first[, ]+.*then[, ]+|replace\s+with|refactor\s+to|set\s+required|openapi\.ya?ml)\b",
    re.I,
)
BARE_EXPORTED_IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def validate_behavioral_requirements(
    behavioral_requirements: list[str] | tuple[str, ...] = (),
    expected_exported_identifiers: list[str] | tuple[str, ...] = (),
) -> list[str]:
    """Enforce the Tier-3 '三不写' zero-spoiler iron law on optional Behavioral Requirements."""
    errors: list[str] = []
    reqs = [str(r).strip() for r in (behavioral_requirements or ()) if str(r).strip()]
    idents = [str(i).strip() for i in (expected_exported_identifiers or ()) if str(i).strip()]
    if len(reqs) > 2:
        errors.append(f"Behavioral Requirements must contain at most 2 concise black-box sentences (got {len(reqs)})")
    for req in reqs:
        m_path = BEHAVIORAL_SPOILER_PATH_RE.search(req)
        if m_path:
            errors.append(
                f"Behavioral Requirements violates zero-spoiler rule (file path, module, or function reference {m_path.group(0)!r})"
            )
        m_impl = BEHAVIORAL_SPOILER_IMPL_RE.search(req)
        if m_impl:
            errors.append(
                f"Behavioral Requirements violates zero-spoiler rule (implementation hint or step prescription {m_impl.group(0)!r})"
            )
    for ident in idents:
        if not BARE_EXPORTED_IDENT_RE.fullmatch(ident):
            errors.append(f"Expected exported identifier must be a bare identifier name, got {ident!r}")
    return errors


def resolve_state_harvest_path(raw_path: str | Path) -> Path:
    """Resolve a harvest/intake artifact path across dual-server HARDCI_STATE_DIR roots."""
    p = Path(raw_path)
    if p.is_file():
        return p
    s = str(raw_path)
    state_dir = os.environ.get("HARDCI_STATE_DIR", "").strip()
    for marker in ("/harvest/", "/harbor-intake/"):
        if marker in s and state_dir:
            rel = s.split(marker, 1)[1]
            cand = Path(state_dir) / marker.strip("/") / rel
            if cand.is_file():
                return cand
            # On-demand fetch from peer server if running on local Kickoff host
            peer = os.environ.get("CWCI_PEER_HARVEST_HOST") or (
                "jiangty9-156-15:/mnt/sda/home/jiangty9/CrossWorkflowCIBench/HardCI-300"
                if os.environ.get("CWCI_KICKOFF_SERVER") == "local"
                else ""
            )
            if peer and ":" in peer:
                r_host, r_state = peer.split(":", 1)
                r_file = f"{r_state.rstrip('/')}/{marker.strip('/')}/{rel}"
                cand.parent.mkdir(parents=True, exist_ok=True)
                tmp = cand.with_suffix(cand.suffix + f".{os.getpid()}.tmp")
                res = subprocess.run(["scp", "-q", f"{r_host}:{r_file}", str(tmp)], capture_output=True, timeout=30)
                if res.returncode == 0 and tmp.is_file() and tmp.stat().st_size > 0:
                    tmp.replace(cand)
                    return cand
                tmp.unlink(missing_ok=True)
    return p


def render_task_instruction(
    tasks,
    output,
    *,
    behavioral_requirements: list[str] | tuple[str, ...] = (),
    expected_exported_identifiers: list[str] | tuple[str, ...] = (),
):
    from jinja2 import Environment, StrictUndefined
    identity = {(t["repository"], t["wrong"], t["right"]) for t in tasks}
    if len(identity) != 1:
        raise ValueError("A task must describe one repository and one commit pair")
    reqs = [str(r).strip() for r in (behavioral_requirements or ()) if str(r).strip()]
    idents = [str(i).strip() for i in (expected_exported_identifiers or ()) if str(i).strip()]
    br_errors = validate_behavioral_requirements(reqs, idents)
    if br_errors:
        raise ValueError("Invalid Behavioral Requirements: " + "; ".join(br_errors))
    rows = {}
    logs = {}
    for task in tasks:
        for wf in task["workflows"]:
            for job in wf["fault_jobs"]:
                row = dict(id=job["id"], name=job["name"], workflow_path=wf["workflow"],
                           conclusion=job["conclusion"])
                if job["id"] in rows and rows[job["id"]] != row:
                    raise ValueError(f"Conflicting job {job['id']}")
                rows[job["id"]] = row
                if job["conclusion"] == "failure":
                    raw = gzip.decompress(resolve_state_harvest_path(job["log"]).read_bytes())
                    if hashlib.sha256(raw).hexdigest() != job["log_sha256"]:
                        raise ValueError(f"Corrupt log for job {job['id']}")
                    logs[job["id"]] = raw
    if not logs:
        raise ValueError("No archived failed jobs")
    context = output / "environment" / "ci_context" / "logs"
    context.mkdir(parents=True, exist_ok=True)
    for job_id, raw in logs.items():
        (context / f"{job_id}.log").write_bytes(raw)
    template = Path(__file__).resolve().parents[1] / "templates/harbor/instruction.md.j2"
    engine = Environment(undefined=StrictUndefined, keep_trailing_newline=True)
    prompt = engine.from_string(template.read_text()).render(
        repository=tasks[0]["repository"],
        jobs=sorted(rows.values(), key=lambda j: (j["workflow_path"], j["id"])),
        behavioral_requirements=reqs,
        expected_exported_identifiers=idents,
    )
    (output / "instruction.md").write_text(prompt)


def job_duration_sec(job: dict | None) -> float:
    """Compute historical GitHub Actions job duration in seconds from job/step ISO-8601 timestamps."""
    if not isinstance(job, dict):
        return 0.0
    from datetime import datetime

    ts: list[float] = []
    for k in ("started_at", "completed_at"):
        v = job.get(k)
        if isinstance(v, str) and v:
            try:
                ts.append(datetime.fromisoformat(v.replace("Z", "+00:00")).timestamp())
            except Exception:
                pass
    for st in (job.get("steps") or ()):
        if not isinstance(st, dict):
            continue
        for k in ("started_at", "completed_at"):
            v = st.get(k)
            if isinstance(v, str) and v:
                try:
                    ts.append(datetime.fromisoformat(v.replace("Z", "+00:00")).timestamp())
                except Exception:
                    pass
    return round(max(0.0, max(ts) - min(ts)), 1) if len(ts) >= 2 else 0.0


def max_target_ci_job_duration_sec(task: dict | None) -> float:
    """Return max historical duration (sec) across target failed jobs and their matched passing repair jobs."""
    if not isinstance(task, dict):
        return 0.0
    max_d = 0.0
    for wf in (task.get("workflows") or ()):
        if not isinstance(wf, dict):
            continue
        matched_wrong = {m.get("wrong_job") for m in (wf.get("jobs") or ()) if isinstance(m, dict) and m.get("wrong_job")}
        matched_right = {m.get("right_job") for m in (wf.get("jobs") or ()) if isinstance(m, dict) and m.get("right_job")}
        failed_names = {
            fj.get("name")
            for fj in (wf.get("fault_jobs") or ())
            if isinstance(fj, dict) and fj.get("conclusion") == "failure" and fj.get("name")
        }
        for fj in (wf.get("fault_jobs") or ()):
            if not isinstance(fj, dict):
                continue
            if fj.get("conclusion") == "failure" or fj.get("id") in matched_wrong:
                max_d = max(max_d, job_duration_sec(fj))
        for rj in (wf.get("repair_jobs") or ()):
            if not isinstance(rj, dict):
                continue
            if rj.get("id") in matched_right or (not matched_right and rj.get("name") in failed_names):
                max_d = max(max_d, job_duration_sec(rj))
    return round(max_d, 1)


