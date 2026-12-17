"""Declarative mining, filter, category registry, and two-axis scoring configuration."""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
from typing import Any


REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_MINING_CONFIG = REPO_ROOT / "configs" / "mining.default.json"
DEFAULT_CATEGORIES_CONFIG = REPO_ROOT / "configs" / "categories.json"


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    merged = dict(base)
    for k, v in override.items():
        if k == "extends":
            continue
        if isinstance(v, dict) and isinstance(merged.get(k), dict):
            merged[k] = _deep_merge(merged[k], v)
        elif k == "exclude_repos" and isinstance(v, list) and isinstance(merged.get(k), list):
            merged[k] = list(dict.fromkeys([*merged[k], *v]))
        else:
            merged[k] = v
    return merged


def compile_or_regex(patterns: list[str], *, flags: int = re.IGNORECASE) -> re.Pattern[str]:
    cleaned = [p for p in (patterns or ()) if isinstance(p, str) and p.strip()]
    if not cleaned:
        return re.compile(r"(?!x)x")
    return re.compile("|".join(f"(?:{p})" for p in cleaned), flags)


def load_mining_config(path: str | Path | None = None) -> dict[str, Any]:
    raw_path = path or os.environ.get("HARDCI_MINING_CONFIG") or DEFAULT_MINING_CONFIG
    cfg_path = Path(raw_path)
    if not cfg_path.is_absolute():
        cfg_path = (REPO_ROOT / cfg_path).resolve()
    cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
    if cfg.get("extends"):
        parent_path = (cfg_path.parent / cfg["extends"]).resolve()
        parent = load_mining_config(parent_path)
        cfg = _deep_merge(parent, cfg)
    return cfg


def load_categories_config(path: str | Path | None = None, *, mining_cfg: dict[str, Any] | None = None) -> dict[str, Any]:
    raw_path = path or os.environ.get("HARDCI_CATEGORIES_CONFIG")
    if not raw_path:
        cfg_file = (mining_cfg or MINING_CONFIG).get("categories_file")
        if cfg_file:
            raw_path = REPO_ROOT / "configs" / cfg_file if not Path(cfg_file).is_absolute() else Path(cfg_file)
        else:
            raw_path = DEFAULT_CATEGORIES_CONFIG
    cfg_path = Path(raw_path)
    if not cfg_path.is_absolute():
        cfg_path = (REPO_ROOT / cfg_path).resolve()
    return json.loads(cfg_path.read_text(encoding="utf-8"))


def compile_filters(cfg: dict[str, Any]) -> dict[str, Any]:
    flt = cfg.get("filters") or {}
    return {
        "default_branches": {b.lower() for b in flt.get("default_branches", [])},
        "trivial_wf": compile_or_regex(flt.get("trivial_workflow_patterns", [])),
        "trivial_job": compile_or_regex(flt.get("trivial_job_or_step_patterns", [])),
        "trivial_commit": compile_or_regex(flt.get("trivial_commit_patterns", [])),
        "flake_log": compile_or_regex(flt.get("flake_log_patterns", [])),
        "transient_net": compile_or_regex(flt.get("transient_net_patterns", [])),
        "secret_log": compile_or_regex(flt.get("secret_or_external_patterns", [])),
        "runtime_dep_upgrade": compile_or_regex(flt.get("runtime_dep_upgrade_patterns", [])),
        "dind_or_heavy_gui": compile_or_regex(flt.get("dind_or_heavy_gui_patterns", [])),
        "dind_bypass": compile_or_regex(flt.get("dind_bypass_patterns", [])),
        "ci_build": compile_or_regex(flt.get("ci_build_file_patterns", [])),
        "self_hosted": [p.lower() for p in flt.get("self_hosted_runner_patterns", [])],
        "allowed_ubuntu": re.compile(
            flt.get("allowed_ubuntu_runner_pattern", r"^ubuntu-(?:latest|\d+\.\d+)$"),
            re.IGNORECASE,
        ),
    }


def compile_categories(cfg: dict[str, Any]) -> list[dict[str, Any]]:
    compiled: list[dict[str, Any]] = []
    for raw in cfg.get("categories") or []:
        if not isinstance(raw, dict) or not raw.get("id") or not raw.get("enabled", True):
            continue
        match = raw.get("match") or {}
        compiled.append({
            "id": str(raw["id"]),
            "name": str(raw.get("name") or raw["id"]),
            "weight": float(raw.get("weight", 3)),
            "target_quota": int(raw.get("target_quota", 0) or 0),
            "max_quota": int(raw.get("max_quota", 0) or 0),
            "match_mode": str(raw.get("match_mode") or "any").lower(),
            "paths_re": compile_or_regex(match.get("paths", []), flags=re.I | re.M) if match.get("paths") else None,
            "wf_jobs_re": compile_or_regex(match.get("workflows_or_jobs", []), flags=re.I) if match.get("workflows_or_jobs") else None,
            "logs_re": compile_or_regex(match.get("logs", []), flags=re.I) if match.get("logs") else None,
            "services_re": compile_or_regex(match.get("services", []), flags=re.I) if match.get("services") else None,
            "structural": set(match.get("structural") or ()),
            "discovery_queries": [q for q in (raw.get("discovery_queries") or []) if isinstance(q, str) and q.strip()],
            "rubric_hint": str(raw.get("rubric_hint") or "").strip(),
        })
    return compiled


def _eval_structural_flags(ctx: dict[str, Any]) -> set[str]:
    flags: set[str] = set()
    paths = [p for p in (ctx.get("paths") or ()) if isinstance(p, str)]
    if int(ctx.get("fail_streak", 1) or 1) >= 2:
        flags.add("fail_streak_ge_2")
    if ctx.get("mining_path") == "path_b_streak_span":
        flags.add("path_b_streak_span")
    if ctx.get("mining_path") == "path_b_fix_pr":
        flags.add("path_b_fix_pr")
    if ctx.get("seesaw"):
        flags.add("seesaw")
    if int(ctx.get("workflows_count", 1) or 1) >= 2:
        flags.add("workflows_ge_2")
    if ctx.get("cross_layer_edit"):
        flags.add("cross_layer_edit")
    if len(paths) >= 5:
        flags.add("files_ge_5")
    if len(paths) >= 3:
        flags.add("files_ge_3")
    if ctx.get("multi_failed_jobs"):
        flags.add("multi_failed_jobs")
    if ctx.get("partial_matrix_failure"):
        flags.add("partial_matrix_failure")
    if ctx.get("has_service_sidecar"):
        flags.add("has_service_sidecar")
    if ctx.get("signal_indirection") == "indirect_high_value":
        flags.add("indirect_high_value")
    pkg_roots = {
        "/".join(Path(p).parts[:2])
        for p in paths
        if len(Path(p).parts) >= 3 and Path(p).parts[0] in ("packages", "crates", "modules", "libs", "services", "plugins", "ext", "subprojects")
    }
    top_dirs = {Path(p).parts[0] for p in paths if len(Path(p).parts) >= 2 and not Path(p).parts[0].startswith(".")}
    if len(pkg_roots) >= 2 or len(top_dirs) >= 3:
        flags.add("monorepo_multi_module")
    return flags


def match_categories(ctx: dict[str, Any], categories: list[dict[str, Any]] | None = None) -> list[str]:
    """Match a candidate context against declarative categories from configs/categories.json."""
    cats = COMPILED_CATEGORIES if categories is None else categories
    paths_blob = "\n".join(str(p) for p in (ctx.get("paths") or ()))
    wf_jobs_blob = "\n".join(str(s) for s in (ctx.get("workflows_or_jobs") or ()))
    logs_blob = str(ctx.get("log_text") or "")
    services_blob = "\n".join(str(s) for s in (ctx.get("services") or ()))
    structural_flags = _eval_structural_flags(ctx)
    matched: list[str] = []
    for cat in cats:
        checks: list[bool] = []
        if cat["paths_re"] is not None:
            checks.append(bool(paths_blob and cat["paths_re"].search(paths_blob)))
        if cat["wf_jobs_re"] is not None:
            checks.append(bool(wf_jobs_blob and cat["wf_jobs_re"].search(wf_jobs_blob)))
        if cat["logs_re"] is not None:
            checks.append(bool(logs_blob and cat["logs_re"].search(logs_blob)))
        if cat["services_re"] is not None:
            checks.append(bool(services_blob and cat["services_re"].search(services_blob)))
        if cat["structural"]:
            checks.append(bool(structural_flags & cat["structural"]))
        if not checks:
            continue
        ok = all(checks) if cat["match_mode"] == "all" else any(checks)
        if ok:
            matched.append(cat["id"])
    return matched


def category_rubric_hints(matched_ids: list[str] | tuple[str, ...], categories: list[dict[str, Any]] | None = None) -> list[str]:
    cats = COMPILED_CATEGORIES if categories is None else categories
    by_id = {c["id"]: c for c in cats}
    hints: list[str] = []
    for cid in matched_ids or ():
        cat = by_id.get(cid)
        if cat and cat["rubric_hint"]:
            hints.append(f"[{cid}] {cat['rubric_hint']}")
    return hints


def category_discovery_queries(
    accepted_by_category: dict[str, int] | None = None,
    categories: list[dict[str, Any]] | None = None,
) -> list[str]:
    """Return discovery queries from enabled categories ordered by largest quota deficit first."""
    cats = COMPILED_CATEGORIES if categories is None else categories
    counts = accepted_by_category or {}

    def deficit_key(cat: dict[str, Any]) -> tuple[float, str]:
        tq = cat["target_quota"]
        if tq <= 0:
            return (0.0, cat["id"])
        have = int(counts.get(cat["id"], 0))
        ratio = max(0.0, 1.0 - (have / float(tq)))
        return (-ratio, cat["id"])

    ordered: list[str] = []
    seen: set[str] = set()
    for cat in sorted(cats, key=deficit_key):
        for q in cat["discovery_queries"]:
            if q not in seen:
                seen.add(q)
                ordered.append(q)
    return ordered


def compute_priority_score(
    signals: dict[str, Any],
    matched_ids: list[str] | tuple[str, ...] = (),
    accepted_by_category: dict[str, int] | None = None,
    *,
    mining_cfg: dict[str, Any] | None = None,
    categories_cfg: dict[str, Any] | None = None,
    compiled_categories: list[dict[str, Any]] | None = None,
) -> tuple[float, dict[str, Any]]:
    """Two-axis capped priority score: StructuralScore + capped DomainBonus + ScarcityBoost - Penalties."""
    mcfg = MINING_CONFIG if mining_cfg is None else mining_cfg
    ccfg = CATEGORIES_CONFIG if categories_cfg is None else categories_cfg
    cats = COMPILED_CATEGORIES if compiled_categories is None else compiled_categories
    w = (mcfg.get("scoring") or {}).get("weights") or {}
    structural = 0.0
    ci_signal_score = 0.0
    reasons: list[str] = []

    def add(points: float, label: str, *, ci_signal: bool = False) -> None:
        nonlocal structural, ci_signal_score
        if points:
            structural += float(points)
            if ci_signal:
                ci_signal_score += float(points)
            reasons.append(f"{label}({points:+g})")

    paths = [str(p) for p in (signals.get("paths") or ())]
    ci_re = compile_filters(mcfg)["ci_build"] if mining_cfg is not None else FILTERS["ci_build"]
    ci_files = [p for p in paths if ci_re.search(p)]
    non_ci_files = [p for p in paths if not ci_re.search(p)]

    touches_workflow = bool(signals.get("touches_workflow") or any(p.startswith(".github/") for p in paths))
    touches_docker = bool(
        signals.get("touches_docker")
        or any("docker" in p.lower() or "compose" in p.lower() or "bake.hcl" in p.lower() for p in paths)
    )
    if touches_workflow:
        add(w.get("touches_workflow", 4), "touches_workflow", ci_signal=True)
    if touches_docker:
        add(w.get("touches_docker", 4), "touches_docker", ci_signal=True)
    if ci_files and not touches_workflow and not touches_docker:
        add(w.get("touches_build_dep", 3), "touches_build_dep", ci_signal=True)

    if signals.get("cross_layer_edit") or (ci_files and non_ci_files):
        add(w.get("cross_layer_fix", 3), "cross_layer_fix", ci_signal=True)

    exts = {Path(p).suffix.lower() for p in paths if Path(p).suffix}
    if len(exts) >= 2:
        add(w.get("multi_ext", 2), f"multi_ext:{len(exts)}")

    num_files = int(signals.get("num_files", len(paths)) or len(paths))
    if num_files >= 5:
        add(w.get("multi_file_5", 4), f"multi_file_5:{num_files}")
    elif num_files >= 3:
        add(w.get("multi_file", 3), f"multi_file:{num_files}")

    if signals.get("partial_matrix_failure"):
        add(w.get("partial_matrix", 2), "partial_matrix", ci_signal=True)
    if signals.get("multi_failed_jobs") or int(signals.get("failed_jobs_count", 1) or 1) >= 2:
        add(w.get("multi_failed_jobs", 2), "multi_failed_jobs", ci_signal=True)

    fail_streak = int(signals.get("fail_streak", 1) or 1)
    if fail_streak >= 2:
        cap = int(w.get("fail_streak_cap", 5))
        add(min(fail_streak, cap), f"fail_streak:{fail_streak}", ci_signal=True)
    if signals.get("used_first_fail") or signals.get("mining_path") == "path_b_streak_span":
        add(w.get("cascading_streak_bonus", 4), "cascading_first_fail", ci_signal=True)
    if signals.get("seesaw") or int(signals.get("workflows_count", 1) or 1) >= 2:
        add(w.get("seesaw_bonus", 4), "cross_workflow_seesaw", ci_signal=True)
    if signals.get("signal_indirection") == "indirect_high_value":
        add(w.get("indirect_signal_bonus", 3), "indirect_signal")
    disjoint_ratio = signals.get("log_patch_disjoint_ratio")
    if disjoint_ratio is not None:
        disjoint_ratio = float(disjoint_ratio)
        nt_files_cnt = signals.get("non_test_files_count")
        if nt_files_cnt is None:
            nt_files_cnt = sum(1 for p in paths if not re.search(r"(?:^|/)(?:tests?|specs?|__tests__)/|(?:_test\.|\.test\.|\.spec\.)", p, re.I))
        else:
            nt_files_cnt = int(nt_files_cnt or 0)
        if disjoint_ratio >= 0.5 and nt_files_cnt >= 2:
            add(w.get("log_patch_disjoint_bonus", 5), f"log_patch_disjoint:{disjoint_ratio:.2f}")
            if disjoint_ratio >= 0.75:
                add(w.get("log_patch_disjoint_high_bonus", 2), f"log_patch_disjoint_high:{disjoint_ratio:.2f}")
        elif nt_files_cnt >= 1 and disjoint_ratio == 0.0 and fail_streak == 1:
            add(w.get("direct_pinpointed_files_penalty", -4), "direct_pinpointed_files")
    if signals.get("has_service_sidecar"):
        add(w.get("service_sidecar_bonus", 6), "service_sidecar", ci_signal=True)
    if signals.get("cross_arch_or_multimod"):
        add(w.get("cross_arch_multimod_bonus", 3), "cross_arch_multimod", ci_signal=True)
    stars = int(signals.get("stars", 0) or 0)
    if stars >= 1000:
        star_pts = float(w.get("high_star_bonus", 2))
        add(star_pts * (2 if stars >= 10000 else 1), f"stars:{stars}")
    if int(signals.get("num_commits", 1) or 1) >= 2:
        add(w.get("multi_commit_fix", 2), "multi_commit_fix", ci_signal=True)

    total_changes = int(signals.get("total_changes", 0) or 0)
    if total_changes >= 80:
        add(w.get("substantive_diff_80", 3), f"diff_80:{total_changes}")
    elif total_changes >= 25:
        add(w.get("substantive_diff_25", 2), f"diff_25:{total_changes}")
    elif total_changes >= 8:
        add(w.get("substantive_diff_8", 1), f"diff_8:{total_changes}")

    if signals.get("all_linux_failed") is True:
        add(w.get("all_failed_linux_bonus", 2), "pure_hosted_ubuntu")
    elif signals.get("all_linux_failed") is False:
        add(w.get("has_mixed_os_penalty", -1), "mixed_os")

    pure_test_only = signals.get("pure_test_only")
    if pure_test_only is None and paths:
        pure_test_only = bool(not ci_files and all(re.search(r"(test|spec|__tests__)", p, re.I) for p in paths))
    if pure_test_only:
        add(w.get("pure_test_only_penalty", -2), "pure_test_only")

    by_id = {c["id"]: c for c in cats}
    matched_objs = [by_id[cid] for cid in matched_ids if cid in by_id]
    cat_cap = float(ccfg.get("category_bonus_cap", 8))
    raw_cat_bonus = sum(c["weight"] for c in matched_objs)
    domain_bonus = min(raw_cat_bonus, cat_cap)

    scarcity_boost = 0.0
    over_quota_penalty = 0.0
    if accepted_by_category is not None and matched_objs:
        boost_max = float(ccfg.get("scarcity_boost_max", 6))
        under_ratios = [
            max(0.0, 1.0 - (int(accepted_by_category.get(c["id"], 0)) / float(c["target_quota"])))
            for c in matched_objs
            if c["target_quota"] > 0
        ]
        if under_ratios:
            scarcity_boost = round(boost_max * max(under_ratios), 2)
        capped_objs = [c for c in matched_objs if c["max_quota"] > 0]
        if capped_objs and all(int(accepted_by_category.get(c["id"], 0)) >= c["max_quota"] for c in capped_objs):
            over_quota_penalty = float(ccfg.get("over_quota_penalty", -6))

    total = round(structural + domain_bonus + scarcity_boost + over_quota_penalty, 2)
    return total, {
        "total": total,
        "structural": round(structural, 2),
        "ci_signal_score": round(ci_signal_score + domain_bonus, 2),
        "domain_bonus": round(domain_bonus, 2),
        "raw_domain_bonus": round(raw_cat_bonus, 2),
        "scarcity_boost": scarcity_boost,
        "over_quota_penalty": over_quota_penalty,
        "matched_categories": [c["id"] for c in matched_objs],
        "reasons": reasons,
    }


def mirror_profile() -> str:
    """Return active regional mirror profile ('default' for upstream registries, 'cn' for China mirrors).

    Honors HARDCI_MIRROR_PROFILE explicitly; when unset, stays on 'default' unless the host environment
    already configures CN mirror hosts in no_proxy/NO_PROXY for backward compatibility with running workers.
    """
    explicit = (os.environ.get("HARDCI_MIRROR_PROFILE") or "").strip().lower()
    if explicit in ("cn", "china"):
        return "cn"
    if explicit in ("default", "upstream", "global", "off", "none"):
        return "default"
    no_proxy = (os.environ.get("no_proxy") or os.environ.get("NO_PROXY") or "").lower()
    if any(host in no_proxy for host in ("mirrors.aliyun.com", "goproxy.cn", "docker.m.daocloud.io")):
        return "cn"
    return "default"


def mirror_settings() -> dict[str, Any]:
    """Return configurable registry and package mirror settings for Docker/apt/npm/pip/Go/Maven."""
    profile = mirror_profile()
    raw_docker = (os.environ.get("HARDCI_DOCKER_MIRRORS") or "").strip()
    if raw_docker:
        docker_mirrors = [m.strip().rstrip("/") for m in raw_docker.split(",") if m.strip()]
    elif profile == "cn":
        docker_mirrors = ["docker.m.daocloud.io", "docker.1ms.run"]
    else:
        docker_mirrors = []
    if profile == "cn":
        apt_cmd = (
            "sed -i 's|http://deb.debian.org/debian-security|http://mirrors.aliyun.com/debian-security|g; "
            "s|http://deb.debian.org/debian|http://mirrors.aliyun.com/debian|g; "
            "s|https://deb.debian.org/debian-security|http://mirrors.aliyun.com/debian-security|g; "
            "s|https://deb.debian.org/debian|http://mirrors.aliyun.com/debian|g' "
            "/etc/apt/sources.list /etc/apt/sources.list.d/*.sources /etc/apt/sources.list.d/*.list 2>/dev/null || true"
        )
        has_outbound_proxy = bool(
            (os.environ.get("CWCI_GHA_RECORD_PROXY") or os.environ.get("https_proxy") or os.environ.get("HTTPS_PROXY") or "").strip()
        )
        default_npm = "https://registry.npmjs.org" if has_outbound_proxy else "https://registry.npmmirror.com"
        default_pip = "https://mirrors.aliyun.com/pypi/simple/"
        default_pip_extra = "https://pypi.org/simple" if has_outbound_proxy else "https://mirrors.aliyun.com/pypi/simple/"
        raw_pip_idx = (os.environ.get("HARDCI_PIP_INDEX_URL") or "").strip()
        raw_pip_extra = (os.environ.get("HARDCI_PIP_EXTRA_INDEX_URL") or "").strip()
        if "nju.edu.cn" in raw_pip_idx:
            raw_pip_idx = default_pip
        if "nju.edu.cn" in raw_pip_extra:
            raw_pip_extra = ""
        if (
            not raw_pip_idx
            or (
                raw_pip_idx.rstrip("/") == "https://pypi.org/simple"
                and os.environ.get("CWCI_FORCE_UPSTREAM_PYPI", "").strip().lower() not in ("1", "true", "yes")
            )
        ):
            pip_idx = default_pip
            pip_extra = raw_pip_extra or default_pip_extra
        else:
            pip_idx = raw_pip_idx
            pip_extra = raw_pip_extra or default_pip_extra
        return {
            "profile": "cn",
            "docker_mirrors": docker_mirrors,
            "npm_registry": os.environ.get("HARDCI_NPM_REGISTRY", default_npm),
            "goproxy": os.environ.get("HARDCI_GOPROXY", "https://goproxy.cn,https://mirrors.aliyun.com/goproxy/,https://proxy.golang.org,direct"),
            "cargo_mirror": os.environ.get("HARDCI_CARGO_MIRROR", "sparse+https://rsproxy.cn/index/"),
            "rustup_dist_server": os.environ.get("HARDCI_RUSTUP_DIST_SERVER", "https://rsproxy.cn"),
            "rustup_update_root": os.environ.get("HARDCI_RUSTUP_UPDATE_ROOT", "https://rsproxy.cn/rustup"),
            "pip_index_url": pip_idx,
            "pypi_index": pip_idx,
            "pip_extra_index_url": pip_extra,
            "pypi_extra_index": pip_extra,
            "maven_mirror_url": os.environ.get("HARDCI_MAVEN_MIRROR_URL", "https://maven.aliyun.com/repository/public"),
            "apt_mirror_cmd": os.environ.get("HARDCI_APT_MIRROR_CMD", apt_cmd),
        }
    return {
        "profile": "default",
        "docker_mirrors": docker_mirrors,
        "npm_registry": os.environ.get("HARDCI_NPM_REGISTRY", ""),
        "goproxy": os.environ.get("HARDCI_GOPROXY", ""),
        "pip_index_url": os.environ.get("HARDCI_PIP_INDEX_URL", ""),
        "pip_extra_index_url": os.environ.get("HARDCI_PIP_EXTRA_INDEX_URL", ""),
        "maven_mirror_url": os.environ.get("HARDCI_MAVEN_MIRROR_URL", ""),
        "apt_mirror_cmd": os.environ.get("HARDCI_APT_MIRROR_CMD", "true"),
    }


MINING_CONFIG = load_mining_config()
FILTERS = compile_filters(MINING_CONFIG)
EXCLUDE_REPOS = {r.casefold() for r in (MINING_CONFIG.get("repo_selection") or {}).get("exclude_repos", [])}


def load_system_seed_repos(*, mining_cfg: dict[str, Any] | None = None) -> set[str]:
    """Return lowercased curated systems/compiler/db kernel seed repos eligible for >=500 stars floor."""
    repos: set[str] = set()
    cfg = MINING_CONFIG if mining_cfg is None else mining_cfg
    sel = cfg.get("repo_selection") or {}
    for key in ("seed_repos", "flagship_repos"):
        for r in sel.get(key) or ():
            if isinstance(r, str) and r.strip():
                repos.add(r.strip().casefold())
    sys_cfg_path = REPO_ROOT / "configs" / "mining.systems_60d.json"
    if sys_cfg_path.is_file():
        try:
            scfg = json.loads(sys_cfg_path.read_text(encoding="utf-8"))
            for r in (scfg.get("repo_selection") or {}).get("seed_repos") or ():
                if isinstance(r, str) and r.strip():
                    repos.add(r.strip().casefold())
        except Exception:
            pass
    return repos


SYSTEM_SEED_REPOS = load_system_seed_repos(mining_cfg=MINING_CONFIG)


def effective_min_stars(
    repo: str,
    *,
    mining_cfg: dict[str, Any] | None = None,
    min_stars: int | None = None,
    systems_min_stars: int | None = None,
    system_seeds: set[str] | None = None,
) -> int:
    """Return required minimum GitHub stars for a repo (default >=1000; curated systems/compiler seeds >=500)."""
    cfg = MINING_CONFIG if mining_cfg is None else mining_cfg
    sel = cfg.get("repo_selection") or {}
    base = int(sel.get("min_stars", 1000) if min_stars is None else min_stars)
    sys_floor = int(sel.get("systems_seed_min_stars", 500) if systems_min_stars is None else systems_min_stars)
    seeds = SYSTEM_SEED_REPOS if system_seeds is None else system_seeds
    if str(repo or "").strip().casefold() in seeds:
        return min(base, sys_floor)
    return base


CATEGORIES_CONFIG = load_categories_config(mining_cfg=MINING_CONFIG)
COMPILED_CATEGORIES = compile_categories(CATEGORIES_CONFIG)
