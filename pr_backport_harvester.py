"""Tier 2 Zero-Invalid-Task ('零错题') Backport & Bump-Shock Task Constructor.

Constructs high-difficulty, 100% causally valid CI repair tasks from merged upstream PRs via two strict paradigms:
1. Paradigm 1 (`pr_test_gate_backport`): Bugfix/regression PRs partitioned cleanly into:
   - `wrong = base_sha ⊕ Δ_check` (regression tests / CI check additions only)
   - `right = merge_or_head_sha` (`wrong ⊕ Δ_fix == right` bit-for-bit on Git trees)
2. Paradigm 2 (`pr_toolchain_bump`): Real toolchain/dependency/strictness migration PRs partitioned cleanly into:
   - `wrong = base_sha ⊕ Δ_bump` (manifest / lockfile / workflow / compiler config bump)
   - `right = merge_or_head_sha` (`wrong ⊕ Δ_fix == right` bit-for-bit on Git trees)

Six Anti-"错题" Gates enforce task validity before entering Harbor's 3-control evaluation (`nop=0, oracle=1, developer=1`):
- Gate 1: Strict non-feature PR intent filter (bugfix/regression or toolchain/dependency migration only).
- Gate 2: Clean file-disjoint partition & exact Git tree commutativity (`wrong ⊕ Δ_fix == right^{tree}`).
- Gate 3: Zero newly-invented symbol/flag/env-var leak (`new_defs(Δ_fix) ∩ added_tokens(Δ_input)` absent in `base_sha` == ∅).
- Gate 4: Standard Linux offline workflow compilation (`workflow_scope` + `workflow_plan`).
- Gate 5: Offline Docker execution probe (`wrong` fails substantively with `reward == 0`; `right` passes all checks with `reward == 1`).
- Gate 6: Codex fairness & multi-hop causal difficulty verification (`fair_and_unambiguous == true` and `len(dependency_chain) >= 3`).
"""
from __future__ import annotations

import argparse
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
import fcntl
import gzip
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import threading
import time
from urllib.parse import urlencode
import yaml

from campaign import cached, read
from commit_range import MAX_FILES, MAX_TOTAL_CHANGES, MIN_TOTAL_CHANGES
from difficulty import TESTFILE
from failure_signatures import signature, silenced_type_error
import harbor_admission
import harbor_dependencies
import harbor_ecosystems
from harbor_image_queue import base as resolve_base_digest
from harbor_intake import campaign_target_reached, pair_key, record_review
from harbor_model import ask
from harbor_review_queue import STORE as HARBOR_STORE, directory
from harvest import (
    CI_BUILD_CONFIG_RE,
    REPOS,
    STOP_WORDS,
    SUBSTANTIVE_CHECK_RE,
    is_transient_infra_log,
    is_trivial_only_failure,
)
from patch_size import SKIP, effective_lines, patch_summary
import replay
from replay import ROOT, clean, save
from scan_workflow_runs import AccessDenied, request, reserve_request
import workflow_environment
import workflow_plan
import workflow_scope
from workflow_yaml import load_workflow

BACKPORT_STORE = ROOT / "harvest" / "pr-backport"
PROBE_BUILD_SEMAPHORE = threading.Semaphore(int(os.environ.get("HARDCI_BACKPORT_BUILD_SLOTS", "6")))
GIT_FETCH_SEMAPHORE = threading.Semaphore(int(os.environ.get("HARDCI_BACKPORT_FETCH_SLOTS", "4")))
PURE_LINT_WF_RE = re.compile(r"(?:^|/)(?:lint|golangci-lint|style|format|flake8|ruff|mypy|eslint)\.ya?ml$", re.I)

BUGFIX_TITLE_RE = re.compile(
    r"\b(?:fix(?:es|ed|ing)?|bug(?:fix)?|regression|crash(?:es|ed)?|panic|deadlock|race|"
    r"leak|corrupt(?:ion)?|overflow|underflow|broken|incorrect|invalid|prevent|resolve[sd]?|handle|"
    r"ensure[sd]?|avoid(?:s|ed|ing)?|correct(?:s|ed|ing|ly)?|respect(?:s|ed|ing)?|honou?r(?:s|ed|ing)?|"
    r"preserve[sd]?|guard(?:s|ed|ing)?|reject(?:s|ed|ing)?|validate[sd]?|check(?:s|ed|ing)?|"
    r"don'?t|do\s+not|stop(?:s|ped|ping)?|enforce[sd]?|escape[sd]?|quote[sd]?|properly|safely|"
    r"missing|wrong|fail(?:s|ed|ing|ure)?|error(?:s)?|exception(?:s)?|edge[- ]?case|revert(?:s|ed|ing)?|"
    r"patch(?:es|ed|ing)?|repair(?:s|ed|ing)?|address(?:es|ed|ing)?|workaround|compat(?:ibility)?)\b",
    re.I,
)
FEATURE_OR_NOISE_TITLE_RE = re.compile(
    r"\b(?:feat(?:ure)?\b|add(?:s|ed|ing)?\s+(?:support|new|option|flag|api|endpoint|command|subcommand|method|hook)|"
    r"implement(?:s|ed|ing)?|introduce[sd]?|refactor|rename[sd]?|deprecate[sd]?|chore|docs?\b|typo|"
    r"changelog|release\s+v?\d|bump\s+version)\b",
    re.I,
)
BUMP_TITLE_RE = re.compile(
    r"\b(?:bump|upgrade[sd]?|update[sd]?|migrate[sd]?|compat(?:ibility)?|support)\b.*"
    r"\b(?:python|cpython|node|nodejs|go|golang|rust|rustc|cargo|java|jdk|typescript|mypy|pyright|"
    r"pydantic|sqlalchemy|django|flask|werkzeug|pytest|numpy|tokio|serde|clap|syn|zod|vite|rollup|webpack|strict)\b",
    re.I,
)
BUMP_INPUT_FILE_RE = re.compile(
    r"(?:^\.github/workflows/.*\.ya?ml$|(?:^|/)(?:pyproject\.toml|setup\.cfg|setup\.py|"
    r"requirements[^/]*\.txt|uv\.lock|poetry\.lock|Cargo\.toml|Cargo\.lock|rust-toolchain(?:\.toml)?|"
    r"go\.mod|go\.sum|package\.json|package-lock\.json|pnpm-lock\.yaml|yarn\.lock|"
    r"tsconfig[^/]*\.json|pom\.xml|build\.gradle(?:\.kts)?|Dockerfile[^/]*|CMakeLists\.txt))$",
    re.I,
)
DOC_OR_META_FILE_RE = re.compile(
    r"(?:^|/)(?:docs?/|README|CHANGELOG|CHANGES|HISTORY|CONTRIBUTING|LICENSE|AUTHORS|\.gitignore|\.editorconfig|"
    r"\.github/(?!workflows/))|\.(?:md|rst|txt|adoc)$",
    re.I,
)
SETUP_STEP_RE = re.compile(
    r"\b(?:pip(?:3)?\s+install|uv\s+sync|poetry\s+install|npm\s+(?:ci|install)|pnpm\s+install|yarn\s+install|"
    r"go\s+mod\s+download|cargo\s+fetch|apt-get\s+(?:update|install)|composer\s+install)\b",
    re.I,
)

DEF_PATTERNS = (
    re.compile(r"^\+\s*(?:async\s+)?def\s+([A-Za-z_][A-Za-z0-9_]{2,})\b", re.M),
    re.compile(r"^\+\s*class\s+([A-Za-z_][A-Za-z0-9_]{2,})\b", re.M),
    re.compile(
        r"^\+\s*(?:pub(?:\([^)]*\))?\s+)?(?:async\s+|unsafe\s+|const\s+)*(?:fn|struct|enum|trait|type|mod)\s+([A-Za-z_][A-Za-z0-9_]{2,})\b",
        re.M,
    ),
    re.compile(r"^\+\s*func\s+(?:\([^)]+\)\s*)?([A-Za-z_][A-Za-z0-9_]{2,})\b", re.M),
    re.compile(r"^\+\s*type\s+([A-Za-z_][A-Za-z0-9_]{2,})\b", re.M),
    re.compile(
        r"^\+\s*(?:export\s+)?(?:default\s+)?(?:async\s+)?(?:function|class|interface|type|enum|const|let)\s+([A-Za-z_$][A-Za-z0-9_$]{2,})\b",
        re.M,
    ),
    re.compile(
        r"^\+\s*(?:public|protected|private|static|final|abstract|virtual|inline|\s)+(?:class|interface|enum|record|[A-Za-z0-9_<>\[\]]+)\s+([A-Za-z_][A-Za-z0-9_]{2,})\s*[\(<{]",
        re.M,
    ),
    re.compile(r"^\+[^+].*?(--[a-z0-9][a-z0-9-]{2,})\b", re.M),
    re.compile(r"^\+[^+].*?\b([A-Z][A-Z0-9_]{4,})\b", re.M),
)

REMOVED_DEF_TOKEN_RE = re.compile(r"(?:--[a-z0-9][a-z0-9-]{2,}|\b[A-Za-z_$][A-Za-z0-9_$]{2,}\b)")

FAIRNESS_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": [
        "fair_and_unambiguous",
        "unfair_reason",
        "decision",
        "reason",
        "dependency_chain",
        "regression_constraint",
        "witness_lines",
        "historical_error",
    ],
    "properties": {
        "fair_and_unambiguous": {"type": "boolean"},
        "unfair_reason": {"type": "string"},
        "decision": {"type": "string", "enum": ["hard", "simple", "invalid"]},
        "reason": {"type": "string"},
        "dependency_chain": {"type": "array", "items": {"type": "string"}},
        "regression_constraint": {"type": "string"},
        "witness_lines": {"type": "array", "items": {"type": "string"}},
        "historical_error": {"type": "string"},
    },
}

FAIRNESS_PROMPT = """Audit this constructed pre-fix CI benchmark candidate for BOTH (1) 100% Task Fairness ("零错题") and (2) Multi-Hop Causal Difficulty.

1. TASK FAIRNESS ("零错题") AUDIT:
The solver sees `/app` checked out at `wrong` (which contains the failing regression tests or toolchain/config bump) and the authentic CI failure log, with NO internet access and NO PR description.
Set `fair_and_unambiguous = false` and `decision = "invalid"` if ANY of the following hold:
- Solving requires guessing an undocumented new feature, newly invented API/CLI flag, or subjective design choice not uniquely determined by the codebase contracts + failing test/build check.
- The failing test asserts an arbitrary newly-coined human prose error string that is not already established in existing error constants/messages in `/app`.
- The patch deletes/skips coverage or works around an environment glitch rather than fixing a real code/build/config defect.

2. MULTI-HOP CAUSAL DIFFICULTY AUDIT:
Set `decision = "hard"` ONLY if:
- `fair_and_unambiguous == true`, AND
- Fixing the failure requires tracing at least 3 distinct named functions, types, build/config layers, or state contracts (`dependency_chain` length >= 3), where a naive single-point edit at the crash line would either fail or break `regression_constraint`.
- Quote at least 1 exact changed `+` or `-` line from `fix_diff` in `witness_lines`, and 1 exact diagnostic substring from `failure_log` in `historical_error`.
Otherwise set `decision = "simple"` (if fair but local/mechanical) or `"invalid"`. Return JSON only.
"""


def classify_pr_paradigm(title: str) -> str | None:
    if not title or not title.strip():
        return None
    if BUMP_TITLE_RE.search(title) and not re.search(r"\b(?:docs?|typo|chore)\b", title, re.I):
        return "pr_toolchain_bump"
    if FEATURE_OR_NOISE_TITLE_RE.search(title):
        return None
    if BUGFIX_TITLE_RE.search(title):
        return "pr_test_gate_backport"
    return None


def partition_pr_files(paradigm: str, file_records: list[dict]) -> tuple[list[str], list[str]] | None:
    """Partition changed PR files into disjoint (input_paths, fix_paths), or return None if unclean."""
    if not file_records or len(file_records) > MAX_FILES:
        return None
    total_changes = sum(int(f.get("changes", int(f.get("additions", 0)) + int(f.get("deletions", 0)))) for f in file_records)
    if not (MIN_TOTAL_CHANGES <= total_changes <= MAX_TOTAL_CHANGES):
        return None
    input_paths: list[str] = []
    fix_paths: list[str] = []
    for rec in file_records:
        path = rec["filename"]
        status = rec.get("status", "modified")
        if status == "renamed":
            # Avoid file renames across synthetic split boundaries.
            return None
        if DOC_OR_META_FILE_RE.search(path) and not BUMP_INPUT_FILE_RE.search(path) and not TESTFILE.search(path):
            # Ignore or reject doc-heavy PRs; if minor doc update accompanies bugfix, keep out of wrong so fix matches head_sha?
            # Wait: for wrong ⊕ Δ_fix == head_sha without unrelated doc requirements, reject PRs touching docs if tests could check docs,
            # or place pure docs in input_paths so solver never has to guess doc edits!
            if status != "removed":
                input_paths.append(path)
                continue
            return None
        if paradigm == "pr_test_gate_backport":
            if TESTFILE.search(path):
                if status == "removed" or int(rec.get("additions", 0)) <= 0:
                    return None
                input_paths.append(path)
            elif path.startswith(".github/workflows/") and path.endswith((".yml", ".yaml")):
                if status == "removed" or STOP_WORDS.search(path):
                    return None
                input_paths.append(path)
            else:
                fix_paths.append(path)
        elif paradigm == "pr_toolchain_bump":
            if BUMP_INPUT_FILE_RE.search(path) and not TESTFILE.search(path):
                input_paths.append(path)
            else:
                fix_paths.append(path)
        else:
            return None

    real_inputs = [p for p in input_paths if not DOC_OR_META_FILE_RE.search(p) or BUMP_INPUT_FILE_RE.search(p) or TESTFILE.search(p)]
    if not real_inputs or not (1 <= len(fix_paths) <= 20):
        return None
    return sorted(set(input_paths)), sorted(set(fix_paths))


def extract_candidate_new_symbols(delta_fix_text: str) -> set[str]:
    added_syms: set[str] = set()
    for pat in DEF_PATTERNS:
        for m in pat.finditer(delta_fix_text):
            sym = m.group(1)
            if sym and len(sym) >= 3:
                added_syms.add(sym)
    removed_lines = "\n".join(
        line[1:] for line in delta_fix_text.splitlines()
        if line.startswith("-") and not line.startswith("---")
    )
    existing_in_removed = set(REMOVED_DEF_TOKEN_RE.findall(removed_lines))
    return added_syms - existing_in_removed


def extract_added_tokens(delta_input_text: str) -> set[str]:
    added_lines = "\n".join(
        line[1:] for line in delta_input_text.splitlines()
        if line.startswith("+") and not line.startswith("+++")
    )
    return set(REMOVED_DEF_TOKEN_RE.findall(added_lines))


def find_leaked_new_symbols(delta_input_text: str, delta_fix_text: str, symbol_exists_in_base) -> set[str]:
    """Return any symbol newly defined in Δ_fix, used in Δ_input, and absent from base_sha."""
    candidates = extract_candidate_new_symbols(delta_fix_text)
    if not candidates:
        return set()
    used_in_input = extract_added_tokens(delta_input_text)
    overlap = candidates & used_in_input
    leaked = set()
    for sym in sorted(overlap):
        if not symbol_exists_in_base(sym):
            leaked.add(sym)
    return leaked


def _git(repo_dir: Path, *args: str, env: dict | None = None, timeout: int = 180) -> bytes:
    merged_env = os.environ.copy()
    if env:
        merged_env.update(env)
    return subprocess.check_output(
        ["git", "--git-dir", str(repo_dir), *args],
        stderr=subprocess.STDOUT,
        env=merged_env,
        timeout=timeout,
    )


def construct_wrong_commit(cache_repo: Path, base_sha: str, right_sha: str, input_paths: list[str]) -> str:
    """Create deterministic synthetic `wrong_sha = base_sha ⊕ input_paths(right_sha)` in `cache_repo`."""
    right_entries = {}
    raw_ls = _git(cache_repo, "ls-tree", "-r", "-z", right_sha)
    for rec in raw_ls.split(b"\0"):
        if not rec:
            continue
        meta, path_b = rec.split(b"\t", 1)
        mode, kind, oid = meta.decode("ascii").split()
        if kind == "blob":
            right_entries[path_b.decode("utf-8", errors="surrogateescape")] = (mode, oid)

    with tempfile.TemporaryDirectory(prefix="hardci-idx-") as tmp:
        idx_file = str(Path(tmp) / "index")
        idx_env = {"GIT_INDEX_FILE": idx_file}
        _git(cache_repo, "read-tree", base_sha, env=idx_env)
        for path in input_paths:
            if path in right_entries:
                mode, oid = right_entries[path]
                _git(cache_repo, "update-index", "--add", "--cacheinfo", f"{mode},{oid},{path}", env=idx_env)
            else:
                _git(cache_repo, "update-index", "--force-remove", "--", path, env=idx_env)
        wrong_tree = _git(cache_repo, "write-tree", env=idx_env).decode("ascii").strip()

    commit_env = {
        "GIT_AUTHOR_NAME": "HardCI",
        "GIT_AUTHOR_EMAIL": "verifier@localhost",
        "GIT_AUTHOR_DATE": "1700000000 +0000",
        "GIT_COMMITTER_NAME": "HardCI",
        "GIT_COMMITTER_EMAIL": "verifier@localhost",
        "GIT_COMMITTER_DATE": "1700000000 +0000",
    }
    proc = subprocess.run(
        ["git", "--git-dir", str(cache_repo), "commit-tree", wrong_tree, "-p", base_sha, "-m", "Constructed CI fault state"],
        capture_output=True,
        check=True,
        text=True,
        env={**os.environ, **commit_env},
    )
    return proc.stdout.strip()


def verify_patch_commutativity(cache_repo: Path, wrong_sha: str, right_sha: str, expected_fix_paths: list[str]) -> bytes | None:
    """Verify `git diff --binary wrong_sha right_sha` touches only `expected_fix_paths` and applies cleanly to yield `right_sha^{tree}`."""
    diff_bytes = _git(cache_repo, "diff", "--binary", wrong_sha, right_sha)
    if not diff_bytes.strip():
        return None
    changed_names = [
        p for p in _git(cache_repo, "diff", "--no-renames", "--name-only", "-z", wrong_sha, right_sha).decode("utf-8").split("\0")
        if p
    ]
    if not changed_names or not set(changed_names).issubset(set(expected_fix_paths)):
        return None
    right_tree = _git(cache_repo, "rev-parse", f"{right_sha}^{{tree}}").decode("ascii").strip()
    with tempfile.TemporaryDirectory(prefix="hardci-comm-") as tmp:
        idx_file = str(Path(tmp) / "index")
        idx_env = {**os.environ, "GIT_INDEX_FILE": idx_file}
        subprocess.run(["git", "--git-dir", str(cache_repo), "read-tree", wrong_sha], check=True, env=idx_env, capture_output=True)
        applied = subprocess.run(
            ["git", "--git-dir", str(cache_repo), "apply", "--cached", "--binary", "-"],
            input=diff_bytes,
            env=idx_env,
            capture_output=True,
        )
        if applied.returncode != 0:
            return None
        rebuilt_tree = subprocess.check_output(
            ["git", "--git-dir", str(cache_repo), "write-tree"],
            env=idx_env,
            text=True,
        ).strip()
    if rebuilt_tree != right_tree:
        return None
    return diff_bytes


def gh_get(endpoint: str):
    def _call():
        last_exc = None
        for attempt in range(3):
            try:
                reserve_request(endpoint)
                return request(endpoint)[0]
            except RuntimeError as exc:
                if "backoff" in str(exc).lower() or attempt == 2:
                    raise
                last_exc = exc
                time.sleep(1.5 * (attempt + 1))
        raise last_exc  # pragma: no cover
    return cached("backport:" + endpoint, _call)


_GQL_CHANGE_MAP = {
    "ADDED": "added",
    "MODIFIED": "modified",
    "DELETED": "removed",
    "RENAMED": "renamed",
    "COPIED": "copied",
    "CHANGED": "modified",
}


def gh_graphql(query: str, variables: dict) -> dict:
    cache_key = "backport:gql:" + hashlib.sha256(
        json.dumps({"q": query, "v": variables}, sort_keys=True).encode()
    ).hexdigest()

    def _call():
        clean_env = {
            k: v for k, v in os.environ.items()
            if k.lower() not in ("http_proxy", "https_proxy", "all_proxy")
        }
        cmd = ["gh", "api", "graphql", "-f", f"query={query}"]
        for k, v in variables.items():
            if v is not None:
                cmd.extend(["-f", f"{k}={v}"])
        last_exc = None
        for attempt in range(3):
            try:
                proc = subprocess.run(cmd, env=clean_env, capture_output=True, text=True, timeout=30)
                if proc.returncode == 0:
                    doc = json.loads(proc.stdout)
                    if doc.get("data"):
                        return doc["data"]
                    last_exc = RuntimeError(str(doc.get("errors", "graphql empty data"))[:180])
                else:
                    last_exc = RuntimeError((proc.stderr or proc.stdout).strip()[:180])
            except Exception as exc:
                last_exc = exc
            time.sleep(1.5 * (attempt + 1))
        raise RuntimeError(f"GraphQL failed: {last_exc}")

    return cached(cache_key, _call)


def fetch_repo_prs_graphql(repo: str, max_pages: int, seen_prs: set[int]) -> tuple[dict, list[dict]] | None:
    if "/" not in repo:
        return None
    owner, name = repo.split("/", 1)
    list_query = """
    query($owner: String!, $name: String!, $cursor: String) {
      repository(owner: $owner, name: $name) {
        isArchived
        isFork
        stargazerCount
        defaultBranchRef { name }
        pullRequests(first: 100, after: $cursor, states: MERGED, orderBy: {field: UPDATED_AT, direction: DESC}) {
          pageInfo { hasNextPage endCursor }
          nodes {
            number
            title
            mergedAt
            baseRefName
            baseRefOid
            headRefName
            headRefOid
          }
        }
      }
    }
    """
    meta: dict | None = None
    raw_prs: list[dict] = []
    cursor: str | None = None
    for _ in range(max_pages):
        data = gh_graphql(list_query, {"owner": owner, "name": name, "cursor": cursor})
        rnode = (data or {}).get("repository")
        if not isinstance(rnode, dict):
            return None
        if meta is None:
            meta = dict(
                archived=bool(rnode.get("isArchived")),
                fork=bool(rnode.get("isFork")),
                stargazers_count=int(rnode.get("stargazerCount") or 0),
                default_branch=((rnode.get("defaultBranchRef") or {}).get("name") or "main"),
            )
            if meta["archived"] or meta["fork"] or meta["stargazers_count"] < 20:
                return meta, []
        conn = rnode.get("pullRequests") or {}
        nodes = conn.get("nodes") or []
        for n in nodes:
            if not isinstance(n, dict) or not n.get("number"):
                continue
            raw_prs.append(
                dict(
                    number=int(n["number"]),
                    title=n.get("title") or "",
                    merged_at=n.get("mergedAt") or "",
                    base={"ref": n.get("baseRefName") or "", "sha": n.get("baseRefOid") or ""},
                    head={"ref": n.get("headRefName") or "", "sha": n.get("headRefOid") or ""},
                )
            )
        pinfo = conn.get("pageInfo") or {}
        if not pinfo.get("hasNextPage") or not pinfo.get("endCursor") or len(nodes) < 100:
            break
        cursor = pinfo["endCursor"]

    if meta is None:
        return None
    default_branch = meta["default_branch"]
    candidate_prs = [
        pr for pr in raw_prs
        if pr["number"] not in seen_prs
        and pr["merged_at"] >= "2023-06-01"
        and pr["base"]["ref"] == default_branch
        and pr["base"]["sha"] != pr["head"]["sha"]
        and classify_pr_paradigm(pr["title"]) is not None
    ]
    by_num = {pr["number"]: pr for pr in candidate_prs}
    nums = list(by_num)
    for start in range(0, len(nums), 15):
        chunk = nums[start:start + 15]
        fields = "\n".join(
            f"""p{num}: pullRequest(number: {num}) {{
              commits(first: 7) {{
                totalCount
                nodes {{ commit {{ oid parents(first: 2) {{ totalCount nodes {{ oid }} }} }} }}
              }}
              files(first: 50) {{
                totalCount
                nodes {{ path additions deletions changeType }}
              }}
            }}"""
            for num in chunk
        )
        detail_query = f"query($owner: String!, $name: String!) {{ repository(owner: $owner, name: $name) {{ {fields} }} }}"
        ddata = gh_graphql(detail_query, {"owner": owner, "name": name})
        r_det = (ddata or {}).get("repository") or {}
        for num in chunk:
            pnode = r_det.get(f"p{num}")
            if not isinstance(pnode, dict):
                continue
            cconn = pnode.get("commits") or {}
            ctotal = int(cconn.get("totalCount") or 0)
            cnodes = cconn.get("nodes") or []
            fconn = pnode.get("files") or {}
            ftotal = int(fconn.get("totalCount") or 0)
            fnodes = fconn.get("nodes") or []
            commit_stubs = []
            anchor_sha = by_num[num]["base"]["sha"]
            for idx_c, cn in enumerate(cnodes):
                cobj = (cn or {}).get("commit") or {}
                pconn = cobj.get("parents") or {}
                pcnt = int(pconn.get("totalCount") or 0)
                pnodes = pconn.get("nodes") or []
                commit_stubs.append({"parents": [{}] * max(1, pcnt)})
                if idx_c == 0 and pcnt == 1 and pnodes and pnodes[0].get("oid"):
                    anchor_sha = pnodes[0]["oid"]
            file_stubs = []
            if ftotal <= 50:
                for fn in fnodes:
                    if not isinstance(fn, dict) or not fn.get("path"):
                        continue
                    adds = int(fn.get("additions") or 0)
                    dels = int(fn.get("deletions") or 0)
                    file_stubs.append(
                        dict(
                            filename=fn["path"],
                            additions=adds,
                            deletions=dels,
                            changes=adds + dels,
                            status=_GQL_CHANGE_MAP.get(str(fn.get("changeType") or "MODIFIED"), "modified"),
                        )
                    )
            by_num[num]["_compare"] = dict(
                status="ahead",
                total_commits=ctotal,
                commits=commit_stubs,
                merge_base_commit={"sha": anchor_sha},
                files=file_stubs,
            )
    return meta, raw_prs


def stage_local_build_repo(cache_repo: Path, row: dict) -> tuple[Path, dict]:
    dest = directory(row, "builds")
    dest.mkdir(parents=True, exist_ok=True)
    target_git = dest / "source.git"
    if target_git.exists():
        shutil.rmtree(target_git)

    def _fast_copy(src: str, dst: str) -> None:
        try:
            os.link(src, dst)
        except OSError:
            shutil.copy2(src, dst)

    shutil.copytree(cache_repo, target_git, copy_function=_fast_copy)
    for ref_name, sha in (("refs/hardci/wrong", row["wrong"]), ("refs/hardci/right", row["right"])):
        subprocess.run(
            ["git", "--git-dir", str(target_git), "update-ref", ref_name, sha],
            check=True,
            capture_output=True,
            timeout=30,
        )
    trees = {}
    configs = {}
    for side in ("wrong", "right"):
        sha = row[side]
        trees[side] = _git(target_git, "rev-parse", f"{sha}^{{tree}}").decode().strip()
        configs[side] = {}
        for name in _git(target_git, "ls-tree", "-r", "--name-only", sha, ".github/workflows/").decode().splitlines():
            if not name.endswith((".yml", ".yaml")):
                continue
            data = _git(target_git, "show", f"{sha}:{name}")
            out = dest / side / name
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_bytes(data)
            configs[side][name] = hashlib.sha256(data).hexdigest()
    diff = _git(target_git, "diff", "--binary", row["wrong"], row["right"])
    (dest / "developer.patch").write_bytes(diff)
    src_receipt = dict(
        state="sources_ready",
        pair=pair_key(row),
        workflows=sorted(row["workflows"]),
        trees=trees,
        workflow_sha256=configs,
        patch_sha256=hashlib.sha256(diff).hexdigest(),
        updated=time.time(),
    )
    save(dest / "source-status.json", src_receipt)
    return dest, src_receipt


def rendered_job_name(job_plan: dict) -> str:
    values = [v for v in job_plan["matrix"].values() if v]
    return f"{job_plan['name']} ({', '.join(values)})" if values else job_plan["name"]


def run_offline_probe(
    dest: Path,
    row: dict,
    src: dict,
    pr_base_ref: str,
    pr_head_ref: str,
    stats: dict | None = None,
) -> tuple[list[dict], dict[int, dict]] | None:
    """Compile workflows, build offline probe image, verify wrong->0 and right->1, and return (plan, job_outcomes)."""
    def bump(key: str):
        if stats is not None:
            stats[key] = stats.get(key, 0) + 1

    wf_paths = []
    keep_jobs_by_wf: dict[str, set[str]] = {}
    total_est_jobs = 0

    def _precheck_hist_file(name_ref, side_ref):
        r = subprocess.run(["git", "-C", str(dest / "source.git"), "show", f"{row[side_ref]}:{name_ref}"], capture_output=True, timeout=30)
        if r.returncode:
            raise workflow_plan.Unsupported(f"{side_ref}: missing {name_ref}")
        return r.stdout

    def _precheck_read_blob(name_ref, side_ref):
        r = subprocess.run(["git", "-C", str(dest / "source.git"), "show", f"{row[side_ref]}:{name_ref}"], capture_output=True, timeout=15)
        return r.stdout if not r.returncode else None

    for name in sorted(src["workflow_sha256"]["right"]):
        if name not in src["workflow_sha256"]["wrong"] or PURE_LINT_WF_RE.search(name):
            continue
        wf_file = dest / "right" / name
        if not wf_file.is_file():
            continue
        if STOP_WORDS.search(name):
            if "coverage" not in name.lower() or not SUBSTANTIVE_CHECK_RE.search(wf_file.read_bytes().decode("utf-8", errors="replace")):
                continue
        try:
            raw_bytes = wf_file.read_bytes()
            wf_def = load_workflow(raw_bytes)
        except Exception:
            continue
        on_cfg = wf_def.get("on") or {}
        has_pr = ("pull_request" in on_cfg) if isinstance(on_cfg, (list, dict)) else (on_cfg == "pull_request")
        if not has_pr:
            continue
        if workflow_scope.AUX_WORKFLOW_NAME_RE.search(name):
            continue
        try:
            inv = workflow_scope.job_inventory(
                wf_def,
                set(),
                [],
                [],
                lambda n: _precheck_read_blob(n, "right"),
                repository=row["repository"],
                path=name,
            )
            good_jobs: set[str] = set()
            wf_job_count = 0
            for jname, rec in inv.items():
                if rec.get("disposition") == "exclude" or "fuzz" in jname.lower():
                    continue
                jdef = (wf_def.get("jobs") or {}).get(jname)
                if not isinstance(jdef, dict):
                    continue
                sub_wf = {**wf_def, "jobs": {jname: jdef}}
                sub_inv = {jname: rec}
                b_check: list = []
                try:
                    sub_src = workflow_scope.selected_source(yaml.safe_dump(sub_wf, sort_keys=False).encode(), sub_inv)
                    jobs_r = workflow_plan.plan_workflow(
                        name,
                        sub_src,
                        lambda n: _precheck_hist_file(n, "right"),
                        blocked=b_check,
                        pins={},
                        adapters={},
                    )
                except Exception:
                    continue
                if jobs_r and not b_check and (total_est_jobs + wf_job_count + len(jobs_r) <= 10):
                    good_jobs.add(jname)
                    wf_job_count += len(jobs_r)
            if not good_jobs:
                continue
        except Exception:
            continue
        wf_paths.append(name)
        keep_jobs_by_wf[name] = good_jobs
        total_est_jobs += wf_job_count
    if not wf_paths:
        bump("g4_no_wf")
        return None

    probe_candidates = []
    for i, wpath in enumerate(wf_paths, 1):
        w_run_id = int(hashlib.sha256(f"{row['repository']}:{row['wrong']}:{wpath}".encode()).hexdigest()[:12], 16) % 9_000_000_000 + 1_000_000_000
        r_run_id = w_run_id + i
        probe_candidates.append(
            dict(
                repository=row["repository"],
                wrong=row["wrong"],
                right=row["right"],
                workflows=[
                    dict(
                        workflow=wpath,
                        wrong_run=f"https://github.com/{row['repository']}/actions/runs/{w_run_id}",
                        right_run=f"https://github.com/{row['repository']}/actions/runs/{r_run_id}",
                        wrong_context=dict(
                            id=w_run_id,
                            head_sha=row["wrong"],
                            event="pull_request",
                            head_branch=pr_head_ref,
                            path=wpath,
                            repository={"full_name": row["repository"]},
                            pull_requests=[{"base": {"ref": pr_base_ref}}],
                        ),
                        right_context=dict(
                            id=r_run_id,
                            head_sha=row["right"],
                            event="pull_request",
                            head_branch=pr_head_ref,
                            path=wpath,
                            repository={"full_name": row["repository"]},
                            pull_requests=[{"base": {"ref": pr_base_ref}}],
                        ),
                        fault_jobs=[],
                        repair_jobs=[],
                    )
                ],
            )
        )

    probe_row = dict(row, workflows={w: "" for w in wf_paths})
    probe_src = dict(src, workflows=wf_paths)
    save(dest / "source-status.json", probe_src)
    scope = workflow_scope.load_or_build(dest, probe_row, probe_src, probe_candidates, ROOT / "upstream")
    required_paths = [p for p in scope["required"] if p in keep_jobs_by_wf]
    scope["required"] = required_paths
    if not required_paths or any(not (dest / side / p).is_file() for side in ("wrong", "right") for p in required_paths):
        bump("g4_scope")
        return None

    plans = {}
    for side in ("wrong", "right"):
        for path in required_paths:
            allowed_j = keep_jobs_by_wf.get(path)
            wf_side_def = load_workflow((dest / side / path).read_bytes())
            fresh_inv = workflow_scope.job_inventory(
                wf_side_def,
                set(),
                scope["context"][side],
                [],
                lambda n, s=side: _precheck_read_blob(n, s),
                repository=row["repository"],
                path=path,
            )
            if allowed_j is not None:
                for jname, rec in fresh_inv.items():
                    if jname not in allowed_j and rec.get("disposition") != "exclude":
                        rec["disposition"] = "exclude"
                        rec["reason"] = "Non-compilable auxiliary sibling job excluded during offline probe"
                        for m in rec.get("matrix", []):
                            m["disposition"] = "exclude"
                            m["reason"] = rec["reason"]
            scope["workflows"][side][path]["jobs"] = fresh_inv
        def hist_file(name, s=side):
            r = subprocess.run(["git", "-C", str(dest / "source.git"), "show", f"{row[s]}:{name}"], capture_output=True, timeout=30)
            if r.returncode:
                raise workflow_plan.Unsupported(f"{s}: missing {name}")
            return r.stdout

        blocked = []
        plans[side] = [
            job
            for path in required_paths
            for job in workflow_plan.plan_workflow(
                path,
                workflow_scope.selected_source((dest / side / path).read_bytes(), scope["workflows"][side][path]["jobs"]),
                hist_file,
                blocked=blocked,
                pins={},
                adapters={},
            )
        ]
        if blocked:
            bump("g4_plan_blocked")
            return None
        workflow_scope.verify_translation(scope, plans[side], side)

    if not plans["right"] or plans["wrong"] != plans["right"] or len(plans["right"]) > 10:
        bump("g4_plan_size")
        return None
    plan = plans["right"]
    families = {lang for job in plan for lang in job["tools"]}
    if len(families) > 1 and not (families.issubset({"python", "node", "go", "rust"}) or families == {"java", "node"}):
        bump("g4_families")
        return None

    test_script = workflow_environment.verifier(plan)
    probe_base = (BACKPORT_STORE / "probe-tmp").resolve()
    probe_base.mkdir(parents=True, exist_ok=True)
    repo_slug = re.sub(r"[^a-z0-9]+", "-", row["repository"].lower()).strip("-")[:28]
    try:
        with tempfile.TemporaryDirectory(prefix="hardci-probe-ctx-", dir=str(probe_base)) as tmp_dir:
            ctx = Path(tmp_dir)
            log_file = ctx / "build.log"
            inventories = {side: harbor_dependencies.inventory(dest / "source.git", row[side]) for side in ("wrong", "right")}
            with log_file.open("w") as log:
                workflow_environment.make_inputs(plan, ctx, resolve_base_digest, log, inventories)
                dockerfile_txt = (ctx / "Dockerfile").read_text()
                probe_cache_key = hashlib.sha256(
                    json.dumps({"repo": row["repository"], "df": dockerfile_txt, "inv": inventories}, sort_keys=True).encode()
                ).hexdigest()[:16]
                probe_tag = f"hardci-probe-cache:{repo_slug}-{probe_cache_key}"
                for side, fname in (("wrong", "fault.tar"), ("right", "repair.tar")):
                    with (ctx / fname).open("wb") as stream:
                        subprocess.run(
                            ["git", "-C", str(dest / "source.git"), "archive", row[side]],
                            stdout=stream,
                            stderr=log,
                            check=True,
                            timeout=180,
                        )
                if subprocess.run(["docker", "image", "inspect", "--format", "{{.Id}}", probe_tag], capture_output=True).returncode != 0:
                    lock_dir = BACKPORT_STORE / "probe-locks"
                    lock_dir.mkdir(parents=True, exist_ok=True)
                    with (lock_dir / f"{probe_cache_key}.lock").open("a") as ilock:
                        fcntl.flock(ilock, fcntl.LOCK_EX)
                        if subprocess.run(["docker", "image", "inspect", "--format", "{{.Id}}", probe_tag], capture_output=True).returncode != 0:
                            with PROBE_BUILD_SEMAPHORE:
                                subprocess.run(
                                    ["docker", "build", "--pull=false", "--progress=plain", "-t", probe_tag, str(ctx)],
                                    stdout=log,
                                    stderr=subprocess.STDOUT,
                                    check=True,
                                    timeout=300,
                                )

            def exec_side(side: str) -> tuple[int, Path]:
                run_dir = Path(tempfile.mkdtemp(prefix=f"hardci-probe-{side}-", dir=probe_base))
                cname = re.sub(r"[^a-zA-Z0-9_.-]+", "-", run_dir.name)
                try:
                    verifier_dir = run_dir / "verifier"
                    logs_dir = run_dir / "logs"
                    verifier_dir.mkdir(parents=True, exist_ok=True)
                    (logs_dir / "verifier").mkdir(parents=True, exist_ok=True)
                    (verifier_dir / "test.sh").write_text(test_script)
                    (verifier_dir / "test.sh").chmod(0o755)
                    if workflow_environment.needs_git_snapshot(plan):
                        with (verifier_dir / "historical-tracked.z").open("wb") as stream:
                            subprocess.run(
                                ["git", "-C", str(dest / "source.git"), "ls-tree", "-r", "-z", "--name-only", row[side]],
                                stdout=stream,
                                check=True,
                            )
                    tar_file = ctx / ("fault.tar" if side == "wrong" else "repair.tar")
                    shutil.copyfile(tar_file, verifier_dir / "tree.tar")
                    entry = (
                        "set -eu; cd / && rm -rf /app && mkdir -p /app && tar -xf /probe/tree.tar -C /app && "
                        "cd /app && bash /probe/test.sh"
                    )
                    try:
                        subprocess.run(
                            [
                                "docker", "run", "--rm", "--name", cname, "--network", "none",
                                "--cpus", "8" if len(plan) >= 3 else "4",
                                "--memory", "16g",
                                "-v", f"{verifier_dir}:/probe:ro",
                                "-v", f"{logs_dir}:/logs",
                                "--entrypoint", "bash",
                                probe_tag, "-c", entry,
                            ],
                            capture_output=True,
                            timeout=180,
                            check=False,
                        )
                    finally:
                        subprocess.run(["docker", "rm", "-f", cname], capture_output=True)
                    reward_txt = logs_dir / "verifier" / "reward.txt"
                    reward = int(reward_txt.read_text().strip()) if reward_txt.is_file() else -1
                    return reward, run_dir
                except BaseException:
                    shutil.rmtree(run_dir, ignore_errors=True)
                    raise

            wrong_reward, wrong_dir = exec_side("wrong")
            try:
                if wrong_reward != 0:
                    bump(f"g5_wrong_reward_{wrong_reward}")
                    return None
                outcomes: dict[int, dict] = {}
                vlogs = wrong_dir / "logs" / "verifier"
                has_substantive_failure = False
                for idx, p_job in enumerate(plan):
                    exit_p = vlogs / f"job-{idx}.exit"
                    last_p = vlogs / f"job-{idx}.last-step"
                    if not exit_p.is_file() or not last_p.is_file():
                        bump("g5_missing_exit")
                        return None
                    rc = int(exit_p.read_text().strip())
                    last_k = int(last_p.read_text().strip())
                    step_log_p = vlogs / f"job-{idx}-step-{last_k}.log"
                    step_log = step_log_p.read_text(errors="replace") if step_log_p.is_file() else ""
                    full_parts = []
                    for k, s in enumerate(p_job["steps"]):
                        if s["kind"] == "run" and k <= last_k:
                            sp = vlogs / f"job-{idx}-step-{k}.log"
                            if sp.is_file():
                                full_parts.append(f"=== Step {k}: {s['name']} ===\n" + sp.read_text(errors="replace"))
                    is_sub = False
                    if rc != 0:
                        failed_step = p_job["steps"][last_k]
                        cmd_txt = failed_step.get("command", "")
                        # Step name must uniquely bind in harbor_admission.job_expectations
                        same_name = [k for k, s in enumerate(p_job["steps"]) if s["kind"] == "run" and s["name"] == failed_step["name"]]
                        if len(same_name) != 1:
                            bump("g5_dup_step_name")
                            return None
                        if SETUP_STEP_RE.search(cmd_txt) and not re.search(r"test|check|mypy|pyright|tsc|cargo\s+check|build|tox|nox", cmd_txt, re.I):
                            bump("g5_setup_fail")
                            return None
                        cmd_is_test = bool(
                            SUBSTANTIVE_CHECK_RE.search(cmd_txt)
                            or re.search(r"\b(?:tox|nox|mypy|pyright|tsc|cargo\s+check)\b", cmd_txt, re.I)
                        )
                        if cmd_is_test or not is_trivial_only_failure(p_job["name"], [failed_step["name"]]):
                            is_sub = True
                            has_substantive_failure = True
                    outcomes[idx] = dict(
                        rc=rc,
                        substantive=is_sub,
                        last_step=last_k,
                        step_name=p_job["steps"][last_k]["name"],
                        step_log=step_log,
                        full_log="\n".join(full_parts),
                    )
                if not has_substantive_failure:
                    bump("g5_trivial_fail")
                    return None

                right_reward, right_dir = exec_side("right")
                shutil.rmtree(right_dir, ignore_errors=True)
                if right_reward != 1:
                    bump(f"g5_right_reward_{right_reward}")
                    return None
                return plan, outcomes
            finally:
                shutil.rmtree(wrong_dir, ignore_errors=True)
    finally:
        # Remove temporary probe scope so harbor_review_queue rebuilds scope with final fault_jobs.
        (dest / "workflow-scope.json").unlink(missing_ok=True)


def evaluate_pr_candidate(repo: str, default_branch: str, pr: dict, stats: dict | None = None) -> bool:
    def bump(key: str):
        if stats is not None:
            stats[key] = stats.get(key, 0) + 1

    title = pr.get("title") or ""
    paradigm = classify_pr_paradigm(title)
    if not paradigm:
        bump("gate1_title")
        return False
    base_sha = (pr.get("base") or {}).get("sha", "")
    head_sha = (pr.get("head") or {}).get("sha", "")
    pr_base_ref = (pr.get("base") or {}).get("ref") or default_branch
    pr_head_ref = (pr.get("head") or {}).get("ref") or f"pr-{pr['number']}"
    if not (re.fullmatch(r"[0-9a-f]{40}", base_sha) and re.fullmatch(r"[0-9a-f]{40}", head_sha)):
        bump("gate1_sha")
        return False
    if pr_base_ref != default_branch or base_sha == head_sha:
        bump("gate1_branch")
        return False

    compare = pr.get("_compare") or gh_get(f"repos/{repo}/compare/{base_sha}...{head_sha}")
    if not isinstance(compare, dict) or compare.get("status") not in ("ahead", "diverged"):
        bump("gate2_compare")
        return False
    total_commits = int(compare.get("total_commits", 0))
    if not (1 <= total_commits <= 6):
        bump("gate2_commits")
        return False
    commits = compare.get("commits") or []
    if any(len(c.get("parents") or []) > 1 for c in commits):
        bump("gate2_merge_commit")
        return False
    anchor_sha = (compare.get("merge_base_commit") or {}).get("sha") or base_sha
    if not re.fullmatch(r"[0-9a-f]{40}", anchor_sha) or anchor_sha == head_sha:
        bump("gate2_anchor")
        return False
    pr_files = compare.get("files")
    if not isinstance(pr_files, list):
        bump("gate2_files")
        return False
    partition = partition_pr_files(paradigm, pr_files)
    if not partition:
        bump("gate2_partition")
        return False
    input_paths, fix_paths = partition

    cache_repo = BACKPORT_STORE / "repos" / (repo.replace("/", "__") + ".git")
    cache_repo.parent.mkdir(parents=True, exist_ok=True)
    if not cache_repo.is_dir():
        subprocess.run(["git", "init", "-q", "--bare", str(cache_repo)], check=True)
    missing = [
        sha for sha in (anchor_sha, head_sha)
        if subprocess.run(["git", "--git-dir", str(cache_repo), "cat-file", "-e", f"{sha}^{{commit}}"], capture_output=True).returncode
    ]
    if missing:
        pr_num = pr.get("number")
        fetch_specs = []
        if anchor_sha in missing:
            fetch_specs.append(anchor_sha)
        if head_sha in missing:
            fetch_specs.append(f"+refs/pull/{pr_num}/head:refs/hardci/pr-{pr_num}" if pr_num else head_sha)
        base_git = [
            "git", "--git-dir", str(cache_repo), "-c", "credential.helper=", "-c", "http.version=HTTP/1.1",
            "fetch", "-q", "--no-tags", "--depth=8",
            f"https://github.com/{repo}.git",
        ]
        proxy_env = {k: v for k, v in os.environ.items() if k.lower() != "all_proxy"}
        direct_env = {k: v for k, v in os.environ.items() if k.lower() not in ("http_proxy", "https_proxy", "all_proxy")}
        def _run_git_pg(cmd: list[str], env: dict, timeout_sec: int = 60) -> None:
            proc = subprocess.Popen(
                cmd,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                env=env,
                start_new_session=True,
            )
            try:
                rc = proc.wait(timeout=timeout_sec)
            except subprocess.TimeoutExpired:
                try:
                    os.killpg(proc.pid, 9)
                except ProcessLookupError:
                    pass
                proc.wait()
                (cache_repo / "shallow.lock").unlink(missing_ok=True)
                raise
            if rc != 0:
                raise subprocess.CalledProcessError(rc, cmd)

        with GIT_FETCH_SEMAPHORE:
            (cache_repo / "shallow.lock").unlink(missing_ok=True)
            try:
                _run_git_pg([*base_git, *fetch_specs], proxy_env, 60)
            except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
                try:
                    _run_git_pg([*base_git, *fetch_specs], direct_env, 60)
                except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
                    _run_git_pg([*base_git, *missing], proxy_env, 60)
            if subprocess.run(["git", "--git-dir", str(cache_repo), "cat-file", "-e", f"{head_sha}^{{commit}}"], capture_output=True).returncode:
                _run_git_pg([*base_git, head_sha], proxy_env, 60)

    wrong_sha = construct_wrong_commit(cache_repo, anchor_sha, head_sha, input_paths)
    right_sha = head_sha
    fix_diff_bytes = verify_patch_commutativity(cache_repo, wrong_sha, right_sha, fix_paths)
    if not fix_diff_bytes:
        bump("gate2_commutativity")
        return False
    fix_diff = fix_diff_bytes.decode("utf-8", errors="replace")
    if SKIP.search(fix_diff):
        bump("gate2_skip_diff")
        return False
    input_diff = _git(cache_repo, "diff", "--no-color", anchor_sha, wrong_sha).decode("utf-8", errors="replace")
    if SKIP.search(input_diff):
        bump("gate2_skip_input")
        return False

    policy = read(HARBOR_STORE / "policy.json", {})
    min_lines = int(policy.get("minimum_developer_effective_lines", 12))
    changed = patch_summary(fix_diff)
    vis_lines = effective_lines(changed)
    if vis_lines < min_lines:
        bump("gate2_small_patch")
        return False

    def sym_in_base(sym: str) -> bool:
        res = subprocess.run(
            ["git", "--git-dir", str(cache_repo), "grep", "-Fq", sym, anchor_sha],
            capture_output=True,
            timeout=20,
        )
        return res.returncode == 0

    if find_leaked_new_symbols(input_diff, fix_diff, sym_in_base):
        bump("gate3_leaked_symbol")
        return False

    existing_cand = ROOT / "harvest" / "pairs" / repo.replace("/", "__") / f"{wrong_sha}_{right_sha}_backport" / "candidate.json"
    if existing_cand.is_file():
        return False

    bump("reached_gate4")
    provisional_row = dict(repository=repo, wrong=wrong_sha, right=right_sha, workflows={})
    dest_build, src = stage_local_build_repo(cache_repo, provisional_row)
    probe = run_offline_probe(dest_build, provisional_row, src, pr_base_ref, pr_head_ref, stats=stats)
    if not probe:
        bump("gate4_or_5_failed")
        shutil.rmtree(dest_build, ignore_errors=True)
        return False
    bump("passed_gate5")
    print(f"[PASSED_GATE5] {repo}#{pr.get('number')} wrong={wrong_sha[:8]} right={right_sha[:8]} title={title[:60]!r}", flush=True)
    plan, outcomes = probe

    # Build workflow archives from ground-truth offline execution
    by_wf: dict[str, list[tuple[int, dict, dict]]] = {}
    for idx, p_job in enumerate(plan):
        by_wf.setdefault(p_job["path"], []).append((idx, p_job, outcomes[idx]))

    failing_wfs = [wpath for wpath, items in by_wf.items() if any(out["rc"] != 0 and out.get("substantive", True) for _, _, out in items)]
    if not failing_wfs:
        shutil.rmtree(dest_build, ignore_errors=True)
        return False

    pair_dir = ROOT / "harvest" / "pairs" / repo.replace("/", "__") / f"{wrong_sha}_{right_sha}_backport"
    pair_dir.mkdir(parents=True, exist_ok=True)
    log_dir = pair_dir / "job-logs"
    log_dir.mkdir(parents=True, exist_ok=True)

    wf_entries = []
    primary_target = None
    primary_sig = None
    primary_log_path = None
    primary_error_snippet = ""

    for w_i, wpath in enumerate(failing_wfs, 1):
        w_run_id = int(hashlib.sha256(f"{repo}:{wrong_sha}:{wpath}:w".encode()).hexdigest()[:12], 16) % 9_000_000_000 + 1_000_000_000
        r_run_id = w_run_id + 100 + w_i
        fault_jobs = []
        repair_jobs = []
        job_links = []
        for idx, p_job, out in by_wf[wpath]:
            rname = rendered_job_name(p_job)
            w_job_id = w_run_id * 100 + idx + 1
            r_job_id = r_run_id * 100 + idx + 1
            steps_fault = []
            steps_repair = []
            for k, st in enumerate(p_job["steps"]):
                if st["kind"] != "run":
                    continue
                steps_repair.append({"name": st["name"], "conclusion": "success", "status": "completed"})
                if k < out["last_step"]:
                    steps_fault.append({"name": st["name"], "conclusion": "success", "status": "completed"})
                elif k == out["last_step"]:
                    steps_fault.append({
                        "name": st["name"],
                        "conclusion": "failure" if out["rc"] != 0 else "success",
                        "status": "completed",
                    })
            f_entry = dict(
                id=w_job_id,
                name=rname,
                conclusion="failure" if out["rc"] != 0 else "success",
                status="completed",
                html_url=f"https://github.com/{repo}/actions/runs/{w_run_id}/job/{w_job_id}",
                steps=steps_fault,
            )
            r_entry = dict(
                id=r_job_id,
                name=rname,
                conclusion="success",
                status="completed",
                html_url=f"https://github.com/{repo}/actions/runs/{r_run_id}/job/{r_job_id}",
                steps=steps_repair,
            )
            if out["rc"] != 0:
                step_clean = clean(out["step_log"])
                if is_transient_infra_log(step_clean, fix_diff):
                    bump("post_g5_infra")
                    print(f"[POST_GATE5_DROP] {repo}#{pr.get('number')} reason=transient_infra", flush=True)
                    shutil.rmtree(pair_dir, ignore_errors=True)
                    shutil.rmtree(dest_build, ignore_errors=True)
                    return False
                all_changed_for_sig = {**changed, **patch_summary(input_diff)}
                sig = signature(step_clean, all_changed_for_sig)
                if not sig or silenced_type_error(step_clean, sig, fix_diff):
                    bump("post_g5_no_sig")
                    print(f"[POST_GATE5_DROP] {repo}#{pr.get('number')} reason=no_sig_or_silenced step={out['step_name']!r} tail={step_clean[-180:]!r}", flush=True)
                    shutil.rmtree(pair_dir, ignore_errors=True)
                    shutil.rmtree(dest_build, ignore_errors=True)
                    return False
                raw_bytes = (out["full_log"] or out["step_log"]).encode("utf-8", errors="replace")
                gz_path = (log_dir / f"{w_job_id}.log.gz").resolve()
                gz_path.write_bytes(gzip.compress(raw_bytes, mtime=0))
                f_entry.update(log=str(gz_path), log_sha256=hashlib.sha256(raw_bytes).hexdigest(), signatures=sig)
                job_links.append({"wrong_job": w_job_id, "right_job": r_job_id})
                if primary_target is None and out.get("substantive", True):
                    primary_target = {"wrong_job": w_job_id, "right_job": r_job_id}
                    primary_sig = sig
                    primary_log_path = gz_path
                    if len(step_clean) <= 4500:
                        primary_error_snippet = step_clean
                    else:
                        anchor_tok = sig[0][0] if sig and sig[0] else ""
                        tail_chunk = step_clean[-3500:]
                        if anchor_tok and anchor_tok not in tail_chunk and (pos := step_clean.find(anchor_tok)) != -1:
                            primary_error_snippet = step_clean[max(0, pos - 1200):pos + 2000] + "\n...\n" + step_clean[-1500:]
                        else:
                            primary_error_snippet = step_clean[-4500:]
            fault_jobs.append(f_entry)
            repair_jobs.append(r_entry)

        wf_entries.append(
            dict(
                workflow=wpath,
                wrong_run=f"https://github.com/{repo}/actions/runs/{w_run_id}",
                right_run=f"https://github.com/{repo}/actions/runs/{r_run_id}",
                wrong_attempt=1,
                right_attempt=1,
                jobs=job_links,
                fault_jobs=fault_jobs,
                repair_jobs=repair_jobs,
                wrong_context=dict(
                    id=w_run_id,
                    head_sha=wrong_sha,
                    event="pull_request",
                    head_branch=pr_head_ref,
                    path=wpath,
                    repository={"full_name": repo},
                    pull_requests=[{"base": {"ref": pr_base_ref}}],
                ),
                right_context=dict(
                    id=r_run_id,
                    head_sha=right_sha,
                    event="pull_request",
                    head_branch=pr_head_ref,
                    path=wpath,
                    repository={"full_name": repo},
                    pull_requests=[{"base": {"ref": pr_base_ref}}],
                ),
            )
        )

    if not primary_target or not primary_sig or not primary_log_path:
        shutil.rmtree(pair_dir, ignore_errors=True)
        shutil.rmtree(dest_build, ignore_errors=True)
        return False

    patch_path = (pair_dir / "comparison-excerpts.diff").resolve()
    patch_path.write_text(fix_diff)

    # Gate 6: Codex Fairness + Multi-Hop Causal Difficulty Audit
    audit_payload = dict(
        repository=repo,
        paradigm=paradigm,
        pr_title=title,
        backported_input_diff=input_diff[:20000],
        fix_diff=fix_diff[:35000],
        failure_log=primary_error_snippet,
        signature_groups=primary_sig,
    )
    audit = ask(FAIRNESS_PROMPT + "\n" + json.dumps(audit_payload, ensure_ascii=False), FAIRNESS_SCHEMA)
    chain = [c.strip() for c in audit.get("dependency_chain", []) if isinstance(c, str) and c.strip()]
    hist_err = (audit.get("historical_error") or "").strip()
    witnesses = [w.strip() for w in audit.get("witness_lines", []) if isinstance(w, str) and w.strip()]
    diff_body_lines = {
        line[1:].strip()
        for line in fix_diff.splitlines()
        if (line.startswith("+") and not line.startswith("+++")) or (line.startswith("-") and not line.startswith("---"))
    }
    witness_verified = any(
        w.lstrip("+-").strip() in diff_body_lines or w in fix_diff
        for w in witnesses
    )
    error_verified = bool(hist_err and hist_err in primary_error_snippet)
    if (
        not audit.get("fair_and_unambiguous")
        or audit.get("decision") != "hard"
        or len(set(chain)) < 3
        or not (audit.get("regression_constraint") or "").strip()
        or not (audit.get("reason") or "").strip()
        or not witness_verified
        or not error_verified
    ):
        bump("gate6_rejected")
        print(f"[POST_GATE5_DROP] {repo}#{pr.get('number')} reason=gate6 decision={audit.get('decision')} fair={audit.get('fair_and_unambiguous')} chain={len(set(chain))} witness={witness_verified} err={error_verified}", flush=True)
        save(pair_dir / "assessment.json", dict(eligible=False, reason=audit.get("unfair_reason") or audit.get("reason") or "rejected_by_fairness_or_difficulty_audit"))
        shutil.rmtree(dest_build, ignore_errors=True)
        return False
    bump("admitted")
    print(f"[ADMITTED] {repo}#{pr.get('number')} paradigm={paradigm} wrong={wrong_sha[:8]} right={right_sha[:8]}", flush=True)

    has_ci_or_build = any(CI_BUILD_CONFIG_RE.search(p) for p in changed)
    has_code = any(not CI_BUILD_CONFIG_RE.search(p) for p in changed)
    candidate_doc = dict(
        repository=repo,
        wrong=wrong_sha,
        right=right_sha,
        title=title,
        changed=changed,
        level="difficulty_review_required",
        signatures=primary_sig,
        target_job=primary_target,
        workflows=wf_entries,
        developer_effective_line_ceiling=vis_lines,
        original_log=str(primary_log_path),
        patch=str(patch_path),
        source_type=paradigm,
        mining_path=paradigm,
        fail_streak=2,
        seesaw=False,
        cross_layer_edit=bool(has_ci_or_build and has_code) or paradigm == "pr_toolchain_bump",
        partial_matrix_failure=any(
            any(j["conclusion"] == "success" for j in wf["fault_jobs"]) for wf in wf_entries
        ),
    )

    # Validate job_expectations contract before publishing candidate!
    harbor_admission.job_expectations(plan, [candidate_doc])

    final_row = dict(
        repository=repo,
        wrong=wrong_sha,
        right=right_sha,
        workflows={wf["workflow"]: str(pair_dir / "candidate.json") for wf in wf_entries},
    )
    stage_local_build_repo(cache_repo, final_row)
    save(pair_dir / "candidate.json", candidate_doc)
    save(pair_dir / "assessment.json", dict(eligible=True, reason="constructed_and_fairness_verified", paradigm=paradigm))

    review_record = dict(
        decision="hard",
        reason=f"[{paradigm}] {audit['reason'].strip()}",
        dependency_chain=chain,
        regression_constraint=audit["regression_constraint"].strip(),
        witness_lines=audit.get("witness_lines", []),
        historical_error=audit.get("historical_error", ""),
        evidence=dict(failure=str(primary_log_path), repair=str(patch_path)),
        reviewer="pr_backport_fairness_model",
    )
    record_review(final_row, review_record)
    (ROOT / "harvest" / "queue-updated").touch()
    return True


PRIORITY_BACKPORT_REPOS = [
    # 21 verified clean-compilable fast PR repos (Go / Python / Rust / TS)
    "pelletier/go-toml",
    "gorilla/mux",
    "rs/zerolog",
    "Masterminds/semver",
    "BurntSushi/toml",
    "google/go-cmp",
    "stretchr/testify",
    "encode/httpcore",
    "more-itertools/more-itertools",
    "pyparsing/pyparsing",
    "pypa/wheel",
    "python-hyper/h2",
    "PyCQA/isort",
    "sqlfluff/sqlfluff",
    "narwhals-dev/narwhals",
    "sindresorhus/globby",
    "serde-rs/serde",
    "rayon-rs/rayon",
    "rust-itertools/itertools",
    "loopx-project/loopx",
    "parquet-go/parquet-go",
    # Additional curated fast repos
    "tobymao/sqlglot",
    "pallets/click",
    "pallets/werkzeug",
    "pallets/flask",
    "pytest-dev/pluggy",
    "pytest-dev/pytest",
    "encode/httpx",
    "encode/starlette",
    "python-attrs/attrs",
    "pypa/packaging",
    "hynek/structlog",
    "lark-parser/lark",
    "colinhacks/zod",
    "immerjs/immer",
    "postcss/postcss",
]

HEAVY_BACKPORT_SKIP = {
    "lance-format/lance",
    "lightseekorg/tokenspeed",
    "numpy/numpy",
    "scipy/scipy",
    "sympy/sympy",
    "unicode-org/icu4x",
    "vuejs/core",
    "pydantic/pydantic-core",
    "embeddings-benchmark/mteb",
    "vllm-project/vllm",
    "pytorch/pytorch",
    "tensorflow/tensorflow",
    "kartoffeltoby/better_thermostat",
    "fossasia/visdom",
    "huggingface/smolagents",
    "hkuds/rag-anything",
    "guillaumemeyer/watermarks-remover",
}


def _active_priority_repos() -> list[str]:
    dyn = read(BACKPORT_STORE / "priority-repos.json", [])
    return [*dyn, *PRIORITY_BACKPORT_REPOS] if isinstance(dyn, list) else list(PRIORITY_BACKPORT_REPOS)


def candidate_repositories() -> list[str]:
    from harbor_repo_health import blocked_repos
    flaky_blocked = set(blocked_repos(ROOT)) | HEAVY_BACKPORT_SKIP
    accepted = [t["repository"] for t in read(ROOT / "accepted.json", []) if t.get("repository")]
    discovered = read(ROOT / "harvest" / "repositories.json", {}).get("repos", [])
    return [
        r for r in dict.fromkeys([*_active_priority_repos(), *REPOS, *accepted, *discovered])
        if r.casefold() not in flaky_blocked
    ]


def scan_repo_prs(repo: str, progress_path: Path, lock_path: Path, stats: dict | None = None) -> int:
    with lock_path.open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        progress = read(progress_path, {})
        seen_prs = set(progress.get(repo, []))

    is_priority = repo.casefold() in {r.casefold() for r in _active_priority_repos()}
    max_pages = 5 if is_priority else 2
    max_admitted = 12 if is_priority else 4
    gql_res = None
    try:
        gql_res = fetch_repo_prs_graphql(repo, max_pages, seen_prs)
    except Exception:
        gql_res = None
    if gql_res is not None:
        meta, pulls = gql_res
        if meta.get("archived") or meta.get("fork") or meta.get("stargazers_count", 0) < 20:
            return 0
        default_branch = meta.get("default_branch", "main")
    else:
        meta = gh_get(f"repos/{repo}")
        if meta.get("archived") or meta.get("fork") or meta.get("stargazers_count", 0) < 20:
            return 0
        default_branch = meta.get("default_branch", "main")
        pulls = []
        for pg in range(1, max_pages + 1):
            page_items = gh_get(f"repos/{repo}/pulls?" + urlencode(dict(state="closed", sort="updated", direction="desc", per_page=100, page=pg)))
            if not isinstance(page_items, list) or not page_items:
                break
            pulls.extend(page_items)
            if len(page_items) < 100:
                break
    admitted = 0
    newly_seen = []
    repo_t0 = time.time()
    for pr in pulls:
        if campaign_target_reached(HARBOR_STORE):
            break
        num = pr.get("number")
        if not num or num in seen_prs:
            continue
        merged_at = pr.get("merged_at") or ""
        if not merged_at or merged_at < "2023-06-01":
            newly_seen.append(num)
            continue
        try:
            if evaluate_pr_candidate(repo, default_branch, pr, stats=stats):
                admitted += 1
            newly_seen.append(num)
        except (AccessDenied, RuntimeError) as exc:
            if isinstance(exc, AccessDenied) or "backoff" in str(exc).lower():
                raise
            if stats is not None:
                stats["exceptions"] = stats.get("exceptions", 0) + 1
                stats["last_error"] = f"{repo}#{num}: {type(exc).__name__}: {str(exc)[:180]}"
        except subprocess.TimeoutExpired as exc:
            if stats is not None:
                stats["exceptions"] = stats.get("exceptions", 0) + 1
                stats["last_error"] = f"{repo}#{num}: TimeoutExpired: {str(exc)[:180]}"
            continue
        except Exception as exc:
            newly_seen.append(num)
            if stats is not None:
                stats["exceptions"] = stats.get("exceptions", 0) + 1
                stats["last_error"] = f"{repo}#{num}: {type(exc).__name__}: {str(exc)[:180]}"
            continue
        if admitted >= max_admitted:
            break
        if stats is not None and admitted == 0:
            if (
                stats.get("g4_no_wf", 0) >= 2
                or stats.get("gate4_or_5_failed", 0) >= 4
                or stats.get("exceptions", 0) >= 3
                or (time.time() - repo_t0) >= 300
            ):
                break

    if newly_seen:
        with lock_path.open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            progress = read(progress_path, {})
            merged = list(dict.fromkeys([*progress.get(repo, []), *newly_seen]))[-400:]
            progress[repo] = merged
            save(progress_path, progress)
    # Evict this repo's cached probe images from /dind-ram once repo scan completes.
    repo_slug = re.sub(r"[^a-z0-9]+", "-", repo.lower()).strip("-")[:28]
    imgs = subprocess.run(["docker", "images", "--format", "{{.Repository}}:{{.Tag}}"], capture_output=True, text=True)
    if imgs.returncode == 0:
        to_rm = [t for t in imgs.stdout.splitlines() if t.startswith(f"hardci-probe-cache:{repo_slug}-")]
        if to_rm:
            subprocess.run(["docker", "image", "rm", "-f", *to_rm], capture_output=True)
    return admitted


def run(follow: bool, workers: int) -> None:
    replay.before_api_request = reserve_request
    BACKPORT_STORE.mkdir(parents=True, exist_ok=True)
    progress_path = BACKPORT_STORE / "progress.json"
    lock_path = BACKPORT_STORE / "progress.lock"
    status_path = BACKPORT_STORE / "status.json"
    cursor = 0
    total_admitted = 0
    completed_repos = 0
    gate_stats: dict = {}

    def _write_status(active_repos: list[str]) -> None:
        save(
            status_path,
            dict(
                updated=time.time(),
                workers=workers,
                cursor=cursor,
                completed_repos=completed_repos,
                total_admitted=total_admitted,
                active_repos=active_repos,
                gate_stats=gate_stats,
            ),
        )

    with ThreadPoolExecutor(max_workers=workers) as pool:
        in_flight: dict = {}
        active_set: set[str] = set()
        one_shot_remaining = workers if not follow else None

        while True:
            paused = campaign_target_reached(HARBOR_STORE)
            if not paused:
                repos = candidate_repositories()
                if repos:
                    progress_seen = set(read(progress_path, {}).keys())
                    while len(in_flight) < workers and (one_shot_remaining is None or one_shot_remaining > 0):
                        if campaign_target_reached(HARBOR_STORE):
                            break
                        picked = next((c for c in repos if c not in active_set and c not in progress_seen), None)
                        if picked is None:
                            for _ in range(len(repos)):
                                cand = repos[cursor % len(repos)]
                                cursor = (cursor + 1) % len(repos)
                                if cand not in active_set:
                                    picked = cand
                                    break
                        if not picked:
                            break
                        r_stats: dict = {}
                        fut = pool.submit(scan_repo_prs, picked, progress_path, lock_path, r_stats)
                        in_flight[fut] = (picked, r_stats)
                        active_set.add(picked)
                        progress_seen.add(picked)
                        if one_shot_remaining is not None:
                            one_shot_remaining -= 1
                    _write_status(sorted(active_set))
                elif not in_flight:
                    if not follow:
                        return
                    time.sleep(30)
                    continue
            elif not in_flight:
                _write_status([])
                return

            if not in_flight:
                if not follow:
                    return
                time.sleep(10)
                continue

            done, _ = wait(in_flight.keys(), timeout=20, return_when=FIRST_COMPLETED)
            for fut in done:
                repo_name, r_stats = in_flight.pop(fut)
                active_set.discard(repo_name)
                completed_repos += 1
                try:
                    total_admitted += fut.result()
                except AccessDenied:
                    time.sleep(30)
                except Exception as exc:
                    gate_stats["batch_exceptions"] = gate_stats.get("batch_exceptions", 0) + 1
                    gate_stats["last_error"] = f"{repo_name}: {type(exc).__name__}: {str(exc)[:180]}"
                for k, v in r_stats.items():
                    if k == "last_error":
                        gate_stats[k] = v
                    else:
                        gate_stats[k] = gate_stats.get(k, 0) + v
            if done:
                _write_status(sorted(active_set))
            if not follow and not in_flight and (one_shot_remaining is not None and one_shot_remaining <= 0):
                return


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--follow", action="store_true")
    parser.add_argument("--workers", type=int, default=int(os.environ.get("HARDCI_BACKPORT_WORKERS", "6")))
    args = parser.parse_args()
    BACKPORT_STORE.mkdir(parents=True, exist_ok=True)
    with (BACKPORT_STORE / "worker.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        run(args.follow, max(1, min(16, args.workers)))
