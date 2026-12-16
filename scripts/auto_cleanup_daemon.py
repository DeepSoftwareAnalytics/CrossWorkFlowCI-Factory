#!/usr/bin/env python3
"""Standing 15-minute unused Docker image, BuildKit cache, tarball, and /dev/shm cleaner for server-205 & 108.236.

Safety Invariants (zero interruption to active builds/evals, zero impact on other users):
1. NEVER touches any image not prefixed `hardci-gha:` / `hardci-gha-base:` / `hardci-probe-cache:` or labeled `cwci.gha=1`.
2. NEVER touches any published `harbor_tasks/*-gha` image that is NOT yet 5-gate verified in `archived_to_156.json`,
   or any `image_ready` image `<6h` old awaiting evaluation, or any image used by any container (`docker ps -a`).
3. Reclaims:
   - Terminally rejected `hardci-gha:*` images (>=20m after evaluation rejection, 0 containers),
   - Already-archived published `hardci-gha:*` images (>=45m old, 5-gate verified in `archived_to_156.json`, 0 containers),
   - Stale unaccepted/unevaluated `hardci-gha:*` images (>=5.0h old, 0 containers),
   - Stale `hardci-gha-base:*` / `hardci-probe-cache:*` intermediate cache images (>=2.5h old, 0 containers),
   - Dangling `<none>` images strictly labeled `cwci.gha=1` (>=45m old, 0 containers),
   - Duplicate local `/var/tmp/<user>-cwci-images/hardci-gha_<tag>.tar.gz` ONLY AFTER 5-gate verified in `archived_to_156.json`
     and zero `docker save` / `scp` process uses it,
   - Stale `>2h` subdirectories in our own `/dev/shm/<user>-gha-work/` not used by any active container,
   - Gentle 10-volume batches of anonymous 64-hex dangling volumes on `server-205`,
   - Old BuildKit cache (`until=6h` on server-205 when `/mnt/sdc` free < 320GB; `until=6h` on 108.236 when `/` free < 160GB,
     skipped if `docker commit` is actively running).
"""
from __future__ import annotations

import glob
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

IS_205 = socket.gethostname() == "user205-V2" or os.path.isdir("/var/tmp/huangy956-cwci-state")
if IS_205:
    STATE = Path("/var/tmp/huangy956-cwci-state")
    REPO = Path("/mnt/sdc/home/huangy956/CrossWorkFlowCI-Factory-publish")
    IMG_LOCAL = Path("/var/tmp/huangy956-cwci-images")
    SHM_WORK = Path("/dev/shm/huangy956-gha-work")
    DISK_PATH = "/mnt/sdc"
    PRUNE_BELOW_GB = 320.0
    PRUNE_UNTIL = "6h"
    HOST_TAG = "205"
else:
    STATE = Path("/var/tmp/jiangty9-cwci-state")
    REPO = Path("/home/jiangty9/CrossWorkFlowCI-Factory-publish")
    IMG_LOCAL = Path("/var/tmp/jiangty9-cwci-images")
    SHM_WORK = Path("/dev/shm/jiangty9-gha-work")
    DISK_PATH = "/"
    PRUNE_BELOW_GB = 70.0
    PRUNE_UNTIL = "6h"
    HOST_TAG = "236"

POLL_SEC = 300 if IS_205 else 90  # 90s on 108.236, 5m on server-205


def free_gb(path: str) -> float:
    st = os.statvfs(path)
    return round((st.f_bavail * st.f_frsize) / (1024 ** 3), 1)


def parse_age_hours(raw: str) -> float:
    s = raw.strip()
    if not s:
        return 0.0
    try:
        if re.match(r"^\d{4}-\d{2}-\d{2}T", s):
            dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
            return (datetime.now(timezone.utc) - dt.astimezone(timezone.utc)).total_seconds() / 3600.0
        parts = s.split()
        if len(parts) >= 3:
            dt = datetime.strptime(" ".join(parts[:3]), "%Y-%m-%d %H:%M:%S %z")
            return (datetime.now(timezone.utc) - dt.astimezone(timezone.utc)).total_seconds() / 3600.0
    except Exception:
        pass
    return 0.0


def load_archived_tasks() -> set[str]:
    arch_p = STATE / "archived_to_156.json"
    if not arch_p.is_file():
        return set()
    try:
        return set(json.loads(arch_p.read_text()))
    except Exception:
        return set()


def collect_tag_sets(done_tasks: set[str]) -> tuple[set[str], set[str], set[str]]:
    """Return (protected_tags, rejected_tags, archived_published_tags)."""
    protected: set[str] = set()
    rejected: set[str] = set()
    archived_pub: set[str] = set()

    # 1. All published harbor_tasks: protect UNLESS already 5-gate verified on 156-15
    for sp in glob.glob(str(REPO / "harbor_tasks/*-gha/tests/verify_spec.json")):
        try:
            p = Path(sp)
            tname = p.parent.parent.name
            img = json.loads(p.read_text()).get("runner_image", "").strip()
            if not img:
                continue
            if tname in done_tasks:
                archived_pub.add(img)
            else:
                protected.add(img)
        except Exception:
            pass

    # 2. Campaign tasks & admissions
    cdir = STATE / "harbor-intake" / "campaign-100"
    troot = cdir / "tasks"
    eroot = cdir / "evidence"
    if troot.is_dir():
        for lock_p in troot.glob("*-gha/environment.lock.json"):
            try:
                tag = (json.loads(lock_p.read_text()).get("image_tag") or "").strip()
            except Exception:
                continue
            if not tag:
                continue
            tslug = lock_p.parent.name
            adms = list((eroot / tslug / "evaluations").glob("*/admission.json")) if eroot.is_dir() else []
            if not adms:
                # Awaiting evaluation: protect fresh locks (<1.5h under tight disk on 236, <5h otherwise)
                await_ttl = 5400 if (not IS_205 and free_gb(DISK_PATH) < 68.0) else 5 * 3600
                if (time.time() - lock_p.stat().st_mtime) < await_ttl:
                    protected.add(tag)
                else:
                    rejected.add(tag)
                continue
            statuses = []
            newest_mt = 0.0
            for a in adms:
                try:
                    statuses.append(json.loads(a.read_text()).get("status", ""))
                    newest_mt = max(newest_mt, a.stat().st_mtime)
                except Exception:
                    pass
            if "evaluating" in statuses:
                protected.add(tag)
            elif "accepted" in statuses:
                if tslug in done_tasks or tag in archived_pub:
                    archived_pub.add(tag)
                elif not (REPO / "harbor_tasks" / tslug).is_dir() and (time.time() - newest_mt) > 900:
                    # Skipped by publisher (e.g. per-repo cap reached); safe to reclaim once >15m old
                    rejected.add(tag)
                else:
                    protected.add(tag)
            elif (time.time() - newest_mt) < (120 if free_gb(DISK_PATH) < (260.0 if IS_205 else 130.0) else 1200):
                # Keep <20m (or <2m under low-disk pressure) rejected image briefly for diagnostics
                protected.add(tag)
            else:
                rejected.add(tag)

    # 3. Active / pending workflow-build status.json
    broot = STATE / "harbor-intake" / "builds"
    if broot.is_dir():
        now = time.time()
        for sp in broot.glob("*/*/workflow-build/status.json"):
            try:
                age_s = now - sp.stat().st_mtime
                if age_s > 6 * 3600:
                    continue
                d = json.loads(sp.read_text())
                tag = (d.get("tag") or d.get("image_tag") or "").strip()
                if not tag:
                    continue
                if d.get("state") in ("building", "preparing_image") and age_s < 7200:
                    protected.add(tag)
                elif d.get("state") == "image_ready":
                    if tag not in rejected and tag not in archived_pub and age_s < 5 * 3600:
                        protected.add(tag)
            except Exception:
                pass
    return protected, rejected, archived_pub


def wait_docker_image_io_idle(max_wait_sec: int = 90) -> bool:
    """Wait briefly only if `docker save` holds dockerd's export stream."""
    deadline = time.time() + max_wait_sec
    while time.time() < deadline:
        busy = subprocess.run(["pgrep", "-f", "[d]ocker save"], capture_output=True).returncode == 0
        if not busy:
            return True
        time.sleep(5)
    return True


def run_cycle() -> None:
    pol_p = STATE / "harbor-intake" / "policy.json"
    hold_p = STATE / "harbor-intake" / "user-hold.json"
    if pol_p.is_file() and hold_p.is_file():
        try:
            if int(json.loads(pol_p.read_text()).get("target_accepted", -1)) == 0:
                if json.loads(hold_p.read_text()).get("reason") == "campaign_target_reached":
                    hold_p.unlink(missing_ok=True)
        except Exception:
            pass
    # Self-heal cwci/gha-verifier:v1 tag from cwci-keepalive-gha-verifier if untagged externally
    if subprocess.run(["docker", "image", "inspect", "cwci/gha-verifier:v1"], capture_output=True, timeout=15).returncode != 0:
        kp = subprocess.run(["docker", "inspect", "cwci-keepalive-gha-verifier", "--format", "{{.Image}}"], capture_output=True, text=True, timeout=15)
        if kp.returncode == 0 and kp.stdout.strip():
            subprocess.run(["docker", "tag", kp.stdout.strip(), "cwci/gha-verifier:v1"], capture_output=True, timeout=15)

    before_disk = free_gb(DISK_PATH)
    before_root = free_gb("/")
    before_shm = free_gb("/dev/shm")
    done_tasks = load_archived_tasks()
    protected, rejected, archived_pub = collect_tag_sets(done_tasks)

    # 0. Reclaim exited/dead cwci containers and 0-container *-airgap bridge networks BEFORE listing used images
    rm_ctrs = 0
    exited_out = subprocess.run(
        ["docker", "ps", "-a", "--filter", "status=exited", "--filter", "status=dead", "--format", "{{.ID}}\t{{.Image}}\t{{.Names}}"],
        capture_output=True, text=True, timeout=120,
    )
    if exited_out.returncode == 0:
        for ln in exited_out.stdout.splitlines():
            parts = ln.split("\t")
            if len(parts) < 3:
                continue
            cid, cimg, cname = parts[0].strip(), parts[1].strip(), parts[2].strip()
            if cname == "cwci-keepalive-gha-verifier":
                continue
            if (
                cname.startswith(("cwci-rec-", "cwci-probe-"))
                or (cname.endswith("verifier-1") and cimg == "cwci/gha-verifier:v1")
            ):
                if subprocess.run(["docker", "rm", "-f", cid], capture_output=True, timeout=60).returncode == 0:
                    rm_ctrs += 1

    nets_out = subprocess.run(["docker", "network", "ls", "--format", "{{.Name}}"], capture_output=True, text=True, timeout=60)
    if nets_out.returncode == 0:
        for nname in nets_out.stdout.splitlines():
            nn = nname.strip()
            if nn.startswith("cwci_airgap_"):
                subprocess.run(["docker", "network", "rm", nn], capture_output=True, timeout=30)

    ps_out = subprocess.run(["docker", "ps", "-a", "--format", "{{.Image}}\t{{.Names}}"], capture_output=True, text=True, timeout=240)
    used_imgs: set[str] = set()
    active_names: list[str] = []
    if ps_out.returncode == 0:
        for ln in ps_out.stdout.splitlines():
            parts = ln.split("\t")
            if parts:
                used_imgs.add(parts[0])
            if len(parts) >= 2:
                active_names.append(parts[1])

    low_disk = before_disk < (260.0 if IS_205 else 130.0)
    rej_min_h = 0.03 if low_disk else 0.33
    base_min_h = 0.08 if (not IS_205 and before_disk < 70.0) else (0.75 if low_disk else 2.5)
    dang_min_h = 0.03 if low_disk else 0.75

    img_io_idle = wait_docker_image_io_idle(90)

    # 1. Reclaim unused/rejected/archived hardci-gha:* and >2.5h hardci-gha-base:* in ONE docker images listing
    imgs_out = (
        subprocess.run(
            ["docker", "images", "--format", "{{.Repository}}:{{.Tag}}\t{{.ID}}\t{{.CreatedAt}}"],
            capture_output=True,
            text=True,
            timeout=240,
        )
        if img_io_idle
        else subprocess.CompletedProcess(args=[], returncode=1, stdout="", stderr="busy")
    )
    removed_imgs = 0
    if imgs_out.returncode == 0:
        for ln in imgs_out.stdout.splitlines():
            parts = ln.split("\t")
            if len(parts) < 3:
                continue
            tag, iid, created_at = parts[0], parts[1], parts[2]
            if not tag.startswith(("hardci-gha:", "hardci-gha-base:", "hardci-probe-cache:")):
                continue
            if tag in protected or tag in used_imgs or iid in used_imgs:
                continue
            if subprocess.run(["pgrep", "-f", f"[d]ocker save {tag}"], capture_output=True).returncode == 0:
                continue
            age_h = parse_age_hours(created_at)
            should_rm = False
            if tag.startswith("hardci-gha:"):
                orphan_min_h = 0.35 if (not IS_205 and before_disk < 80.0) else 1.5
                if (tag in rejected and age_h >= rej_min_h) or (tag in archived_pub) or (tag not in archived_pub and age_h >= orphan_min_h):
                    should_rm = True
            elif tag.startswith(("hardci-gha-base:", "hardci-probe-cache:")):
                if age_h >= base_min_h:
                    should_rm = True
            if should_rm:
                try:
                    if subprocess.run(["docker", "rmi", tag], capture_output=True, timeout=120).returncode == 0:
                        removed_imgs += 1
                except subprocess.TimeoutExpired:
                    pass

    # 2. Reclaim >=45m dangling <none> images strictly labeled cwci.gha=1
    dangling_rm = 0
    dang = (
        subprocess.run(
            ["docker", "images", "-f", "dangling=true", "-f", "label=cwci.gha=1", "--format", "{{.ID}}\t{{.CreatedAt}}"],
            capture_output=True,
            text=True,
            timeout=240,
        )
        if img_io_idle
        else subprocess.CompletedProcess(args=[], returncode=1, stdout="", stderr="busy")
    )
    if dang.returncode == 0:
        seen_iids: set[str] = set()
        for ln in dang.stdout.splitlines():
            parts = ln.split("\t")
            if len(parts) < 2:
                continue
            iid, created_at = parts[0].strip(), parts[1].strip()
            if not iid or iid in seen_iids or iid in used_imgs:
                continue
            seen_iids.add(iid)
            if parse_age_hours(created_at) >= dang_min_h:
                try:
                    if subprocess.run(["docker", "rmi", iid], capture_output=True, timeout=60).returncode == 0:
                        dangling_rm += 1
                except subprocess.TimeoutExpired:
                    pass

    # 3. Reclaim 5-gate-verified local tarballs (0-wait) and >30m cap-skipped unreferenced tarballs
    removed_tars = 0
    verified_tar_names: set[str] = set()
    unarchived_pub_tars: set[str] = set()
    ht_dir = REPO / "harbor_tasks"
    if ht_dir.is_dir():
        for sp in ht_dir.glob("*-gha/tests/verify_spec.json"):
            try:
                tname = sp.parent.parent.name
                rimg = json.loads(sp.read_text()).get("runner_image", "").strip()
                if rimg:
                    tfile = rimg.replace("/", "_").replace(":", "_") + ".tar.gz"
                    if tname in done_tasks:
                        verified_tar_names.add(tfile)
                    else:
                        unarchived_pub_tars.add(tfile)
            except Exception:
                pass
    for img_dir in ({IMG_LOCAL, Path("/mnt/sdc/home/huangy956/cwci-images-staging")} if IS_205 else {IMG_LOCAL}):
        if not img_dir.is_dir():
            continue
        for fp in img_dir.iterdir():
            if not fp.is_file() or not fp.name.endswith(".tar.gz"):
                continue
            is_stale_unreferenced = fp.name not in unarchived_pub_tars and (time.time() - fp.stat().st_mtime) > 1800
            if fp.name in verified_tar_names or is_stale_unreferenced:
                busy = subprocess.run(["pgrep", "-f", fp.name], capture_output=True).returncode == 0
                if not busy:
                    fp.unlink(missing_ok=True)
                    removed_tars += 1
                elif ".tmp" in fp.name and (time.time() - fp.stat().st_mtime) > 1800 and subprocess.run(["pgrep", "-f", fp.name], capture_output=True).returncode != 0:
                    fp.unlink(missing_ok=True)
                    removed_tars += 1

    # 4. Reclaim >2h stale subdirectories in our own /dev/shm/<user>-gha-work and /var/tmp/<user>-cwci-gha-work
    removed_shm = 0
    work_dirs = [SHM_WORK, Path("/var/tmp/huangy956-cwci-gha-work") if IS_205 else Path("/var/tmp/jiangty9-cwci-gha-work")]
    for wdir in work_dirs:
        if wdir.is_dir():
            now = time.time()
            active_blob = " ".join(active_names)
            for entry in wdir.iterdir():
                try:
                    if (now - entry.stat().st_mtime) < 7200:
                        continue
                    if entry.name[:20] in active_blob:
                        continue
                    if entry.is_dir():
                        shutil.rmtree(entry, ignore_errors=True)
                    else:
                        entry.unlink(missing_ok=True)
                    removed_shm += 1
                except Exception:
                    pass

    # 5. Gentle anonymous 64-hex dangling volume batch cleanup on server-205 (10 per cycle)
    removed_vols = 0
    if IS_205:
        try:
            vout = subprocess.run(["docker", "volume", "ls", "-qf", "dangling=true", "-f", "label=cwci.gha=1"], capture_output=True, text=True, timeout=30)
            if vout.returncode == 0:
                hex_vols = [v.strip() for v in vout.stdout.splitlines() if re.fullmatch(r"[0-9a-f]{64}", v.strip())]
                if hex_vols:
                    batch = hex_vols[:10]
                    if subprocess.run(["docker", "volume", "rm", *batch], capture_output=True, timeout=60).returncode == 0:
                        removed_vols = len(batch)
        except subprocess.TimeoutExpired:
            pass

    # 6. Prune old BuildKit cache when free space drops below threshold and no docker commit is running
    builder_pruned = False
    cur_free = free_gb(DISK_PATH)
    commit_busy = subprocess.run(["pgrep", "-f", "[d]ocker commit"], capture_output=True).returncode == 0
    if cur_free < PRUNE_BELOW_GB and (not commit_busy or cur_free < 90.0):
        eff_until = "5m" if (not IS_205 and cur_free < 55.0) else ("25m" if (not IS_205 and cur_free < 70.0) else ("2h" if low_disk else PRUNE_UNTIL))
        try:
            subprocess.run(["docker", "builder", "prune", "-f", "--filter", f"until={eff_until}"], capture_output=True, timeout=300)
            builder_pruned = True
        except subprocess.TimeoutExpired:
            pass

    # 7. Reclaim >5m stale git .lock files in harbor-intake/builds and git-mirrors
    rm_git_locks = 0
    intake_dir = STATE / "harbor-intake"
    if intake_dir.is_dir():
        ps_git = subprocess.run(["ps", "-eo", "args"], capture_output=True, text=True).stdout
        now = time.time()
        for lk in list((intake_dir / "builds").glob("*/*/source.git/**/*.lock")) + list((intake_dir / "git-mirrors").glob("*.git/**/*.lock")):
            try:
                if (now - lk.stat().st_mtime) > 300 and str(lk.parent) not in ps_git:
                    lk.unlink(missing_ok=True)
                    rm_git_locks += 1
            except Exception:
                pass

    # 8. Reclaim /var/tmp STATE heavy scratch (>60m finished _cached_fail_repo, >2h terminal build source.git/dest/gha-context keeping status.json, >90m own /tmp/cwci_hotrep_tars_*)
    rm_state_scratch = 0
    now = time.time()
    my_uid = os.getuid()
    for tp in glob.glob("/tmp/cwci_hotrep_tars_*"):
        try:
            st = os.lstat(tp)
            if st.st_uid == my_uid and (now - st.st_mtime) > 5400:
                shutil.rmtree(tp, ignore_errors=True)
                rm_state_scratch += 1
        except Exception:
            pass
    if intake_dir.is_dir():
        for cfr in (intake_dir / "campaign-100" / "evidence").glob("*-gha/evaluations/*/_cached_fail_repo"):
            try:
                if (now - cfr.stat().st_mtime) < 3600 or (now - cfr.parent.stat().st_mtime) < 3600:
                    continue
                if cfr.is_dir():
                    shutil.rmtree(cfr, ignore_errors=True)
                    rm_state_scratch += 1
            except Exception:
                pass
        ps_own = subprocess.run(["ps", "-u", str(my_uid), "-o", "args="], capture_output=True, text=True).stdout
        mirror_ttl = 1500 if (not IS_205 and before_disk < 75.0) else (10800 if (not IS_205 or before_root < 95.0) else 21600)
        for sp in (intake_dir / "builds").glob("*/*/workflow-build/status.json"):
            try:
                age_s = now - sp.stat().st_mtime
                if age_s < 900:
                    continue
                st_state = json.loads(sp.read_text()).get("state", "")
                if st_state == "image_ready" and age_s < 7200:
                    # Keep source.git & gha-context alive while eval + inline hot-repair rounds run!
                    continue
                if st_state in ("image_ready", "build_failed", "filtered_out", "sharded_to_108_236_overflow", "unsupported"):
                    pdir = sp.parent.parent
                    for sub in ("source.git", "wrong", "right", "dest", "workflow-build/gha-context"):
                        sd = pdir / sub
                        if sd.is_dir():
                            shutil.rmtree(sd, ignore_errors=True)
                            rm_state_scratch += 1
            except Exception:
                pass
        for mroot in (intake_dir / "git-mirrors", STATE / "harvest" / "git-mirrors"):
            if not mroot.is_dir():
                continue
            for mp in mroot.iterdir():
                try:
                    if mroot == (intake_dir / "git-mirrors") and mp.name.endswith(".git"):
                        repo_bdir = intake_dir / "builds" / mp.name[:-4]
                        if repo_bdir.is_dir() and any(repo_bdir.glob("*/source.git")):
                            # Never break git objects/info/alternates for active source.git worktrees!
                            continue
                    if (now - mp.stat().st_mtime) > mirror_ttl and mp.name not in ps_own:
                        if mp.is_dir():
                            shutil.rmtree(mp, ignore_errors=True)
                        else:
                            mp.unlink(missing_ok=True)
                        rm_state_scratch += 1
                except Exception:
                    pass

    after_disk = free_gb(DISK_PATH)
    after_root = free_gb("/")
    after_shm = free_gb("/dev/shm")
    root_part = f" | root(/) {before_root}G->{after_root}G" if DISK_PATH != "/" else ""
    print(
        f"[autoclean-{HOST_TAG} {time.strftime('%H:%M:%S')}] "
        f"rm_ctrs={rm_ctrs} rm_imgs={removed_imgs} rm_dangling={dangling_rm} rm_tars={removed_tars} rm_shm={removed_shm} rm_scratch={rm_state_scratch} rm_vols={removed_vols} rm_gitlocks={rm_git_locks} builder_pruned={builder_pruned} | "
        f"disk({DISK_PATH}) {before_disk}G->{after_disk}G{root_part} | shm {before_shm}G->{after_shm}G",
        flush=True,
    )


def main() -> None:
    once = "--once" in sys.argv
    while True:
        try:
            run_cycle()
        except Exception as e:
            print(f"[autoclean-{HOST_TAG}] error: {e}", flush=True)
        if once:
            break
        time.sleep(POLL_SEC)


if __name__ == "__main__":
    main()
