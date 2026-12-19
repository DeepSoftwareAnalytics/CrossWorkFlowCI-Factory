#!/usr/bin/env python3
"""Self-Contained Air-Gapped GitHub Actions Engine (Official MS actions/runner via runner.server).

Zero persistent daemons, zero Forgejo, strict `/mnt/sda` or portable workdir support:
  - Ephemeral in-process `LocalActionServer` (127.0.0.1:0) serves pre-archived Action tarballs
  - `airgap_docker_shim` enforces Docker `--internal` networks, blocks online `docker pull`,
    tags child containers & networks with `cwci.gha=1` + `cwci.gha.run=<id>` for leak-free cleanup,
    caps CPU/memory per job container, bridges Harbor Separate Verifier networks (DooD),
    and mounts `fast_innodb.cnf` for MariaDB/MySQL
  - Cleans up container-created UID-0 files and ephemeral networks/containers automatically
"""
from __future__ import annotations

import os
import shutil
import stat
import subprocess
import tempfile
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

import yaml

from .local_action_server import LocalActionServer
from .normalizer import normalize_repo_workflows

DEFAULT_CONTAINER_RUNTIME_ROOT = Path("/opt/cwci_gha")
DEFAULT_HOST_RUNTIME_ROOT = Path("/mnt/sda/home/jiangty9/CrossWorkflowCIBench/gha-runtime")
DEFAULT_CLEANUP_IMAGE = os.environ.get("CWCI_GHA_CLEANUP_IMAGE", "debian:bookworm")

FAST_INNODB_CNF = """[mysqld]
innodb_flush_log_at_trx_commit = 0
innodb_doublewrite = 0
sync_binlog = 0
"""


@dataclass
class EnginePaths:
    runner_client: Path
    tarballs_dir: Path
    mirrors_dir: Path
    shim_dir: Path
    fast_innodb_shared_path: Path
    shared_work_root: Path
    node20_dir: Path

    @classmethod
    def from_env(
        cls,
        root: Path | None = None,
        shared_work_root: Path | None = None,
    ) -> "EnginePaths":
        env_root = os.environ.get("CWCI_GHA_ROOT") or os.environ.get("CI_BENCH_GHA_ROOT")
        if root is not None:
            r = Path(root)
        elif env_root:
            r = Path(env_root)
        elif DEFAULT_CONTAINER_RUNTIME_ROOT.is_dir():
            r = DEFAULT_CONTAINER_RUNTIME_ROOT
        elif DEFAULT_HOST_RUNTIME_ROOT.is_dir():
            r = DEFAULT_HOST_RUNTIME_ROOT
        elif (Path.home() / "cwci-local" / "gha-runtime").is_dir():
            r = Path.home() / "cwci-local" / "gha-runtime"
        else:
            r = Path("/tmp/cwci_gha_runtime")

        env_work = os.environ.get("CWCI_GHA_WORK_ROOT") or os.environ.get("CI_BENCH_GHA_WORK_ROOT")
        sw = Path(shared_work_root or env_work or "/tmp/cwci_gha_work")
        if shared_work_root is None and str(sw).startswith("/dev/shm"):
            try:
                if shutil.disk_usage("/dev/shm").free < 18 * (1024 ** 3):
                    repo_parent = Path(__file__).resolve().parents[3]
                    alt_sdc = repo_parent / f"cwci-gha-work-{os.getuid()}"
                    if shutil.disk_usage(repo_parent).free >= 80 * (1024 ** 3):
                        sw = alt_sdc
                    else:
                        sw = Path(f"/var/tmp/{sw.name or f'cwci-gha-work-{os.getuid()}'}")
            except OSError:
                pass
        sw.mkdir(parents=True, exist_ok=True)
        shim_dir = r / "bin" / "airgap_docker_shim"
        shim_dir.mkdir(parents=True, exist_ok=True)
        fast_cnf = sw / "fast_innodb.cnf"
        if not fast_cnf.exists():
            fast_cnf.write_text(FAST_INNODB_CNF, encoding="utf-8")
            fast_cnf.chmod(0o644)
        node20_cand = r / "bin" / "node20"
        try:
            if not (node20_cand / "bin" / "node").exists():
                alt_node20 = Path("/root/.local/share/runner.server/node20")
                if (alt_node20 / "bin" / "node").exists():
                    node20_cand = alt_node20
        except OSError:
            pass
        return cls(
            runner_client=r / "bin" / "runner_server" / "Runner.Client",
            tarballs_dir=r / "mirrors" / "tarballs",
            mirrors_dir=r / "mirrors" / "actions",
            shim_dir=shim_dir,
            fast_innodb_shared_path=fast_cnf,
            shared_work_root=sw,
            node20_dir=node20_cand,
        )


_OFFLINE_ENV_SH = """# Auto-sourced via BASH_ENV inside offline verifier job containers (CrossWorkFlowCI Engine B)
_cwci_had_e=0; case "$-" in *e*) _cwci_had_e=1; set +e ;; esac
_cwci_had_pf=0; if [ -o pipefail ] 2>/dev/null; then _cwci_had_pf=1; set +o pipefail; fi
for _cwci_pv in http_proxy https_proxy HTTP_PROXY HTTPS_PROXY all_proxy ALL_PROXY; do
  if [ -z "${!_cwci_pv:-}" ]; then
    unset "$_cwci_pv"
  fi
done
unset _cwci_pv
if [ -d /_cwci_offline_bin ]; then
  case "$PATH" in
    /_cwci_offline_bin:*) ;;
    *) export PATH="/_cwci_offline_bin:$PATH" ;;
  esac
fi
if [ -d /root/.cache/mongodb-binaries ]; then
  export MONGOMS_DOWNLOAD_DIR=/root/.cache/mongodb-binaries npm_config_mongoms_download_dir=/root/.cache/mongodb-binaries MONGOMS_LAUNCH_TIMEOUT=60000 npm_config_mongoms_launch_timeout=60000
fi
if [ -d /opt/wheels ]; then
  export UV_FIND_LINKS=/opt/wheels PIP_FIND_LINKS=/opt/wheels
fi
export PIP_DISABLE_PIP_VERSION_CHECK=1
export TURBO_CONCURRENCY="${TURBO_CONCURRENCY:-4}"
unset GIT_DISCOVERY_ACROSS_FILESYSTEM
if [ -n "${UV_PYTHON:-}" ]; then case "$UV_PYTHON" in /*) [ -x "$UV_PYTHON" ] || unset UV_PYTHON ;; esac; fi
if [ "${CARGO_TARGET_DIR:-}" = "target" ]; then unset CARGO_TARGET_DIR; fi
if [ "${XDG_CONFIG_HOME:-}" = "/etc/cwci-xdg" ]; then
  if [ -d /etc/cwci-xdg ]; then mkdir -p /root/.config && cp -rn /etc/cwci-xdg/. /root/.config/ 2>/dev/null || true; fi
  export XDG_CONFIG_HOME=/root/.config
fi
for _cwci_g in /__w/_cwci_offline_bin/git /_cwci_offline_bin/git; do
  if [ -x "$_cwci_g" ] && [ -w /usr/local/bin ]; then
    cp -f "$_cwci_g" /usr/local/bin/git 2>/dev/null || true
    break
  fi
done
for _cwci_ls in /__w/_cwci_offline_bin/lsof /_cwci_offline_bin/lsof; do
  if [ -x "$_cwci_ls" ] && [ ! -x /usr/bin/lsof ] && [ -w /usr/local/bin ]; then
    cp -f "$_cwci_ls" /usr/local/bin/lsof 2>/dev/null || true
    break
  fi
done
mkdir -p -m 0755 /tmp/pytest-of-root 2>/dev/null && chmod 0755 /tmp/pytest-of-root 2>/dev/null || true
if [ ! -s /etc/machine-id ] || [ "$(tr -cd '0-9a-fA-F' </etc/machine-id 2>/dev/null | wc -c)" -ne 32 ]; then
  echo 0123456789abcdef0123456789abcdef >/etc/machine-id 2>/dev/null || true
fi
if [ -d /var/lib/dbus ] && [ ! -s /var/lib/dbus/machine-id ]; then
  cp -f /etc/machine-id /var/lib/dbus/machine-id 2>/dev/null || true
fi
if [ -f /etc/profile.d/cwci-agent-env.sh ]; then
  . /etc/profile.d/cwci-agent-env.sh 2>/dev/null || true
fi
if [ -d /opt/cwci-submodules ] && [ -n "${GITHUB_WORKSPACE:-}" ] && [ -d "${GITHUB_WORKSPACE}" ]; then
  cp -rn /opt/cwci-submodules/. "${GITHUB_WORKSPACE}/" 2>/dev/null || true
fi
if [ -z "${UV_PYTHON:-}" ] && [ -d /opt/wheels ]; then
  _hi_uvp="$(ls -d /opt/eco-cache/uv-python/cpython-3.[0-9]* 2>/dev/null | sed -n 's|.*cpython-3\\.\\([0-9]*\\).*|cp3\\1|p' | sort -V | tail -n 1 || true)"
  _cur_py_tag="${_hi_uvp:-$(python3 -V 2>/dev/null | sed -n 's/^Python 3\\.\\([0-9]*\\).*/cp3\\1/p' || true)}"
  if [ -n "$_cur_py_tag" ] && ls /opt/wheels/*-cp3*-*.whl >/dev/null 2>&1 && ! ls /opt/wheels/*-"${_cur_py_tag}"-*.whl >/dev/null 2>&1; then
    for _try_min in 11 12 13 10 14; do
      if ls /opt/wheels/*-"cp3${_try_min}"-*.whl >/dev/null 2>&1; then
        for _cand_py in /opt/eco-cache/uv-python/*3."${_try_min}"*/bin/python3."${_try_min}" /usr/local/bin/python3."${_try_min}" /usr/bin/python3."${_try_min}" /__t/Python/3."${_try_min}".*/x64/bin/python3; do
          if [ -x "$_cand_py" ]; then
            export UV_PYTHON="$_cand_py"
            break 2
          fi
        done
      fi
    done
  fi
  unset _hi_uvp _cur_py_tag _try_min _cand_py
fi
for _cwci_n in /__w/_cwci_offline_bin/npm /_cwci_offline_bin/npm; do
  if [ -x "$_cwci_n" ]; then
    for _tn in /__t/node/*/*/bin/npm /usr/local/bin/npm; do
      if [ -e "$_tn" ] && ! grep -q 'CWCI_OFFLINE_NPM_SHIM' "$_tn" 2>/dev/null; then
        if [ -L "$_tn" ]; then
          _rt="$(readlink -f "$_tn" 2>/dev/null || true)"
          [ -n "$_rt" ] && ln -sf "$_rt" "${_tn}.cwci-real" 2>/dev/null || true
          rm -f "$_tn" 2>/dev/null || true
        else
          mv -f "$_tn" "${_tn}.cwci-real" 2>/dev/null || true
        fi
        cp -f "$_cwci_n" "$_tn" 2>/dev/null || true
        chmod 755 "$_tn" 2>/dev/null || true
      fi
    done
    break
  fi
done
if [ "$_cwci_had_pf" = "1" ]; then set -o pipefail; fi
if [ "$_cwci_had_e" = "1" ]; then set -e; fi
unset _cwci_had_e _cwci_had_pf
"""

_OFFLINE_APT_SHIM = """#!/usr/bin/env bash
cmd="$(basename "$0")"
has_deb=0
is_net_op=0
for arg in "$@"; do
  case "$arg" in
    *.deb) has_deb=1 ;;
    update|install|upgrade|dist-upgrade|full-upgrade) is_net_op=1 ;;
  esac
done
if [ "$is_net_op" = "1" ] && [ "$has_deb" = "0" ]; then
  echo "[cwci offline R4] skipped pre-baked $cmd $*"
  exit 0
fi
exec "/usr/bin/$cmd" "$@"
"""

_OFFLINE_SUDO_SHIM = """#!/usr/bin/env bash
args=("$@")
i=0
n=${#args[@]}
while [ "$i" -lt "$n" ]; do
  arg="${args[$i]}"
  case "$arg" in
    -u|-g|-C|-h|-p|-r|-t|-T|-U) i=$((i + 2)) ;;
    -*) i=$((i + 1)) ;;
    *=*) i=$((i + 1)) ;;
    apt|apt-get|/usr/bin/apt|/usr/bin/apt-get)
      base="$(basename "$arg")"
      shift $((i + 1))
      exec "/_cwci_offline_bin/$base" "$@"
      ;;
    *) break ;;
  esac
done
if [ -x /opt/harbor-sudo ]; then
  exec /opt/harbor-sudo "$@"
fi
exec /usr/bin/sudo "$@"
"""


_OFFLINE_NPM_SHIM = """#!/usr/bin/env bash
# CWCI_OFFLINE_NPM_SHIM
_sd="$(cd "$(dirname "$0")" && pwd)"
_cp=":${PATH}:"
_cp="${_cp//:${_sd}:/:}"
_cp="${_cp#:}"
_cp="${_cp%:}"
_rn=""
if [ -x "${_sd}/npm.cwci-real" ]; then
  _rn="${_sd}/npm.cwci-real"
fi
if [ -z "$_rn" ]; then
  for _nf in /__t/node/*/*/bin/npm.cwci-real /usr/local/bin/npm.cwci-real /__t/node/*/x64/bin/npm /usr/local/bin/npm /usr/bin/npm; do
    if [ -x "$_nf" ] && ! grep -q 'CWCI_OFFLINE_NPM_SHIM' "$_nf" 2>/dev/null; then _rn="$_nf"; break; fi
  done
fi
if [ -z "$_rn" ]; then
  _cand="$(PATH="$_cp" command -v npm 2>/dev/null || true)"
  if [ -n "$_cand" ] && ! grep -q 'CWCI_OFFLINE_NPM_SHIM' "$_cand" 2>/dev/null; then _rn="$_cand"; fi
fi
if [ -z "$_rn" ]; then
  echo "bash: npm: command not found" >&2
  exit 127
fi
_nd="$(dirname "$_rn")"
export PATH="${_sd}:${_nd}:/usr/local/bin${_cp:+:$_cp}"
if [ "$#" -eq 1 ] && { [ "$1" = "--version" ] || [ "$1" = "-v" ]; } && [ -s /tmp/.cwci_pinned_npm_version ]; then
  cat /tmp/.cwci_pinned_npm_version
  exit 0
fi
_is_inst=0
_is_glob=0
_pkgs=()
for _a in "$@"; do
  case "$_a" in
    install|i|add) _is_inst=1 ;;
    -g|--global|--location=global) _is_glob=1 ;;
    -*) ;;
    *)
      if [ "$_is_inst" = "1" ]; then
        _pkgs+=("$_a")
      fi
      ;;
  esac
done
if [ "$_is_inst" = "1" ] && [ "$_is_glob" = "1" ] && [ "${#_pkgs[@]}" -gt 0 ]; then
  _all_have=1
  _req_npm_ver=""
  for _p in "${_pkgs[@]}"; do
    _base="$_p"
    case "$_base" in
      npm@[0-9]*) _req_npm_ver="${_base#npm@}"; _base="npm" ;;
      @*/*@*) _base="${_base%@*}" ;;
      @*/*) ;;
      *@*) _base="${_base%%@*}" ;;
    esac
    _bin=""
    case "$_base" in
      corepack) _bin="corepack" ;;
      pnpm|@pnpm/exe) _bin="pnpm" ;;
      yarn) _bin="yarn" ;;
      npm) _bin="npm" ;;
      typescript) _bin="tsc" ;;
      tsx) _bin="tsx" ;;
      turbo) _bin="turbo" ;;
    esac
    if [ -z "$_bin" ] || ( [ "$_bin" != "npm" ] && ! PATH="$_cp:$_nd:/usr/local/bin" command -v "$_bin" >/dev/null 2>&1 ); then
      _all_have=0
      break
    fi
  done
  if [ "$_all_have" = "1" ]; then
    if [ -n "$_req_npm_ver" ]; then
      if "$_rn" "$@" --offline >/dev/null 2>&1; then
        rm -f /tmp/.cwci_pinned_npm_version 2>/dev/null || true
        exit 0
      fi
      printf '%s\n' "$_req_npm_ver" >/tmp/.cwci_pinned_npm_version 2>/dev/null || true
    fi
    echo "[cwci offline] using pre-baked global tool(s) for: npm $*" >&2
    exit 0
  fi
fi
exec "$_rn" "$@"
"""


_OFFLINE_GIT_SHIM = """#!/bin/bash
_tdir="${GIT_DIR:-}"
if [ -z "$_tdir" ]; then
  _tdir="$(pwd -P 2>/dev/null || pwd)"
  _prev=""
  for _ga in "$@"; do
    if [ "$_prev" = "-C" ]; then _tdir="$_ga"; _prev=""; continue; fi
    case "$_ga" in -C) _prev="-C" ;; -C*) _tdir="${_ga#-C}" ;; --git-dir=*) _tdir="${_ga#--git-dir=}" ;; esac
  done
fi
_tdir="$(cd "$_tdir" 2>/dev/null && pwd -P || printf "%s" "$_tdir")"
_ws="$(cd "${GITHUB_WORKSPACE:-/app}" 2>/dev/null && pwd -P || printf "%s" "${GITHUB_WORKSPACE:-/app}")"
case "$_tdir" in
  /app|/app/*|"$_ws"|"$_ws"/*) ;;
  *) exec /usr/bin/git "$@" ;;
esac
_top="$(/usr/bin/git -C "$_tdir" rev-parse --show-toplevel 2>/dev/null || true)"
if [ -n "$_top" ]; then
  _top="$(cd "$_top" 2>/dev/null && pwd -P || printf "%s" "$_top")"
  if [ "$_top" != "/app" ] && [ "$_top" != "$_ws" ]; then
    exec /usr/bin/git "$@"
  fi
  if [ "${GITHUB_ACTIONS:-}" = "true" ] || [ "${CI:-}" = "true" ]; then
    if ! /usr/bin/git -C "$_top" rev-parse --verify -q refs/remotes/origin/main >/dev/null 2>&1; then
      if /usr/bin/git -C "$_top" rev-parse --verify -q HEAD~1 >/dev/null 2>&1; then
        /usr/bin/git -C "$_top" update-ref refs/remotes/origin/main HEAD~1 2>/dev/null || true
      else
        /usr/bin/git -C "$_top" update-ref refs/remotes/origin/main HEAD 2>/dev/null || true
      fi
    fi
    case " $* " in
      *" status "*" --porcelain"*|*" --porcelain"*" status "*)
        _out="$(/usr/bin/git "$@")" || exit $?
        printf "%s\\n" "$_out" | /bin/grep -vE "^.. \\.github/(actions|workflows)/" || true
        exit 0 ;;
    esac
    if [ "${1:-}" = "fetch" ]; then
      case " $* " in
        *" file://"*|*" /tmp/"*|*" ./"*|*" ../"*) ;;
        *) if [ "${CARGO_NET_OFFLINE:-}" = "true" ] || [ "${UV_OFFLINE:-}" = "1" ]; then exit 0; fi
           case " $* " in *origin*main*) exit 0 ;; esac ;;
      esac
    fi
  fi
elif [ "$_tdir" = "/app" ] || [ "$_tdir" = "$_ws" ]; then
  case "${1:-}" in
    status|diff) exit 0 ;;
    config)
      case " $* " in
        *" --global "*|*" --system "*|*" --file "*|*" -f "*|*" --get"*|*" --list"*|*" -l "*) ;;
        *) exit 0 ;;
      esac ;;
  esac
fi
exec /usr/bin/git "$@"
"""


_OFFLINE_LSOF_SHIM = """#!/usr/bin/env bash
if [ -x /usr/bin/lsof ]; then exec /usr/bin/lsof "$@"; fi
exec python3 - "$@" <<'PY'
import glob, os, sys
args = sys.argv[1:]
terse = "-t" in args
listen_only = any("LISTEN" in a.upper() for a in args)
port = None
for i, a in enumerate(args):
    if a == "-i" and i + 1 < len(args) and ":" in args[i + 1]:
        try: port = int(args[i + 1].rsplit(":", 1)[1])
        except Exception: pass
    elif a.startswith("-i") and ":" in a:
        try: port = int(a.rsplit(":", 1)[1])
        except Exception: pass
if port is None:
    sys.exit(1)
inodes = set()
for tf in ("/proc/net/tcp", "/proc/net/tcp6"):
    if not os.path.isfile(tf): continue
    for ln in open(tf, errors="ignore").read().splitlines()[1:]:
        ps = ln.split()
        if len(ps) < 10: continue
        try: lp = int(ps[1].rsplit(":", 1)[1], 16)
        except Exception: continue
        if lp != port: continue
        if listen_only and ps[3].upper() != "0A": continue
        inodes.add(ps[9])
if not inodes:
    sys.exit(1)
pids = []
for fd in glob.glob("/proc/[0-9]*/fd/*"):
    try:
        tgt = os.readlink(fd)
        if tgt.startswith("socket:[") and tgt[8:-1] in inodes:
            pid = fd.split("/")[2]
            if pid not in pids:
                pids.append(pid)
    except Exception:
        pass
if not pids:
    sys.exit(1)
for pid in pids:
    if terse:
        print(pid)
    else:
        print(f"proc {pid} root 0u IPv4 0 0t0 TCP *:{port} (LISTEN)")
PY
"""


def _atomic_write_if_changed(path: Path, body: str, mode: int) -> None:
    try:
        if path.is_file() and path.read_text(encoding="utf-8", errors="ignore") == body:
            if (path.stat().st_mode & 0o777) == mode:
                return
    except OSError:
        pass
    tmp = path.parent / f".{path.name}.{os.getpid()}.{uuid.uuid4().hex[:8]}.tmp"
    try:
        tmp.write_text(body, encoding="utf-8")
        tmp.chmod(mode)
        os.replace(tmp, path)
    finally:
        try:
            if tmp.exists():
                tmp.unlink()
        except OSError:
            pass


def _ensure_offline_runtime_helpers(shared_work_root: Path) -> tuple[Path, Path]:
    env_sh = shared_work_root / "_cwci_offline_env.sh"
    bin_dir = shared_work_root / "_cwci_offline_bin"
    bin_dir.mkdir(parents=True, exist_ok=True)
    _atomic_write_if_changed(env_sh, _OFFLINE_ENV_SH, 0o644)
    for name, body in (("apt-get", _OFFLINE_APT_SHIM), ("apt", _OFFLINE_APT_SHIM), ("sudo", _OFFLINE_SUDO_SHIM), ("npm", _OFFLINE_NPM_SHIM), ("git", _OFFLINE_GIT_SHIM), ("lsof", _OFFLINE_LSOF_SHIM)):
        _atomic_write_if_changed(bin_dir / name, body, 0o755)
    return env_sh, bin_dir


def ensure_airgap_docker_shim(paths: EnginePaths) -> Path:
    """Write hardened airgap_docker_shim enforcing --internal networks, offline pulls, resource caps, and labels."""
    offline_env_sh, offline_bin_dir = _ensure_offline_runtime_helpers(paths.shared_work_root)
    shim = paths.shim_dir / "docker"
    script = f"""#!/usr/bin/env bash
# Hermetic Air-Gap Docker Shim for Official Microsoft actions/runner (CrossWorkFlowCI Engine B)
REAL_DOCKER="/usr/bin/docker"
FAST_INNODB_CNF="{paths.fast_innodb_shared_path}"
OFFLINE_ENV_SH="{offline_env_sh}"
OFFLINE_BIN_DIR="{offline_bin_dir}"
RUN_LABEL="${{CWCI_GHA_RUN_ID:-unknown}}"
JOB_CPUS="${{CWCI_GHA_JOB_CPUS:-24}}"
JOB_MEM="${{CWCI_GHA_JOB_MEMORY:-16g}}"

if [ "${{1:-}}" = "pull" ]; then
  img=""
  for a in "${{@:2}}"; do
    case "$a" in -*) ;; *) img="$a" ;; esac
  done
  if [ -n "$img" ] && "$REAL_DOCKER" image inspect "$img" >/dev/null 2>&1; then
    echo "[airgap-docker-shim] offline local image present: $img (skipping pull)"
    exit 0
  fi
  echo "[airgap-docker-shim] BLOCKED online docker pull for missing image: $img" >&2
  exit 1

elif [ "${{1:-}}" = "network" ] && [ "${{2:-}}" = "create" ]; then
  shift 2
  exec "$REAL_DOCKER" network create --internal --label cwci.gha=1 --label "cwci.gha.run=$RUN_LABEL" "$@"

elif [ "${{1:-}}" = "network" ] && [ "${{2:-}}" = "prune" ]; then
  # Never let a fast finishing parallel job prune another in-flight job's freshly created
  # github_network_* before `docker start` (all cwci.gha.run=$RUN_LABEL networks are reaped in finally).
  exit 0

elif [ "${{1:-}}" = "create" ]; then
  is_mysql_db=0
  is_pg_db=0
  pg_tmpfs_dir=/var/lib/postgresql/data
  is_job_img=0
  has_health_cmd=0
  has_tmp_tmpfs=0
  for a in "${{@:2}}"; do
    case "$a" in
      --health-cmd|--health-cmd=*) has_health_cmd=1 ;;
      --tmpfs=/tmp|--tmpfs=/tmp:*|/tmp|/tmp:*) has_tmp_tmpfs=1 ;;
      mariadb:*|mysql:*|*/mariadb:*|*/mysql:*) is_mysql_db=1 ;;
      postgres:1[89]*|*/postgres:1[89]*|postgres:2[0-9]*|*/postgres:2[0-9]*|postgres:latest|*/postgres:latest|*pg1[89]*) is_pg_db=1; pg_tmpfs_dir=/var/lib/postgresql ;;
      postgres:*|*/postgres:*|pgvector/*|*/pgvector/*|postgis/*|*/postgis/*|timescale/*|*/timescale/*) is_pg_db=1 ;;
      hardci-gha:*|*/hardci-gha:*|sha256:[0-9a-f]*) is_job_img=1 ;;
    esac
  done
  shift 1
  extra_args=(--label cwci.gha=1 --label "cwci.gha.run=$RUN_LABEL" --cpus "$JOB_CPUS" --memory "$JOB_MEM" --sysctl net.ipv6.conf.all.disable_ipv6=0 --security-opt seccomp=unconfined)
  if [ "$is_job_img" = "1" ]; then
    extra_args+=(--init --shm-size=2g --cap-drop=DAC_OVERRIDE --cap-drop=DAC_READ_SEARCH)
    if [ "$has_tmp_tmpfs" = "0" ]; then
      extra_args+=(--tmpfs /tmp:rw,exec,size=6g)
    fi
    if [ -f "$OFFLINE_ENV_SH" ] && [ -d "$OFFLINE_BIN_DIR" ]; then
      extra_args+=(-v "${{OFFLINE_ENV_SH}}:/_cwci_offline_env.sh:ro" -v "${{OFFLINE_BIN_DIR}}:/_cwci_offline_bin:ro" -e "BASH_ENV=/_cwci_offline_env.sh")
    fi
  fi
  if [ -n "${{CWCI_GHA_JOB_CACHE_DIR:-}}" ] && [ -d "${{CWCI_GHA_JOB_CACHE_DIR}}" ]; then
    extra_args+=(-v "${{CWCI_GHA_JOB_CACHE_DIR}}:/_cwci_job_cache")
  fi
  if [ "$is_mysql_db" = "1" ] && [ -f "$FAST_INNODB_CNF" ]; then
    extra_args+=(--tmpfs /var/lib/mysql:rw,size=1g,mode=1777 -v "${{FAST_INNODB_CNF}}:/etc/mysql/conf.d/zz-ci-fast.cnf:ro")
    if [ "$has_health_cmd" = "1" ]; then
      extra_args+=(--health-start-period=45s)
    fi
  fi
  if [ "$is_pg_db" = "1" ]; then
    extra_args+=(--tmpfs "${{pg_tmpfs_dir}}:rw,size=1g,mode=1777" -e POSTGRES_INITDB_ARGS=--nosync)
    if [ "$has_health_cmd" = "1" ]; then
      extra_args+=(--health-start-period=45s)
    fi
  fi
  cid=$("$REAL_DOCKER" create "${{extra_args[@]}}" "$@")
  rc=$?
  VNET="${{CWCI_VERIFIER_NETWORK:-${{CI_BENCH_VERIFIER_NETWORK:-}}}}"
  if [ $rc -eq 0 ] && [ -n "$VNET" ] && [ -n "$cid" ]; then
    vnet_internal=$("$REAL_DOCKER" network inspect --format '{{{{.Internal}}}}' "$VNET" 2>/dev/null || echo "false")
    if [ "$vnet_internal" = "true" ]; then
      "$REAL_DOCKER" network connect "$VNET" "$cid" >/dev/null 2>&1 || true
    else
      echo "[airgap-docker-shim] REFUSING to connect child container $cid to non-internal network: $VNET" >&2
    fi
  fi
  printf '%s\\n' "$cid"
  exit $rc

elif [ "${{1:-}}" = "start" ]; then
  "$REAL_DOCKER" "$@"
  _rc=$?
  if [ $_rc -eq 0 ]; then
    for _cid in "${{@:2}}"; do
      case "$_cid" in -*) continue ;; esac
      "$REAL_DOCKER" exec "$_cid" sh -c 'if [ -d /__t ]; then [ -d /opt/cwci-toolcache ] && cp -an /opt/cwci-toolcache/. /__t/ 2>/dev/null || true; if [ -x /usr/local/bin/node ]; then _nv=$(/usr/local/bin/node -v 2>/dev/null | sed "s/^v//"); if [ -n "$_nv" ] && [ ! -e "/__t/node/$_nv/x64.complete" ]; then mkdir -p "/__t/node/$_nv/x64/bin" && for _nb in node npm npx corepack pnpm yarn; do [ -e "/usr/local/bin/$_nb" ] && ln -sf "/usr/local/bin/$_nb" "/__t/node/$_nv/x64/bin/$_nb"; done; touch "/__t/node/$_nv/x64.complete"; fi; fi; fi' >/dev/null 2>&1 || true
    done
  fi
  exit $_rc

elif [ "${{1:-}}" = "inspect" ]; then
  _iargs=()
  _p1='{{{{if .Config.Healthcheck}}}}'
  _p2='{{{{if and .Config.Healthcheck .State.Health}}}}'
  for _ia in "$@"; do
    case "$_ia" in
      *".State.Health.Status"*)
        _ia="${{_ia//$_p1/$_p2}}"
        ;;
    esac
    _iargs+=("$_ia")
  done
  exec "$REAL_DOCKER" "${{_iargs[@]}}"

else
  exec "$REAL_DOCKER" "$@"
fi
"""
    shim.write_text(script, encoding="utf-8")
    shim.chmod(shim.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return shim


def _setup_verifier_internal_bridge(run_id: str) -> tuple[str | None, str | None, list[str], str | None]:
    """Ensure the verifier container talks to DooD job containers ONLY over a `--internal` bridge.

    Returns `(airgap_net, net_owner, disconnected_nets, created_net)`.
    When running inside a container whose Docker network is NOT `--internal` (e.g. Harbor's
    default compose bridge paired with an egress sidecar), attaching child containers directly
    to that bridge would grant child containers external internet access. Instead, we create a
    dedicated `--internal` network for `run_id`, attach the verifier's netns owner to it, and
    temporarily detach non-internal bridges so `Runner.Client` binds to the `--internal` IP
    and child containers never receive a default gateway or DNS route to the internet.
    """
    if not Path("/.dockerenv").exists():
        return None, None, [], None
    try:
        hn = subprocess.check_output(["hostname"], text=True, timeout=10).strip()
        if not hn:
            return None, None, [], None
        net_mode = subprocess.check_output(
            ["/usr/bin/docker", "inspect", "--format", "{{.HostConfig.NetworkMode}}", hn],
            text=True,
            timeout=10,
        ).strip()
        if net_mode == "none" or net_mode == "host":
            return None, None, [], None
        net_owner = net_mode.split(":", 1)[1] if net_mode.startswith("container:") else hn
        nets = subprocess.check_output(
            [
                "/usr/bin/docker",
                "inspect",
                "--format",
                "{{range $k,$v := .NetworkSettings.Networks}}{{$k}} {{end}}",
                net_owner,
            ],
            text=True,
            timeout=10,
        ).strip().split()
    except Exception:
        return None, None, [], None

    internal_nets: list[str] = []
    non_internal_nets: list[str] = []
    for n in nets:
        try:
            is_int = subprocess.check_output(
                ["/usr/bin/docker", "network", "inspect", "--format", "{{.Internal}}", n],
                text=True,
                timeout=10,
            ).strip().lower()
        except Exception:
            is_int = "false"
        if is_int == "true":
            internal_nets.append(n)
        else:
            non_internal_nets.append(n)

    if internal_nets and not non_internal_nets:
        return internal_nets[0], net_owner, [], None

    airgap_net = f"cwci_airgap_{run_id}"
    try:
        subprocess.run(
            [
                "/usr/bin/docker",
                "network",
                "create",
                "--internal",
                "--label",
                "cwci.gha=1",
                "--label",
                f"cwci.gha.run={run_id}",
                airgap_net,
            ],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=20,
        )
        subprocess.run(
            ["/usr/bin/docker", "network", "connect", airgap_net, net_owner],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=20,
        )
    except Exception:
        subprocess.run(
            ["/usr/bin/docker", "network", "rm", airgap_net],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=15,
        )
        return (internal_nets[0] if internal_nets else None), net_owner, [], None

    disconnected: list[str] = []
    for n in non_internal_nets:
        res = subprocess.run(
            ["/usr/bin/docker", "network", "disconnect", n, net_owner],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=15,
        )
        if res.returncode == 0:
            disconnected.append(n)
    return airgap_net, net_owner, disconnected, airgap_net


def _teardown_verifier_internal_bridge(
    net_owner: str | None,
    disconnected_nets: list[str],
    created_net: str | None,
) -> None:
    """Restore original verifier networks and detach/remove ephemeral `--internal` bridge."""
    if not net_owner:
        return
    for n in disconnected_nets:
        try:
            subprocess.run(
                ["/usr/bin/docker", "network", "connect", n, net_owner],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=15,
            )
        except Exception:
            pass
    if created_net:
        try:
            subprocess.run(
                ["/usr/bin/docker", "network", "disconnect", "-f", created_net, net_owner],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=15,
            )
        except Exception:
            pass
        try:
            subprocess.run(
                ["/usr/bin/docker", "network", "rm", created_net],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=15,
            )
        except Exception:
            pass


def _cleanup_run_docker_resources(run_id: str) -> None:
    """Reap any child containers and --internal networks left over from a single run_id."""
    try:
        cids = subprocess.run(
            ["/usr/bin/docker", "ps", "-aq", "--filter", f"label=cwci.gha.run={run_id}"],
            capture_output=True,
            text=True,
            timeout=20,
        )
        if cids.returncode == 0 and cids.stdout.strip():
            subprocess.run(
                ["/usr/bin/docker", "rm", "-f", *cids.stdout.split()],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=30,
            )
    except Exception:
        pass
    try:
        nids = subprocess.run(
            ["/usr/bin/docker", "network", "ls", "-q", "--filter", f"label=cwci.gha.run={run_id}"],
            capture_output=True,
            text=True,
            timeout=20,
        )
        if nids.returncode == 0 and nids.stdout.strip():
            subprocess.run(
                ["/usr/bin/docker", "network", "rm", *nids.stdout.split()],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=30,
            )
    except Exception:
        pass


def _apply_seed_artifacts_job(
    wf_dir: Path,
    seed_cfg: dict[str, Any],
    runner_label: str,
) -> None:
    """Declaratively replace a heavy cross-compile build job with a Warm-Snapshot artifact seed job."""
    wf_file = wf_dir / seed_cfg["workflow"]
    if not wf_file.exists():
        return
    doc = yaml.safe_load(wf_file.read_text(encoding="utf-8"))
    if True in doc and "on" not in doc:
        doc["on"] = doc.pop(True)

    seed_job_id = seed_cfg.get("seed_job_id", "build")
    steps: list[dict[str, Any]] = [{"uses": "actions/checkout@v4"}]
    if seed_cfg.get("prepare_command"):
        steps.append({"name": "Stage prebuilt Warm-Snapshot artifacts", "run": seed_cfg["prepare_command"]})
    for art in seed_cfg.get("artifacts", []):
        steps.append({
            "uses": "actions/upload-artifact@v4",
            "with": {"name": art["name"], "path": art["path"]},
        })

    doc["jobs"][seed_job_id] = {
        "name": seed_cfg.get("seed_job_name", "Seed Warm-Snapshot Build Artifacts"),
        "runs-on": runner_label,
        "steps": steps,
    }
    for consumer in seed_cfg.get("consumer_jobs", []):
        if consumer in doc["jobs"]:
            doc["jobs"][consumer]["needs"] = [seed_job_id]
    wf_file.write_text(yaml.safe_dump(doc, sort_keys=False), encoding="utf-8")


@dataclass
class GhaRunResult:
    all_passed: bool
    exit_code: int
    elapsed_sec: float
    workflows_run: list[str] = field(default_factory=list)
    workflow_outcomes: list[str] = field(default_factory=list)
    job_outcomes: list[str] = field(default_factory=list)
    artifacts_produced: list[str] = field(default_factory=list)
    normalization_report: dict[str, Any] = field(default_factory=dict)
    raw_log: str = ""
    timed_out: bool = False

    def to_dict(self, include_log: bool = False) -> dict[str, Any]:
        d = {
            "all_passed": self.all_passed,
            "exit_code": self.exit_code,
            "elapsed_sec": self.elapsed_sec,
            "timed_out": self.timed_out,
            "workflows_run": self.workflows_run,
            "workflow_outcomes": self.workflow_outcomes,
            "job_outcomes": self.job_outcomes,
            "artifacts_produced": self.artifacts_produced,
            "normalization_summary": {
                "kept_workflows": [
                    w["file"] for w in self.normalization_report.get("workflows", []) if w.get("status") == "kept"
                ],
                "service_images": self.normalization_report.get("discovered_service_images", []),
                "external_actions": self.normalization_report.get("discovered_external_actions", []),
            },
        }
        if include_log:
            d["raw_log"] = self.raw_log
        return d


def _inspect_image_env(image: str) -> dict[str, str]:
    """Read ENV key=value pairs baked into a Docker image so R4 doesn't clobber them."""
    try:
        res = subprocess.run(
            ["/usr/bin/docker", "image", "inspect", "--format", "{{range .Config.Env}}{{println .}}{{end}}", image],
            capture_output=True,
            text=True,
            timeout=15,
        )
        if res.returncode != 0:
            return {}
        out: dict[str, str] = {}
        for line in res.stdout.splitlines():
            if "=" in line:
                k, v = line.split("=", 1)
                out[k] = v
        return out
    except Exception:
        return {}


def _stage_node20_on_shared_work(epaths: EnginePaths) -> Path:
    """Ensure Runner.Server's node20 (and node24 alias) runtimes live on shared_work_root so DooD child mounts succeed."""
    xdg_data = epaths.shared_work_root / "xdg_data"
    for ver in ("node20", "node24"):
        rs_node = xdg_data / "runner.server" / ver
        if not (rs_node / "bin" / "node").exists() and (epaths.node20_dir / "bin" / "node").exists():
            rs_node.parent.mkdir(parents=True, exist_ok=True)
            tmp_dst = xdg_data / "runner.server" / f".{ver}_tmp_{os.getpid()}_{uuid.uuid4().hex[:6]}"
            try:
                shutil.copytree(epaths.node20_dir, tmp_dst, dirs_exist_ok=True)
                try:
                    tmp_dst.rename(rs_node)
                except OSError:
                    # Another concurrent worker already staged rs_node
                    shutil.rmtree(tmp_dst, ignore_errors=True)
            except Exception:
                shutil.rmtree(tmp_dst, ignore_errors=True)
    return xdg_data


def backfill_external_paths_filter_outputs(
    repo_dir: Path,
    norm_out: Path,
    *,
    source_git: Path | None = None,
    sha: str = "",
) -> None:
    """Populate dorny/paths-filter outputs when `with.filters` points to an external JSON/YAML file."""
    import json, re
    orig_wf_dir = Path(repo_dir) / ".github" / "workflows"
    if not orig_wf_dir.is_dir() or not Path(norm_out).is_dir():
        return
    for nwf in sorted(Path(norm_out).glob("*.y*ml")):
        owf = orig_wf_dir / nwf.name
        if not owf.is_file():
            continue
        otxt = owf.read_text(encoding="utf-8", errors="replace")
        if "paths-filter" not in otxt:
            continue
        try:
            odoc = yaml.safe_load(otxt)
            ndoc = yaml.safe_load(nwf.read_text(encoding="utf-8", errors="replace"))
        except Exception:
            continue
        if not isinstance(odoc, dict) or not isinstance(ndoc, dict):
            continue
        ojobs = odoc.get("jobs") if isinstance(odoc.get("jobs"), dict) else {}
        njobs = ndoc.get("jobs") if isinstance(ndoc.get("jobs"), dict) else {}
        dirty = False
        for jid, oj in ojobs.items():
            nj = njobs.get(jid)
            if not isinstance(oj, dict) or not isinstance(nj, dict):
                continue
            for ostep in oj.get("steps") or []:
                if not isinstance(ostep, dict) or "paths-filter" not in str(ostep.get("uses") or ""):
                    continue
                sid = str(ostep.get("id") or "").strip()
                fval = str(((ostep.get("with") or {}).get("filters")) or "").strip().removeprefix("./")
                if not sid or not fval or "\n" in fval or ":" in fval or ".." in fval.split("/"):
                    continue
                fp = (Path(repo_dir) / fval).resolve()
                fdoc = None
                try:
                    if fp.is_file() and fp.is_relative_to(Path(repo_dir).resolve()):
                        fdoc = yaml.safe_load(fp.read_text(encoding="utf-8", errors="replace"))
                    elif source_git is not None and sha and Path(source_git).is_dir():
                        gs = subprocess.run(
                            ["git", "-C", str(source_git), "show", f"{sha}:{fval}"],
                            capture_output=True, text=True, timeout=10, check=False,
                        )
                        if gs.returncode == 0 and gs.stdout.strip():
                            fdoc = yaml.safe_load(gs.stdout)
                except Exception:
                    continue
                if not isinstance(fdoc, dict):
                    continue
                keys = [k for k in fdoc.keys() if isinstance(k, str) and re.fullmatch(r"[A-Za-z0-9_-]+", k)]
                if not keys:
                    continue
                for nstep in nj.get("steps") or []:
                    if isinstance(nstep, dict) and str(nstep.get("id") or "").strip() == sid:
                        lines = [f'echo "{k}=true" >> "$GITHUB_OUTPUT"' for k in keys]
                        lines.append('echo "any_changed=true" >> "$GITHUB_OUTPUT"')
                        lines.append(f'echo \'changes={json.dumps(keys)}\' >> "$GITHUB_OUTPUT"')
                        nstep["run"] = "\n".join(lines) + "\n"
                        dirty = True
        if dirty:
            if True in ndoc and "on" not in ndoc:
                ndoc["on"] = ndoc.pop(True)
            nwf.write_text(yaml.safe_dump(ndoc, sort_keys=False), encoding="utf-8")


def run_workflows_airgapped(
    repo_dir: Path,
    *,
    repo_slug: str,
    runner_label: str,
    runner_image: str,
    paths: EnginePaths | None = None,
    allowed_workflows: list[str] | None = None,
    allowed_jobs: dict[str, list[str]] | None = None,
    service_image_overrides: dict[str, str] | None = None,
    matrix_pin: dict[str, list[Any]] | None = None,
    seed_artifacts: dict[str, Any] | None = None,
    extra_workflows: dict[str, str] | None = None,
    post_normalize_hook: Callable[[Path], None] | None = None,
    parallel: int = 2,
    timeout_sec: int = 900,
    cleanup_image: str = DEFAULT_CLEANUP_IMAGE,
) -> GhaRunResult:
    """Execute normalized real `.github/workflows/*.yml` for `repo_dir` on air-gapped Engine B."""
    epaths = paths or EnginePaths.from_env()
    ensure_airgap_docker_shim(epaths)

    t0 = time.time()
    run_id = uuid.uuid4().hex[:12]
    td = tempfile.mkdtemp(prefix=f"cwci_gha_{run_id}_", dir=str(epaths.shared_work_root))
    bridge_net_owner: str | None = None
    bridge_disconnected: list[str] = []
    bridge_created_net: str | None = None
    try:
        td_path = Path(td)
        work = td_path / "repo"
        art_dir = td_path / "artifacts"
        log_dir = td_path / "logs"
        runner_dir = td_path / "runner_work"
        job_cache_dir = td_path / "job_cache"
        art_dir.mkdir()
        log_dir.mkdir()
        runner_dir.mkdir()
        job_cache_dir.mkdir()

        shutil.copytree(repo_dir, work, symlinks=True)
        norm_out = td_path / "norm_wf"
        image_env = _inspect_image_env(runner_image)
        rep = normalize_repo_workflows(
            work,
            norm_out,
            action_mirror_mode="passthrough",
            runner_label=runner_label,
            use_prebaked_toolchains=True,
            allowed_workflows=allowed_workflows,
            allowed_jobs=allowed_jobs,
            service_image_overrides=service_image_overrides,
            matrix_pin=matrix_pin,
            normalize_local_actions_in_place=True,
            image_env=image_env,
        )
        backfill_external_paths_filter_outputs(work, norm_out)

        wf_dst = norm_out
        if seed_artifacts:
            _apply_seed_artifacts_job(wf_dst, seed_artifacts, runner_label)
        if extra_workflows:
            for wname, wcontent in extra_workflows.items():
                (wf_dst / wname).write_text(wcontent, encoding="utf-8")
        if post_normalize_hook:
            post_normalize_hook(work)

        wf_names = sorted([f.name for f in wf_dst.glob("*.yml")] + [f.name for f in wf_dst.glob("*.yaml")])
        if not wf_names:
            return GhaRunResult(
                all_passed=False,
                exit_code=2,
                elapsed_sec=round(time.time() - t0, 1),
                normalization_report=rep,
                raw_log="ERROR: zero workflows remained after normalization",
            )

        with LocalActionServer(epaths.tarballs_dir) as srv:
            base_url = srv.base_url
            cmd = [
                str(epaths.runner_client),
                "-C", str(work),
                "-W", str(wf_dst),
                "-P", f"{runner_label}={runner_image}",
                "-P", f"ubuntu-latest={runner_image}",
                "-P", f"ubuntu-24.04={runner_image}",
                "-P", f"ubuntu-22.04={runner_image}",
                "-P", f"ubuntu-20.04={runner_image}",
                "--repository", repo_slug,
                "--git-api-server-url", f"{base_url}/api/v1",
                "--git-tarball-url", f"{base_url}/{{0}}/archive/{{1}}.tar.gz",
                "--git-zipball-url", f"{base_url}/{{0}}/archive/{{1}}.zip",
                "--artifact-output-dir", str(art_dir),
                "--log-output-dir", str(log_dir),
                "--runner-directory", str(runner_dir),
                "--parallel", str(parallel),
                "-s", "GITHUB_TOKEN=ghs_offline_dummy_cwci",
                "--var", "system.runner.server.allow_dind=true",
            ]
            local_maps = (
                ("actions/checkout@v4", "actions__checkout__v4"),
                ("actions/upload-artifact@v4", "actions__upload-artifact__v4"),
                ("actions/download-artifact@v4", "actions__download-artifact__v4"),
                ("actions/cache@v4", "actions__cache__v4"),
                ("actions/cache/restore@v4", "actions__cache__v4"),
                ("actions/cache/save@v4", "actions__cache__v4"),
            )
            for ref_name, folder_name in local_maps:
                local_dir = epaths.mirrors_dir / folder_name
                if local_dir.is_dir():
                    cmd.extend(["--local-repository", f"{ref_name}={local_dir}"])
            try:
                import json as _ev_json
                _head_r = subprocess.run(
                    ["git", "-C", str(work), "rev-parse", "HEAD"],
                    capture_output=True, text=True, timeout=5, check=False,
                )
                _head_sha = _head_r.stdout.strip() if _head_r.returncode == 0 and len(_head_r.stdout.strip()) == 40 else ("0" * 40)
                _base_r = subprocess.run(
                    ["git", "-C", str(work), "rev-parse", "HEAD~1"],
                    capture_output=True, text=True, timeout=5, check=False,
                )
                _base_sha = _base_r.stdout.strip() if _base_r.returncode == 0 and len(_base_r.stdout.strip()) == 40 else _head_sha
                _ev_path = td_path / "_cwci_event_payload.json"
                _ev_path.write_text(
                    _ev_json.dumps({
                        "before": _base_sha,
                        "after": _head_sha,
                        "pull_request": {
                            "number": 1,
                            "base": {"sha": _base_sha, "ref": "main"},
                            "head": {"sha": _head_sha, "ref": "cwci-eval"},
                        },
                    }),
                    encoding="utf-8",
                )
                cmd.extend(["-e", str(_ev_path)])
            except Exception:
                pass
            cmd.append("push")

            env = os.environ.copy()
            env["PATH"] = f"{epaths.shim_dir}:{env.get('PATH', '')}"
            env["SYSTEM_RUNNER_SERVER_ALLOW_DIND"] = "true"
            env["DOTNET_SYSTEM_GLOBALIZATION_INVARIANT"] = "1"
            env["DOTNET_gcServer"] = "0"
            env["DOTNET_GCHeapCount"] = "4"
            env["DOTNET_GCHeapHardLimit"] = "0x100000000"
            env["DOTNET_EnableWriteXorExecute"] = "0"
            env["DOTNET_EnableDiagnostics"] = "0"
            env["CWCI_GHA_RUN_ID"] = run_id
            env["CWCI_GHA_JOB_CACHE_DIR"] = str(job_cache_dir)

            xdg_data = _stage_node20_on_shared_work(epaths)
            env["XDG_DATA_HOME"] = str(xdg_data)

            if Path("/.dockerenv").exists():
                airgap_net, bridge_net_owner, bridge_disconnected, bridge_created_net = _setup_verifier_internal_bridge(run_id)
                if airgap_net:
                    env["CWCI_VERIFIER_NETWORK"] = airgap_net
                else:
                    env.pop("CWCI_VERIFIER_NETWORK", None)
                    env.pop("CI_BENCH_VERIFIER_NETWORK", None)

            timed_out = False
            try:
                proc = subprocess.run(
                    cmd,
                    env=env,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    timeout=timeout_sec,
                )
                rc = proc.returncode
                out_txt = proc.stdout or ""
            except subprocess.TimeoutExpired as e:
                timed_out = True
                rc = -1
                raw_out = e.stdout
                out_txt = raw_out.decode("utf-8", errors="replace") if isinstance(raw_out, bytes) else (raw_out or "")
                out_txt += f"\n[CWCI TIMEOUT after {timeout_sec}s]\n"

        elapsed = round(time.time() - t0, 1)
        job_outcomes: list[str] = []
        wf_outcomes: list[str] = []
        for ln in out_txt.splitlines():
            if "Job Completed with Status:" in ln:
                job_outcomes.append(ln.strip())
            elif "Workflow " in ln and "Completed with Status:" in ln:
                wf_outcomes.append(ln.strip())

        artifacts_produced = [str(p.relative_to(art_dir)) for p in art_dir.rglob("*") if p.is_file()]
        return GhaRunResult(
            all_passed=(rc == 0 and not timed_out and len(job_outcomes) > 0),
            exit_code=rc,
            elapsed_sec=elapsed,
            workflows_run=wf_names,
            workflow_outcomes=wf_outcomes,
            job_outcomes=job_outcomes,
            artifacts_produced=artifacts_produced,
            normalization_report=rep,
            raw_log=out_txt,
            timed_out=timed_out,
        )
    finally:
        _teardown_verifier_internal_bridge(bridge_net_owner, bridge_disconnected, bridge_created_net)
        _cleanup_run_docker_resources(run_id)
        try:
            subprocess.run(
                ["/usr/bin/docker", "run", "--rm", "--network", "none", "-v", f"{td}:/cleanup", cleanup_image,
                 "sh", "-c", "rm -rf /cleanup/* /cleanup/.[!.]* 2>/dev/null || true"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=30,
            )
        except Exception:
            pass
        shutil.rmtree(td, ignore_errors=True)
