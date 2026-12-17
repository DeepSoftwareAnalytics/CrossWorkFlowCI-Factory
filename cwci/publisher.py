"""Auto-publisher: exports newly accepted pure real-CI Harbor tasks, lints them, updates catalog, and pushes to GitHub."""
from __future__ import annotations

import fcntl
import hashlib
import json
import logging
import os
from pathlib import Path
import re
import shutil
import subprocess
import time
from typing import Any

from cwci import core, linter
from cwci.auditor import hard_repo_max_accepted


RECIPE_FILES = (
    "Dockerfile",
    "dependency-preflight.sh",
    "harbor-sudo",
    "service-runner.sh",
)


def normalized_patch_hash(patch_text: str) -> str:
    """Hash unified diff body stripping git commit/index header lines to catch rebase/force-push clones."""
    lines = [
        ln.rstrip()
        for ln in (patch_text or "").splitlines()
        if ln.strip() and not ln.startswith(("diff --git ", "index ", "--- ", "+++ ", "@@ "))
    ]
    if not lines:
        return ""
    return hashlib.sha256("\n".join(lines).encode("utf-8", errors="replace")).hexdigest()


def patch_diff_lineset(patch_text: str) -> frozenset[str]:
    """Extract normalized +/- changed lines (>3 chars) for fuzzy rebase+amend Jaccard dedup."""
    return frozenset(
        ln.strip()
        for ln in (patch_text or "").splitlines()
        if ((ln.startswith("+") and not ln.startswith("+++")) or (ln.startswith("-") and not ln.startswith("---")))
        and len(ln.strip()) > 3
    )


def is_fuzzy_duplicate_patch(lines_a: frozenset[str], lines_b: frozenset[str], threshold: float = 0.70) -> bool:
    if len(lines_a) < 8 or len(lines_b) < 8:
        return False
    union_n = len(lines_a | lines_b)
    return union_n > 0 and (len(lines_a & lines_b) / union_n) >= threshold


def is_single_job_non_sidecar_task(task_dir: Path) -> bool:
    """Return True if a built GHA Harbor task only runs <=1 workflow and <=1 job without service containers."""
    vspec_p = task_dir / "tests" / "verify_spec.json"
    plan_p = task_dir / "workflow-plan.json"
    lock_p = task_dir / "environment.lock.json"
    vspec = json.loads(vspec_p.read_bytes()) if vspec_p.is_file() else {}
    lock = json.loads(lock_p.read_bytes()) if lock_p.is_file() else {}
    is_gha = bool(vspec) or lock.get("engine") == "gha-runner" or task_dir.name.endswith("-gha")
    if not is_gha:
        return False
    plan = json.loads(plan_p.read_bytes()) if plan_p.is_file() else []
    plan_list = [j for j in plan if isinstance(j, dict)] if isinstance(plan, list) else []
    raw_wfs = vspec.get("workflows") or vspec.get("gha_workflows") or lock.get("workflows") or ()
    wfs_cnt = max(
        len(set(raw_wfs)) if isinstance(raw_wfs, (list, tuple)) else 0,
        len({j.get("path") for j in plan_list if j.get("path")}),
    )
    jobs_map = vspec.get("jobs") or vspec.get("gha_jobs") or {}
    if isinstance(jobs_map, dict):
        vspec_jobs = sum(len(v) for v in jobs_map.values() if isinstance(v, list))
    elif isinstance(jobs_map, list):
        vspec_jobs = len(jobs_map)
    else:
        vspec_jobs = 0
    jobs_cnt = max(len(plan_list), vspec_jobs)
    has_svcs = (
        bool(vspec.get("service_images"))
        or bool(vspec.get("service_image_overrides"))
        or any(bool(j.get("services")) for j in plan_list)
    )
    if (bool(vspec) or bool(plan_list)) and wfs_cnt < 2 and jobs_cnt < 2 and not has_svcs:
        # Engine B stores YAML job keys in `verify_spec.json` (`{"test-python.yml": ["test-python"]}`),
        # where 1 YAML job key may expand to >=2 matrix shards (e.g. polars 7-Python matrix) or define `services:`.
        mp = vspec.get("matrix_pin")
        if isinstance(mp, dict) and any(isinstance(v, list) and len(v) >= 2 for v in mp.values()):
            jobs_cnt = max(jobs_cnt, 2)
        scope_p_raw = ((lock.get("coverage") or {}).get("scope_file") or "").strip()
        if jobs_cnt < 2 and not has_svcs and scope_p_raw and Path(scope_p_raw).is_file():
            try:
                sdoc = json.loads(Path(scope_p_raw).read_bytes())
                wrong_wfs = (sdoc.get("workflows") or {}).get("wrong") or {}
                kept_wf_names = {Path(w).name for w in (raw_wfs if isinstance(raw_wfs, (list, tuple)) else ())}
                expanded = 0
                for wf_rel, wf_info in wrong_wfs.items():
                    wf_bn = Path(wf_rel).name
                    if kept_wf_names and wf_bn not in kept_wf_names:
                        continue
                    kept_jkeys = set(jobs_map.get(wf_bn) or ()) if isinstance(jobs_map, dict) else set()
                    for jk, jinfo in ((wf_info or {}).get("jobs") or {}).items():
                        if kept_jkeys and jk not in kept_jkeys:
                            continue
                        if not isinstance(jinfo, dict):
                            continue
                        if jinfo.get("services"):
                            has_svcs = True
                        mat = [
                            m for m in (jinfo.get("matrix") or ())
                            if isinstance(m, dict) and m.get("disposition") != "exclude"
                        ]
                        expanded += max(1, len(mat))
                jobs_cnt = max(jobs_cnt, expanded)
            except Exception:
                pass
    return (bool(vspec) or bool(plan_list)) and wfs_cnt < 2 and jobs_cnt < 2 and not has_svcs


def _is_real_ci_accepted(state_dir: Path, doc: dict[str, Any], task_dir: Path) -> bool:
    """Confirm the accepted task came from a real upstream GitHub Actions failure (never Tier-2 backport)."""
    src_type = str(doc.get("source_type") or "")
    if src_type.startswith("pr_"):
        return False
    repo = str(doc.get("repository") or "")
    right = str(doc.get("right") or "")
    pairs_repo_dir = state_dir / "harvest" / "pairs" / repo.replace("/", "__")
    if pairs_repo_dir.is_dir() and right:
        saw_any = False
        saw_real = False
        for cpath in pairs_repo_dir.glob("*/candidate.json"):
            try:
                cd = json.loads(cpath.read_bytes())
            except Exception:
                continue
            if cd.get("right") == right:
                saw_any = True
                if not str(cd.get("source_type") or "").startswith("pr_"):
                    saw_real = True
        if saw_any and not saw_real:
            return False
    ck_path = task_dir / "stage2-checklist.json"
    if ck_path.is_file():
        try:
            ck = json.loads(ck_path.read_bytes())
            if str(ck.get("source_type") or "").startswith("pr_"):
                return False
        except Exception:
            pass
    return True


def _copy_base_recipe(state_dir: Path, doc: dict[str, Any], dst_task: Path) -> None:
    repo = str(doc.get("repository") or "")
    wrong = str(doc.get("wrong") or "")
    right = str(doc.get("right") or "")
    if not (repo and wrong and right):
        return
    base_b = state_dir / "harbor-intake" / "builds" / repo.replace("/", "__") / f"{wrong}..{right}"
    ctx = None
    for cand in (base_b / "package" / "context", base_b / "workflow-build" / "gha-context", base_b / "workflow-build" / "context"):
        if cand.is_dir():
            ctx = cand
            break
    if ctx is None:
        return
    recipe_dir = dst_task / "environment" / "base_recipe"
    recipe_dir.mkdir(parents=True, exist_ok=True)
    for item in ctx.iterdir():
        if not item.is_file():
            continue
        if item.name in RECIPE_FILES or item.name in ("cgroup-nproc", "harbor-cgroup-cpus.cjs") or re.fullmatch(r"(?:warm-[a-z]+\.sh|service-\d+\.env)", item.name):
            shutil.copy2(item, recipe_dir / item.name)


def _scrub_host_paths_in_lock(dst_task: Path) -> None:
    lock_path = dst_task / "environment.lock.json"
    if not lock_path.is_file():
        return
    try:
        lock = json.loads(lock_path.read_bytes())
    except Exception:
        return
    changed = False
    for key in ("developer_task",):
        if key in lock:
            lock.pop(key, None)
            changed = True
    cov = lock.get("coverage")
    if isinstance(cov, dict) and "scope_file" in cov:
        cov.pop("scope_file", None)
        changed = True
    if changed:
        lock_path.write_text(json.dumps(lock, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def _lookup_harvest_meta(state_dir: Path | None, repo: str, right: str) -> dict[str, Any]:
    out: dict[str, Any] = {}
    if not state_dir or not repo or not right:
        return out
    acc_dir = state_dir / "harbor-intake" / core.CAMPAIGN_NAME / "accepted" / repo.replace("/", "__")
    acc_file = acc_dir / f"{right}.json"
    if acc_file.is_file():
        try:
            ad = json.loads(acc_file.read_bytes())
            if ad.get("wrong"):
                out["wrong"] = str(ad["wrong"])
            if ad.get("right"):
                out["right"] = str(ad["right"])
        except Exception:
            pass
    pdir = state_dir / "harvest" / "pairs" / repo.replace("/", "__")
    if pdir.is_dir():
        for c in pdir.glob("*/candidate.json"):
            try:
                cd = json.loads(c.read_bytes())
            except Exception:
                continue
            if cd.get("right") == right:
                if cd.get("wrong"):
                    out.setdefault("wrong", str(cd["wrong"]))
                out["streak"] = max(int(out.get("streak", 1)), int(cd.get("fail_streak", 1) or 1))
                out["num_commits"] = max(int(out.get("num_commits", 1)), int(cd.get("num_commits", 1) or 1))
                wfs = cd.get("workflows") or []
                if wfs and wfs[0].get("wrong_run"):
                    out.setdefault("fail_run", str(wfs[0]["wrong_run"]))
                break
    return out


def _extract_task_row(task_dir: Path, *, state_dir: Path | None = None, prior_rows: dict[str, dict[str, str]] | None = None) -> dict[str, Any]:
    slug = task_dir.name
    lock = json.loads((task_dir / "environment.lock.json").read_bytes()) if (task_dir / "environment.lock.json").is_file() else {}
    plan = json.loads((task_dir / "workflow-plan.json").read_bytes()) if (task_dir / "workflow-plan.json").is_file() else []
    ck = json.loads((task_dir / "stage2-checklist.json").read_bytes()) if (task_dir / "stage2-checklist.json").is_file() else {}
    ws = json.loads((task_dir / "workflow-scope.json").read_bytes()) if (task_dir / "workflow-scope.json").is_file() else {}
    repo = str(lock.get("repository") or "")
    wrong = str(lock.get("wrong") or "")
    right = str(lock.get("right") or "")
    for pair_src in (ck.get("pair"), ws.get("pair")):
        pair_str = str(pair_src or "")
        if "@" in pair_str:
            r_part, rng = pair_str.split("@", 1)
            repo = repo or r_part
            if ".." in rng:
                w_part, rt_part = rng.split("..", 1)
                wrong = wrong or w_part
                right = right or rt_part
    if state_dir and (not repo or not right or not wrong):
        acc_dir = state_dir / "harbor-intake" / core.CAMPAIGN_NAME / "accepted"
        if acc_dir.is_dir():
            for p in acc_dir.glob("*/*.json"):
                try:
                    ad = json.loads(p.read_bytes())
                except Exception:
                    continue
                if Path(str(ad.get("task") or "")).name == slug:
                    repo = str(ad.get("repository") or "")
                    wrong = wrong or str(ad.get("wrong") or "")
                    right = right or str(ad.get("right") or "")
                    break
    hmeta = _lookup_harvest_meta(state_dir, repo, right)
    wrong = wrong or hmeta.get("wrong", "")
    right = right or hmeta.get("right", "")
    fail_run = hmeta.get("fail_run", "")
    streak = int(hmeta.get("streak", 1) or 1)
    num_commits = int(hmeta.get("num_commits", 1) or 1)
    prior = (prior_rows or {}).get(slug) or {}
    if not fail_run and prior.get("fail_run"):
        fail_run = prior["fail_run"]
    if not wrong and prior.get("wrong"):
        wrong = prior["wrong"]
    if not right and prior.get("right"):
        right = prior["right"]

    tools = sorted({
        f"{t.capitalize()} {v}" if v else t.capitalize()
        for job in (plan if isinstance(plan, list) else [])
        for t, v in (job.get("tools") or {}).items()
        if t != "system"
    })
    svcs = sorted({
        str(s.get("image") or s.get("kind"))
        for job in (plan if isinstance(plan, list) else [])
        for s in (job.get("services") or ())
    })
    vspec = json.loads((task_dir / "tests" / "verify_spec.json").read_bytes()) if (task_dir / "tests" / "verify_spec.json").is_file() else {}
    wfs_cnt = (
        len({j.get("path") for j in (plan if isinstance(plan, list) else []) if j.get("path")})
        or len(vspec.get("workflows") or ())
        or len(lock.get("workflows") or ())
    )
    jobs_cnt = len(plan) if (isinstance(plan, list) and plan) else sum(len(v) for v in (vspec.get("jobs") or {}).values())
    topo_parts = []
    if tools:
        topo_parts.append(" + ".join(tools))
    elif vspec:
        topo_parts.append("Runner.Client (Separate-Verifier)")
    else:
        topo_parts.append("Linux Offline CI")
    if svcs:
        topo_parts.append("**" + " + ".join(svcs) + "**")
    if wfs_cnt >= 2:
        topo_parts.append(f"**{wfs_cnt} Workflows / {jobs_cnt} Jobs**")
    elif jobs_cnt >= 2:
        topo_parts.append(f"{jobs_cnt} Jobs")

    patch_path = task_dir / "solution" / "reference.patch"
    files_cnt = 0
    eff_lines = 0
    if patch_path.is_file():
        ptxt = patch_path.read_text(encoding="utf-8", errors="replace")
        summary = core.substantive_patch_summary(ptxt)
        raw_files = [ln.partition(" b/")[2].strip() for ln in ptxt.splitlines() if ln.startswith("diff --git ")]
        files_cnt = max(len(summary), len(set(raw_files)))
        eff_lines = core.effective_lines(summary)
    return {
        "slug": slug,
        "repo": repo or slug,
        "topology": " + ".join(topo_parts),
        "wrong": wrong,
        "right": right,
        "fail_run": fail_run,
        "streak": streak,
        "num_commits": num_commits,
        "files": files_cnt,
        "eff_lines": eff_lines,
        "jobs": jobs_cnt,
        "wfs": wfs_cnt,
    }


def _parse_prior_catalog_links(catalog_path: Path) -> dict[str, dict[str, str]]:
    prior: dict[str, dict[str, str]] = {}
    if not catalog_path.is_file():
        return prior
    for ln in catalog_path.read_text(encoding="utf-8", errors="replace").splitlines():
        if not ln.startswith("|"):
            continue
        m_slug = re.search(r"\|\s*\d+\s*\|\s*`([^`]+)`\s*\|", ln)
        if not m_slug:
            continue
        slug = m_slug.group(1)
        entry: dict[str, str] = {}
        m_run = re.search(r"\[Fail Run\]\((https://github\.com/[^)]+/actions/runs/\d+)\)", ln)
        if m_run:
            entry["fail_run"] = m_run.group(1)
        m_cmp = re.search(r"\[Compare\]\(https://github\.com/[^)]+/compare/([0-9a-f]+)\.\.\.([0-9a-f]+)\)", ln)
        if m_cmp:
            entry["wrong"] = m_cmp.group(1)
            entry["right"] = m_cmp.group(2)
        if entry:
            prior[slug] = entry
    return prior


def _format_catalog_table_rows(rows: list[dict[str, Any]]) -> list[str]:
    table = [
        "| # | Task Slug | 仓库 & 架构拓扑 | 失败 → 修复范围 | GitHub Actions 失败 Run & Compare | QA (`nop`/`oracle`/`developer`) |",
        "|---|---|---|---|---|---|",
    ]
    for idx, r in enumerate(rows, 1):
        repo_cell = f"`{r['repo']}`<br>{r['topology']}"
        scope_parts = []
        if r["num_commits"] >= 2:
            scope_parts.append(f"{r['num_commits']} commits")
        if r["files"] > 0:
            scope_parts.append(f"{r['files']} files")
        if r["eff_lines"] > 0:
            scope_parts.append(f"{r['eff_lines']}L")
        scope_text = "**" + " / ".join(scope_parts) + "**" if scope_parts else "—"
        if r["streak"] >= 2:
            scope_text += f"（`streak={r['streak']}`）"
        links = []
        if r["fail_run"]:
            links.append(f"[Fail Run]({r['fail_run']})")
        if r["wrong"] and r["right"] and "/" in r["repo"]:
            links.append(f"[Compare](https://github.com/{r['repo']}/compare/{r['wrong'][:12]}...{r['right'][:12]})")
        elif r["right"] and "/" in r["repo"]:
            links.append(f"[Commit](https://github.com/{r['repo']}/commit/{r['right'][:12]})")
        link_cell = " · ".join(links) if links else "—"
        table.append(f"| {idx} | `{r['slug']}` | {repo_cell} | {scope_text} | {link_cell} | `0.0` / `1.0` / `1.0` |")
    return table


def regenerate_catalog(repo_dir: Path, *, state_dir: Path | None = None) -> tuple[int, int]:
    """Regenerate docs/BENCHMARK_CATALOG.md and README.md task table in the clean 6-column catalog format."""
    tasks_dir = repo_dir / "harbor_tasks"
    catalog_path = repo_dir / "docs" / "BENCHMARK_CATALOG.md"
    prior_links = _parse_prior_catalog_links(catalog_path)
    task_dirs = sorted(p for p in tasks_dir.iterdir() if p.is_dir() and not p.name.startswith(".")) if tasks_dir.is_dir() else []
    rows = [_extract_task_row(td, state_dir=state_dir, prior_rows=prior_links) for td in task_dirs]
    repos = {r["repo"].casefold() for r in rows}
    table_lines = _format_catalog_table_rows(rows)

    lines = [
        "# CrossWorkFlowCI-Factory Pure-Linux Harbor Benchmark Catalog",
        "",
        "> 存储路径：`harbor_tasks/`",
        '> 统一规范：Harbor `0.27.0`（`schema_version = "1.4"`）、**100% 真实 GitHub Actions CI 错误**（零构造题）、**零剧透 `instruction.md`**、**完整未删减原始 GHA 失败日志**（只读 `/ci_context/logs/`）、剥离 git history（`orphan baseline`）、**支持内核级 `[agent] network_mode = "allowlist"`**（配合 `scripts/egress_bridge_override.yaml`）、**`[verifier] network_mode = "no-network"`**、全部通过 `cwci lint-tasks` 与 **`nop=0.0` / `oracle=1.0` / `developer=1.0`** 三端 QA 门禁。',
        "",
        "---",
        "",
        f"## 高难纯 Linux CI/CD 题目清单（{len(rows)} 题 / {len(repos)} 仓库 · 多容器 / 级联多提交 / 多 Workflow 回归）",
        "",
        *table_lines,
    ]
    catalog_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    readme_path = repo_dir / "README.md"
    if readme_path.is_file():
        txt = readme_path.read_text(encoding="utf-8")
        txt = re.sub(
            r"\*\*\d+ QA-Verified Real GitHub Actions CI Tasks\*\*",
            f"**{len(rows)} QA-Verified Real GitHub Actions CI Tasks**",
            txt,
        )
        txt = re.sub(
            r"across \*\*\d+\*\* public repositories",
            f"across **{len(repos)}** public repositories",
            txt,
        )
        txt = re.sub(
            r"# \d+ QA-verified pure real-CI offline Harbor 1\.4 tasks",
            f"# {len(rows)} QA-verified pure real-CI offline Harbor 1.4 tasks",
            txt,
        )
        overview_block = "\n".join([
            f"## Benchmark Tasks Overview ({len(rows)} Real CI Tasks Across {len(repos)} Repositories)",
            "",
            f"- **Real Upstream GitHub Actions CI Failures (`new_upstream_actions`)**: `{len(rows)}` tasks (all synthetic/constructed Tier-2 backport tasks removed; collection continues strictly on real CI episodes)",
            "",
            "See [`docs/BENCHMARK_CATALOG.md`](docs/BENCHMARK_CATALOG.md) for the full catalog:",
            "",
            *table_lines,
            "",
        ])
        if "## Benchmark Tasks Overview" in txt:
            txt = txt[:txt.index("## Benchmark Tasks Overview")] + overview_block
        readme_path.write_text(txt, encoding="utf-8")
    return len(rows), len(repos)


def publish_once(
    state_dir: Path,
    repo_dir: Path,
    *,
    push: bool = True,
    branch: str = "main",
) -> list[str]:
    """Export any newly accepted real-CI tasks from state_dir into repo_dir/harbor_tasks and push immediately."""
    state_dir = Path(state_dir)
    repo_dir = Path(repo_dir)
    accepted_dir = state_dir / "harbor-intake" / core.CAMPAIGN_NAME / "accepted"
    if not accepted_dir.is_dir():
        return []

    lock_path = state_dir / "harbor-intake" / "publish.lock"
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    published: list[str] = []

    with lock_path.open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        tasks_out = repo_dir / "harbor_tasks"
        tasks_out.mkdir(parents=True, exist_ok=True)
        existing_pairs: set[tuple[str, str, str]] = set()
        existing_repo_endpoints: set[tuple[str, str]] = set()
        existing_repo_patch_hashes: set[tuple[str, str]] = set()
        existing_repo_linesets: dict[str, list[frozenset[str]]] = {}
        for lk_p in tasks_out.glob("*/environment.lock.json"):
            try:
                lk = json.loads(lk_p.read_bytes())
                r_cf = str(lk.get("repository") or "").casefold()
                w12 = str(lk.get("fault") or "")[:12]
                ri12 = str(lk.get("repair") or "")[:12]
                existing_pairs.add((r_cf, w12, ri12))
                if r_cf and len(w12) >= 8:
                    existing_repo_endpoints.add((r_cf, w12[:8]))
                if r_cf and len(ri12) >= 8:
                    existing_repo_endpoints.add((r_cf, ri12[:8]))
                p_ref = lk_p.parent / "solution" / "reference.patch"
                if r_cf and p_ref.is_file():
                    ptxt = p_ref.read_text(encoding="utf-8", errors="replace")
                    ph = normalized_patch_hash(ptxt)
                    if ph:
                        existing_repo_patch_hashes.add((r_cf, ph))
                    pls = patch_diff_lineset(ptxt)
                    if pls:
                        existing_repo_linesets.setdefault(r_cf, []).append(pls)
            except Exception:
                continue
        policy_path = state_dir / "harbor-intake" / "policy.json"
        policy = json.loads(policy_path.read_bytes()) if policy_path.exists() else {}
        repo_cap = int(policy.get("max_accepted_per_repo") or 0)
        newly_added: list[tuple[str, str]] = []

        for acc_json in sorted(accepted_dir.glob("*/*.json")):
            try:
                doc = json.loads(acc_json.read_bytes())
            except Exception:
                continue
            src_task = Path(str(doc.get("task") or ""))
            if not src_task.is_dir():
                continue
            slug = src_task.name
            dst_task = tasks_out / slug
            if dst_task.exists():
                continue
            if os.environ.get("CWCI_BLOCK_SINGLE_REQUIRED_JOB", "0") == "1" and is_single_job_non_sidecar_task(src_task):
                logging.info("Skipping banned single-job non-sidecar task %s", slug)
                continue
            pair_sig = (
                str(doc.get("repository") or "").casefold(),
                str(doc.get("wrong") or "")[:12],
                str(doc.get("right") or "")[:12],
            )
            if pair_sig[0] and pair_sig in existing_pairs:
                logging.info("Skipping duplicate pair publish %s (%s)", slug, pair_sig[0])
                continue
            if pair_sig[0] and (
                (len(pair_sig[1]) >= 8 and (pair_sig[0], pair_sig[1][:8]) in existing_repo_endpoints)
                or (len(pair_sig[2]) >= 8 and (pair_sig[0], pair_sig[2][:8]) in existing_repo_endpoints)
            ):
                logging.info("Skipping same-PR shared fault/repair endpoint duplicate publish %s (%s)", slug, pair_sig[0])
                continue
            src_patch_file = src_task / "solution" / "reference.patch"
            src_patch_hash = ""
            src_patch_ls: frozenset[str] = frozenset()
            if pair_sig[0] and src_patch_file.is_file():
                src_ptxt = src_patch_file.read_text(encoding="utf-8", errors="replace")
                src_patch_hash = normalized_patch_hash(src_ptxt)
                src_patch_ls = patch_diff_lineset(src_ptxt)
                if src_patch_hash and (pair_sig[0], src_patch_hash) in existing_repo_patch_hashes:
                    logging.info("Skipping rebase/force-push duplicate patch publish %s (%s)", slug, pair_sig[0])
                    continue
                if src_patch_ls and any(is_fuzzy_duplicate_patch(src_patch_ls, prev_ls) for prev_ls in existing_repo_linesets.get(pair_sig[0], ())):
                    logging.info("Skipping fuzzy rebase+amend duplicate patch publish %s (%s)", slug, pair_sig[0])
                    continue
            effective_repo_cap = hard_repo_max_accepted(pair_sig[0], policy) if repo_cap else 0
            if effective_repo_cap and sum(sig[0] == pair_sig[0] for sig in existing_pairs) >= effective_repo_cap:
                continue
            if policy.get("hard_source_gate"):
                from cwci.auditor import hard_funnel_v2_enabled, hard_source_gate
                patch_file = src_task / "solution/reference.patch"
                if not patch_file.is_file():
                    continue
                patch = patch_file.read_text(errors="replace")
                if not hard_source_gate(pair_sig[0], core.substantive_patch_summary(patch), patch,
                                        hard_funnel_v2=hard_funnel_v2_enabled(policy)):
                    logging.info("Skipping publish for %s due to hard source gate", slug)
                    continue
            if not _is_real_ci_accepted(state_dir, doc, src_task):
                logging.info("Skipping non-real-CI accepted task %s", slug)
                continue

            tmp_dst = tasks_out / f".staging-{slug}-{os.getpid()}"
            if tmp_dst.exists():
                shutil.rmtree(tmp_dst)
            try:
                shutil.copytree(src_task, tmp_dst)
                _copy_base_recipe(state_dir, doc, tmp_dst)
                _scrub_host_paths_in_lock(tmp_dst)
                errs, _warns = linter.lint_task(tmp_dst)
                if errs:
                    logging.warning("Skipping publish for %s due to lint errors: %s", slug, "; ".join(errs))
                    shutil.rmtree(tmp_dst, ignore_errors=True)
                    continue
                tmp_dst.rename(dst_task)
                existing_pairs.add(pair_sig)
                if pair_sig[0] and len(pair_sig[1]) >= 8:
                    existing_repo_endpoints.add((pair_sig[0], pair_sig[1][:8]))
                if pair_sig[0] and len(pair_sig[2]) >= 8:
                    existing_repo_endpoints.add((pair_sig[0], pair_sig[2][:8]))
                if pair_sig[0] and src_patch_hash:
                    existing_repo_patch_hashes.add((pair_sig[0], src_patch_hash))
                if pair_sig[0] and src_patch_ls:
                    existing_repo_linesets.setdefault(pair_sig[0], []).append(src_patch_ls)
                newly_added.append((slug, str(doc.get("repository") or "")))
            except Exception:
                shutil.rmtree(tmp_dst, ignore_errors=True)
                logging.exception("Failed staging accepted task %s", slug)

        if not newly_added:
            return []

        regenerate_catalog(repo_dir, state_dir=state_dir)
        paths_to_add = [f"harbor_tasks/{slug}" for slug, _ in newly_added] + [
            "docs/BENCHMARK_CATALOG.md",
            "README.md",
        ]
        subprocess.run(["git", "-C", str(repo_dir), "add", "--", *paths_to_add], check=True)
        # Ensure no Dockerfile ADD/COPY archive (e.g. source.tar) or test archive was silently ignored by .gitignore
        for slug, _ in newly_added:
            td = tasks_out / slug
            required_assets: list[str] = []
            for src in linter._dockerfile_local_sources(td / "environment" / "Dockerfile"):
                if not any(ch in src for ch in "*?[") and (td / "environment" / src).is_file():
                    required_assets.append(f"harbor_tasks/{slug}/environment/{src}")
            for rel in ("tests/official_tests.tar", "tests/protected-zone.tar", "tests/historical-tracked.z"):
                if (td / rel).is_file():
                    required_assets.append(f"harbor_tasks/{slug}/{rel}")
            if required_assets:
                subprocess.run(["git", "-C", str(repo_dir), "add", "-f", "--", *required_assets], check=True)
        diff_check = subprocess.run(["git", "-C", str(repo_dir), "diff", "--cached", "--quiet"])
        if diff_check.returncode == 0:
            return []

        if len(newly_added) == 1:
            slug, repo = newly_added[0]
            msg = f"Publish accepted real-CI Harbor task: {slug} ({repo})"
        else:
            repos_preview = ", ".join(sorted({r for _, r in newly_added})[:4])
            msg = f"Publish {len(newly_added)} accepted real-CI Harbor tasks ({repos_preview})"
        subprocess.run(["git", "-C", str(repo_dir), "commit", "-m", msg], check=True)
        if push:
            subprocess.run(["git", "-C", str(repo_dir), "pull", "--rebase", "--autostash", "origin", branch], check=True)
            subprocess.run(["git", "-C", str(repo_dir), "push", "origin", branch], check=True)
        published = [slug for slug, _ in newly_added]
        logging.info("Published %d real-CI task(s) to GitHub: %s", len(published), published)
    return published


def run_publisher(state_dir: Path, repo_dir: Path, *, follow: bool = False, interval: int = 30, push: bool = True) -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [publisher] %(levelname)s: %(message)s")
    while True:
        try:
            publish_once(state_dir, repo_dir, push=push)
        except Exception:
            logging.exception("Publish iteration failed; will retry")
        if not follow:
            return
        time.sleep(max(5, int(interval)))
