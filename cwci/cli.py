"""Unified command-line entrypoint (`cwci <subcommand>` / `python3 -m cwci <subcommand>`)."""
from __future__ import annotations

import argparse
import fcntl
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile


def cmd_scan(args: argparse.Namespace) -> None:
    from cwci import miner

    if args.follow:
        miner.supervise(args.reset)
    elif args.reset is not None:
        if miner.release_pause(args.reset):
            miner.run_scanner()
    else:
        miner.run_scanner()


def cmd_index(args: argparse.Namespace) -> None:
    from cwci import miner

    if args.follow_scanned:
        miner.follow_scanned_repositories()
    else:
        if not args.prefilter_only:
            miner.build_history_index(include_live=args.include_live)
        miner.prefilter_history()


def cmd_intake(args: argparse.Namespace) -> None:
    import time
    from cwci import auditor, core

    store = core.ROOT / "harbor-intake"
    store.mkdir(parents=True, exist_ok=True)
    if args.record_review:
        entry = json.loads(args.record_review.read_bytes())
        auditor.record_review(entry, entry["review"])
    elif args.require_hard:
        ready = auditor.collect(publish=False)["build_ready"]
        if not any(auditor.pair_key(row) == args.require_hard for row in ready):
            raise SystemExit("Pair is outside the difficulty-approved build queue.")
        print(args.require_hard)
    elif args.reviewed_patch:
        print(json.dumps(auditor.repair_size(args.reviewed_patch)))
    else:
        with (store / "queue.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            while True:
                reviews = store / "difficulty-reviews.json"
                version = reviews.stat().st_mtime_ns if reviews.exists() else None
                auditor.collect()
                if not args.follow or auditor.campaign_target_reached(store):
                    break
                for _ in range(30):
                    time.sleep(1)
                    if auditor.campaign_target_reached(store):
                        break
                    current = reviews.stat().st_mtime_ns if reviews.exists() else None
                    if current != version:
                        break
                if auditor.campaign_target_reached(store):
                    break


def cmd_review_packets(args: argparse.Namespace) -> None:
    from cwci import auditor

    auditor.STORE.mkdir(parents=True, exist_ok=True)
    with (auditor.STORE / "review-worker.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        auditor.run_review_queue(args.follow)


def cmd_difficulty(args: argparse.Namespace) -> None:
    from cwci import auditor

    auditor.STORE.mkdir(parents=True, exist_ok=True)
    with (auditor.STORE / "difficulty-worker.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        auditor.run_difficulty_worker(args.follow)


def cmd_semantic(args: argparse.Namespace) -> None:
    from cwci import auditor

    auditor.STORE.mkdir(parents=True, exist_ok=True)
    with (auditor.STORE / "semantic-worker.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        auditor.run_semantic_queue(args.follow, args.workers)


def cmd_model_build(args: argparse.Namespace) -> None:
    from cwci import auditor, runtimes

    auditor.STORE.mkdir(parents=True, exist_ok=True)
    with (auditor.STORE / "model-build-worker.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        runtimes.run_model_build(args.follow)


def cmd_image_build(args: argparse.Namespace) -> None:
    from cwci import auditor, packager
    import re as _re

    auditor.STORE.mkdir(parents=True, exist_ok=True)
    lane = _re.sub(r"[^a-zA-Z0-9_-]", "", str(getattr(args, "lane", "") or "")).strip("_-")
    if getattr(args, "boost", False):
        lock_name = f"image-worker-boost-{lane}.lock" if lane else "image-worker-boost.lock"
    else:
        lock_name = f"image-worker-{lane}.lock" if lane else "image-worker.lock"
    with (auditor.STORE / lock_name).open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        packager.run_image_queue(
            args.follow,
            workers_override=getattr(args, "workers", 0) or None,
            boost=bool(getattr(args, "boost", False)),
            lane=lane,
        )


def cmd_image_build_one(_args: argparse.Namespace) -> None:
    import time
    import yaml
    from cwci import auditor, packager

    row = json.load(sys.stdin)
    if auditor.is_pair_published_in_harbor_tasks(row):
        return
    dest = auditor.directory(row, "builds")
    st_file = dest / "workflow-build" / "status.json"
    if not st_file.is_file():
        has_local_ready = (
            (dest / "source.git").is_dir()
            and (dest / "wrong").is_dir()
            and (dest / "right").is_dir()
        )
        pol_p = auditor.STORE / "policy.json"
        pol = auditor.read(pol_p) if pol_p.is_file() else {}
        if not has_local_ready and not auditor.pair_in_runtime_shard(row, pol):
            return
    dest.mkdir(parents=True, exist_ok=True)
    with (dest / "image-build.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return
        try:
            packager.build(row)
        except yaml.YAMLError as exc:
            st_file.parent.mkdir(parents=True, exist_ok=True)
            auditor.save(
                st_file,
                {
                    "pair": auditor.pair_key(row),
                    "state": "filtered_out",
                    "gha_prefiltered_v6": True,
                    "reason": f"invalid_workflow_yaml: {str(exc)[:240]}",
                    "finished": time.time(),
                    "updated": time.time(),
                },
            )


def cmd_eval(args: argparse.Namespace) -> None:
    from cwci import auditor, packager

    if not args.harbor:
        raise SystemExit("Set HARDCI_HARBOR_BIN or install `harbor` on PATH.")
    auditor.STORE.mkdir(parents=True, exist_ok=True)
    with (auditor.STORE / "evaluation-worker.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        packager.run_eval_queue(args.harbor, args.follow, args.workers)


def cmd_backport(args: argparse.Namespace) -> None:
    from cwci import backport

    backport.BACKPORT_STORE.mkdir(parents=True, exist_ok=True)
    with (backport.BACKPORT_STORE / "worker.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        backport.run(args.follow, max(1, min(16, args.workers)))


def cmd_gc(args: argparse.Namespace) -> None:
    from cwci import gc

    sys.argv = ["cwci-gc", "--state-dir", args.state_dir, "--interval", str(args.interval)]
    if args.follow:
        sys.argv.append("--follow")
    if args.dry_run:
        sys.argv.append("--dry-run")
    gc.main()


def cmd_notify(args: argparse.Namespace) -> None:
    from cwci import core

    core.NOTIFY_STATE.mkdir(parents=True, exist_ok=True)
    with (core.NOTIFY_STATE / "watch.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        core.watch_accepted_session(args.session)


def cmd_build_task_images(args: argparse.Namespace) -> None:
    targets = [args.tasks_dir / s for s in args.slugs] if args.slugs else sorted(p for p in args.tasks_dir.iterdir() if p.is_dir())
    for task_dir in targets:
        lock = json.loads((task_dir / "environment.lock.json").read_text())
        recipe_dir = task_dir / "environment" / "base_recipe"
        tag = lock["image_tag"]
        if subprocess.run(["docker", "image", "inspect", tag], capture_output=True).returncode == 0:
            print(f"[SKIP] {task_dir.name}: {tag} already exists")
            continue
        repo, repair_sha = lock["repository"], lock["repair"]
        patch_file = (task_dir / "solution" / "reference.patch").resolve()
        with tempfile.TemporaryDirectory(prefix="cwci-rebuild-") as tmp:
            tmp_path = Path(tmp)
            git_dir, ctx_dir = tmp_path / "src", tmp_path / "context"
            shutil.copytree(recipe_dir, ctx_dir)
            for helper in ("cgroup-nproc", "harbor-cgroup-cpus.cjs"):
                hp = task_dir / "environment" / helper
                if hp.is_file() and not (ctx_dir / helper).exists():
                    shutil.copy2(hp, ctx_dir / helper)
            git_dir.mkdir()
            subprocess.run(["git", "-C", str(git_dir), "init", "-q"], check=True)
            subprocess.run(["git", "-C", str(git_dir), "fetch", "--no-tags", "--depth=1", f"https://github.com/{repo}.git", repair_sha], check=True)
            subprocess.run(["git", "-C", str(git_dir), "checkout", "-q", "FETCH_HEAD"], check=True)
            with (ctx_dir / "repair.tar").open("wb") as out:
                subprocess.run(["git", "-C", str(git_dir), "archive", "HEAD"], stdout=out, check=True)
            subprocess.run(["git", "-C", str(git_dir), "apply", "-R", "--binary", str(patch_file)], check=True)
            subprocess.run(["git", "-C", str(git_dir), "add", "-A"], check=True)
            subprocess.run(["git", "-C", str(git_dir), "-c", "user.name=cwci", "-c", "user.email=cwci@local", "commit", "-q", "-m", "fault"], check=True)
            with (ctx_dir / "fault.tar").open("wb") as out:
                subprocess.run(["git", "-C", str(git_dir), "archive", "HEAD"], stdout=out, check=True)
            subprocess.run(["docker", "build", "--progress=plain", "-t", tag, str(ctx_dir)], check=True)


def cmd_lint_tasks(args: argparse.Namespace) -> None:
    from cwci import linter

    report = linter.lint_tasks(args.path, strict=args.strict)
    if args.json:
        print(json.dumps(report, indent=2, ensure_ascii=False))
    else:
        for slug, item in report["results"].items():
            errs, warns = item["errors"], item["warnings"]
            status = "FAIL" if (errs or (args.strict and warns)) else ("WARN" if warns else "PASS")
            print(f"[{status}] {slug}: {len(errs)} error(s), {len(warns)} warning(s)")
            for e in errs:
                print(f"  ERROR: {e}")
            for w in warns:
                print(f"  WARN:  {w}")
        print(f"Summary: {report['tasks']} task(s) checked, {report['failed']} failed.")
    if not report["ok"]:
        raise SystemExit(1)


def cmd_publish_accepted(args: argparse.Namespace) -> None:
    from cwci import core, publisher

    state_dir = Path(args.state_dir) if args.state_dir else core.ROOT
    repo_dir = Path(args.repo_dir).resolve()
    publisher.run_publisher(
        state_dir,
        repo_dir,
        follow=args.follow,
        interval=args.interval,
        push=not args.no_push,
    )


def cmd_eval_prep(args: argparse.Namespace) -> None:
    from cwci import eval_modes

    argv = ["--tasks-dir", str(args.tasks_dir), "--out-dir", str(args.out_dir), "--mode", args.mode]
    if args.preserve_instruction:
        argv.append("--preserve-instruction")
    for jr in args.jobs_root or []:
        argv.extend(["--jobs-root", str(jr)])
    eval_modes.main(argv)


def cmd_eval_audit(args: argparse.Namespace) -> None:
    from cwci import eval_auditor

    argv = [str(args.job_dir)]
    if args.markdown:
        argv.append("--markdown")
    if args.out_json:
        argv.extend(["--out-json", str(args.out_json)])
    eval_auditor.main(argv)


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="cwci", description="CrossWorkFlowCI-Factory unified CLI")
    sub = p.add_subparsers(dest="command", required=True)

    s_scan = sub.add_parser("scan", help="Run real Tier-1 GitHub Actions scanner & quota supervisor")
    s_scan.add_argument("reset", type=int, nargs="?")
    s_scan.add_argument("--follow", action="store_true")
    s_scan.set_defaults(func=cmd_scan)

    s_idx = sub.add_parser("index", help="Index cached GitHub Actions run leads")
    s_idx.add_argument("--follow-scanned", action="store_true")
    s_idx.add_argument("--prefilter-only", action="store_true")
    s_idx.add_argument("--include-live", action="store_true")
    s_idx.set_defaults(func=cmd_index)

    s_in = sub.add_parser("intake", help="Route candidate pairs and enforce campaign target auto-stop")
    s_in.add_argument("--follow", action="store_true")
    s_in.add_argument("--reviewed-patch", type=Path)
    s_in.add_argument("--require-hard")
    s_in.add_argument("--record-review", type=Path)
    s_in.set_defaults(func=cmd_intake)

    s_rp = sub.add_parser("review-packets", help="Stage Git trees, workflow scopes, and review packets")
    s_rp.add_argument("--follow", action="store_true")
    s_rp.set_defaults(func=cmd_review_packets)

    s_df = sub.add_parser("difficulty", help="Run static multi-hop dependency pre-reviewer")
    s_df.add_argument("--follow", action="store_true")
    s_df.set_defaults(func=cmd_difficulty)

    s_sem = sub.add_parser("semantic", help="Run Codex citation-verified causal reviewer")
    s_sem.add_argument("--follow", action="store_true")
    s_sem.add_argument("--workers", type=int, default=int(os.environ.get("HARDCI_SEMANTIC_WORKERS", "6")))
    s_sem.set_defaults(func=cmd_semantic)

    s_mb = sub.add_parser("model-build", help="Propose source-bound workflow adapters for blocked builds")
    s_mb.add_argument("--follow", action="store_true")
    s_mb.set_defaults(func=cmd_model_build)

    s_ib = sub.add_parser("image-build", help="Compile workflows and build offline Docker environments")
    s_ib.add_argument("--follow", action="store_true")
    s_ib.add_argument("--boost", action="store_true", help="Run supplemental non-disruptive build slots")
    s_ib.add_argument("--lane", default="", help="Optional supplemental lane suffix for non-disruptive horizontal scaling")
    s_ib.add_argument("--workers", type=int, default=0)
    s_ib.set_defaults(func=cmd_image_build)

    s_ibo = sub.add_parser("image-build-one", help=argparse.SUPPRESS)
    s_ibo.set_defaults(func=cmd_image_build_one)

    s_ev = sub.add_parser("eval", help="Run 3-control Harbor verification (nop=0, oracle=1, developer=1)")
    s_ev.add_argument("--follow", action="store_true")
    s_ev.add_argument("--harbor", default=os.environ.get("HARDCI_HARBOR_BIN") or shutil.which("harbor"))
    s_ev.add_argument("--workers", type=int, default=int(os.environ.get("HARDCI_EVAL_WORKERS", "6")))
    s_ev.set_defaults(func=cmd_eval)

    s_bp = sub.add_parser("backport", help="Run optional Tier-2 6-gate PR backport constructor")
    s_bp.add_argument("--follow", action="store_true")
    s_bp.add_argument("--workers", type=int, default=int(os.environ.get("HARDCI_BACKPORT_WORKERS", "6")))
    s_bp.set_defaults(func=cmd_backport)

    s_gc = sub.add_parser("gc", help="Run low-CPU/IO container, git-fetch, and BuildKit GC daemon")
    s_gc.add_argument("--state-dir", default=os.environ.get("HARDCI_STATE_DIR", str(Path(__file__).resolve().parents[1] / "state")))
    s_gc.add_argument("--follow", "--daemon", dest="follow", action="store_true")
    s_gc.add_argument("--interval", type=int, default=90)
    s_gc.add_argument("--dry-run", action="store_true")
    s_gc.set_defaults(func=cmd_gc)

    s_nt = sub.add_parser("notify", help="Watch accepted tasks and notify a tmux session")
    s_nt.add_argument("session")
    s_nt.set_defaults(func=cmd_notify)

    s_bti = sub.add_parser("build-task-images", help="Rebuild frozen base images for packaged harbor_tasks")
    s_bti.add_argument("slugs", nargs="*")
    s_bti.add_argument("--tasks-dir", type=Path, default=Path("harbor_tasks"))
    s_bti.set_defaults(func=cmd_build_task_images)

    s_lt = sub.add_parser("lint-tasks", help="Run static compliance, zero-spoiler, and secret-hygiene lint on Harbor tasks")
    s_lt.add_argument("path", type=Path, nargs="?", default=Path("harbor_tasks"))
    s_lt.add_argument("--strict", action="store_true", help="Treat warnings as errors")
    s_lt.add_argument("--json", action="store_true", help="Output JSON report")
    s_lt.set_defaults(func=cmd_lint_tasks)

    s_pub = sub.add_parser("publish-accepted", help="Auto-export, lint, catalog, and git-push newly accepted real-CI tasks")
    s_pub.add_argument("--state-dir", default=os.environ.get("HARDCI_STATE_DIR"))
    s_pub.add_argument("--repo-dir", default=str(Path(__file__).resolve().parents[1]))
    s_pub.add_argument("--follow", action="store_true", help="Poll continuously and push each newly accepted task immediately")
    s_pub.add_argument("--interval", type=int, default=30, help="Polling interval in seconds")
    s_pub.add_argument("--no-push", action="store_true", help="Commit locally without pushing to origin")
    s_pub.set_defaults(func=cmd_publish_accepted)

    s_ep = sub.add_parser("eval-prep", help="Prepare 3-regime (nolog/wfonly/offline_log) Harbor task overlays")
    s_ep.add_argument("--tasks-dir", type=Path, default=Path("harbor_tasks"))
    s_ep.add_argument("--out-dir", type=Path, required=True)
    s_ep.add_argument("--mode", choices=("nolog", "wfonly", "offline_log"), default="nolog")
    s_ep.add_argument("--preserve-instruction", action="store_true")
    s_ep.add_argument("--jobs-root", action="append", default=[])
    s_ep.set_defaults(func=cmd_eval_prep)

    s_ea = sub.add_parser("eval-audit", help="Zero-pollution failure classifier and trajectory anti-cheat auditor")
    s_ea.add_argument("job_dir", type=Path)
    s_ea.add_argument("--markdown", action="store_true")
    s_ea.add_argument("--out-json", type=Path, default=None)
    s_ea.set_defaults(func=cmd_eval_audit)

    return p


def main(argv: list[str] | None = None) -> None:
    parser = build_parser()
    args = parser.parse_args(argv)
    args.func(args)


if __name__ == "__main__":
    main()
