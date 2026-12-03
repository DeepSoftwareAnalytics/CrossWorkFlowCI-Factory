#!/usr/bin/env python3
"""Rebuild frozen `hardci-env:<hash>` Docker base images for packaged Harbor tasks."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import shutil
import subprocess
import tempfile


def build_task_base(task_dir: Path) -> None:
    lock = json.loads((task_dir / "environment.lock.json").read_text())
    recipe_dir = task_dir / "environment" / "base_recipe"
    if not (recipe_dir / "Dockerfile").is_file():
        raise FileNotFoundError(f"Missing environment/base_recipe/Dockerfile in {task_dir}")
    tag = lock["image_tag"]
    chk = subprocess.run(["docker", "image", "inspect", tag], capture_output=True)
    if chk.returncode == 0:
        print(f"[SKIP] {task_dir.name}: {tag} already exists")
        return

    repo = lock["repository"]
    repair_sha = lock["repair"]
    patch_file = (task_dir / "solution" / "reference.patch").resolve()

    with tempfile.TemporaryDirectory(prefix="hardci-rebuild-") as tmp:
        tmp_path = Path(tmp)
        git_dir = tmp_path / "src"
        ctx_dir = tmp_path / "context"
        shutil.copytree(recipe_dir, ctx_dir)
        for helper in ("cgroup-nproc", "harbor-cgroup-cpus.cjs"):
            hp = task_dir / "environment" / helper
            if hp.is_file() and not (ctx_dir / helper).exists():
                shutil.copy2(hp, ctx_dir / helper)

        git_dir.mkdir()
        subprocess.run(["git", "-C", str(git_dir), "init", "-q"], check=True)
        subprocess.run(
            ["git", "-C", str(git_dir), "fetch", "--no-tags", "--depth=1", f"https://github.com/{repo}.git", repair_sha],
            check=True,
        )
        subprocess.run(["git", "-C", str(git_dir), "checkout", "-q", "FETCH_HEAD"], check=True)
        with (ctx_dir / "repair.tar").open("wb") as out:
            subprocess.run(["git", "-C", str(git_dir), "archive", "HEAD"], stdout=out, check=True)

        subprocess.run(["git", "-C", str(git_dir), "apply", "-R", "--binary", str(patch_file)], check=True)
        subprocess.run(["git", "-C", str(git_dir), "add", "-A"], check=True)
        subprocess.run(
            ["git", "-C", str(git_dir), "-c", "user.name=hardci", "-c", "user.email=hardci@local", "commit", "-q", "-m", "fault"],
            check=True,
        )
        with (ctx_dir / "fault.tar").open("wb") as out:
            subprocess.run(["git", "-C", str(git_dir), "archive", "HEAD"], stdout=out, check=True)

        print(f"[BUILD] {task_dir.name} -> {tag}")
        subprocess.run(["docker", "build", "--progress=plain", "-t", tag, str(ctx_dir)], check=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("slugs", nargs="*", help="Task directory names under harbor_tasks/ (default: all)")
    parser.add_argument("--tasks-dir", type=Path, default=Path("harbor_tasks"))
    args = parser.parse_args()

    targets = [args.tasks_dir / s for s in args.slugs] if args.slugs else sorted(p for p in args.tasks_dir.iterdir() if p.is_dir())
    for t in targets:
        build_task_base(t)


if __name__ == "__main__":
    main()
