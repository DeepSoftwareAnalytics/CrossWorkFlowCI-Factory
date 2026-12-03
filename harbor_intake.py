"""Index newly collected commit pairs for offline, failure-aware patch review."""
import argparse
import fcntl
import hashlib
import json
import os
import re
import time
from pathlib import Path

from patch_size import effective_lines, patch_summary, patch_line_ceiling
from replay import ROOT, save


def accepted_task_count(store: Path | None = None) -> int:
    """Count distinct accepted Harbor receipts in campaign-100."""
    base = (ROOT / "harbor-intake") if store is None else store
    acc_dir = base / "campaign-100" / "accepted"
    if not acc_dir.is_dir():
        return 0
    return sum(1 for _ in acc_dir.glob("*/*.json"))


def campaign_target_reached(store: Path | None = None, target: int | None = None) -> bool:
    """Return True if user-hold.json exists or campaign-100 accepted tasks reached target (default 100)."""
    base = (ROOT / "harbor-intake") if store is None else store
    hold_path = base / "user-hold.json"
    if target is None:
        raw = os.environ.get("HARDCI_TARGET_ACCEPTED", "100").strip()
        target = int(raw) if raw else 100
    if target > 0:
        count = accepted_task_count(base)
        if count >= target:
            payload = dict(
                reason="campaign_target_reached",
                target=target,
                accepted=count,
                updated=time.time(),
            )
            receipt = base / "campaign-100" / "target-reached.json"
            if not receipt.exists():
                save(receipt, payload)
            if not hold_path.exists():
                save(hold_path, payload)
            return True
    return hold_path.exists()


def difficulty_route(review):
    """Use a pair-specific, evidence-backed decision before allocating a build."""
    if not isinstance(review, dict) or not review.get("reason"):
        return "pending_causal_review"
    evidence = review.get("evidence") or {}
    if not isinstance(evidence, dict) or not all(
        isinstance(evidence.get(role), str) and Path(evidence[role]).is_file()
        for role in ("failure", "repair")
    ):
        return "pending_causal_review"
    if review.get("decision") == "simple" and review.get("sufficient_change"):
        return "excluded_simple"
    if review.get("decision") == "coverage_removed" and review.get("lost_check"):
        return "excluded_coverage_removed"
    chain = review.get("dependency_chain")
    if (review.get("decision") == "hard" and isinstance(chain, list)
            and all(isinstance(node, str) and node.strip() for node in chain)
            and len(set(chain)) >= 3 and review.get("regression_constraint")):
        return "build_ready"
    return "pending_causal_review"


def pair_key(row):
    return row["repository"].casefold() + "@" + row["wrong"] + ".." + row["right"]


def record_review(row, review):
    """Merge one decision under the shared lock without losing concurrent reviews."""
    if not review.get("reason") or (difficulty_route(review) == "pending_causal_review"
            and review.get("decision") != "needs_evidence"):
        raise ValueError("Review is missing a supported decision or its evidence")
    path = ROOT / "harbor-intake" / "difficulty-reviews.json"
    key = pair_key(row)
    with path.with_suffix(".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        reviews = json.loads(path.read_bytes()) if path.exists() else {}
        old = reviews.get(key)
        if old is not None and old != review and old.get("decision") != "needs_evidence":
            raise ValueError(f"Existing decision requires reconciliation for {key}")
        reviews[key] = review
        save(path, reviews)


def collected_tasks(rows, reviews):
    # A passing commit counts once, even if more than one fault pair explains it.
    tasks = {}
    for row in rows:
        key = row["repository"].casefold() + "@" + row["right"]
        task = tasks.setdefault(key, dict(repository=row["repository"], right=row["right"], faults={}))
        task["faults"][row["wrong"]] = dict(workflows=row["workflows"],
                                             review=reviews[pair_key(row)])
    return dict(count=len(tasks), tasks=tasks)


DEFAULT_BRANCHES = {"main", "master", "trunk", "develop", "dev", "staging", "production", "next", "canary", "gh-pages"}


def is_path_a_candidate(task, *, strict=False):
    """Accept only Path A (PR or non-default feature branch failure->fix->pass with right_attempt==1)."""
    wfs = task.get("workflows") or []
    if not wfs:
        return not strict
    saw_pr_or_feature = False
    for wf in wfs:
        if int(wf.get("right_attempt") or 1) != 1:
            return False
        ctx = wf.get("wrong_context") or wf.get("right_context") or {}
        ev = ctx.get("event")
        br = ctx.get("head_branch") or ""
        if ev == "push" and (br in DEFAULT_BRANCHES or br.startswith(("release/", "hotfix/"))):
            return False
        if ev == "pull_request" and (br not in DEFAULT_BRANCHES or bool(ctx.get("pull_requests"))):
            saw_pr_or_feature = True
        elif ev == "push" and br and br not in DEFAULT_BRANCHES and not br.startswith(("release/", "hotfix/")):
            saw_pr_or_feature = True
    if strict and not saw_pr_or_feature:
        return False
    return True


COMPILER_CODEGEN_RE = re.compile(
    r"(?:mypyc|codegen|irbuild|bytecode|abi|i686|32bit|multilib|llvm|jit)",
    re.I,
)
SANITIZER_SYSTEMS_RE = re.compile(
    r"(?:\.(?:c|cc|cpp|cxx|h|hpp|s|asm)$|CMakeLists\.txt$|\.cmake$|asan|ubsan|tsan|sanitizer|valgrind|simd|allocator)",
    re.I | re.M,
)
WASM_CROSS_RE = re.compile(
    r"(?:\.wat$|\.wit$|wasm|wasi|musl|cross|embedded|no_std|target/)",
    re.I | re.M,
)
POLYGLOT_FFI_IDL_RE = re.compile(
    r"(?:\.(?:pyx|pxd|proto|thrift|fbs|avsc)$|build\.rs$|pyo3|maturin|pybind|nanobind|napi|cgo|ffi|jni|grpc|arrow)",
    re.I | re.M,
)
PLANNER_SOLVER_RE = re.compile(
    r"(?:optimizer|planner|pushdown|typecheck|inference|binder|checker|solver|ssa|cfg|ast/|parser/|lexer/|rego|cue|cel)",
    re.I,
)
PROPERTY_SIM_RE = re.compile(
    r"(?:hypothesis|proptest|quickcheck|fast[-_]?check|stateful|fuzz|corpus|shrink|simulation)",
    re.I,
)
PROTOCOL_CONCURRENCY_RE = re.compile(
    r"(?:raft|consensus|crdt|deadlock|race|mutex|semaphore|channel|stream|handshake|tls|http2|quic|pool|lease)",
    re.I,
)
SERVICE_DB_RE = re.compile(
    r"(?:\.sql$|/migrations?/|/migrator/|/schema/|postgres|mariadb|mysql|clickhouse|redis|valkey|docker-compose)",
    re.I | re.M,
)
MESSAGING_STORAGE_RE = re.compile(
    r"(?:rabbitmq|amqp|nats|kafka|memcached|minio|s3|broker|pubsub|queue)",
    re.I,
)


def detect_hard_categories(task: dict) -> list[str]:
    cats: list[str] = []
    changed = list((task.get("changed") or {}).keys())
    joined = "\n".join(changed)
    if SERVICE_DB_RE.search(joined):
        cats.append("multi_service_topology")
    if MESSAGING_STORAGE_RE.search(joined):
        cats.append("messaging_storage_sidecar")
    if COMPILER_CODEGEN_RE.search(joined):
        cats.append("compiler_abi_codegen")
    if SANITIZER_SYSTEMS_RE.search(joined):
        cats.append("sanitizer_memory_safety")
    if WASM_CROSS_RE.search(joined):
        cats.append("wasm_cross_target")
    if POLYGLOT_FFI_IDL_RE.search(joined):
        cats.append("polyglot_ffi_idl")
    if PLANNER_SOLVER_RE.search(joined):
        cats.append("compiler_planner_solver")
    if PROPERTY_SIM_RE.search(joined):
        cats.append("property_stateful_simulation")
    if PROTOCOL_CONCURRENCY_RE.search(joined):
        cats.append("protocol_concurrency_state")
    pkg_roots = {
        "/".join(Path(p).parts[:2])
        for p in changed
        if len(Path(p).parts) >= 3 and Path(p).parts[0] in ("packages", "crates", "modules", "libs", "services", "plugins", "ext", "subprojects")
    }
    top_dirs = {Path(p).parts[0] for p in changed if len(Path(p).parts) >= 2 and not Path(p).parts[0].startswith(".")}
    if len(pkg_roots) >= 2 or len(top_dirs) >= 3:
        cats.append("monorepo_multi_module")
    if int(task.get("fail_streak", 1)) >= 2 or task.get("mining_path") == "path_b_streak_span":
        cats.append("cascading_repair_streak")
    if task.get("seesaw") or len(task.get("workflows") or []) >= 2:
        cats.append("cross_workflow_seesaw")
    if task.get("cross_layer_edit") or len(changed) >= 5:
        cats.append("cross_layer_architecture")
    return cats


def collect(*, publish=True):
    from harbor_semantic_evidence import priority
    store = ROOT / "harbor-intake"
    policy = json.loads((store / "policy.json").read_bytes())
    strict_path_a = bool(policy.get("require_path_a_pr", False))
    exclude_tier2 = bool(policy.get("exclude_tier2_backport", os.environ.get("HARDCI_DISABLE_TIER2", "0") == "1"))
    min_files = int(policy.get("minimum_changed_files", 1))
    accepted_keys = {
        p.parent.name.replace("__", "/", 1).casefold() + "@" + p.stem
        for p in (store / "campaign-100" / "accepted").glob("*/*.json")
    } if (store / "campaign-100" / "accepted").is_dir() else set()
    existing = set(policy["existing_pairs"]).difference(policy.get("reopened_pairs", []))
    grouped = {}
    excluded = {}
    excluded_non_path_a = 0
    excluded_tier2 = 0
    excluded_few_files = 0
    for path in (ROOT / "harvest" / "pairs").glob("*/*/candidate.json"):
        task = json.loads(path.read_bytes())
        key = pair_key(task)
        if key in existing:
            continue
        repair_id = task["repository"].casefold() + "@" + task["right"]
        src_type = str(task.get("source_type", ""))
        changed_map = task.get("changed") or {}
        if repair_id not in accepted_keys:
            if exclude_tier2 and src_type.startswith("pr_"):
                excluded_tier2 += 1
                continue
            if not is_path_a_candidate(task, strict=strict_path_a):
                excluded_non_path_a += 1
                continue
            if changed_map and len(changed_map) < min_files:
                excluded_few_files += 1
                continue
        ceiling = task.get("developer_effective_line_ceiling")
        if "developer_effective_line_ceiling" not in task:
            cache_key = task["repository"] + task["wrong"] + task["right"] + "/files"
            cached = ROOT/"upstream"/(hashlib.sha256(cache_key.encode()).hexdigest() + ".json")
            if cached.is_file():
                files = json.loads(cached.read_bytes())["files"]
                ceiling = patch_line_ceiling(task["changed"], files)
        if repair_id not in accepted_keys and ceiling is not None and ceiling < policy["minimum_developer_effective_lines"]:
            excluded[key] = ceiling
            continue
        item = grouped.setdefault(key, dict(repository=task["repository"], wrong=task["wrong"],
                                  right=task["right"], workflows={}, related_effective_lines=None))
        cats = detect_hard_categories(task)
        merged_cats = sorted(set(item.get("hard_categories", [])) | set(cats))
        item["hard_categories"] = merged_cats
        item["changed_files_count"] = max(item.get("changed_files_count", 0), len(changed_map))
        high_signal = bool(
            merged_cats
            or priority(changed_map)
            or task.get("seesaw")
            or task.get("fail_streak", 1) >= 2
            or task.get("cross_layer_edit")
            or (task.get("partial_matrix_failure") and len(changed_map) >= 3)
        )
        item["semantic_priority"] = item.get("semantic_priority", False) or high_signal
        item["fail_streak"] = max(item.get("fail_streak", 1), int(task.get("fail_streak", 1)))
        item["seesaw"] = bool(item.get("seesaw", False) or task.get("seesaw", False))
        item["cross_layer_edit"] = bool(item.get("cross_layer_edit", False) or task.get("cross_layer_edit", False))
        item["partial_matrix_failure"] = bool(item.get("partial_matrix_failure", False) or task.get("partial_matrix_failure", False))
        if task.get("mining_path") and not item.get("mining_path"):
            item["mining_path"] = task["mining_path"]
        for wf in task["workflows"]:
            item["workflows"][wf["workflow"]] = str(path)
    rows = sorted(
        grouped.values(),
        key=lambda row: (
            -len(row.get("hard_categories", ())),
            -len(row["workflows"]),
            not row.get("seesaw", False),
            not row.get("cross_layer_edit", False),
            -min(row.get("fail_streak", 1), 6),
            -min(row.get("changed_files_count", 0), 15),
            not row.get("semantic_priority", False),
            row["repository"],
            row["right"],
        ),
    )
    review_path = store / "difficulty-reviews.json"
    reviews = json.loads(review_path.read_bytes()) if review_path.is_file() else {}
    queues = {name: [] for name in ("build_ready", "excluded_simple", "excluded_coverage_removed", "pending_causal_review")}
    for row in rows:
        key = pair_key(row)
        queue = difficulty_route(reviews.get(key))
        queues[queue].append(row)
    result = dict(updated=time.time(), new_pairs=len(rows), excluded_non_path_a=excluded_non_path_a,
                  excluded_tier2=excluded_tier2, excluded_few_files=excluded_few_files,
                  excluded_below_minimum=excluded, **queues)
    if publish:
        save(store / "queue.json", result)
        index = collected_tasks(queues["build_ready"], reviews)
        save(store / "campaign-100" / "collected.json", dict(updated=result["updated"], **index))
    return result


def repair_size(patch):
    # Call only on the isolated patch supported by the failure/repair replay.
    counts = patch_summary(patch.read_text(errors="replace"))
    lines = effective_lines(counts)
    return dict(related_effective_lines=lines)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--follow", action="store_true")
    parser.add_argument("--reviewed-patch", type=Path, help="Count an already isolated causal patch; this does not admit a task")
    parser.add_argument("--require-hard", metavar="REPO@FAULT..REPAIR",
                        help="Exit successfully only for a currently build-ready pair")
    parser.add_argument("--record-review", type=Path, help="Merge a JSON record with repository, wrong, right and review fields")
    args = parser.parse_args()
    store = ROOT / "harbor-intake"
    if args.record_review:
        entry = json.loads(args.record_review.read_bytes())
        record_review(entry, entry["review"])
    elif args.require_hard:
        ready = collect(publish=False)["build_ready"]
        if not any(pair_key(row) == args.require_hard for row in ready):
            parser.exit(1, "Pair is outside the difficulty-approved build queue.\n")
        print(args.require_hard)
    elif args.reviewed_patch:
        print(json.dumps(repair_size(args.reviewed_patch)))
    else:
        with (store / "queue.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            while True:
                reviews = store / "difficulty-reviews.json"
                version = reviews.stat().st_mtime_ns if reviews.exists() else None
                collect()
                if not args.follow or campaign_target_reached(store):
                    break
                for _ in range(30):
                    time.sleep(1)
                    if campaign_target_reached(store):
                        break
                    current = reviews.stat().st_mtime_ns if reviews.exists() else None
                    if current != version:
                        break
                if campaign_target_reached(store):
                    break
