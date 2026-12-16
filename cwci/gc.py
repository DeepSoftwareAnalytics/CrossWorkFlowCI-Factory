"""Unified CPU / Disk I/O / Container / DinD RAM-Disk Garbage Collector for HardCI + Harbor.

Safely reaps leaked resources strictly inside the current user's isolated HardCI state & DinD daemon:
1. Stopped or timed-out probe (`hardci-probe-*` / `/probe` mounts) & orphaned Harbor trial containers.
2. Orphaned (`ppid == 1`) runaway `git fetch` / `git index-pack` / `git-remote-https` subprocesses & stale `shallow.lock` files.
3. Stale `probe-tmp/hardci-probe-*` and `TMPDIR/tmp*` directories not mounted by any live container.
4. Unused `<none>` layers, finished `hb__*` / `*__env-main:*` wrapper images, inactive `hardci-probe-cache:*` images, and duplicate exact-patch base images.
5. Adaptive DinD BuildKit cache pruning when `/dind-ram` usage exceeds target headroom.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import fcntl
import json
import os
from pathlib import Path
from cwci.core import CAMPAIGN_NAME
import re
import shutil
import signal
import subprocess
import time

EXACT_PATCH_TAG_RE = re.compile(
    r"^(golang|python|node|php):(\d+\.\d+)\.(\d+)(-.*)$"
)


def _read_json(path: Path, default):
    if not path.is_file():
        return default
    try:
        return json.loads(path.read_text())
    except Exception:
        return default


def _parse_iso_age(raw: str, now: float | None = None) -> float:
    now = time.time() if now is None else now
    raw = (raw or "").strip()
    if not raw:
        return 0.0
    if raw.endswith("Z"):
        raw = raw[:-1] + "+00:00"
    if "." in raw:
        head, _, tail = raw.partition(".")
        frac, tz_sep, tz = tail.partition("+")
        if not tz_sep:
            frac, tz_sep, tz = tail.partition("-")
        raw = f"{head}.{frac[:6]}{tz_sep}{tz}"
    try:
        dt = datetime.fromisoformat(raw)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return max(0.0, now - dt.timestamp())
    except ValueError:
        return 0.0


def live_proc_harbor_prefixes(proc: Path = Path("/proc")) -> set[str]:
    """Collect task/trial prefixes for ALL live `harbor run|task|tasks` processes across all host users."""
    prefixes: set[str] = set()
    for entry in proc.iterdir() if proc.is_dir() else ():
        if not entry.name.isdecimal():
            continue
        try:
            argv = os.fsdecode((entry / "cmdline").read_bytes()).split("\0")
        except OSError:
            continue
        if not any(
            Path(a).name == "harbor" and argv[i + 1 : i + 2] in (["run"], ["task"], ["tasks"])
            for i, a in enumerate(argv[:4])
            if a
        ):
            continue
        for idx, arg in enumerate(argv):
            if not arg:
                continue
            nxt = argv[idx + 1] if idx + 1 < len(argv) else ""
            if arg in ("-p", "--path", "-t", "--task-id", "--task", "--trial-name") and nxt:
                prefixes.add(Path(nxt).name.lower())
            elif arg.startswith(("--path=", "--task-id=", "--task=", "--trial-name=")):
                val = arg.split("=", 1)[1]
                if val:
                    prefixes.add(Path(val).name.lower())
            elif arg in ("-o", "--output-dir", "--jobs-dir") and nxt:
                out_p = Path(nxt)
                prefixes.add(out_p.name.lower())
                if out_p.is_dir():
                    try:
                        for sub in out_p.rglob("*"):
                            if sub.is_dir() and "__" in sub.name:
                                prefixes.add(sub.name.lower())
                    except OSError:
                        pass
    return {p for p in prefixes if p}


def live_proc_cwci_rec_names(proc: Path = Path("/proc")) -> set[str]:
    """Collect active `cwci-rec-<hex>` and `cwci-rec-inc-<hex>` container names referenced by live host processes."""
    names: set[str] = set()
    uid = os.getuid()
    pat = re.compile(r"cwci-rec-(?:inc-)?[0-9a-f]{8,24}")
    for entry in proc.iterdir() if proc.is_dir() else ():
        if not entry.name.isdecimal():
            continue
        try:
            if entry.stat().st_uid != uid:
                continue
            cmdline = os.fsdecode((entry / "cmdline").read_bytes())
        except OSError:
            continue
        if "cwci-rec-" in cmdline:
            for m in pat.findall(cmdline):
                names.add(m.lower())
    return names


def active_harbor_trial_prefixes(state_dir: Path) -> set[str]:
    ev = _read_json(state_dir / "harbor-intake" / CAMPAIGN_NAME / "evaluation-status.json", {})
    prefixes: set[str] = live_proc_harbor_prefixes()
    for item in ev.get("active", []):
        jobs_dir = item.get("jobs")
        role = item.get("role")
        if not jobs_dir or not role:
            continue
        role_dir = Path(jobs_dir) / role
        if role_dir.is_dir():
            for child in role_dir.iterdir():
                if child.is_dir():
                    prefixes.add(child.name.lower())
    return prefixes


def active_backport_slugs(state_dir: Path) -> set[str]:
    st = _read_json(state_dir / "harvest" / "pr-backport" / "status.json", {})
    return {
        re.sub(r"[^a-z0-9]+", "-", r.lower()).strip("-")[:28]
        for r in st.get("active_repos", [])
        if isinstance(r, str)
    }


def _dedicated_dind() -> bool:
    host = os.environ.get("DOCKER_HOST", "")
    return host.startswith("unix://") and host.endswith(
        ("/CrossWorkflowCIBench/dind/sock/docker.sock", "/CrossWorkflowCIBench/eval-dind/sock/docker.sock")
    )


def reap_containers(
    state_dir: Path,
    *,
    max_probe_age: int = 240,
    harbor_grace_sec: int = 240,
    max_eval_age: int = 2760,
    max_record_age: int = 2760,
    dry_run: bool = False,
) -> tuple[list[str], set[str]]:
    """Reap stopped, leaked probe, and orphaned Harbor containers; return (reaped_names, mounted_host_paths)."""
    ps = subprocess.run(["docker", "ps", "-aq"], capture_output=True, text=True)
    if ps.returncode != 0 or not ps.stdout.strip():
        return [], set()
    cids = [c.strip() for c in ps.stdout.splitlines() if c.strip()]
    insp = subprocess.run(["docker", "inspect", *cids], capture_output=True, text=True)
    if insp.returncode != 0:
        return [], set()
    try:
        docs = json.loads(insp.stdout)
    except Exception:
        return [], set()

    active_trials = active_harbor_trial_prefixes(state_dir)
    active_recs = live_proc_cwci_rec_names()
    now = time.time()
    dedicated = _dedicated_dind()
    campaign = state_dir / "harbor-intake" / CAMPAIGN_NAME / "tasks"
    task_names = {p.name for p in campaign.iterdir()} if campaign.is_dir() else set()
    stopped = []
    to_reap: list[tuple[str, str]] = []
    live_mounts: set[str] = set()

    import pwd
    uname = pwd.getpwuid(os.getuid()).pw_name
    allowed_roots = tuple(
        Path(p).resolve()
        for p in (
            str(state_dir),
            os.environ.get("CWCI_GHA_WORK_HOST_DIR", "").strip(),
            os.environ.get("CWCI_GHA_WORK_ROOT", "").strip(),
            f"/var/tmp/{uname}-cwci-gha-work",
            f"/dev/shm/{uname}-cwci-gha-work",
        )
        if p and p.startswith("/") and p not in ("/", "/tmp", "/var/tmp", "/dev/shm")
    )

    for doc in docs:
        cid = doc.get("Id", "")[:12]
        name = (doc.get("Name") or "").lstrip("/")
        lname = name.lower()
        state = doc.get("State") or {}
        status = str(state.get("Status") or "").lower()
        created_age = _parse_iso_age(str(doc.get("Created") or ""), now)
        cfg = doc.get("Config") or {}
        image = str(cfg.get("Image") or "")
        mounts = doc.get("Mounts") or []
        mount_srcs = [str(m.get("Source") or "") for m in mounts if m.get("Source")]
        mount_dsts = {str(m.get("Destination") or "") for m in mounts}

        labels = cfg.get("Labels") or {}
        # Only match recording containers strictly by name prefix `cwci-rec-`!
        # Do NOT match `labels["cwci.gha.record"]` because `docker commit` inherits
        # container labels into frozen `hardci-gha:*` images, which would otherwise
        # cause live Runner.Client evaluation containers to be misclassified as
        # orphaned recording containers and SIGKILLed at 120s!
        is_gha_record = lname.startswith("cwci-rec-")
        is_probe = (
            lname.startswith("hardci-probe-")
            or image.startswith("hardci-probe-cache:")
            or "/probe" in mount_dsts
            or any("/probe-tmp/" in s for s in mount_srcs)
        )
        is_harbor = (
            "__env-" in lname
            or "__verifier__" in lname
            or lname.endswith(("-main-1", "-egress-1"))
            or image.startswith("hb__")
            or "__env-main:" in image
            or "__verifier__" in image
        )

        compose_paths = [
            tok.strip()
            for k in ("com.docker.compose.project.working_dir", "com.docker.compose.project.config_files", "cwci.fast_eval_jobs")
            if labels.get(k)
            for tok in str(labels.get(k) or "").split(",")
            if tok.strip()
        ]
        all_host_paths = [*mount_srcs, *compose_paths]
        external_bind_paths = [
            s for s in all_host_paths
            if s.startswith("/") and s not in ("/var/run/docker.sock", "/run/docker.sock") and not s.startswith("/var/lib/docker/")
        ]
        owned_mount = any(
            any(Path(src).resolve().is_relative_to(rt) for rt in allowed_roots)
            for src in external_bind_paths
        )
        owned_probe = lname.startswith("hardci-probe-") or any("/probe-tmp/hardci-probe-" in src for src in mount_srcs)
        has_foreign_host_path = bool(external_bind_paths) and not owned_mount and not owned_probe
        has_foreign_compose = bool(labels.get("com.docker.compose.project")) and not owned_mount
        net_names = set(((doc.get("NetworkSettings") or {}).get("Networks") or {}).keys())
        is_our_dood_net = any(
            n.startswith(("github_network_", "cwci_airgap_")) or n.endswith("-v-airgap")
            for n in net_names
        )
        # Never treat another user's container spawned from our `hardci-gha:*` image (which inherits
        # `cwci.gha=1` via `docker commit`) as our child unless it has no foreign paths/compose labels
        # and is attached to our DooD airgap network or mounts our CWCI roots.
        is_gha_child = (
            str(labels.get("cwci.gha") or "") == "1"
            and not is_gha_record
            and not is_harbor
            and not has_foreign_host_path
            and not has_foreign_compose
            and (owned_mount or is_our_dood_net or not net_names)
        )
        owned_trial = (
            not external_bind_paths
            and not has_foreign_compose
            and any(lname.startswith(task.lower() + "__") for task in task_names)
        )
        owned = (
            not has_foreign_host_path
            and not has_foreign_compose
            and (is_gha_record or is_gha_child or owned_probe or owned_mount or owned_trial)
        )
        if os.environ.get("CWCI_GC_STOPPED_ONLY") == "1" and status not in ("exited", "dead"):
            live_mounts.update(mount_srcs)
            continue
        if status in ("created", "paused", "restarting", "removing") or (not dedicated and not owned):
            live_mounts.update(mount_srcs)
            continue
        if status in ("exited", "dead"):
            finished_age = _parse_iso_age(str(state.get("FinishedAt") or ""), now)
            if cid and finished_age >= 60 and lname not in active_recs:
                stopped.append((cid, name or cid))
            else:
                live_mounts.update(mount_srcs)
            continue
        reap = False
        if is_gha_record and created_age >= max_record_age and lname not in active_recs:
            reap = True
        elif is_gha_child and created_age >= max_eval_age:
            reap = True
        elif is_probe and created_age >= max_probe_age:
            reap = True
        elif is_harbor:
            state_resolved = str(state_dir.resolve())
            external_eval_mount = bool(all_host_paths) and not any(state_resolved in s for s in all_host_paths)
            trial_match = external_eval_mount or any(
                lname == t
                or lname.startswith(t + "-")
                or lname.startswith(t + "_")
                or lname.startswith(t + "__")
                or t in lname
                for t in active_trials
            )
            if not trial_match and created_age >= harbor_grace_sec:
                reap = True
            elif not external_eval_mount and created_age >= max_eval_age and not any(t in lname for t in live_proc_harbor_prefixes()):
                reap = True

        if reap and cid:
            to_reap.append((cid, name or cid))
        else:
            live_mounts.update(mount_srcs)

    if stopped and not dry_run:
        removed = []
        for cid, name in stopped:
            if subprocess.run(["docker", "rm", cid], capture_output=True).returncode == 0:
                removed.append((cid, name))
        stopped = removed
    if to_reap and not dry_run:
        subprocess.run(["docker", "rm", "-f", *[cid for cid, _ in to_reap]], capture_output=True)
        subprocess.run(["docker", "network", "prune", "-f", "--filter", "label=cwci.gha=1", "--filter", "until=30m"], capture_output=True)
    elif not dry_run:
        # Prune any dangling --internal networks leaked by timed-out Runner.Client runs
        gha_nets = subprocess.run(
            ["docker", "network", "ls", "-q", "--filter", "label=cwci.gha=1"],
            capture_output=True, text=True,
        )
        if gha_nets.returncode == 0 and gha_nets.stdout.strip():
            subprocess.run(["docker", "network", "prune", "-f", "--filter", "label=cwci.gha=1", "--filter", "until=30m"], capture_output=True)
    return [n for _, n in stopped + to_reap], live_mounts


def reap_orphan_git_io(
    state_dir: Path,
    *,
    max_git_age: int = 240,
    dry_run: bool = False,
) -> tuple[list[int], int]:
    """Kill orphaned (ppid == 1) runaway git fetch / index-pack processes owned by current UID in state_dir."""
    my_uid = os.getuid()
    state_str = str(state_dir.resolve())
    ps = subprocess.run(
        ["ps", "-u", str(my_uid), "-o", "pid=,ppid=,etimes=,comm=,args="],
        capture_output=True,
        text=True,
    )
    killed_pids: list[int] = []
    live_repo_Refs: set[str] = set()
    if ps.returncode == 0:
        for line in ps.stdout.splitlines():
            parts = line.strip().split(None, 4)
            if len(parts) < 5:
                continue
            try:
                pid, ppid, etimes = int(parts[0]), int(parts[1]), int(parts[2])
            except ValueError:
                continue
            comm, args = parts[3], parts[4]
            if not comm.startswith("git"):
                continue
            in_state = state_str in args
            if not in_state:
                try:
                    cwd = os.readlink(f"/proc/{pid}/cwd")
                    in_state = cwd.startswith(state_str)
                except OSError:
                    in_state = False
            if not in_state:
                continue
            if ppid == 1 and etimes >= max_git_age:
                killed_pids.append(pid)
                if not dry_run:
                    try:
                        os.kill(pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
            else:
                live_repo_Refs.add(args)

    locks_removed = 0
    repos_dir = state_dir / "harvest" / "pr-backport" / "repos"
    now = time.time()
    if repos_dir.is_dir():
        for lock_file in repos_dir.glob("*.git/shallow.lock"):
            try:
                age = now - lock_file.stat().st_mtime
            except OSError:
                continue
            repo_dir_str = str(lock_file.parent)
            if age >= 300 and not any(repo_dir_str in a for a in live_repo_Refs):
                locks_removed += 1
                if not dry_run:
                    lock_file.unlink(missing_ok=True)
    return killed_pids, locks_removed


def clean_temp_dirs(
    state_dir: Path,
    live_mounts: set[str],
    *,
    probe_tmp_max_age: int = 600,
    tmpdir_max_age: int = 3000,
    dry_run: bool = False,
) -> tuple[int, int]:
    """Remove unmounted stale probe-tmp and TMPDIR directories; return (dirs_removed, bytes_freed_approx)."""
    now = time.time()
    removed = 0
    freed = 0

    def _dir_size(p: Path) -> int:
        total = 0
        for root, _, files in os.walk(p):
            for fn in files:
                try:
                    total += os.path.getsize(os.path.join(root, fn))
                except OSError:
                    pass
        return total

    probe_tmp = state_dir / "harvest" / "pr-backport" / "probe-tmp"
    if probe_tmp.is_dir():
        for child in probe_tmp.iterdir():
            if not child.is_dir() or not child.name.startswith("hardci-probe-"):
                continue
            c_str = str(child.resolve())
            if any(m.startswith(c_str) for m in live_mounts):
                continue
            try:
                age = now - child.stat().st_mtime
            except OSError:
                continue
            if age >= probe_tmp_max_age:
                freed += _dir_size(child)
                removed += 1
                if not dry_run:
                    shutil.rmtree(child, ignore_errors=True)

    tmp_env = os.environ.get("TMPDIR")
    if tmp_env:
        troot = Path(tmp_env)
        if troot.is_dir() and "CrossWorkflowCIBench" in str(troot.resolve()):
            for child in troot.iterdir():
                if not child.is_dir() or not child.name.startswith(("tmp", "hardci-")):
                    continue
                c_str = str(child.resolve())
                if any(m.startswith(c_str) for m in live_mounts):
                    continue
                try:
                    age = now - child.stat().st_mtime
                except OSError:
                    continue
                if age >= tmpdir_max_age:
                    freed += _dir_size(child)
                    removed += 1
                    if not dry_run:
                        shutil.rmtree(child, ignore_errors=True)
    return removed, freed


def select_removable_images(
    images: list[tuple[str, str]],
    used_by_containers: set[str],
    protected_env_tags: set[str],
    active_probe_slugs: set[str],
) -> list[str]:
    """Pure selector returning image refs/IDs safe to delete from DinD."""
    all_tags = {rt for rt, _ in images if rt != "<none>:<none>"}
    protected_ids: set[str] = set(protected_env_tags)
    for pref in list(protected_env_tags):
        if isinstance(pref, str) and pref.startswith("sha256:") and len(pref) > 19:
            raw_hex = pref[7:]
            protected_ids.add(raw_hex)
            protected_ids.add(raw_hex[:12])
    to_remove: list[str] = []
    seen_targets: set[str] = set()

    for repo_tag, img_id in images:
        if (
            repo_tag in used_by_containers
            or img_id in used_by_containers
            or repo_tag in protected_ids
            or img_id in protected_ids
        ):
            continue
        target = None
        if repo_tag == "<none>:<none>":
            target = img_id
        elif repo_tag.startswith("hb__") or "__env-main:" in repo_tag or "__verifier__" in repo_tag:
            target = repo_tag
        elif repo_tag.startswith(("docker.1ms.run/", "docker.m.daocloud.io/")):
            stripped = repo_tag.split("/", 1)[1]
            canon = stripped[len("library/"):] if stripped.startswith("library/") else stripped
            if canon in all_tags or stripped in all_tags:
                target = repo_tag
        elif repo_tag.startswith("hardci-probe-cache:"):
            tag_part = repo_tag.split(":", 1)[1]
            if not any(tag_part.startswith(slug + "-") for slug in active_probe_slugs):
                target = repo_tag
        elif repo_tag.startswith(("hardci-env:", "hardci-gha:", "hardci-gha-base:")):
            if repo_tag not in protected_env_tags:
                target = repo_tag
        else:
            m = EXACT_PATCH_TAG_RE.match(repo_tag)
            if m:
                fam, maj_min, _, suffix = m.groups()
                floating_minor = f"{fam}:{maj_min}{suffix}"
                if floating_minor in all_tags:
                    target = repo_tag
        if target and target not in seen_targets:
            seen_targets.add(target)
            to_remove.append(target)
    return to_remove


def protected_hardci_env_tags(state_dir: Path) -> set[str]:
    """Keep hardci-env:* tags only for recent or actively evaluating tasks (prevent stale RAM-disk ENOSPC leaks)."""
    campaign = state_dir / "harbor-intake" / CAMPAIGN_NAME
    tasks_dir = campaign / "tasks"
    keep: set[str] = set()
    stopped_only = os.environ.get("CWCI_GC_STOPPED_ONLY") == "1"
    # UNCONDITIONALLY protect every published task image in harbor_tasks/ (never gate on CWCI_GC_STOPPED_ONLY).
    ht_root = Path(__file__).resolve().parents[1] / "harbor_tasks"
    if ht_root.is_dir():
        for spec in ht_root.glob("*/tests/verify_spec.json"):
            tag = _read_json(spec, {}).get("runner_image")
            if tag:
                keep.add(tag)
        for lk in ht_root.glob("*/environment.lock.json"):
            lk_d = _read_json(lk, {})
            for k in ("image_tag", "image"):
                val = lk_d.get(k)
                if isinstance(val, str) and val.strip():
                    keep.add(val.strip())
    completed_tag_mtime: dict[str, float] = {}
    now = time.time()
    # Unconditionally protect any task currently in `evaluation-status.json` `active` or live `harbor run`
    # so Separate-Verifier `extract_baseline_from_image(spec.runner_image)` never loses its image mid-trial!
    ev_status = _read_json(campaign / "evaluation-status.json", {})
    live_eval_slugs: set[str] = set()
    for item in ev_status.get("active", []):
        jpath = str(item.get("jobs") or "")
        if "/evidence/" in jpath:
            live_eval_slugs.add(jpath.split("/evidence/", 1)[1].split("/", 1)[0])
    live_harbor_pfxs = live_proc_harbor_prefixes()
    if tasks_dir.is_dir():
        for tdir in tasks_dir.iterdir():
            if not tdir.is_dir():
                continue
            low_name = tdir.name.lower()
            if tdir.name in live_eval_slugs or any(p == low_name or p.startswith(low_name[:28]) for p in live_harbor_pfxs):
                vsp = _read_json(tdir / "tests" / "verify_spec.json", {})
                if vsp.get("runner_image"):
                    keep.add(str(vsp["runner_image"]))
                lkd = _read_json(tdir / "environment.lock.json", {})
                for k in ("image_tag", "image"):
                    if isinstance(lkd.get(k), str) and lkd[k].strip():
                        keep.add(lkd[k].strip())
    if tasks_dir.is_dir():
        for lock_file in tasks_dir.glob("*/environment.lock.json"):
            cfg = _read_json(lock_file, {})
            tag = cfg.get("image_tag")
            cfg_img = cfg.get("image")
            if not tag:
                continue
            def _keep_lock_refs() -> None:
                keep.add(tag)
                if isinstance(cfg_img, str) and cfg_img.strip():
                    keep.add(cfg_img.strip())
            task_slug = lock_file.parent.name
            ev_dir = campaign / "evidence" / task_slug / "evaluations"
            adm_files = list(ev_dir.glob("*/admission.json")) if ev_dir.is_dir() else []
            try:
                lock_age = now - lock_file.stat().st_mtime
            except OSError:
                lock_age = 999999.0
            if not adm_files:
                # Never expire built Engine B (hardci-gha:*) packages awaiting evaluation;
                # only expire legacy hardci-env:* locks after 60m.
                if tag.startswith("hardci-gha:") or lock_age < 3600:
                    _keep_lock_refs()
            elif any(
                _read_json(a, {}).get("status") == "evaluating" and (now - a.stat().st_mtime) < 14400
                for a in adm_files
            ):
                # Must exceed the 9600s nop->oracle evaluation budget so long verifications never lose their image.
                _keep_lock_refs()
            elif tag.startswith("hardci-gha:") and any(
                _read_json(a, {}).get("status") == "accepted"
                for a in adm_files
            ):
                # Unconditionally protect accepted Engine B images (never expire by TTL).
                _keep_lock_refs()
            elif tag.startswith("hardci-gha:") and any(
                str(_read_json(a, {}).get("status") or "") in (
                    "nop_offline_env_error", "nop_zero_jobs_executed", "nop_execution_error",
                    "oracle_unexpected_reward", "oracle_fail", "oracle_execution_error",
                    "developer_unexpected_reward", "historical_diagnostic_mismatch",
                ) and (now - a.stat().st_mtime) < 3600
                for a in adm_files
            ):
                # Keep repairable GHA images for 60m so model-build -> FROM <prev_tag> overlay hits cache
                _keep_lock_refs()
            else:
                latest_adm = max((a.stat().st_mtime for a in adm_files), default=0.0)
                if latest_adm > completed_tag_mtime.get(tag, 0.0):
                    completed_tag_mtime[tag] = latest_adm
    # Also keep any recently built (< 4h) image_ready tag not yet evaluated (OR rebuilt MORE RECENTLY
    # than an older admission.json after a candidate reset — prevents GC deleting fresh rebuilds in 45s!),
    # and any `prev_tag` actively referenced by a pending (< 15m) gha-model-repair.json
    builds_dir = state_dir / "harbor-intake" / "builds"
    if builds_dir.is_dir():
        for st_file in builds_dir.glob("*/*/workflow-build/status.json"):
            st = _read_json(st_file, {})
            tag = st.get("tag") or st.get("image_tag")
            fp = str(st.get("fingerprint") or "")
            if st.get("state") in ("preparing_image", "building", "image_ready"):
                for svc_img in (st.get("service_image_overrides") or {}).values():
                    if isinstance(svc_img, str) and svc_img.strip():
                        keep.add(svc_img.strip())
            if stopped_only and tag and st.get("state") in ("preparing_image", "building", "image_ready"):
                keep.add(tag)
            if st.get("state") in ("preparing_image", "building") and (now - float(st.get("started") or st.get("updated") or 0)) < 7200:
                if tag:
                    keep.add(tag)
                if fp:
                    import hashlib
                    keep.add(f"hardci-gha-base:{hashlib.sha256(fp.encode()).hexdigest()[:16]}")
            st_ts = float(st.get("finished") or st.get("updated") or 0)
            if st.get("state") == "image_ready" and tag:
                # Never delete built Engine B (`hardci-gha:*`) image_ready images regardless of age;
                # legacy `hardci-env:*` retains the 4h TTL window.
                if tag.startswith("hardci-gha:") or (
                    (tag not in completed_tag_mtime or st_ts > completed_tag_mtime[tag])
                    and (now - st_ts) < 14400
                ):
                    keep.add(tag)
                    img_id = st.get("image")
                    if isinstance(img_id, str) and img_id.strip():
                        keep.add(img_id.strip())
            rep_file = st_file.parent / "gha-model-repair.json"
            if rep_file.is_file():
                rep = _read_json(rep_file, {})
                prev_t = rep.get("prev_tag")
                if (
                    rep.get("offline_feasible") is True
                    and prev_t
                    and prev_t != tag
                    and (now - float(rep.get("updated") or 0)) < 900
                ):
                    keep.add(prev_t)
    return keep


def dind_root_disk_stats() -> tuple[int, float]:
    """Return (used_percent, available_gb) for Docker's root filesystem."""
    res = None
    for probe_img in ("ubuntu:24.04", "debian:bookworm", "alpine"):
        try:
            r = subprocess.run(
                ["docker", "run", "--rm", "--network", "none", probe_img, "df", "-Pk", "/"],
                capture_output=True,
                text=True,
                timeout=30,
            )
        except (subprocess.TimeoutExpired, OSError):
            return -1, -1.0
        if r.returncode == 0:
            res = r
            break
    if res is None:
        return -1, -1.0
    lines = [ln for ln in res.stdout.splitlines() if ln.strip()]
    if len(lines) < 2:
        return -1, -1.0
    cols = lines[-1].split()
    used_pct = -1
    avail_gb = -1.0
    if len(cols) >= 5 and cols[3].isdigit():
        avail_gb = round(int(cols[3]) / (1024.0 * 1024.0), 1)
    for col in cols:
        if col.endswith("%") and col[:-1].isdigit():
            used_pct = int(col[:-1])
            break
    return used_pct, avail_gb


def dind_root_used_percent() -> int:
    return dind_root_disk_stats()[0]


def _is_recent_harbor_wrapper_image(repo_tag: str, created_since: str, live_prefixes: set[str]) -> bool:
    """Protect freshly built (<30m) or actively running Harbor wrapper images from racing `docker compose up`."""
    if not (repo_tag.startswith("hb__") or "__env-main:" in repo_tag or "__verifier__" in repo_tag):
        return False
    low_tag = repo_tag.lower()
    if any(p in low_tag for p in live_prefixes):
        return True
    cs = (created_since or "").strip().lower()
    if not cs or "second" in cs or "less than a second" in cs or "about a minute" in cs:
        return True
    m = re.match(r"^(\d+)\s+minutes?\b", cs)
    if m and int(m.group(1)) < 30:
        return True
    return False


def prune_dind_images_and_cache(
    state_dir: Path,
    *,
    builder_threshold_pct: int = 55,
    min_free_gb_no_prune: float = 55.0,
    critical_free_gb: float = 22.0,
    dry_run: bool = False,
) -> dict:
    ps = subprocess.run(["docker", "ps", "-a", "--format", "{{.Image}}"], capture_output=True, text=True)
    used_imgs = set(ps.stdout.splitlines()) if ps.returncode == 0 else set()
    live_prefixes = live_proc_harbor_prefixes()
    imgs_out = subprocess.run(
        ["docker", "images", "--format", "{{.Repository}}:{{.Tag}}\t{{.ID}}\t{{.CreatedSince}}"],
        capture_output=True,
        text=True,
    )
    images: list[tuple[str, str]] = []
    if imgs_out.returncode == 0:
        for line in imgs_out.stdout.splitlines():
            parts = line.split("\t")
            if len(parts) >= 2:
                repo_tag, img_id = parts[0], parts[1]
                created_since = parts[2] if len(parts) >= 3 else ""
                images.append((repo_tag, img_id))
                if _is_recent_harbor_wrapper_image(repo_tag, created_since, live_prefixes):
                    used_imgs.add(repo_tag)

    keep_env = protected_hardci_env_tags(state_dir)
    active_slugs = active_backport_slugs(state_dir)
    candidates = select_removable_images(images, used_imgs, keep_env, active_slugs)

    dedicated = _dedicated_dind()
    if not dedicated:
        candidates = [ref for ref in candidates if ref.startswith(
            ("hardci-env:", "hardci-gha:", "hardci-gha-base:", "hardci-probe-cache:")
        )]
    removed_imgs = 0
    if candidates and not dry_run:
        for ref in candidates:
            r = subprocess.run(["docker", "image", "rm", ref], capture_output=True)
            if r.returncode == 0:
                removed_imgs += 1
        if dedicated:
            subprocess.run(["docker", "image", "prune", "-f"], capture_output=True)
    elif candidates and dry_run:
        removed_imgs = len(candidates)
    if dedicated and not dry_run:
        subprocess.run(["docker", "volume", "prune", "-f"], capture_output=True)

    used_before, avail_gb_before = dind_root_disk_stats()
    builder_pruned = False
    # On multi-TB disks (e.g. 7.4TB /mnt/sdc with 170GB free = 98% used), do NOT wipe active BuildKit
    # caches every 45s when plenty of absolute GB remain free!
    low_space = (avail_gb_before < 0 and used_before >= builder_threshold_pct) or (
        0 <= avail_gb_before < min_free_gb_no_prune and used_before >= builder_threshold_pct
    )
    if dedicated and low_space and not dry_run:
        critical = (avail_gb_before < 0 and used_before >= 75) or (0 <= avail_gb_before < critical_free_gb)
        if critical:
            subprocess.run(["docker", "builder", "prune", "--all", "-f"], capture_output=True)
        else:
            subprocess.run(["docker", "builder", "prune", "-f", "--keep-storage", "4GB"], capture_output=True)
        builder_pruned = True
    used_after = dind_root_used_percent() if builder_pruned else used_before
    return {
        "removed_images": removed_imgs,
        "dind_used_pct_before": used_before,
        "dind_avail_gb_before": avail_gb_before,
        "dind_used_pct_after": used_after,
        "builder_pruned": builder_pruned,
    }


def reap_orphan_sandbox_agy(*, max_age: int = 600, dry_run: bool = False) -> list[int]:
    """Kill orphaned (ppid == 1) stale headless `agy --disable-slash-commands --sandbox` workers."""
    my_uid = os.getuid()
    ps = subprocess.run(
        ["ps", "-u", str(my_uid), "-o", "pid=,ppid=,etimes=,args="],
        capture_output=True,
        text=True,
    )
    killed: list[int] = []
    if ps.returncode != 0:
        return killed
    for line in ps.stdout.splitlines():
        parts = line.strip().split(None, 3)
        if len(parts) < 4:
            continue
        try:
            pid, ppid, etimes = int(parts[0]), int(parts[1]), int(parts[2])
        except ValueError:
            continue
        args = parts[3]
        if ppid == 1 and etimes >= max_age and "--disable-slash-commands" in args and "--sandbox" in args:
            killed.append(pid)
            if not dry_run:
                try:
                    os.kill(pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
    return killed


def prune_upstream_cache(
    state_dir: Path,
    *,
    max_gb: float | None = None,
    min_age_sec: int = 180,
    dry_run: bool = False,
) -> tuple[int, int]:
    """Keep `state_dir/upstream` bounded (default 8 GB) by evicting oldest API cache entries."""
    up_dir = state_dir / "upstream"
    if not up_dir.is_dir():
        return 0, 0
    if max_gb is None:
        try:
            max_gb = float(os.environ.get("CWCI_GC_MAX_UPSTREAM_GB", "8.0") or 8.0)
        except ValueError:
            max_gb = 8.0
    if max_gb <= 0:
        return 0, 0
    max_bytes = int(max_gb * (1024 ** 3))
    now = time.time()
    entries: list[tuple[float, int, str]] = []
    total_bytes = 0
    try:
        for scan_dir in [up_dir] + [p for p in up_dir.iterdir() if p.is_dir() and not p.is_symlink()]:
            with os.scandir(scan_dir) as it:
                for e in it:
                    try:
                        st = e.stat(follow_symlinks=False)
                    except OSError:
                        continue
                    if not e.is_file(follow_symlinks=False):
                        continue
                    total_bytes += st.st_size
                    entries.append((st.st_mtime, st.st_size, e.path))
    except OSError:
        return 0, 0
    if total_bytes <= max_bytes:
        return 0, 0
    # Evict oldest entries first until total <= 75% of max_bytes (avoids thrashing every sweep).
    target_bytes = int(max_bytes * 0.75)
    entries.sort(key=lambda x: x[0])
    removed = 0
    freed = 0
    remaining = total_bytes
    for mtime, sz, fpath in entries:
        if remaining <= target_bytes:
            break
        if now - mtime < min_age_sec:
            continue
        if not dry_run:
            try:
                os.remove(fpath)
            except OSError:
                continue
        removed += 1
        freed += sz
        remaining -= sz
    return removed, freed


def prune_harvest_mirrors(
    state_dir: Path,
    *,
    max_gb: float | None = None,
    min_age_sec: int = 1200,
    dry_run: bool = False,
) -> tuple[int, int]:
    """Keep `state_dir/harvest/git-mirrors` bounded (default 24 GB) by evicting oldest bare clones."""
    gm_dir = state_dir / "harvest" / "git-mirrors"
    if not gm_dir.is_dir():
        return 0, 0
    if max_gb is None:
        try:
            max_gb = float(os.environ.get("CWCI_GC_MAX_HARVEST_MIRRORS_GB", "24.0") or 24.0)
        except ValueError:
            max_gb = 24.0
    if max_gb <= 0:
        return 0, 0
    max_bytes = int(max_gb * (1024 ** 3))
    now = time.time()
    entries: list[tuple[float, int, Path]] = []
    total_bytes = 0

    def _dir_bytes(path: Path) -> int:
        tot = 0
        for root, _, files in os.walk(path):
            for fn in files:
                try:
                    tot += (Path(root) / fn).stat().st_size
                except OSError:
                    pass
        return tot

    try:
        for child in gm_dir.iterdir():
            try:
                st = child.stat()
            except OSError:
                continue
            sz = _dir_bytes(child) if child.is_dir() else st.st_size
            total_bytes += sz
            entries.append((st.st_mtime, sz, child))
    except OSError:
        return 0, 0

    if total_bytes <= max_bytes:
        return 0, 0
    target_bytes = int(max_bytes * 0.70)
    entries.sort(key=lambda x: x[0])
    removed = 0
    freed = 0
    remaining = total_bytes
    for mtime, sz, child in entries:
        if remaining <= target_bytes:
            break
        if now - mtime < min_age_sec:
            continue
        if not dry_run:
            try:
                if child.is_dir():
                    shutil.rmtree(child, ignore_errors=True)
                else:
                    child.unlink(missing_ok=True)
            except OSError:
                continue
        removed += 1
        freed += sz
        remaining -= sz
    return removed, freed


def run_gc_cycle(state_dir: Path, *, dry_run: bool = False) -> dict:
    reaped_containers, live_mounts = reap_containers(state_dir, dry_run=dry_run)
    killed_git_pids, removed_locks = reap_orphan_git_io(state_dir, dry_run=dry_run)
    killed_agy_pids = reap_orphan_sandbox_agy(dry_run=dry_run)
    removed_dirs, freed_bytes = clean_temp_dirs(state_dir, live_mounts, dry_run=dry_run)
    removed_up, freed_up_bytes = prune_upstream_cache(state_dir, dry_run=dry_run)
    removed_gm, freed_gm_bytes = prune_harvest_mirrors(state_dir, dry_run=dry_run)
    dind_stats = prune_dind_images_and_cache(state_dir, dry_run=dry_run)
    return {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "dry_run": dry_run,
        "reaped_containers": reaped_containers,
        "killed_orphan_git_pids": killed_git_pids,
        "killed_orphan_agy_pids": killed_agy_pids,
        "removed_shallow_locks": removed_locks,
        "removed_temp_dirs": removed_dirs,
        "freed_temp_mb": round(freed_bytes / (1024 * 1024), 2),
        "removed_upstream_files": removed_up,
        "freed_upstream_mb": round(freed_up_bytes / (1024 * 1024), 2),
        "removed_harvest_mirrors": removed_gm,
        "freed_harvest_mirrors_mb": round(freed_gm_bytes / (1024 * 1024), 2),
        **dind_stats,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state-dir", default=os.environ.get("HARDCI_STATE_DIR", str(Path(__file__).resolve().parents[1] / "state")))
    parser.add_argument("--follow", "--daemon", dest="follow", action="store_true", help="Run continuously every --interval seconds")
    parser.add_argument("--interval", type=int, default=90, help="Seconds between GC sweeps in --follow mode")
    parser.add_argument("--dry-run", action="store_true", help="Report reclaimable resources without deleting")
    args = parser.parse_args()

    try:
        os.nice(10)
    except OSError:
        pass

    state_dir = Path(args.state_dir).resolve()
    if not args.follow:
        report = run_gc_cycle(state_dir, dry_run=args.dry_run)
        print(json.dumps(report, ensure_ascii=False, indent=2), flush=True)
        return

    lock_path = state_dir / "harbor-intake" / "resource-gc.lock"
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with lock_path.open("a") as lk:
        fcntl.flock(lk, fcntl.LOCK_EX | fcntl.LOCK_NB)
        while True:
            report = run_gc_cycle(state_dir, dry_run=args.dry_run)
            if (
                report["reaped_containers"]
                or report["killed_orphan_git_pids"]
                or report.get("killed_orphan_agy_pids")
                or report["removed_temp_dirs"]
                or report.get("removed_upstream_files")
                or report.get("removed_harvest_mirrors")
                or report["removed_images"]
                or report["builder_pruned"]
            ):
                print(json.dumps(report, ensure_ascii=False), flush=True)
            time.sleep(max(15, args.interval))


if __name__ == "__main__":
    main()
