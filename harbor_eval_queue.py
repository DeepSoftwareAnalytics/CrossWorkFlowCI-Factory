"""Run offline Harbor controls when a reviewed pair has a finished task package."""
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

from harbor_review_queue import STORE, read, directory
from harbor_intake import accepted_task_count, campaign_target_reached, pair_key
from harbor_matrix_images import publish_task
import harbor_admission
from harbor_admission import assess_side, finalize
from harbor_stage2_audit import MAX_VERIFIER_SEC, verifier_duration_seconds
from replay import save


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


def retryable(receipt):
    if not receipt.exists():
        return True
    r = read(receipt)
    return r.get("state") == "evaluation_error" and r.get("attempt", 1) < 3


def due(receipt):
    if not receipt.exists():
        return True
    r=read(receipt)
    return (r.get("state")=="evaluation_error" and r.get("attempt",1)<3
            and time.time()>=r.get("finished",0)+60*2**(r.get("attempt",1)-1))


def execute(task, agent, jobs, cli):
    jobs.mkdir(parents=True,exist_ok=True)
    with (jobs/(agent+".lock")).open("a") as lock:
        try:
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:
            return
        execute_locked(task,agent,jobs,cli)


def cleanup_trial_containers(jobs):
    """Remove any leftover stopped or leaked containers belonging to trial directories."""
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
    if not trial_names:
        return
    ps = subprocess.run(["docker", "ps", "-a", "--format", "{{.ID}}\t{{.Image}}\t{{.Names}}"],
                        capture_output=True, text=True)
    if ps.returncode:
        return
    stale = []
    for line in ps.stdout.splitlines():
        parts = line.split("\t")
        if len(parts) != 3:
            continue
        cid, img, name = parts
        lname = name.lower()
        if any(lname == t or lname.startswith(t + "-") or lname.startswith(t + "_") for t in trial_names):
            stale.append(cid)
    if stale:
        subprocess.run(["docker", "rm", "-f", *stale], capture_output=True)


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


def cleanup_orphaned_containers(active_keys, grace_sec=180):
    """Reap Harbor compose containers whose trials are no longer actively tracked."""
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
                if entry.stat().st_uid != os.getuid():
                    continue
                argv = os.fsdecode((entry / "cmdline").read_bytes()).split("\0")
            except OSError:
                continue
            if any(Path(a).name == "harbor" and argv[i + 1 : i + 2] == ["run"] for i, a in enumerate(argv[:4])):
                for idx, arg in enumerate(argv[:-1]):
                    if arg in ("-p", "--path") and argv[idx + 1]:
                        active_trials.add(Path(argv[idx + 1]).name.lower())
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
        if "__env-" not in lname:
            continue
        prefix = lname.split("__env-", 1)[0]
        if prefix in active_trials or any(prefix.startswith(t) for t in active_trials):
            continue
        is_stopped = status.lower().startswith(("exited", "dead", "created"))
        if is_stopped or _container_age_seconds(cid) >= grace_sec:
            orphans.append((cid, name))
    if orphans:
        subprocess.run(["docker", "rm", "-f", *[cid for cid, _ in orphans]], capture_output=True)
        subprocess.run(["docker", "network", "prune", "-f"], capture_output=True)
        logging.info("Reaped %d orphaned Harbor container(s): %s",
                     len(orphans), ", ".join(name for _, name in orphans[:6]))
    return [cid for cid, _ in orphans]


def archive_and_reclaim_image(cfg, image_id, is_accepted, in_use_ids):
    """When HARDCI_IMAGE_ARCHIVE_DIR is set, archive accepted images to disk and reclaim finished tags."""
    archive_root = os.environ.get("HARDCI_IMAGE_ARCHIVE_DIR")
    tag = cfg.get("image_tag")
    if not archive_root or not tag or not tag.startswith("hardci-env:"):
        return
    insp = subprocess.run(["docker", "image", "inspect", "--format", "{{.Id}}", tag],
                          capture_output=True, text=True)
    if insp.returncode:
        return
    if is_accepted:
        dest_dir = Path(archive_root)
        dest_dir.mkdir(parents=True, exist_ok=True)
        safe = tag.replace("/", "_").replace(":", "_")
        out = dest_dir / f"{safe}.tar.gz"
        if not out.is_file() or out.stat().st_size < 1024:
            tmp = dest_dir / f".{safe}.{os.getpid()}.tar.gz.tmp"
            compressor = "pigz -1" if shutil.which("pigz") else "gzip -1"
            cmd = f"docker save {tag} | {compressor} > {tmp}"
            res = subprocess.run(["bash", "-o", "pipefail", "-c", cmd], capture_output=True)
            if res.returncode == 0 and tmp.is_file() and tmp.stat().st_size >= 1024:
                tmp.replace(out)
            else:
                tmp.unlink(missing_ok=True)
                return
    if image_id not in in_use_ids:
        subprocess.run(["docker", "image", "rm", tag], capture_output=True)


def execute_locked(task, agent, jobs, cli):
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
    if not results:
        with (jobs / (agent + ".log")).open("a") as log:
            subprocess.run([cli, "run", "-p", str(task), "-a", "nop" if agent=="developer" else agent, "--jobs-dir", str(jobs),
                            "--job-name", agent], stdout=log, stderr=subprocess.STDOUT, check=False)
        cleanup_trial_containers(job)
        results = list(job.glob("*/result.json"))
    payload = {"agent": agent, "state": "evaluation_error", "finished": time.time(),"attempt": attempt}
    if len(results) == 1:
        trial = read(results[0])
        reward = (trial.get("verifier_result") or {}).get("rewards", {}).get("reward")
        ver_sec = verifier_duration_seconds(trial)
        payload.update(result=str(results[0]), reward=reward, exception=trial.get("exception_info"),
                       verifier_duration_sec=ver_sec)
        if ver_sec is not None and ver_sec > MAX_VERIFIER_SEC:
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
            if not any(Path(arg).name == "harbor" and argv[i+1:i+2] == ["run"]
                       for i,arg in enumerate(argv[:3])):
                continue
            jobs = Path(argv[argv.index("--jobs-dir") + 1])
            role = argv[argv.index("--job-name") + 1]
        except (OSError, ValueError, IndexError):
            continue
        if jobs.is_relative_to(campaign/"evidence") and role in {"nop", "oracle", "developer"}:
            live.add((jobs, role))
    return live


def run(cli, follow, workers=6):
    if not 1 <= workers <= 16:
        raise ValueError("Harbor evaluation workers must be between 1 and 16")
    campaign = STORE / "campaign-100"
    active = {}
    signatures = {}
    last_orphan_sweep = 0.0
    last_builder_prune = 0.0
    with ThreadPoolExecutor(max_workers=workers) as pool:
        while True:
            for key, future in list(active.items()):
                if future.done():
                    try:
                        future.result()
                    except Exception:
                        logging.exception("Harbor evaluation failed for %s", key)
                    del active[key]
            rows = read(STORE / "queue.json").get("build_ready", [])
            from harbor_repo_health import blocked_repos
            flaky_blocked = blocked_repos(STORE.parent)
            throttle = read(STORE / "throttle.json") if (STORE / "throttle.json").is_file() else {}
            effective_workers = max(1, min(workers, int(throttle.get("eval_workers", workers))))
            ready_tasks = {}
            for row in rows:
                if row["repository"].casefold() in flaky_blocked:
                    continue
                build = directory(row, "builds")
                receipt = build / "workflow-build/status.json"
                if not receipt.is_file():
                    continue
                image = read(receipt)
                if (image.get("state") == "image_ready" and image.get("pair") == pair_key(row)
                        and image.get("recipe") == "workflow-plan" and image.get("image")):
                    try:
                        published = publish_task(row, build, image, campaign)
                        if published:
                            ready_tasks[published] = image["image"]
                    except (KeyError, OSError, ValueError, subprocess.SubprocessError):
                        logging.exception("Unable to publish Harbor package for %s", image["pair"])
            inherited = running_controls(campaign) - active.keys()
            task_repo = {}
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
                if not all((task / p).is_file() for p in (
                        "instruction.md", "task.toml", "environment/Dockerfile", "tests/test.sh",
                        "solution/solve.sh", "solution/reference.patch")):
                    continue
                base = subprocess.run(["docker", "image", "inspect", "--format", "{{.Id}}",
                                       cfg["image_tag"]], capture_output=True, text=True)
                if base.returncode or base.stdout.strip() != cfg["image"]:
                    continue
                # Packages are frozen when published. Detect changes before reusing a receipt.
                stamp = tuple((p, p.stat().st_mtime_ns, p.stat().st_size)
                              for p in sorted(task.rglob("*")) if p.is_file())
                if task not in signatures or stamp != signatures[task][0]:
                    signatures[task] = stamp, package_key(task)
                jobs = campaign / "evidence" / task.name / "evaluations" / signatures[task][1]
                task_repo[jobs] = pair[0]
                plan = read(task / "workflow-plan.json") if (task / "workflow-plan.json").is_file() else []
                roles = ("nop", "oracle", "developer") if cfg.get("developer_task") else ("nop", "oracle")
                existing = [jobs / (role + ".json") for role in roles if (jobs / (role + ".json")).exists()]
                admission = jobs / "admission.json"
                if admission.exists():
                    adm_status = str(read(admission).get("status", ""))
                    policy_mtime = Path(harbor_admission.__file__).stat().st_mtime_ns
                    if ((adm_status == "historical_diagnostic_mismatch" and admission.stat().st_mtime_ns < policy_mtime)
                            or (adm_status.endswith("_execution_error") and any(retryable(p) for p in existing))):
                        admission.unlink(missing_ok=True)
                if cfg.get("developer_task") and existing and not any(retryable(p) for p in existing):
                    if not admission.exists() or max(p.stat().st_mtime_ns for p in existing) > admission.stat().st_mtime_ns:
                        finalize(task, jobs, cfg, campaign)
                    if admission.exists() and read(admission).get("status") != "evaluating":
                        reclaimable.append((cfg, cfg["image"], accepted.exists()))
                        continue
                # Two-stage gating: verify nop reproduces the historical failure before spending repair slots.
                nop_receipt = jobs / "nop.json"
                if due(nop_receipt):
                    next_roles = ("nop",)
                elif retryable(nop_receipt) or (jobs, "nop") in active or (jobs, "nop") in inherited or not nop_receipt.exists():
                    next_roles = ()
                else:
                    try:
                        nop_ok = assess_side("nop", 0, plan, jobs, cfg) == "ok"
                    except (OSError, KeyError, ValueError):
                        nop_ok = False
                    if not nop_ok:
                        if cfg.get("developer_task"):
                            finalize(task, jobs, cfg, campaign)
                        reclaimable.append((cfg, cfg["image"], accepted.exists()))
                        continue
                    next_roles = tuple(r for r in roles[1:] if due(jobs / (r + ".json")))
                in_use_ids.add(cfg["image"])
                for agent in next_roles:
                    key = (jobs, agent)
                    if key not in active and key not in inherited:
                        target = Path(cfg["developer_task"]) if agent == "developer" else task
                        candidates.append((pair[0], len(plan) or 999, task.name, key, target, agent, jobs))
            for rec_cfg, rec_id, rec_acc in reclaimable:
                archive_and_reclaim_image(rec_cfg, rec_id, rec_acc, in_use_ids)
            target_reached = campaign_target_reached(STORE)
            if target_reached:
                candidates.clear()
            now = time.time()
            if now - last_orphan_sweep >= 120:
                cleanup_orphaned_containers(set(active) | inherited | running_controls(campaign))
                last_orphan_sweep = now
            if os.environ.get("HARDCI_IMAGE_ARCHIVE_DIR") and now - last_builder_prune >= 180:
                subprocess.run(["docker", "builder", "prune", "-f", "--keep-storage", "4GB"],
                               capture_output=True)
                if not active and not inherited:
                    hb_imgs = subprocess.run(["docker", "images", "--format", "{{.Repository}}:{{.Tag}}"],
                                             capture_output=True, text=True)
                    if hb_imgs.returncode == 0:
                        hb_rm = [t for t in hb_imgs.stdout.splitlines() if t.startswith("hb__") or "__env-main:" in t]
                        if hb_rm:
                            subprocess.run(["docker", "image", "rm", "-f", *hb_rm], capture_output=True)
                last_builder_prune = now
            accepted_repos = {
                p.parent.name.replace("__", "/", 1).casefold()
                for p in (campaign / "accepted").glob("*/*.json")
            } if (campaign / "accepted").is_dir() else set()
            failed_repo_counts = {}
            for adm_p in (campaign / "evidence").glob("*/evaluations/*/admission.json") if (campaign / "evidence").is_dir() else ():
                try:
                    adm_d = read(adm_p)
                    if adm_d.get("status") != "accepted":
                        rk = str(adm_d.get("repository", "")).casefold()
                        failed_repo_counts[rk] = failed_repo_counts.get(rk, 0) + 1
                except Exception:
                    pass
            repo_load = {}
            for jobs_dir, _ in set(active) | inherited:
                repo = task_repo.get(jobs_dir)
                if not repo:
                    lock = campaign / "tasks" / jobs_dir.parents[1].name / "environment.lock.json"
                    repo = read(lock).get("repository", "") if lock.is_file() else ""
                if repo:
                    repo_load[repo] = repo_load.get(repo, 0) + 1
            while len(active) + len(inherited) < effective_workers and candidates:
                candidates.sort(key=lambda item: (
                    item[5] == "nop",
                    item[0].casefold() in accepted_repos,
                    repo_load.get(item[0], 0) > 0,
                    failed_repo_counts.get(item[0].casefold(), 0) >= 2,
                    item[1],
                    repo_load.get(item[0], 0),
                    item[2],
                ))
                chosen_idx = 0
                if any(c[5] != "nop" or repo_load.get(c[0], 0) < 2 for c in candidates):
                    for idx_c, cand in enumerate(candidates):
                        if cand[5] != "nop" or repo_load.get(cand[0], 0) < 2:
                            chosen_idx = idx_c
                            break
                repo, _, _, key, target, agent, jobs = candidates.pop(chosen_idx)
                active[key] = pool.submit(execute, target, agent, jobs, cli)
                repo_load[repo] = repo_load.get(repo, 0) + 1
            save(campaign/"evaluation-status.json", dict(updated=time.time(), workers=workers,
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


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--follow", action="store_true")
    parser.add_argument("--harbor", default=os.environ.get("HARDCI_HARBOR_BIN") or shutil.which("harbor"))
    parser.add_argument("--workers", type=int, choices=range(1, 17),
                        default=int(os.environ.get("HARDCI_EVAL_WORKERS", "6")))
    args = parser.parse_args()
    if not args.harbor:
        parser.error("Set HARDCI_HARBOR_BIN to the Harbor executable")
    with (STORE / "evaluation-worker.lock").open("a") as guard:
        fcntl.flock(guard, fcntl.LOCK_EX | fcntl.LOCK_NB)
        run(args.harbor, args.follow, args.workers)
