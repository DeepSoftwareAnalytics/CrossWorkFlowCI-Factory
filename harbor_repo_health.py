"""Shared circuit breaker to stop wasting API, LLM, build, and eval slots on flaky repositories."""
from collections import Counter, defaultdict
import json
from pathlib import Path
import time

from replay import ROOT, save

_CACHE: dict[str, tuple[float, dict[str, str]]] = {}
CACHE_TTL_SEC = 30.0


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
    c100 = hi / "campaign-100"

    override = _read_json(hi / "blocked-repos.json", {})
    if isinstance(override, list):
        manual_block = {str(r).strip().casefold() for r in override if str(r).strip()}
        manual_allow = set()
    elif isinstance(override, dict):
        manual_block = {str(r).strip().casefold() for r in override.get("block", []) if str(r).strip()}
        manual_allow = {str(r).strip().casefold() for r in override.get("allow", []) if str(r).strip()}
    else:
        manual_block, manual_allow = set(), set()

    accepted = set()
    acc_dir = c100 / "accepted"
    if acc_dir.is_dir():
        for p in acc_dir.glob("*/*.json"):
            accepted.add(p.parent.name.replace("__", "/", 1).casefold())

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
            if not repo or not wrong or not right or not status:
                continue
            pkey = (repo, wrong, right)
            if pkey not in latest_pair_outcome or mtime > latest_pair_outcome[pkey][0]:
                latest_pair_outcome[pkey] = (mtime, status)

    eval_fails: dict[str, int] = defaultdict(int)
    for (repo, _, _), (_, status) in latest_pair_outcome.items():
        if status != "accepted":
            eval_fails[repo] += 1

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
        if outside >= 3 and hard == 0:
            tripped[rkey] = f"flaky_semantic(outside_scope={outside},hard=0)"
        elif outside >= 8 and outside >= 2 * hard:
            tripped[rkey] = f"flaky_semantic_ratio(outside_scope={outside},hard={hard})"
        elif efails >= 3:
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
