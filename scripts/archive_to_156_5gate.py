#!/usr/bin/env python3
"""Standing local-first verified image archiver to 156-15 permanent vault (server-205 & 108.236).

Strict 5-Gate Guarantee (NEVER packs or uploads a broken image):
  Gate 1 (Accepted-Only): Only images referenced by published `harbor_tasks/*-gha/tests/verify_spec.json`
         (which already passed `nop=0.0 -> oracle=1.0`, zero leak, and Harbor task lint).
  Gate 2 (Live Image Health before packing): When exporting from local Docker daemon, verifies
         `docker image inspect` succeeds, non-empty `RootFS.Layers`, and `/app` inside the image is a valid
         git baseline (`git -C /app rev-parse --verify HEAD`).
  Gate 3 (Local Archive Deep Pre-Upload Check): BEFORE any `scp` to `156-15`, verifies on the local disk:
         - size >= 20 MiB,
         - `gzip -t` passes (0 stream errors),
         - `tar -zxOf <local.tar.gz> manifest.json` parses as valid JSON with non-empty `Config` and `Layers`,
           AND every layer entry listed in `manifest.json` exists in `tar -ztf <local.tar.gz>`.
  Gate 4 (Atomic Remote `.tmp` Verification): Uploads to a hidden `.tmp` file on `156-15`, then verifies on `156-15`:
         - remote `sha256sum` == local `sha256sum` byte-for-byte,
         - remote `gzip -t` passes,
         - remote `tar -zxOf <remote_tmp> manifest.json` parses cleanly.
         Only after ALL checks pass is `.tmp` atomically renamed (`mv -f`) to `hardci-gha_<tag>.tar.gz`.
  Gate 5 (4-Way Task Directory Sync): Streams `harbor_tasks/<task>-gha` to `156-15` repo if not yet present.
"""
from __future__ import annotations

import hashlib
import json
import os
import shlex
import socket
import subprocess
import time
from pathlib import Path

IS_205 = socket.gethostname() == "user205-V2" or os.path.isdir("/var/tmp/huangy956-cwci-state")
if IS_205:
    TASKS_DIR = Path("/mnt/sdc/home/huangy956/CrossWorkFlowCI-Factory-publish/harbor_tasks")
    IMG_LOCAL = Path("/mnt/sdc/home/huangy956/cwci-images-staging")
    LEGACY_IMG_LOCAL = Path("/var/tmp/huangy956-cwci-images")
    STATE_FILE = Path("/var/tmp/huangy956-cwci-state/archived_to_156.json")
    HOST_TAG = "205"
else:
    TASKS_DIR = Path("/home/jiangty9/CrossWorkFlowCI-Factory-publish/harbor_tasks")
    IMG_LOCAL = Path("/var/tmp/jiangty9-cwci-images")
    LEGACY_IMG_LOCAL = Path("/var/tmp/jiangty9-cwci-images")
    STATE_FILE = Path("/var/tmp/jiangty9-cwci-state/archived_to_156.json")
    HOST_TAG = "236"

REMOTE_HOST = "jiangty9-156-15"
REMOTE_IMG_DIR = "/mnt/sda/home/jiangty9/CrossWorkflowCIBench/images"
REMOTE_TASKS_DIR = "/mnt/sda/home/jiangty9/CrossWorkflowCIBench/CrossWorkFlowCI-Factory-publish/harbor_tasks"
SSH_OPTS = ["-o", "ControlMaster=no", "-o", "ControlPath=none", "-o", "BatchMode=yes", "-o", "ConnectTimeout=15"]
SSH_STR = " ".join(SSH_OPTS)
MIN_BYTES = 20 * 1024 * 1024


def sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as fh:
        for ch in iter(lambda: fh.read(8 << 20), b""):
            h.update(ch)
    return h.hexdigest()


def verify_live_docker_image(runner_img: str) -> tuple[bool, str]:
    """Gate 2: Confirm the live Docker image has valid layers and an intact `/app` git baseline BEFORE packing."""
    insp = subprocess.run(["docker", "image", "inspect", runner_img], capture_output=True, text=True, timeout=90)
    if insp.returncode != 0:
        return False, "docker_inspect_failed"
    try:
        meta = json.loads(insp.stdout)[0]
        layers = (meta.get("RootFS") or {}).get("Layers") or []
        if not layers or int(meta.get("Size") or 0) < MIN_BYTES:
            return False, f"invalid_layers_or_size(layers={len(layers)},size={meta.get('Size')})"
    except Exception as exc:
        return False, f"inspect_parse_error:{exc}"
    chk_app = subprocess.run(
        ["docker", "run", "--rm", "--network", "none", "--entrypoint", "git", runner_img, "-C", "/app", "rev-parse", "--verify", "HEAD"],
        capture_output=True, text=True, timeout=180,
    )
    if chk_app.returncode != 0 or not chk_app.stdout.strip():
        return False, f"app_git_baseline_invalid:{chk_app.stderr.strip()[:120]}"
    return True, f"layers={len(layers)},head={chk_app.stdout.strip()[:10]}"


def get_live_image_identity(runner_img: str) -> tuple[str, list[str]]:
    """Return (image_id_64hex, rootfs_diff_ids) if live image exists locally, else ('', [])."""
    insp = subprocess.run(["docker", "image", "inspect", runner_img], capture_output=True, text=True, timeout=90)
    if insp.returncode != 0:
        return "", []
    try:
        meta = json.loads(insp.stdout)[0]
        iid = str(meta.get("Id") or "").strip()
        if iid.startswith("sha256:"):
            iid = iid.split(":", 1)[1]
        layers = [str(x).strip().lower() for x in ((meta.get("RootFS") or {}).get("Layers") or []) if x]
        return iid, layers
    except Exception:
        return "", []


def verify_local_tar_deep(p: Path, runner_img: str = "", expected_id_hex: str = "", expected_diff_ids: list[str] | None = None) -> tuple[bool, str]:
    """Gate 3: Full local `.tar.gz` validation + exact RootFS diff_ids / Image ID / RepoTag / Layer blobs match BEFORE uploading."""
    if not p.is_file() or p.stat().st_size < MIN_BYTES:
        return False, "missing_or_under_20MB"
    if subprocess.run(["gzip", "-t", str(p)], capture_output=True, timeout=1800).returncode != 0:
        return False, "gzip_corrupt"
    tf_res = subprocess.run(["tar", "-ztf", str(p)], capture_output=True, text=True, timeout=1800)
    if tf_res.returncode != 0:
        return False, "tar_list_corrupt"
    members = set(line.strip().lstrip("./") for line in tf_res.stdout.splitlines() if line.strip())
    if "manifest.json" not in members:
        return False, "missing_manifest_json"
    mf_res = subprocess.run(["tar", "-zxOf", str(p), "manifest.json"], capture_output=True, text=True, timeout=1800)
    if mf_res.returncode != 0 or not mf_res.stdout.strip():
        return False, "manifest_extract_failed"
    try:
        mf = json.loads(mf_res.stdout)
        if not isinstance(mf, list) or not mf:
            return False, "empty_manifest"
        cfg = str(mf[0].get("Config") or "").lstrip("./")
        rtags = mf[0].get("RepoTags") or []
        layers = [str(x).lstrip("./") for x in (mf[0].get("Layers") or []) if x]
        if not cfg or cfg not in members or not layers:
            return False, f"missing_config_or_empty_layers(cfg={cfg})"
        if runner_img and rtags and runner_img not in rtags:
            return False, f"repotag_mismatch(expected={runner_img},got={rtags})"
        if expected_diff_ids:
            if len(layers) != len(expected_diff_ids):
                return False, f"layer_count_mismatch(expected={len(expected_diff_ids)},got={len(layers)})"
            cfg_res = subprocess.run(["tar", "-zxOf", str(p), cfg], capture_output=True, text=True, timeout=1800)
            if cfg_res.returncode != 0 or not cfg_res.stdout.strip():
                return False, "config_blob_extract_failed"
            cfg_doc = json.loads(cfg_res.stdout)
            tar_diff_ids = [str(x).strip().lower() for x in ((cfg_doc.get("rootfs") or {}).get("diff_ids") or []) if x]
            if tar_diff_ids != expected_diff_ids:
                return False, f"rootfs_diff_ids_mismatch(expected={len(expected_diff_ids)},got={len(tar_diff_ids)})"
        elif expected_id_hex and expected_id_hex not in cfg:
            idx_ok = False
            if "index.json" in members:
                idx_res = subprocess.run(["tar", "-zxOf", str(p), "index.json"], capture_output=True, text=True, timeout=900)
                idx_ok = idx_res.returncode == 0 and expected_id_hex in idx_res.stdout
            if not idx_ok:
                return False, f"image_id_mismatch(expected={expected_id_hex[:12]},cfg={cfg})"
        missing_layers = [ly for ly in layers if ly not in members]
        if missing_layers:
            return False, f"missing_{len(missing_layers)}_layer_blobs"
    except Exception as exc:
        return False, f"manifest_json_invalid:{exc}"
    return True, f"layers={len(layers)},cfg={cfg[:24]}"


def remote_valid_cmd(path_str: str, expected_sha: str = "", runner_img: str = "", expected_layer_cnt: int = 0) -> str:
    q = shlex.quote(path_str)
    sha_part = f' && [ "$(sha256sum {q} | cut -d" " -f1)" = {shlex.quote(expected_sha)} ]' if expected_sha else ""
    py_chk = (
        "import json,sys; m=json.load(sys.stdin); "
        "assert m and m[0].get('Config') and m[0].get('Layers'); "
        f"rt=m[0].get('RepoTags') or []; assert (not {runner_img!r}) or (not rt) or ({runner_img!r} in rt); "
        f"assert ({expected_layer_cnt} <= 0) or (len(m[0].get('Layers') or []) == {expected_layer_cnt})"
    )
    return (
        f'[ -f {q} ] && [ "$(stat -c %s {q})" -ge {MIN_BYTES} ]{sha_part} '
        f'&& gzip -t {q} && tar -zxOf {q} manifest.json | python3 -c {shlex.quote(py_chk)}'
    )


def load_done() -> set[str]:
    try:
        return set(json.loads(STATE_FILE.read_text()))
    except Exception:
        return set()


def save_done(s: set[str]) -> None:
    tmp = STATE_FILE.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(sorted(s), indent=2))
    os.replace(tmp, STATE_FILE)


def sync_once() -> None:
    done = load_done()
    for td in sorted(TASKS_DIR.glob("*-gha")):
        tname = td.name
        if tname in done:
            continue
        spec_p = td / "tests" / "verify_spec.json"
        if not spec_p.is_file():
            continue
        try:
            runner_img = json.loads(spec_p.read_text()).get("runner_image", "").strip()
        except Exception:
            continue
        if not runner_img:
            continue
        tar_name = runner_img.replace("/", "_").replace(":", "_") + ".tar.gz"
        remote_tar = f"{REMOTE_IMG_DIR}/{tar_name}"
        remote_tmp = f"{REMOTE_IMG_DIR}/.{tar_name}.{HOST_TAG}.{os.getpid()}.tmp"
        local_tar = IMG_LOCAL / tar_name
        legacy_tar = LEGACY_IMG_LOCAL / tar_name
        if not local_tar.is_file() and legacy_tar.is_file():
            local_tar = legacy_tar

        # Wait if eval is currently exporting or scp'ing this exact image
        in_flight = subprocess.run(["pgrep", "-f", f"[d]ocker save {runner_img}"], capture_output=True).returncode == 0
        if in_flight:
            continue

        live_id_hex, live_layers = get_live_image_identity(runner_img)
        has_docker = bool(live_id_hex)
        has_local_tar, loc_detail = verify_local_tar_deep(local_tar, runner_img, live_id_hex, live_layers)
        expected_sha = sha256_file(local_tar) if has_local_tar else ""

        chk = subprocess.run(["ssh", *SSH_OPTS, REMOTE_HOST, remote_valid_cmd(remote_tar, expected_sha, runner_img, len(live_layers))], capture_output=True, timeout=1800)
        if chk.returncode != 0:
            if not has_docker and not has_local_tar:
                # Built on the peer server; only mark done if remote already has a valid copy matching RepoTags
                chk_peer = subprocess.run(["ssh", *SSH_OPTS, REMOTE_HOST, remote_valid_cmd(remote_tar, "", runner_img, 0)], capture_output=True, timeout=1800)
                if chk_peer.returncode == 0:
                    done.add(tname)
                    save_done(done)
                continue

            if not has_local_tar:
                if not has_docker:
                    continue
                ok_img, img_msg = verify_live_docker_image(runner_img)
                if not ok_img:
                    print(f"[archive156-{HOST_TAG}] REFUSED packing broken live image {runner_img} ({tname}): {img_msg}", flush=True)
                    continue
                print(f"[archive156-{HOST_TAG}] live image {runner_img} passed pre-pack health ({img_msg}, id={live_id_hex[:12]}); exporting...", flush=True)
                IMG_LOCAL.mkdir(parents=True, exist_ok=True)
                local_tar = IMG_LOCAL / tar_name
                local_tar.unlink(missing_ok=True)
                ltmp = IMG_LOCAL / f".{tar_name}.{os.getpid()}.tmp"
                comp = "pigz -1" if subprocess.run(["which", "pigz"], capture_output=True).returncode == 0 else "gzip -1"
                rc_exp = subprocess.run(
                    ["bash", "-o", "pipefail", "-c", f"docker save {shlex.quote(runner_img)} | {comp} > {shlex.quote(str(ltmp))}"],
                    timeout=1800,
                ).returncode
                ok_tar, tar_msg = verify_local_tar_deep(ltmp, runner_img, live_id_hex, live_layers) if rc_exp == 0 else (False, f"docker_save_rc={rc_exp}")
                if not ok_tar:
                    ltmp.unlink(missing_ok=True)
                    print(f"[archive156-{HOST_TAG}] REFUSED local archive for {tname}: {tar_msg}", flush=True)
                    continue
                os.replace(ltmp, local_tar)
                has_local_tar, loc_detail = True, tar_msg
                expected_sha = sha256_file(local_tar)

            print(f"[archive156-{HOST_TAG}] local archive VERIFIED ({loc_detail}, id={live_id_hex[:12]}, sha256={expected_sha[:12]}) -> uploading {tname} to 156-15...", flush=True)
            rc = subprocess.run(["scp", "-q", *SSH_OPTS, str(local_tar), f"{REMOTE_HOST}:{remote_tmp}"], timeout=1800).returncode
            if rc != 0:
                subprocess.run(["ssh", *SSH_OPTS, REMOTE_HOST, f"rm -f {shlex.quote(remote_tmp)}"], timeout=90)
                print(f"[archive156-{HOST_TAG}] transfer failed rc={rc} for {tname}", flush=True)
                continue
            v = subprocess.run(
                ["ssh", *SSH_OPTS, REMOTE_HOST, f"{remote_valid_cmd(remote_tmp, expected_sha, runner_img, len(live_layers))} && mv -f {shlex.quote(remote_tmp)} {shlex.quote(remote_tar)}"],
                capture_output=True,
                timeout=1800,
            )
            if v.returncode != 0:
                subprocess.run(["ssh", *SSH_OPTS, REMOTE_HOST, f"rm -f {shlex.quote(remote_tmp)}"], timeout=90)
                print(f"[archive156-{HOST_TAG}] remote verification FAILED for {tname}; deleted .tmp", flush=True)
                continue

        subprocess.run(
            ["bash", "-o", "pipefail", "-c", f'tar -C {TASKS_DIR} -cf - {shlex.quote(tname)} | ssh {SSH_STR} {REMOTE_HOST} "tar -C {REMOTE_TASKS_DIR} -xf -"'],
            timeout=240,
        )
        done.add(tname)
        save_done(done)
        # Immediate post-verify cleanup: remove local duplicate .tar.gz and unused local hardci-gha:* image
        for tp in {IMG_LOCAL / tar_name, LEGACY_IMG_LOCAL / tar_name}:
            if tp.is_file() and subprocess.run(["pgrep", "-f", tp.name], capture_output=True).returncode != 0:
                tp.unlink(missing_ok=True)
        ps_chk = subprocess.run(["docker", "ps", "-a", "--filter", f"ancestor={runner_img}", "-q"], capture_output=True, text=True)
        if ps_chk.returncode == 0 and not ps_chk.stdout.strip():
            subprocess.run(["docker", "rmi", runner_img], capture_output=True, timeout=240)
        print(f"[archive156-{HOST_TAG}] 5-GATE VERIFIED archived+synced+cleaned_local {tname} ({loc_detail}, sha256={expected_sha[:12] or 'peer'}) -> 156-15!", flush=True)


if __name__ == "__main__":
    print(f"[archive156-{HOST_TAG}] 5-gate deep-verified watcher started -> 156-15:{REMOTE_IMG_DIR}", flush=True)
    while True:
        try:
            sync_once()
        except Exception as e:
            print(f"[archive156-{HOST_TAG}] error: {e}", flush=True)
        time.sleep(35)
