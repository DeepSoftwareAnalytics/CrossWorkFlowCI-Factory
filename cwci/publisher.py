"""Auto-publisher: exports newly accepted pure real-CI Harbor tasks, lints them, updates catalog, and pushes to GitHub."""
from __future__ import annotations

import fcntl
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


RECIPE_FILES = (
    "Dockerfile",
    "dependency-preflight.sh",
    "harbor-sudo",
    "service-runner.sh",
)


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
    ctx = state_dir / "harbor-intake" / "builds" / repo.replace("/", "__") / f"{wrong}..{right}" / "package" / "context"
    if not ctx.is_dir():
        return
    recipe_dir = dst_task / "environment" / "base_recipe"
    recipe_dir.mkdir(parents=True, exist_ok=True)
    for item in ctx.iterdir():
        if not item.is_file():
            continue
        if item.name in RECIPE_FILES or re.fullmatch(r"(?:warm-[a-z]+\.sh|service-\d+\.env)", item.name):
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


def _extract_task_row(task_dir: Path) -> dict[str, Any]:
    slug = task_dir.name
    lock = json.loads((task_dir / "environment.lock.json").read_bytes()) if (task_dir / "environment.lock.json").is_file() else {}
    plan = json.loads((task_dir / "workflow-plan.json").read_bytes()) if (task_dir / "workflow-plan.json").is_file() else []
    ck = json.loads((task_dir / "stage2-checklist.json").read_bytes()) if (task_dir / "stage2-checklist.json").is_file() else {}
    repo = str(lock.get("repository") or "")
    pair_str = str(ck.get("pair") or "")
    if not repo and "@" in pair_str:
        repo = pair_str.split("@", 1)[0]
    right = str(lock.get("right") or "")
    if not right and ".." in pair_str:
        right = pair_str.rsplit("..", 1)[1]
    tools = sorted({
        t for job in (plan if isinstance(plan, list) else [])
        for t in (job.get("tools") or {}).keys()
        if t != "system"
    })
    stack = ", ".join(tools) if tools else "linux"
    jobs_cnt = len(plan) if isinstance(plan, list) else 0
    patch_path = task_dir / "solution" / "reference.patch"
    files_cnt = 0
    eff_lines = 0
    if patch_path.is_file():
        ptxt = patch_path.read_text(encoding="utf-8", errors="replace")
        summary = core.substantive_patch_summary(ptxt)
        files_cnt = len(summary)
        eff_lines = core.effective_lines(summary)
    hops = int(((ck.get("checks") or {}).get("causal_review") or {}).get("chain_nodes") or 3)
    return {
        "slug": slug,
        "repo": repo or slug,
        "paradigm": "new_upstream_actions",
        "stack": stack,
        "jobs": jobs_cnt,
        "files": files_cnt,
        "eff_lines": eff_lines,
        "hops": hops,
        "right": right,
    }


def regenerate_catalog(repo_dir: Path) -> tuple[int, int]:
    """Regenerate docs/BENCHMARK_CATALOG.md and update counts in README.md from harbor_tasks/."""
    tasks_dir = repo_dir / "harbor_tasks"
    task_dirs = sorted(p for p in tasks_dir.iterdir() if p.is_dir() and not p.name.startswith(".")) if tasks_dir.is_dir() else []
    rows = [_extract_task_row(td) for td in task_dirs]
    repos = {r["repo"].casefold() for r in rows}

    lines = [
        f"# Benchmark Catalog ({len(rows)} QA-Verified Real GitHub Actions CI Tasks)",
        "",
        f"All **{len(rows)}** tasks in [`harbor_tasks/`](../harbor_tasks) come strictly from **real upstream GitHub Actions CI failure → developer fix → success episodes** (`new_upstream_actions`, zero synthetic/constructed PR backports) across **{len(repos)}** public repositories. Every task passed causal audit (`stage2-checklist.json`) plus offline 3-control Harbor verification (`nop == 0`, `oracle == 1`, `developer == 1`, exact normalized historical diagnostic match).",
        "",
        "| # | Task Slug | Repository | Paradigm | Stack | Jobs | Files | Eff. Lines | Causal Hops | Repair Commit |",
        "|---:|---|---|---|---|---:|---:|---:|---:|---|",
    ]
    for idx, r in enumerate(rows, 1):
        commit_col = f"[`{r['right'][:8]}`](https://github.com/{r['repo']}/commit/{r['right']})" if r["right"] else "—"
        files_col = str(r["files"]) if r["files"] else "—"
        lines.append(
            f"| {idx} | `{r['slug']}` | `{r['repo']}` | `{r['paradigm']}` | `{r['stack']}` | "
            f"{r['jobs']} | {files_col} | {r['eff_lines']} | {r['hops']} | {commit_col} |"
        )
    (repo_dir / "docs" / "BENCHMARK_CATALOG.md").write_text("\n".join(lines) + "\n", encoding="utf-8")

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
        txt = re.sub(
            r"## Benchmark Tasks Overview \(\d+ Real CI Tasks Across \d+ Repositories\)",
            f"## Benchmark Tasks Overview ({len(rows)} Real CI Tasks Across {len(repos)} Repositories)",
            txt,
        )
        txt = re.sub(
            r"- \*\*Real Upstream GitHub Actions CI Failures \(`new_upstream_actions`\)\*\*: `\d+` tasks",
            f"- **Real Upstream GitHub Actions CI Failures (`new_upstream_actions`)**: `{len(rows)}` tasks",
            txt,
        )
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
    accepted_dir = state_dir / "harbor-intake" / "campaign-100" / "accepted"
    if not accepted_dir.is_dir():
        return []

    lock_path = state_dir / "harbor-intake" / "publish.lock"
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    published: list[str] = []

    with lock_path.open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        tasks_out = repo_dir / "harbor_tasks"
        tasks_out.mkdir(parents=True, exist_ok=True)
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
                newly_added.append((slug, str(doc.get("repository") or "")))
            except Exception:
                shutil.rmtree(tmp_dst, ignore_errors=True)
                logging.exception("Failed staging accepted task %s", slug)

        if not newly_added:
            return []

        regenerate_catalog(repo_dir)
        paths_to_add = [f"harbor_tasks/{slug}" for slug, _ in newly_added] + [
            "docs/BENCHMARK_CATALOG.md",
            "README.md",
        ]
        subprocess.run(["git", "-C", str(repo_dir), "add", "--", *paths_to_add], check=True)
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
