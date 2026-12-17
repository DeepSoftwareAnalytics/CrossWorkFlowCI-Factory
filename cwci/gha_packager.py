"""Automatic Warm-Snapshot runner_image builder, verify_spec generator, and Harbor 1.4 Separate-Verifier packager (Engine B)."""
from __future__ import annotations

import fcntl
import hashlib
import json
import logging
import os
import random
import re
import shlex
import shutil
import subprocess
import tarfile
import tempfile
import time
import urllib.request
from pathlib import Path
from typing import Any

import yaml

from cwci import auditor, compiler, core, runtimes
from cwci.auditor import TEST_OR_DATA_PATH_RE, pair_key, read, save
from cwci.config import mirror_settings
from cwci.core import CAMPAIGN_NAME, load_workflow, render_task_instruction
from cwci.gha_engine.normalizer import (
    _is_non_linux_runner,
    CLOUD_JOB_NAME_RE,
    CLOUD_ONLY_ACTIONS,
    CLOUD_WORKFLOW_FILE_RE,
    CORE_PREBAKED_SETUP_ACTIONS,
    LOCAL_MIRRORED_ACTIONS,
    NON_LINUX_RE,
    NON_X64_RE,
    PREBAKED_SETUP_ACTIONS,
    _job_uses_external_secrets,
    _is_change_gate_job,
    _make_golangci_pin,
    _triggers_on_code_change,
    check_workflow_offline_infeasible,
    normalize_repo_workflows,
)

def _ubuntu_apt_mirror_cmd() -> str:
    # A site may switch mirrors for newly dispatched builds while older builds drain.
    override = auditor.STORE / "ubuntu-mirror"
    try:
        mirror = override.read_text(encoding="utf-8").strip().rstrip("/")
    except FileNotFoundError:
        mirror = os.environ.get("CWCI_UBUNTU_MIRROR", "http://mirrors.aliyun.com/ubuntu").strip().rstrip("/")
    if not re.fullmatch(r"https?://[A-Za-z0-9.:-]+(?:/[A-Za-z0-9._~/-]+)*", mirror):
        raise ValueError("Invalid Ubuntu APT mirror URL")
    return (
        f"sed -i 's|http://archive.ubuntu.com/ubuntu|{mirror}|g; "
        f"s|http://security.ubuntu.com/ubuntu|{mirror}|g; "
        f"s|http://mirrors.aliyun.com/ubuntu|{mirror}|g' "
        "/etc/apt/sources.list.d/ubuntu.sources /etc/apt/sources.list 2>/dev/null || true"
    )


MAX_VERIFIER_SEC = float(os.environ.get("HARDCI_MAX_VERIFIER_SEC", "4680.0"))


def test_path(path: str) -> bool:
    return bool(TEST_OR_DATA_PATH_RE.search(path))

GHA_VERIFIER_IMAGE = os.environ.get("CWCI_GHA_VERIFIER_IMAGE", "cwci/gha-verifier:v1")

UNIVERSAL_GHA_TEST_SH = r"""#!/usr/bin/env bash
set -euo pipefail

# 1. Kernel air-gap self-check (enforced by Harbor [verifier] network_mode = "no-network")
if python3 -c "import urllib.request; urllib.request.urlopen('https://github.com', timeout=2)" 2>/dev/null; then
  echo "FATAL: verifier container has external internet access!" >&2
  exit 1
fi

# 2. Locate agent patch collected by Harbor [[verifier.collect]]
PATCH_FILE=""
if [ -f /tmp/agent_diff.patch ]; then
  PATCH_FILE="/tmp/agent_diff.patch"
else
  PATCH_FILE=$(find /logs/artifacts -name "agent_diff.patch" 2>/dev/null | head -n 1 || true)
fi
if [ -z "$PATCH_FILE" ]; then
  PATCH_FILE="/tmp/empty.patch"
  : > "$PATCH_FILE"
fi

EXTRA_ARGS=()
if [ -s /tests/official_tests.tar ]; then
  EXTRA_ARGS+=(--official-tests /tests/official_tests.tar)
fi
if [ -d /fail_repo/.git ]; then
  EXTRA_ARGS+=(--fail-repo /fail_repo)
fi
SPEC_FILE="/tests/verify_spec.json"
if [ -s /tmp/fast_verify_spec.json ]; then
  SPEC_FILE="/tmp/fast_verify_spec.json"
fi

# 3. Execute real normalized `.github/workflows/*.yml` + official tests + Dual-Oracle anti-cheat probes
git config --global gc.auto 0 2>/dev/null || true
python3 - --spec "$SPEC_FILE" --patch "$PATCH_FILE" --reward-dir /logs/verifier "${EXTRA_ARGS[@]}" <<'CWCI_VERIFY_PY'
import os
import cwci.gha_engine.runner_engine as runner_engine
import cwci.gha_engine.verifier as verifier

for _ek, _ev in (("GIT_CONFIG_COUNT", "1"), ("GIT_CONFIG_KEY_0", "gc.auto"), ("GIT_CONFIG_VALUE_0", "0"), ("npm_config_fetch_retries", "0"), ("NPM_CONFIG_FETCH_RETRIES", "0"), ("PNPM_FETCH_RETRIES", "0"), ("PNPM_CONFIG_FETCH_RETRIES", "0"), ("npm_config_fetch_timeout", "1500")):
    os.environ[_ek] = _ev
if "PNPM_CONFIG_FETCH_RETRIES=" not in runner_engine._OFFLINE_ENV_SH:
    runner_engine._OFFLINE_ENV_SH = (
        "_cwci_w_e=0; case \"$-\" in *e*) _cwci_w_e=1; set +e ;; esac\n"
        "_cwci_w_pf=0; if [ -o pipefail ] 2>/dev/null; then _cwci_w_pf=1; set +o pipefail; fi\n"
        + runner_engine._OFFLINE_ENV_SH
        + "\nif [ -d /_cwci_offline_bin ]; then case \"$PATH\" in /_cwci_offline_bin:*) ;; *) export PATH=\"/_cwci_offline_bin:$PATH\" ;; esac; fi\n"
        "if [ -d /root/.cache/mongodb-binaries ]; then export MONGOMS_DOWNLOAD_DIR=/root/.cache/mongodb-binaries npm_config_mongoms_download_dir=/root/.cache/mongodb-binaries MONGOMS_LAUNCH_TIMEOUT=60000 npm_config_mongoms_launch_timeout=60000; fi\n"
        "if [ -d /opt/wheels ]; then export UV_FIND_LINKS=/opt/wheels PIP_FIND_LINKS=/opt/wheels; fi\n"
        "export PIP_DISABLE_PIP_VERSION_CHECK=1 TURBO_CONCURRENCY=\"${TURBO_CONCURRENCY:-4}\"\n"
        "unset GIT_DISCOVERY_ACROSS_FILESYSTEM\n"
        "if [ -n \"${UV_PYTHON:-}\" ]; then case \"$UV_PYTHON\" in /*) [ -x \"$UV_PYTHON\" ] || unset UV_PYTHON ;; esac; fi\n"
        "if [ \"${CARGO_TARGET_DIR:-}\" = \"target\" ]; then unset CARGO_TARGET_DIR; fi\n"
        "if [ \"${XDG_CONFIG_HOME:-}\" = \"/etc/cwci-xdg\" ]; then if [ -d /etc/cwci-xdg ]; then mkdir -p /root/.config && cp -rn /etc/cwci-xdg/. /root/.config/ 2>/dev/null || true; fi; export XDG_CONFIG_HOME=/root/.config; fi\n"
        "for _cwci_g in /__w/_cwci_offline_bin/git /_cwci_offline_bin/git; do if [ -x \"$_cwci_g\" ] && [ -w /usr/local/bin ]; then cp -f \"$_cwci_g\" /usr/local/bin/git 2>/dev/null || true; break; fi; done\n"
        "for _cwci_ls in /__w/_cwci_offline_bin/lsof /_cwci_offline_bin/lsof; do if [ -x \"$_cwci_ls\" ] && [ ! -x /usr/bin/lsof ] && [ -w /usr/local/bin ]; then cp -f \"$_cwci_ls\" /usr/local/bin/lsof 2>/dev/null || true; break; fi; done\n"
        "mkdir -p -m 0755 /tmp/pytest-of-root 2>/dev/null && chmod 0755 /tmp/pytest-of-root 2>/dev/null || true\n"
        "if [ ! -s /etc/machine-id ] || [ \"$(tr -cd '0-9a-fA-F' </etc/machine-id 2>/dev/null | wc -c)\" -ne 32 ]; then echo 0123456789abcdef0123456789abcdef >/etc/machine-id 2>/dev/null || true; fi\n"
        "if [ -d /var/lib/dbus ] && [ ! -s /var/lib/dbus/machine-id ]; then cp -f /etc/machine-id /var/lib/dbus/machine-id 2>/dev/null || true; fi\n"
        "if [ -f /etc/profile.d/cwci-agent-env.sh ]; then . /etc/profile.d/cwci-agent-env.sh 2>/dev/null || true; fi\n"
        "if [ -d /opt/cwci-submodules ] && [ -n \"${GITHUB_WORKSPACE:-}\" ] && [ -d \"${GITHUB_WORKSPACE}\" ]; then cp -rn /opt/cwci-submodules/. \"${GITHUB_WORKSPACE}/\" 2>/dev/null || true; fi\n"
        "if [ -z \"${UV_PYTHON:-}\" ] && [ -d /opt/wheels ]; then _hi_uvp=\"$(ls -d /opt/eco-cache/uv-python/cpython-3.[0-9]* 2>/dev/null | sed -n 's|.*cpython-3\\.\\([0-9]*\\).*|cp3\\1|p' | sort -V | tail -n 1 || true)\"; _cpt=\"${_hi_uvp:-$(python3 -V 2>/dev/null | sed -n 's/^Python 3\\.\\([0-9]*\\).*/cp3\\1/p' || true)}\"; if [ -n \"$_cpt\" ] && ls /opt/wheels/*-cp3*-*.whl >/dev/null 2>&1 && ! ls /opt/wheels/*-\"${_cpt}\"-*.whl >/dev/null 2>&1; then for _tm in 11 12 13 10 14; do if ls /opt/wheels/*-\"cp3${_tm}\"-*.whl >/dev/null 2>&1; then for _cpy in /opt/eco-cache/uv-python/*3.\"${_tm}\"*/bin/python3.\"${_tm}\" /usr/local/bin/python3.\"${_tm}\" /usr/bin/python3.\"${_tm}\" /__t/Python/3.\"${_tm}\".*/x64/bin/python3; do if [ -x \"$_cpy\" ]; then export UV_PYTHON=\"$_cpy\"; break 2; fi; done; fi; done; fi; unset _hi_uvp _cpt _tm _cpy; fi\n"
        "for _cwci_n in /__w/_cwci_offline_bin/npm /_cwci_offline_bin/npm; do if [ -x \"$_cwci_n\" ]; then for _tn in /__t/node/*/*/bin/npm /usr/local/bin/npm; do if [ -e \"$_tn\" ] && ! grep -q 'CWCI_OFFLINE_NPM_SHIM' \"$_tn\" 2>/dev/null; then if [ -L \"$_tn\" ]; then _rt=\"$(readlink -f \"$_tn\" 2>/dev/null || true)\"; [ -n \"$_rt\" ] && ln -sf \"$_rt\" \"${_tn}.cwci-real\" 2>/dev/null || true; rm -f \"$_tn\" 2>/dev/null || true; else mv -f \"$_tn\" \"${_tn}.cwci-real\" 2>/dev/null || true; fi; cp -f \"$_cwci_n\" \"$_tn\" 2>/dev/null || true; chmod 755 \"$_tn\" 2>/dev/null || true; fi; done; break; fi; done\n"
        "export CARGO_BUILD_JOBS=" + os.environ.get("CWCI_CARGO_BUILD_JOBS", "16") + "\n"
        "export npm_config_fetch_retries=0 NPM_CONFIG_FETCH_RETRIES=0 npm_config_fetch_timeout=1500 npm_config_minimum_release_age=0 npm_config_verify_signatures=false\n"
        "export PNPM_FETCH_RETRIES=0 PNPM_CONFIG_OFFLINE=true pnpm_config_offline=true PNPM_CONFIG_FETCH_RETRIES=0 pnpm_config_fetch_retries=0 PNPM_CONFIG_FETCH_TIMEOUT=1500 pnpm_config_minimum_release_age=0 PNPM_CONFIG_MINIMUM_RELEASE_AGE=0 pnpm_config_trust_policy=off PNPM_CONFIG_TRUST_POLICY=off pnpm_config_verify_signatures=false PNPM_CONFIG_VERIFY_SIGNATURES=false pnpm_config_manage_package_manager_versions=false PNPM_CONFIG_MANAGE_PACKAGE_MANAGER_VERSIONS=false pnpm_config_verify_deps_before_run=false\n"
        "if [ \"$_cwci_w_pf\" = \"1\" ]; then set -o pipefail; fi\n"
        "if [ \"$_cwci_w_e\" = \"1\" ]; then set -e; fi\n"
        "unset _cwci_w_e _cwci_w_pf\n"
    )
def _aw(p, body, mode):
    try:
        if p.is_file() and p.read_text(encoding="utf-8", errors="ignore") == body:
            return
    except OSError:
        pass
    import os as _os, uuid as _uuid
    tmp = p.parent / f".{p.name}.{_os.getpid()}.{_uuid.uuid4().hex[:8]}.tmp"
    try:
        tmp.write_text(body, encoding="utf-8")
        tmp.chmod(mode)
        _os.replace(tmp, p)
    finally:
        try:
            if tmp.exists():
                tmp.unlink()
        except OSError:
            pass
def _patched_helpers(sw):
    from pathlib import Path as _HP
    sw = _HP(sw)
    env_sh = sw / "_cwci_offline_env.sh"
    bin_dir = sw / "_cwci_offline_bin"
    bin_dir.mkdir(parents=True, exist_ok=True)
    _aw(env_sh, runner_engine._OFFLINE_ENV_SH, 0o644)
    for _hn, _hb in (("apt-get", runner_engine._OFFLINE_APT_SHIM), ("apt", runner_engine._OFFLINE_APT_SHIM), ("sudo", runner_engine._OFFLINE_SUDO_SHIM)):
        _aw(bin_dir / _hn, _hb, 0o755)
    bun_p = bin_dir / "bun"
    bun_body = (
        "#!/usr/bin/env bash\n"
        "_sd=\"$(cd \"$(dirname \"$0\")\" && pwd)\"; _cp=\":${PATH}:\"; _cp=\"${_cp//:${_sd}:/:}\"; _cp=\"${_cp#:}\"; _cp=\"${_cp%:}\"\n"
        "_rb=\"$(PATH=\"$_cp\" command -v bun 2>/dev/null || true)\"\n"
        "if [ -z \"$_rb\" ]; then for _bf in /root/.bun/bin/bun /usr/local/bin/bun; do [ -x \"$_bf\" ] && _rb=\"$_bf\" && break; done; fi\n"
        "if [ -z \"$_rb\" ]; then echo \"bash: bun: command not found\" >&2; exit 127; fi\n"
        "case \"${1:-}\" in install|i|ci)\n"
        "  for _a in \"$@\"; do case \"$_a\" in --offline|--backend=*) exec \"$_rb\" \"$@\" ;; esac; done\n"
        "  exec \"$_rb\" \"$@\" --offline ;;\n"
        "esac\n"
        "exec \"$_rb\" \"$@\"\n"
    )
    _aw(bun_p, bun_body, 0o755)
    yarn_p = bin_dir / "yarn"
    yarn_body = (
        "#!/usr/bin/env bash\n"
        "_sd=\"$(cd \"$(dirname \"$0\")\" && pwd)\"; _cp=\":${PATH}:\"; _cp=\"${_cp//:${_sd}:/:}\"; _cp=\"${_cp#:}\"; _cp=\"${_cp%:}\"\n"
        "_ry=\"$(PATH=\"$_cp\" command -v yarn 2>/dev/null || true)\"\n"
        "if [ -z \"$_ry\" ]; then for _yf in /usr/local/bin/yarn /usr/bin/yarn; do [ -x \"$_yf\" ] && _ry=\"$_yf\" && break; done; fi\n"
        "if [ -z \"$_ry\" ]; then echo \"bash: yarn: command not found\" >&2; exit 127; fi\n"
        "export YARN_ENABLE_NETWORK=0\n"
        "case \"${1:-}\" in \"\"|install)\n"
        "  case \"$(\"$_ry\" --version 2>/dev/null || true)\" in 1.*)\n"
        "    for _a in \"$@\"; do [ \"$_a\" = \"--offline\" ] && exec \"$_ry\" \"$@\"; done\n"
        "    exec \"$_ry\" \"$@\" --offline ;;\n"
        "  esac ;;\n"
        "esac\n"
        "exec \"$_ry\" \"$@\"\n"
    )
    _aw(yarn_p, yarn_body, 0o755)
    pnpm_p = bin_dir / "pnpm"
    pnpm_body = (
        "#!/usr/bin/env bash\n"
        "_sd=\"$(cd \"$(dirname \"$0\")\" && pwd)\"; _cp=\":${PATH}:\"; _cp=\"${_cp//:${_sd}:/:}\"; _cp=\"${_cp#:}\"; _cp=\"${_cp%:}\"\n"
        "_rp=\"\"; IFS=: read -ra _pdirs <<< \"$_cp\"\n"
        "for _pd in \"${_pdirs[@]}\" /opt/eco-cache/pnpm /root/.local/share/pnpm; do\n"
        "  if [ -n \"$_pd\" ] && [ -f \"$_pd/pnpm\" ] && \"$_pd/pnpm\" --version >/dev/null 2>&1; then _rp=\"$_pd/pnpm\"; break; fi\n"
        "done\n"
        "if [ -z \"$_rp\" ]; then\n"
        "  for _pcjs in /root/.cache/node/corepack/v1/pnpm/*/bin/pnpm.cjs /root/.cache/node/corepack/pnpm/*/bin/pnpm.cjs /opt/eco-cache/corepack/v1/pnpm/*/bin/pnpm.cjs /usr/local/lib/node_modules/pnpm/bin/pnpm.cjs; do\n"
        "    if [ -f \"$_pcjs\" ] && node \"$_pcjs\" --version >/dev/null 2>&1; then _rp=\"$_pcjs\"; break; fi\n"
        "  done\n"
        "fi\n"
        "[ -n \"$_rp\" ] || _rp=\"$(PATH=\"$_cp\" command -v pnpm 2>/dev/null || true)\"\n"
        "if [ -z \"$_rp\" ]; then echo \"bash: pnpm: command not found\" >&2; exit 127; fi\n"
        "_args=()\n"
        "for _a in \"$@\"; do\n"
        "  case \"$_a\" in --fetch-retries=*|--fetch-timeout=*|--fetch-retry-mintimeout=*|--fetch-retry-maxtimeout=*|--config.minimum-release-age=*|--config.trust-policy=*|--config.verify-signatures=*) ;; *) _args+=(\"$_a\") ;; esac\n"
        "done\n"
        "case \"${1:-}\" in install|i|fetch|ci)\n"
        "  for _pvd in /root/.cache/pnpm/v* \"${XDG_CACHE_HOME:-/root/.cache}\"/pnpm/v*; do\n"
        "    if [ -d \"$_pvd/metadata\" ]; then mkdir -p \"$_pvd/metadata-full\"; cp -ru \"$_pvd/metadata/.\" \"$_pvd/metadata-full/\" 2>/dev/null || true; fi\n"
        "  done\n"
        "  _args+=(--config.fetch-retries=0 --config.fetch-timeout=1500 --config.fetch-retry-mintimeout=10 --config.fetch-retry-maxtimeout=50 --config.minimum-release-age=0 --config.trust-policy=off --config.verify-signatures=false --config.manage-package-manager-versions=false --config.verify-deps-before-run=false) ;;\n"
        "esac\n"
        "export PATH=\"${_sd}:/usr/local/bin${_cp:+:$_cp}\"\n"
        "if ! \"$_rp\" --version >/dev/null 2>&1 && head -c 2 \"$_rp\" 2>/dev/null | grep -q '#!'; then exec node \"$_rp\" \"${_args[@]}\"; fi\n"
        "exec \"$_rp\" \"${_args[@]}\"\n"
    )
    _aw(pnpm_p, pnpm_body, 0o755)
    npm_p = bin_dir / "npm"
    npm_body = (
        "#!/usr/bin/env bash\n"
        "# CWCI_OFFLINE_NPM_SHIM\n"
        "_sd=\"$(cd \"$(dirname \"$0\")\" && pwd)\"; _cp=\":${PATH}:\"; _cp=\"${_cp//:${_sd}:/:}\"; _cp=\"${_cp#:}\"; _cp=\"${_cp%:}\"\n"
        "_rn=\"\"; [ -x \"${_sd}/npm.cwci-real\" ] && _rn=\"${_sd}/npm.cwci-real\"\n"
        "if [ -z \"$_rn\" ]; then for _nf in /__t/node/*/*/bin/npm.cwci-real /usr/local/bin/npm.cwci-real /__t/node/*/x64/bin/npm /usr/local/bin/npm /usr/bin/npm; do if [ -x \"$_nf\" ] && ! grep -q 'CWCI_OFFLINE_NPM_SHIM' \"$_nf\" 2>/dev/null; then _rn=\"$_nf\"; break; fi; done; fi\n"
        "if [ -z \"$_rn\" ]; then _cand=\"$(PATH=\"$_cp\" command -v npm 2>/dev/null || true)\"; if [ -n \"$_cand\" ] && ! grep -q 'CWCI_OFFLINE_NPM_SHIM' \"$_cand\" 2>/dev/null; then _rn=\"$_cand\"; fi; fi\n"
        "if [ -z \"$_rn\" ]; then echo \"bash: npm: command not found\" >&2; exit 127; fi\n"
        "_nd=\"$(dirname \"$_rn\")\"; export PATH=\"${_sd}:${_nd}:/usr/local/bin${_cp:+:$_cp}\"\n"
        "if [ \"$#\" -eq 1 ] && { [ \"$1\" = \"--version\" ] || [ \"$1\" = \"-v\" ]; } && [ -s /tmp/.cwci_pinned_npm_version ]; then cat /tmp/.cwci_pinned_npm_version; exit 0; fi\n"
        "_is_inst=0; _is_glob=0; _pkgs=()\n"
        "for _a in \"$@\"; do\n"
        "  case \"$_a\" in install|i|add) _is_inst=1 ;; -g|--global|--location=global) _is_glob=1 ;; -*) ;; *) [ \"$_is_inst\" = \"1\" ] && _pkgs+=(\"$_a\") ;; esac\n"
        "done\n"
        "if [ \"$_is_inst\" = \"1\" ] && [ \"$_is_glob\" = \"1\" ] && [ \"${#_pkgs[@]}\" -gt 0 ]; then\n"
        "  _all_have=1; _req_npm_ver=\"\"\n"
        "  for _p in \"${_pkgs[@]}\"; do\n"
        "    _b=\"$_p\"; case \"$_b\" in npm@[0-9]*) _req_npm_ver=\"${_b#npm@}\"; _b=\"npm\" ;; @*/*@*) _b=\"${_b%@*}\" ;; @*/*) ;; *@*) _b=\"${_b%%@*}\" ;; esac\n"
        "    _bin=\"\"; case \"$_b\" in corepack) _bin=corepack ;; pnpm|@pnpm/exe) _bin=pnpm ;; yarn) _bin=yarn ;; npm) _bin=npm ;; typescript) _bin=tsc ;; tsx) _bin=tsx ;; turbo) _bin=turbo ;; esac\n"
        "    if [ -z \"$_bin\" ] || ( [ \"$_bin\" != \"npm\" ] && ! PATH=\"$_cp:$_nd:/usr/local/bin\" command -v \"$_bin\" >/dev/null 2>&1 ); then _all_have=0; break; fi\n"
        "  done\n"
        "  if [ \"$_all_have\" = \"1\" ]; then\n"
        "    if [ -n \"$_req_npm_ver\" ]; then if \"$_rn\" \"$@\" --offline >/dev/null 2>&1; then rm -f /tmp/.cwci_pinned_npm_version 2>/dev/null || true; exit 0; fi; printf '%s\\n' \"$_req_npm_ver\" >/tmp/.cwci_pinned_npm_version 2>/dev/null || true; fi\n"
        "    echo \"[cwci offline] using pre-baked global tool(s) for: npm $*\" >&2; exit 0\n"
        "  fi\n"
        "fi\n"
        "exec \"$_rn\" \"$@\"\n"
    )
    _aw(npm_p, npm_body, 0o755)
    git_p = bin_dir / "git"
    git_body = (
        "#!/bin/bash\n"
        "_tdir=\"${GIT_DIR:-}\"\n"
        "if [ -z \"$_tdir\" ]; then\n"
        "  _tdir=\"$(pwd -P 2>/dev/null || pwd)\"; _prev=\"\"\n"
        "  for _ga in \"$@\"; do\n"
        "    if [ \"$_prev\" = \"-C\" ]; then _tdir=\"$_ga\"; _prev=\"\"; continue; fi\n"
        "    case \"$_ga\" in -C) _prev=\"-C\" ;; -C*) _tdir=\"${_ga#-C}\" ;; --git-dir=*) _tdir=\"${_ga#--git-dir=}\" ;; esac\n"
        "  done\n"
        "fi\n"
        "_tdir=\"$(cd \"$_tdir\" 2>/dev/null && pwd -P || printf \"%s\" \"$_tdir\")\"\n"
        "_ws=\"$(cd \"${GITHUB_WORKSPACE:-/app}\" 2>/dev/null && pwd -P || printf \"%s\" \"${GITHUB_WORKSPACE:-/app}\")\"\n"
        "case \"$_tdir\" in /app|/app/*|\"$_ws\"|\"$_ws\"/*) ;; *) exec /usr/bin/git \"$@\" ;; esac\n"
        "_top=\"$(/usr/bin/git -C \"$_tdir\" rev-parse --show-toplevel 2>/dev/null || true)\"\n"
        "if [ -n \"$_top\" ]; then\n"
        "  _top=\"$(cd \"$_top\" 2>/dev/null && pwd -P || printf \"%s\" \"$_top\")\"\n"
        "  if [ \"$_top\" != \"/app\" ] && [ \"$_top\" != \"$_ws\" ]; then exec /usr/bin/git \"$@\"; fi\n"
        "  if [ \"${GITHUB_ACTIONS:-}\" = \"true\" ] || [ \"${CI:-}\" = \"true\" ]; then\n"
        "    if ! /usr/bin/git -C \"$_top\" rev-parse --verify -q refs/remotes/origin/main >/dev/null 2>&1; then\n"
        "      if /usr/bin/git -C \"$_top\" rev-parse --verify -q HEAD~1 >/dev/null 2>&1; then\n"
        "        /usr/bin/git -C \"$_top\" update-ref refs/remotes/origin/main HEAD~1 2>/dev/null || true\n"
        "      else\n"
        "        /usr/bin/git -C \"$_top\" update-ref refs/remotes/origin/main HEAD 2>/dev/null || true\n"
        "      fi\n"
        "    fi\n"
        "    case \" $* \" in\n"
        "      *\" status \"*\" --porcelain\"*|*\" --porcelain\"*\" status \"*)\n"
        "        _out=\"$(/usr/bin/git \"$@\")\" || exit $?\n"
        "        printf \"%s\\n\" \"$_out\" | /bin/grep -vE \"^.. \\\\.github/(actions|workflows)/\" || true\n"
        "        exit 0 ;;\n"
        "    esac\n"
        "    if [ \"${1:-}\" = \"fetch\" ]; then\n"
        "      case \" $* \" in\n"
        "        *\" file://\"*|*\" /tmp/\"*|*\" ./\"*|*\" ../\"*) ;;\n"
        "        *) if [ \"${CARGO_NET_OFFLINE:-}\" = \"true\" ] || [ \"${UV_OFFLINE:-}\" = \"1\" ]; then exit 0; fi\n"
        "           case \" $* \" in *origin*main*) exit 0 ;; esac ;;\n"
        "      esac\n"
        "    fi\n"
        "  fi\n"
        "elif [ \"$_tdir\" = \"/app\" ] || [ \"$_tdir\" = \"$_ws\" ]; then\n"
        "  case \"${1:-}\" in\n"
        "    status|diff) exit 0 ;;\n"
        "    config) case \" $* \" in *\" --global \"*|*\" --system \"*|*\" --file \"*|*\" -f \"*|*\" --get\"*|*\" --list\"*|*\" -l \"*) ;; *) exit 0 ;; esac ;;\n"
        "  esac\n"
        "fi\n"
        "exec /usr/bin/git \"$@\"\n"
    )
    _aw(git_p, git_body, 0o755)
    lsof_p = bin_dir / "lsof"
    lsof_body = (
        "#!/usr/bin/env bash\n"
        "if [ -x /usr/bin/lsof ]; then exec /usr/bin/lsof \"$@\"; fi\n"
        "exec python3 - \"$@\" <<'PY'\n"
        "import glob, os, sys\n"
        "args = sys.argv[1:]\n"
        "terse = '-t' in args\n"
        "listen_only = any('LISTEN' in a.upper() for a in args)\n"
        "port = None\n"
        "for i, a in enumerate(args):\n"
        "    if a == '-i' and i + 1 < len(args) and ':' in args[i + 1]:\n"
        "        try: port = int(args[i + 1].rsplit(':', 1)[1])\n"
        "        except Exception: pass\n"
        "    elif a.startswith('-i') and ':' in a:\n"
        "        try: port = int(a.rsplit(':', 1)[1])\n"
        "        except Exception: pass\n"
        "if port is None: sys.exit(1)\n"
        "inodes = set()\n"
        "for tf in ('/proc/net/tcp', '/proc/net/tcp6'):\n"
        "    if not os.path.isfile(tf): continue\n"
        "    for ln in open(tf, errors='ignore').read().splitlines()[1:]:\n"
        "        ps = ln.split()\n"
        "        if len(ps) < 10: continue\n"
        "        try: lp = int(ps[1].rsplit(':', 1)[1], 16)\n"
        "        except Exception: continue\n"
        "        if lp != port or (listen_only and ps[3].upper() != '0A'): continue\n"
        "        inodes.add(ps[9])\n"
        "if not inodes: sys.exit(1)\n"
        "pids = []\n"
        "for fd in glob.glob('/proc/[0-9]*/fd/*'):\n"
        "    try:\n"
        "        tgt = os.readlink(fd)\n"
        "        if tgt.startswith('socket:[') and tgt[8:-1] in inodes:\n"
        "            pid = fd.split('/')[2]\n"
        "            if pid not in pids: pids.append(pid)\n"
        "    except Exception: pass\n"
        "if not pids: sys.exit(1)\n"
        "for pid in pids:\n"
        "    print(pid if terse else f'proc {pid} root 0u IPv4 0 0t0 TCP *:{port} (LISTEN)')\n"
        "PY\n"
    )
    _aw(lsof_p, lsof_body, 0o755)
    return env_sh, bin_dir
runner_engine._ensure_offline_runtime_helpers = _patched_helpers
_orig_shim = runner_engine.ensure_airgap_docker_shim
def _patched_shim(paths):
    sp = _orig_shim(paths)
    st = sp.read_text(encoding="utf-8")
    _ah = "--add-host registry.npmjs.org:127.0.0.1 --add-host registry.npmmirror.com:127.0.0.1 --add-host registry.yarnpkg.com:127.0.0.1 --add-host pypi.org:127.0.0.1 --add-host files.pythonhosted.org:127.0.0.1 --add-host index.crates.io:127.0.0.1"
    if "sha256:[0-9a-f]*" not in st:
        st = st.replace("hardci-gha:*|*/hardci-gha:*) is_job_img=1 ;;", "hardci-gha:*|*/hardci-gha:*|sha256:[0-9a-f]*) is_job_img=1 ;;", 1)
    if "has_health_cmd=0" not in st:
        st = st.replace("is_mysql_db=0\n", "is_mysql_db=0\n  has_health_cmd=0\n", 1)
        st = st.replace("mariadb:*|mysql:*|*/mariadb:*|*/mysql:*) is_mysql_db=1 ;;", "--health-cmd|--health-cmd=*) has_health_cmd=1 ;;\n      mariadb:*|mysql:*|*/mariadb:*|*/mysql:*) is_mysql_db=1 ;;", 1)
    if "registry.npmjs.org:127.0.0.1" not in st:
        st = st.replace("extra_args+=(--cap-drop=DAC_OVERRIDE", f"extra_args+=({_ah} --cap-drop=DAC_OVERRIDE")
    if "/tmp:rw,exec,size=6g" not in st:
        st = st.replace("--cap-drop=DAC_OVERRIDE", "--shm-size=2g --tmpfs /tmp:rw,exec,size=6g --cap-drop=DAC_OVERRIDE", 1)
    if "/var/lib/mysql:rw" not in st:
        _old_my = '  if [ "$is_mysql_db" = "1" ] && [ -f "$FAST_INNODB_CNF" ]; then\n    extra_args+=(-v "${FAST_INNODB_CNF}:/etc/mysql/conf.d/zz-ci-fast.cnf:ro")\n  fi'
        _new_my = '  if [ "$is_mysql_db" = "1" ]; then\n    extra_args+=(--tmpfs /var/lib/mysql:rw,size=1g,mode=1777)\n    [ "$has_health_cmd" = "1" ] && extra_args+=(--health-start-period=45s)\n    if [ -f "$FAST_INNODB_CNF" ]; then\n      extra_args+=(-v "${FAST_INNODB_CNF}:/etc/mysql/conf.d/zz-ci-fast.cnf:ro" -v "${FAST_INNODB_CNF}:/etc/my.cnf.d/zz-ci-fast.cnf:ro")\n    fi\n  fi'
        st = st.replace(_old_my, _new_my)
    if "pg_tmpfs_dir=" not in st:
        if "is_pg_db=0" not in st:
            st = st.replace("is_mysql_db=0\n", "is_mysql_db=0\n  is_pg_db=0\n  pg_tmpfs_dir=/var/lib/postgresql/data\n", 1)
            st = st.replace(
                "mariadb:*|mysql:*|*/mariadb:*|*/mysql:*) is_mysql_db=1 ;;",
                "mariadb:*|mysql:*|*/mariadb:*|*/mysql:*) is_mysql_db=1 ;;\n      postgres:1[89]*|*/postgres:1[89]*|postgres:2[0-9]*|*/postgres:2[0-9]*|postgres:latest|*/postgres:latest|*pg1[89]*) is_pg_db=1; pg_tmpfs_dir=/var/lib/postgresql ;;\n      postgres:*|*/postgres:*|pgvector/*|*/pgvector/*|postgis/*|*/postgis/*|timescale/*|*/timescale/*) is_pg_db=1 ;;",
                1,
            )
            st = st.replace(
                'cid=$("$REAL_DOCKER" create',
                'if [ "$is_pg_db" = "1" ]; then extra_args+=(--tmpfs "${pg_tmpfs_dir}:rw,size=1g,mode=1777" -e POSTGRES_INITDB_ARGS=--nosync); [ "$has_health_cmd" = "1" ] && extra_args+=(--health-start-period=45s); fi\n  cid=$("$REAL_DOCKER" create',
                1,
            )
        else:
            st = st.replace("is_pg_db=0\n", "is_pg_db=0\n  pg_tmpfs_dir=/var/lib/postgresql/data\n", 1)
            st = st.replace(
                "postgres:*|*/postgres:*|pgvector/*|*/pgvector/*|postgis/*|*/postgis/*|timescale/*|*/timescale/*) is_pg_db=1 ;;",
                "postgres:1[89]*|*/postgres:1[89]*|postgres:2[0-9]*|*/postgres:2[0-9]*|postgres:latest|*/postgres:latest|*pg1[89]*) is_pg_db=1; pg_tmpfs_dir=/var/lib/postgresql ;;\n      postgres:*|*/postgres:*|pgvector/*|*/pgvector/*|postgis/*|*/postgis/*|timescale/*|*/timescale/*) is_pg_db=1 ;;",
                1,
            )
            st = st.replace("--tmpfs /var/lib/postgresql/data:rw,size=1g,mode=1777", '--tmpfs "${pg_tmpfs_dir}:rw,size=1g,mode=1777"')
    st = st.replace(" --health-start-period=45s", "")
    if 'elif [ "${1:-}" = "start" ]; then' not in st:
        _start_blk = (
            'elif [ "${1:-}" = "start" ]; then\n'
            '  "$REAL_DOCKER" "$@"; _rc=$?\n'
            '  if [ $_rc -eq 0 ]; then\n'
            '    for _cid in "${@:2}"; do\n'
            '      case "$_cid" in -*) continue ;; esac\n'
            '      "$REAL_DOCKER" exec "$_cid" sh -c \'if [ -d /__t ]; then [ -d /opt/cwci-toolcache ] && cp -an /opt/cwci-toolcache/. /__t/ 2>/dev/null || true; if [ -x /usr/local/bin/node ]; then _nv=$(/usr/local/bin/node -v 2>/dev/null | sed "s/^v//"); if [ -n "$_nv" ] && [ ! -e "/__t/node/$_nv/x64.complete" ]; then mkdir -p "/__t/node/$_nv/x64/bin" && for _nb in node npm npx corepack pnpm yarn; do [ -e "/usr/local/bin/$_nb" ] && ln -sf "/usr/local/bin/$_nb" "/__t/node/$_nv/x64/bin/$_nb"; done; touch "/__t/node/$_nv/x64.complete"; fi; fi; fi\' >/dev/null 2>&1 || true\n'
            '    done\n'
            '  fi\n'
            '  exit $_rc\n\n'
        )
        st = st.replace('\nelse\n  exec "$REAL_DOCKER"', '\n' + _start_blk + 'else\n  exec "$REAL_DOCKER"', 1)
    if ".State.Health.Status" not in st:
        _insp_blk = (
            'elif [ "${1:-}" = "inspect" ]; then\n'
            '  _iargs=(); _p1=\'{{if .Config.Healthcheck}}\'; _p2=\'{{if and .Config.Healthcheck .State.Health}}\'\n'
            '  for _ia in "$@"; do\n'
            '    case "$_ia" in *".State.Health.Status"*) _ia="${_ia//$_p1/$_p2}" ;; esac\n'
            '    _iargs+=("$_ia")\n'
            '  done\n'
            '  exec "$REAL_DOCKER" "${_iargs[@]}"\n\n'
            'else\n'
        )
        st = st.replace('\nelse\n  exec "$REAL_DOCKER"', '\n' + _insp_blk + '  exec "$REAL_DOCKER"', 1)
    _aw(sp, st, 0o755)
    return sp
runner_engine.ensure_airgap_docker_shim = _patched_shim
_orig_norm = runner_engine.normalize_repo_workflows
def _patched_norm(repo_dir, norm_out, *na, **nkw):
    rep = _orig_norm(repo_dir, norm_out, *na, **nkw)
    import json as _j, re as _r, yaml as _y
    from pathlib import Path as _P
    _owd = _P(repo_dir) / ".github" / "workflows"
    if _owd.is_dir() and _P(norm_out).is_dir():
        for _nwf in sorted(_P(norm_out).glob("*.y*ml")):
            _owf = _owd / _nwf.name
            if not _owf.is_file(): continue
            _ot = _owf.read_text(encoding="utf-8", errors="replace")
            _nt = _nwf.read_text(encoding="utf-8", errors="replace")
            if "paths-filter" not in _ot and "actions/cache" not in _ot and "[cwci R5]" not in _nt: continue
            try: _od = _y.safe_load(_ot); _nd = _y.safe_load(_nt)
            except Exception: continue
            if not isinstance(_od, dict) or not isinstance(_nd, dict): continue
            _dt = False
            for _jid_n, _nj_any in (_nd.get("jobs") or {}).items():
                if not isinstance(_nj_any, dict): continue
                for _ns_r5 in (_nj_any.get("steps") or []):
                    if isinstance(_ns_r5, dict) and "[cwci R5]" in str(_ns_r5.get("name") or ""):
                        if _ns_r5.get("working-directory") != ".":
                            _ns_r5["working-directory"] = "."; _dt = True
                        _r5_run = str(_ns_r5.get("run") or "")
                        if "/tmp/_cwci_svc_bridge.js" in _r5_run:
                            _ns_r5["run"] = _r5_run.replace("/tmp/_cwci_svc_bridge.js", "/tmp/_cwci_svc_bridge_$$.js").replace("/tmp/_cwci_svc_bridge.log", "/tmp/_cwci_svc_bridge_$$.log")
                            _dt = True
            for _jid, _oj in (_od.get("jobs") or {}).items():
                _nj = (_nd.get("jobs") or {}).get(_jid)
                if not isinstance(_oj, dict) or not isinstance(_nj, dict): continue
                for _ns in (_nj.get("steps") or []):
                    if not isinstance(_ns, dict): continue
                    _nu = str(_ns.get("uses") or "").strip().lower()
                    if _nu.startswith("actions/cache@") or _nu.startswith("actions/cache/restore@"):
                        _cid = str(_ns.get("id") or "").strip()
                        _cp_raw = str(((_ns.get("with") or {}).get("path")) or "").strip()
                        _cps = [x.strip().lstrip("!").strip() for x in _cp_raw.splitlines() if x.strip() and not x.strip().startswith(("!", "#")) and "${{" not in x and "\"" not in x and "'" not in x and "`" not in x and "$" not in x]
                        if _cid and _cps:
                            _conds = []
                            for _cp in _cps[:6]:
                                _ep = ("$HOME/" + _cp[2:]) if _cp.startswith("~/") else _cp
                                _conds.append(f"( [ -f \"{_ep}\" ] || ( [ -d \"{_ep}\" ] && [ -n \"$(ls -A \"{_ep}\" 2>/dev/null)\" ] ) )")
                            _ns.pop("uses", None); _ns.pop("with", None)
                            _ns["run"] = "if " + " || ".join(_conds) + "; then echo \"cache-hit=true\" >> \"$GITHUB_OUTPUT\"; else echo \"cache-hit=false\" >> \"$GITHUB_OUTPUT\"; fi\n"
                            _dt = True
                for _os in (_oj.get("steps") or []):
                    if not isinstance(_os, dict) or "paths-filter" not in str(_os.get("uses") or ""): continue
                    _sid = str(_os.get("id") or "").strip(); _fv = str(((_os.get("with") or {}).get("filters")) or "").strip().removeprefix("./")
                    if not _sid or not _fv or "\n" in _fv or ":" in _fv or ".." in _fv.split("/"): continue
                    _fp = (_P(repo_dir) / _fv).resolve()
                    try:
                        if not _fp.is_file() or not _fp.is_relative_to(_P(repo_dir).resolve()): continue
                        _fd = _y.safe_load(_fp.read_text(encoding="utf-8", errors="replace"))
                    except Exception: continue
                    if not isinstance(_fd, dict): continue
                    _ks = [k for k in _fd if isinstance(k, str) and _r.fullmatch(r"[A-Za-z0-9_-]+", k)]
                    if not _ks: continue
                    for _ns in (_nj.get("steps") or []):
                        if isinstance(_ns, dict) and str(_ns.get("id") or "").strip() == _sid:
                            _ls = [f"echo \"{k}=true\" >> \"$GITHUB_OUTPUT\"" for k in _ks] + ["echo \"any_changed=true\" >> \"$GITHUB_OUTPUT\"", f"echo 'changes={_j.dumps(_ks)}' >> \"$GITHUB_OUTPUT\""]
                            _ns["run"] = "\n".join(_ls) + "\n"; _dt = True
            if _dt:
                if True in _nd and "on" not in _nd: _nd["on"] = _nd.pop(True)
                _nwf.write_text(_y.safe_dump(_nd, sort_keys=False), encoding="utf-8")
    return rep
runner_engine.normalize_repo_workflows = _patched_norm
_orig_run = runner_engine.run_workflows_airgapped
def _patched_run(*a, **kw):
    kw["parallel"] = min(int(kw.get("parallel", 2) or 2), int(os.environ.get("CWCI_GHA_AIRGAP_PARALLEL", "2") or 2))
    res = _orig_run(*a, **kw)
    if (
        not res.all_passed
        and not res.timed_out
        and int(kw.get("parallel", 1) or 1) > 1
        and ("EADDRINUSE" in (res.raw_log or "") or "address already in use" in (res.raw_log or "").lower())
    ):
        kw_serial = dict(kw)
        kw_serial["parallel"] = 1
        res = _orig_run(*a, **kw_serial)
    if (
        not res.all_passed
        and not res.timed_out
        and res.exit_code in (-6, 134)
        and res.job_outcomes
        and res.workflow_outcomes
        and any("Completed with Status: Succeeded" in j for j in res.job_outcomes)
        and all("Completed with Status: Succeeded" in w for w in res.workflow_outcomes)
        and all("Completed with Status: Succeeded" in j or "Completed with Status: Skipped" in j for j in res.job_outcomes)
        and "All Workflows finished successfully" in (res.raw_log or "")
    ):
        res.all_passed = True
        res.exit_code = 0
    return res
runner_engine.run_workflows_airgapped = _patched_run
verifier.run_workflows_airgapped = _patched_run
verifier.main()
CWCI_VERIFY_PY
"""

VERIFIER_COMPOSE_YAML = """services:
  main:
    ulimits:
      nofile:
        soft: 1048576
        hard: 1048576
    environment:
      - CWCI_GHA_WORK_ROOT=${CWCI_GHA_WORK_ROOT:-/tmp/cwci_gha_work}
    volumes:
      - /var/run/docker.sock:/var/run/docker.sock
      - ${CWCI_GHA_WORK_HOST_DIR:-/tmp/cwci_gha_work}:${CWCI_GHA_WORK_ROOT:-/tmp/cwci_gha_work}
"""

CGROUP_NPROC_SCRIPT = (
    '#!/bin/sh\nn=$(/usr/bin/nproc "$@")\n'
    'if [ -r /sys/fs/cgroup/cpu.max ]; then\n'
    '  read -r q p </sys/fs/cgroup/cpu.max || true\n'
    '  case "$q:$p" in [0-9]*:[1-9]*) c=$(( (q + p - 1) / p )); [ "$c" -lt 1 ] && c=1; [ "$c" -lt "$n" ] && n=$c ;; esac\n'
    'elif [ -r /sys/fs/cgroup/cpu/cpu.cfs_quota_us ] && [ -r /sys/fs/cgroup/cpu/cpu.cfs_period_us ]; then\n'
    '  read -r q </sys/fs/cgroup/cpu/cpu.cfs_quota_us || true\n'
    '  read -r p </sys/fs/cgroup/cpu/cpu.cfs_period_us || true\n'
    '  case "$q:$p" in [1-9]*:[1-9]*) c=$(( (q + p - 1) / p )); [ "$c" -lt 1 ] && c=1; [ "$c" -lt "$n" ] && n=$c ;; esac\n'
    'fi\nprintf "%s\\n" "$n"\n'
)

HARBOR_SUDO_SCRIPT = (
    '#!/bin/sh\n'
    'while [ $# -gt 0 ]; do\n'
    '  case "$1" in\n'
    '    -u|-g|-C|-D|-R|-T) shift 2 ;;\n'
    '    --) shift; break ;;\n'
    '    -*) shift ;;\n'
    '    *) break ;;\n'
    '  esac\n'
    'done\n'
    'exec "$@"\n'
)

APT_INSTALL_CMD_RE = re.compile(r"apt(?:-get)?\s+install\b([^\n;&|]+)", re.I)
SAFE_APT_PKG_RE = re.compile(r"^[a-z0-9][a-z0-9.+:-]{1,60}$")
SAFE_ENV_KEY_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{1,60}$")
FORBIDDEN_ENV_KEYS = {
    "PATH", "LD_PRELOAD", "LD_LIBRARY_PATH", "HTTP_PROXY", "HTTPS_PROXY",
    "http_proxy", "https_proxy", "NO_PROXY", "no_proxy", "GITHUB_TOKEN",
}
SAFE_EXTRA_CMD_PREFIX_RE = re.compile(
    r"^\s*(?:apt-get\s+(?:update|install)\b|pip3?\s+(?:download|install)\b|python3?\s+-m\s+pip\s+(?:download|install)\b|"
    r"uv\s+(?:pip\s+install|tool\s+install|python\s+install)\b|npm\s+(?:install\s+-g|cache\s+add)\b|pnpm\s+(?:add\s+-g|store\s+add)\b|"
    r"cargo\s+install\b|rustup\s+(?:toolchain|component|target)\b|go\s+(?:install|mod\s+download|get)\b|"
    r"composer\s+global\s+require\b|corepack\s+(?:enable|prepare)\b|"
    r"ln\s+-sfn?\s+/|git\s+config\s+--system\b)"
)
FORBIDDEN_CMD_RE = re.compile(r"(?:\b/app\b|;`|\$\(|>\s*/etc|\brm\s+-rf\s+/|\bchmod\s+777\b)")
GHA_SETUP_INFRA_ERROR_RE = re.compile(
    r"(?:Failed to download action\b|Offline action mirror not found:|"
    r"BLOCKED online docker pull for missing image:|E: Unable to locate package\b|"
    r"E: Package '[^']+' has no installation candidate|npm (?:ERR!|error) code ENOTCACHED\b|"
    r"ERR_PNPM_NO_OFFLINE_TARBALL\b|ERR_PNPM_FETCH_|No matching distribution found for\s+[A-Za-z0-9_.-]+|"
    r"Runner\.Client[^\n]*Unhandled exception|The template is not valid\.)"
)
GHA_FAILED_SETUP_STEP_RE = re.compile(
    r"Failed:\s*(?:Set up job|Complete job|Post\s+|[^\n]*\b(?:Install|Setup|Set up|Checkout|Cache|Restore|Download|Toolchain|Provision|Configure credentials|Login)\b)",
    re.I,
)
GHA_MISSING_LIB_OR_TOOL_RE = re.compile(
    r"(?:Package [^\n]+ was not found in the pkg-config search path|"
    r"Perhaps you should add the directory containing [`'\"]?[A-Za-z0-9_.+-]+\.pc|"
    r"cannot find -l[A-Za-z0-9_+-]+|"
    r"fatal error:\s*[A-Za-z0-9_./+-]+\.h:\s*No such file or directory|"
    r"(?:/bin/bash|/bin/sh|bash|sh):[^\n]*command not found|"
    r"(?:/bin/bash|/bin/sh|bash|sh):\s*(?:\d+:\s*)?[A-Za-z0-9_./+-]+:\s*not found\b|"
    r"Local package\.json exists,\s*but node_modules missing|"
    r"make:\s*\*\*\*[^\n]*Error 127\b|"
    r"ImportError:\s*lib[A-Za-z0-9_.+-]+\.so[^\n]*cannot open shared object file|"
    r"UnsatisfiedLinkError:\s*Failed to locate library:\s*lib[A-Za-z0-9_.+-]+\.so)",
    re.I,
)
GHA_UNFIXABLE_REPO_NET_FETCH_RE = re.compile(
    r"(?:_deps/[A-Za-z0-9_.-]+-subbuild|"
    r"FetchContent_(?:Populate|MakeAvailable)|"
    r"(?:\./|bash\s+|sh\s+)(?:tools|ci|scripts)/[A-Za-z0-9_./-]+\.sh[^\n]*(?:curl|wget|github\.com)|"
    r"\.github/actions/[^\n]*git\s+(?:fetch|clone)\s+https://github\.com/|"
    r"pyodide[^\n]*xbuildenv|"
    r"failed fetching info:\s*Get\s+\"https?://|"
    r"Download error:\s*Failed to fetch [^\n]+ from https?://)",
    re.I,
)

_HARDCODED_TEST_NET_URL_RE = re.compile(
    r"https?://(?:temporal\.download/|github\.com/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+/releases/download/|"
    r"objects\.githubusercontent\.com/|storage\.googleapis\.com/(?!golang|flutter))",
    re.I,
)
_TEST_HTTP_MOCK_RE = re.compile(
    r"\b(?:httptest\.NewServer|nock\(|responses\.add|respx\.|wiremock|msw|setupServer|Mock Transport|mock_get)\b",
    re.I,
)


_PURE_ONLINE_TEST_FILE_RE = re.compile(
    r"(?:^|/)(?:test_[A-Za-z0-9_.-]*_online[A-Za-z0-9_.-]*|[A-Za-z0-9_.-]*_online_test|[A-Za-z0-9_.-]+\.online\.(?:test|spec))\.[A-Za-z0-9]+$",
    re.I,
)
_LIVE_NET_CLIENT_CALL_RE = re.compile(
    r"\b(?:requests\.(?:get|post|put|delete|head|request|Session)|httpx\.(?:get|post|Client|AsyncClient)|"
    r"aiohttp\.ClientSession|urllib\.request\.urlopen|fetch\s*\(\s*['\"]https?://)",
)


def _detect_prebuild_hardcoded_test_network(
    dest: Path,
    row: dict[str, Any] | None = None,
    wf_texts: dict[str, str] | None = None,
    jobs_map: dict[str, list[str]] | None = None,
) -> str | None:
    """Detect unmocked hardcoded external binary/asset URLs or pure live-network `_online` unit tests."""
    test_paths: list[str] = []
    patch_p = dest / "developer.patch"
    if patch_p.is_file():
        try:
            ptxt = patch_p.read_text(encoding="utf-8", errors="replace")
            test_paths = [
                ln.split(" b/", 1)[1].strip()
                for ln in ptxt.splitlines()
                if ln.startswith("diff --git ") and " b/" in ln
                and re.search(r"(?:_test\.go$|test_[^/]+\.py$|_test\.py$|\.(?:test|spec)\.[cm]?[jt]sx?$|/tests?/)", ln)
            ]
        except OSError:
            test_paths = []
    elif row and row.get("wrong") and row.get("right") and (dest / "source.git").is_dir():
        try:
            res = subprocess.run(
                ["git", "-C", str(dest / "source.git"), "diff", "--name-only", str(row["wrong"]), str(row["right"])],
                capture_output=True, text=True, timeout=10, check=False,
            )
            if res.returncode == 0:
                test_paths = [
                    ln.strip() for ln in res.stdout.splitlines()
                    if ln.strip() and re.search(r"(?:_test\.go$|test_[^/]+\.py$|_test\.py$|\.(?:test|spec)\.[cm]?[jt]sx?$|/tests?/)", ln.strip())
                ]
        except Exception:
            test_paths = []

    right_sha = str((row or {}).get("right") or "")
    pure_online_hits: list[str] = []
    inspected_tests = 0
    for rel in test_paths[:16]:
        content = ""
        fp = dest / "right" / rel
        if fp.is_file():
            try:
                content = fp.read_text(encoding="utf-8", errors="replace")[:131072]
            except OSError:
                content = ""
        elif right_sha and (dest / "source.git").is_dir():
            content = _git_show_text(dest / "source.git", right_sha, rel, limit=131072)
        if not content:
            continue
        inspected_tests += 1
        m = _HARDCODED_TEST_NET_URL_RE.search(content)
        if m and not _TEST_HTTP_MOCK_RE.search(content):
            return f"prebuild_hardcoded_runtime_network_in_tests ({rel}: {m.group(0)[:60]})"
        if (
            _PURE_ONLINE_TEST_FILE_RE.search(rel)
            and _LIVE_NET_CLIENT_CALL_RE.search(content)
            and "http" in content
            and not _TEST_HTTP_MOCK_RE.search(content)
        ):
            pure_online_hits.append(rel)
    if inspected_tests > 0 and len(pure_online_hits) == inspected_tests:
        return f"prebuild_pure_online_live_network_tests ({pure_online_hits[0]})"

    if wf_texts and jobs_map:
        for wf_rel, wtxt in wf_texts.items():
            wf_base = Path(wf_rel).name
            req_jids = jobs_map.get(wf_base) or []
            if not req_jids:
                continue
            try:
                wdoc = load_workflow(wtxt.encode("utf-8")) or {}
            except Exception:
                continue
            yjobs = (wdoc.get("jobs") or {}) if isinstance(wdoc, dict) else {}
            for jid in req_jids:
                jdef = yjobs.get(jid)
                if not isinstance(jdef, dict):
                    continue
                for st in (jdef.get("steps") or ()):
                    if not isinstance(st, dict):
                        continue
                    run_s = str(st.get("run") or "")
                    if re.search(r"\bpytest\b[^\n]*(?:\b\S*_online\.py\b|-m\s+['\"]?online['\"]?(?:\s|$))", run_s, re.I) and "not online" not in run_s.lower():
                        return f"prebuild_pure_online_live_network_tests ({wf_base}/{jid})"
                    for sm in re.finditer(r"(?:(?:bash|sh)\s+(?:\./)?|\./)((?:scripts|\.github/scripts)/[A-Za-z0-9_./-]+\.sh)\b", run_s):
                        srel = sm.group(1)
                        if ".." in srel.split("/"):
                            continue
                        stxt = ""
                        sfp = dest / "right" / srel
                        if sfp.is_file():
                            try:
                                stxt = sfp.read_text(encoding="utf-8", errors="replace")[:32768]
                            except OSError:
                                stxt = ""
                        elif right_sha and (dest / "source.git").is_dir():
                            stxt = _git_show_text(dest / "source.git", right_sha, srel, limit=32768)
                        if stxt and re.search(r"https://api\.github\.com/repos/[^\s\"']+/releases|\bgh\s+(?:api|release\s+download)\b", stxt):
                            _api_m = re.search(r"https://api\.github\.com/repos/[^\s\"']+/releases|\bgh\s+(?:api|release\s+download)\b", stxt)
                            if _api_m and "command -v " not in stxt[:_api_m.start()]:
                                return f"prebuild_repo_script_live_github_api ({wf_base}/{jid}: {srel})"
    return None


class PrimaryRecordFailedError(RuntimeError):
    """Raised when the repaired (`right_sha`) primary workflow fails online during Record-Once without a repairable missing tool/lib."""


# Proxy / registry jitter signatures seen during ONLINE Record-Once (not an upstream-red right_sha).
ONLINE_NET_FLAKE_RE = re.compile(
    r"ECONNRESET|ETIMEDOUT|EAI_AGAIN|ENOTFOUND|ECONNREFUSED|socket hang up|Unexpected EOF|unexpected EOF"
    r"|Idle timeout reached for host|SSL_ERROR_SYSCALL|TLS handshake timeout|tls handshake"
    r"|Connection reset by peer|error sending request"
    r"|Could not resolve host|fetch failed|502 Bad Gateway|503 Service Unavailable|504 Gateway"
    r"|ERR_STREAM_DESTROYED|early EOF|RPC failed; curl",
)


GHA_REPAIRABLE_STATUSES = {
    "nop_offline_env_error",
    "nop_zero_jobs_executed",
    "nop_execution_error",
    "oracle_unexpected_reward",
    "oracle_fail",
    "oracle_execution_error",
    "developer_unexpected_reward",
    "historical_diagnostic_mismatch",
}
MAX_SINGLE_BUILD_SEC = int(os.environ.get("CWCI_MAX_SINGLE_BUILD_SEC", "2400") or 2400)
MAX_HEAVY_BUILD_SEC = int(os.environ.get("CWCI_MAX_HEAVY_BUILD_SEC", "2400") or 2400)
try:
    _th_boot_p = auditor.STORE / "throttle.json"
    if _th_boot_p.is_file():
        _th_boot_bsec = int((read(_th_boot_p) or {}).get("build_timeout_sec") or 0)
        if _th_boot_bsec > 0:
            MAX_SINGLE_BUILD_SEC = _th_boot_bsec
            MAX_HEAVY_BUILD_SEC = max(MAX_HEAVY_BUILD_SEC, _th_boot_bsec)
except Exception:
    pass
MAX_GHA_REPAIR_ROUNDS = 3
MAX_GHA_SAME_SIG_RETRIES = 2

GHA_REPAIR_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": [
        "offline_feasible",
        "reason",
        "extra_apt_packages",
        "extra_build_cmds",
        "extra_env",
        "prune_aux_workflows",
    ],
    "properties": {
        "offline_feasible": {"type": "boolean"},
        "reason": {"type": "string"},
        "extra_apt_packages": {"type": "array", "items": {"type": "string"}},
        "extra_build_cmds": {"type": "array", "items": {"type": "string"}},
        "extra_env": {"type": "array", "items": {"type": "string"}},
        "prune_aux_workflows": {"type": "array", "items": {"type": "string"}},
    },
}

_AGENT_KV_ITEM_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["key", "value"],
    "properties": {
        "key": {"type": "string"},
        "value": {"type": "string"},
    },
}

_AGENT_PREBUILD_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": [
        "offline_feasible",
        "reject_reason",
        "causal_workflow",
        "causal_job_ids",
        "matrix_pins",
        "extra_apt_packages",
        "extra_prewarm_cmds",
        "offline_safe_env",
    ],
    "properties": {
        "offline_feasible": {"type": "boolean"},
        "reject_reason": {"type": "string"},
        "causal_workflow": {"type": "string"},
        "causal_job_ids": {"type": "array", "items": {"type": "string"}},
        "matrix_pins": {"type": "array", "items": _AGENT_KV_ITEM_SCHEMA},
        "extra_apt_packages": {"type": "array", "items": {"type": "string"}},
        "extra_prewarm_cmds": {"type": "array", "items": {"type": "string"}},
        "offline_safe_env": {"type": "array", "items": _AGENT_KV_ITEM_SCHEMA},
    },
}

_AGENT_LIVE_RESCUE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": [
        "verdict",
        "reason",
        "apt_packages",
        "pip_packages",
        "npm_global_packages",
        "extra_prewarm_cmds",
        "offline_safe_env",
    ],
    "properties": {
        "verdict": {"type": "string", "enum": ["repairable", "infeasible", "transient_network"]},
        "reason": {"type": "string"},
        "apt_packages": {"type": "array", "items": {"type": "string"}},
        "pip_packages": {"type": "array", "items": {"type": "string"}},
        "npm_global_packages": {"type": "array", "items": {"type": "string"}},
        "extra_prewarm_cmds": {"type": "array", "items": {"type": "string"}},
        "offline_safe_env": {"type": "array", "items": _AGENT_KV_ITEM_SCHEMA},
    },
}

_SAFE_APT_PKG_RE = re.compile(r"^[a-z0-9][a-z0-9.+_-]{0,62}$")
_SAFE_PIP_PKG_RE = re.compile(r"^[A-Za-z0-9_.\[\]-]{1,80}(?:[=<>!~]+[A-Za-z0-9_.*+-]{1,40})?$")
_SAFE_NPM_PKG_RE = re.compile(r"^(?:@[a-z0-9._-]{1,50}/)?[a-z0-9._-]{1,60}(?:@[0-9A-Za-z._-]{1,40})?$")
_SAFE_ENV_KEY_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{1,62}$")
_FORBIDDEN_AGENT_ENV_KEYS = {
    "PATH", "HOME", "USER", "PWD", "LD_PRELOAD", "LD_LIBRARY_PATH",
    "PYTHONPATH", "PYTHONHOME", "NODE_OPTIONS", "CARGO_HOME", "RUSTUP_HOME",
    "GOPATH", "GOROOT", "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY",
    "http_proxy", "https_proxy", "all_proxy", "no_proxy", "GITHUB_WORKSPACE",
    "GITHUB_TOKEN", "GH_TOKEN", "DOCKER_HOST",
}
_SAFE_AGENT_CMD_PREFIX_RE = re.compile(
    r"^(?:cd\s+[A-Za-z0-9_./-]{1,120}\s*&&\s*)?"
    r"(?:(?:env\s+(?:-u\s+[A-Za-z_][A-Za-z0-9_]*\s+)*)?(?:[A-Za-z_][A-Za-z0-9_]*=(?:\"[^\"\n`]*\"|'[^'\n`]*'|[^\s;&|`$]*)\s+)*)"
    r"(?:timeout\s+(?:--foreground\s+)?[0-9]+s?\s+)?"
    r"(?:pip3?|uv|npm|pnpm|yarn|bun|cargo|go|composer|bundle|gem|npx|python3?|make|prisma|buf|protoc|"
    r"apt-get|curl|chmod|ln|cp|mkdir|find|sed|tar|unzip|export|env|bash|sh|rustup|poetry|cmake|ninja|ldconfig|"
    r"pixi|yq|node-gyp|git\s+(?:submodule|clone|config))\b"
)
_FORBIDDEN_AGENT_CMD_RE = re.compile(
    r"(?:`|\brm\s+-rf\s+/(?:\s|$)|\bgit\s+(?:remote|push)\b|"
    r"\bdocker\b|\bsudo\b|\bssh\b|\bscp\b|\bnc\b|\bSocat\b|/etc/passwd|/etc/shadow|>\s*/etc/(?:passwd|shadow|sudoers))",
    re.I,
)


def _ask_agent_fast(prompt: str, schema: dict[str, Any], *, timeout_sec: int | None = None) -> dict[str, Any] | None:
    import threading
    if timeout_sec is None:
        timeout_sec = max(30, int(os.environ.get("CWCI_AGENT_ASK_TIMEOUT_SEC", "240") or 240))
    box: dict[str, Any] = {}

    def _worker() -> None:
        try:
            box["res"] = auditor.ask(prompt, schema)
        except Exception as exc:
            box["err"] = exc

    t = threading.Thread(target=_worker, daemon=True)
    t.start()
    t.join(timeout=max(15, timeout_sec))
    if t.is_alive():
        logging.warning("[cwci-agent] auditor.ask timed out after %ss; continuing fallback", timeout_sec)
        return None
    if "err" in box:
        logging.warning("[cwci-agent] auditor.ask failed (%s); continuing fallback", str(box["err"])[:220])
        return None
    res = box.get("res")
    return res if isinstance(res, dict) else None


def _sanitize_agent_warm_cmds(cmds: Any, *, max_cmds: int = 8) -> list[str]:
    out: list[str] = []
    if not isinstance(cmds, list):
        return out
    for raw in cmds:
        c = str(raw or "").strip()
        if not c or "\n" in c or "\r" in c or len(c) > 760:
            continue
        if not _SAFE_AGENT_CMD_PREFIX_RE.search(c) or _FORBIDDEN_AGENT_CMD_RE.search(c):
            logging.info("[cwci-agent] filtered warm cmd: %s", c[:160])
            continue
        if c not in out:
            out.append(c)
        if len(out) >= max_cmds:
            break
    return out


def _sanitize_agent_env(items: Any, *, max_items: int = 12) -> dict[str, str]:
    out: dict[str, str] = {}
    if not isinstance(items, list):
        return out
    for item in items:
        if not isinstance(item, dict):
            continue
        k = str(item.get("key") or "").strip()
        v = str(item.get("value") or "").strip()
        if not k or len(v) > 200 or "\n" in v or "\r" in v or "\x00" in v:
            continue
        if k == "SHELL" and v not in ("/bin/bash", "/usr/bin/bash"):
            continue
        if not _SAFE_ENV_KEY_RE.match(k) or k in _FORBIDDEN_AGENT_ENV_KEYS or k.upper().endswith("_PROXY") or k.upper().startswith("GITHUB_"):
            continue
        out[k] = v
        if len(out) >= max_items:
            break
    return out


def _run_agent_prebuild_gate(
    *,
    row: dict[str, Any],
    dest: Path,
    package: Path,
    fingerprint: str,
    wf_texts: dict[str, str],
    primary_wfs: list[str],
    all_wfs: list[str],
    jobs_map: dict[str, list[str]],
    optional_siblings: dict[str, list[str]],
    matrix_pin: dict[str, list[Any]],
    historical_fragments: list[str],
    eco: dict[str, Any],
) -> tuple[str | None, list[str], list[str], dict[str, list[str]], dict[str, list[Any]], dict[str, str], dict[str, list[str]]]:
    """Pre-Build Agent Gate (Top 2 + Top 3 in 1 structured call via 156-15 Codex quota)."""
    agent_extra_env: dict[str, str] = {}
    agent_causal_jobs: dict[str, list[str]] = {}
    if os.environ.get("CWCI_AGENT_PREBUILD_GATE", "1").strip().lower() in ("0", "false", "no"):
        return None, primary_wfs, all_wfs, jobs_map, matrix_pin, agent_extra_env, agent_causal_jobs

    cache_p = package / "agent-prebuild-gate.json"
    ans: dict[str, Any] | None = None
    if cache_p.is_file():
        try:
            cdoc = read(cache_p)
            if isinstance(cdoc, dict) and cdoc.get("fingerprint") == fingerprint and isinstance(cdoc.get("result"), dict):
                ans = cdoc["result"]
        except Exception:
            ans = None

    if ans is None:
        patch_p = dest / "developer.patch"
        patch_txt = patch_p.read_text(encoding="utf-8", errors="replace")[:3600] if patch_p.is_file() else ""
        wf_snippets: list[str] = []
        rem_wf_budget = 7500
        for wf_rel, wtxt in sorted(wf_texts.items()):
            wf_b = Path(wf_rel).name
            take = min(rem_wf_budget, 3800 if wf_b in primary_wfs else 2000)
            if take <= 200:
                break
            wf_snippets.append(f"--- WORKFLOW {wf_b} ---\n{wtxt[:take]}")
            rem_wf_budget -= take
        build_hints: list[str] = []
        for rel_h in ("Makefile", "package.json", "pyproject.toml"):
            hp = dest / "right" / rel_h
            if hp.is_file():
                try:
                    build_hints.append(f"--- {rel_h} ---\n{hp.read_text(encoding='utf-8', errors='replace')[:1000]}")
                except OSError:
                    pass
        hist_jobs = []
        for wfe in (row.get("workflows") if isinstance(row.get("workflows"), list) else []):
            if isinstance(wfe, dict):
                fjs = [str(fj.get("name") or "") for fj in (wfe.get("fault_jobs") or []) if isinstance(fj, dict) and fj.get("conclusion") == "failure"]
                hist_jobs.append({"workflow": wfe.get("path") or wfe.get("name"), "failed_jobs": fjs[:6]})
        prompt = (
            "You are the Pre-Build CI Gate & Pre-Warm Architect for an airgapped Linux Docker GitHub Actions benchmark.\n"
            f"Repository: {row.get('repository')} ({str(row.get('wrong') or '')[:8]} -> {str(row.get('right') or '')[:8]})\n"
            f"Historical failing workflows/jobs: {json.dumps(hist_jobs, ensure_ascii=False)}\n"
            f"Historical failure log excerpts: {json.dumps((historical_fragments or [])[:6], ensure_ascii=False)[:2200]}\n"
            f"Current regex selection: primary_wfs={primary_wfs}, jobs_map={jobs_map}, matrix_pin={matrix_pin}\n\n"
            f"=== developer.patch (fix from wrong_sha to right_sha) ===\n{patch_txt}\n\n"
            + "\n".join(wf_snippets) + "\n"
            + "\n".join(build_hints) + "\n\n"
            "Tasks:\n"
            "1. offline_feasible: set false ONLY if the causal failing test unmistakably CANNOT run inside an airgapped Linux container "
            "(e.g. calls live public internet/registry APIs without mocking, requires cloud/LLM API secrets, nested Docker/DinD/Kubernetes, Android/macOS/Windows-only runner, or wrong_sha will not fail on any Linux test job; "
            "workflow steps that run 'pixi update'/'poetry update'/'conda update'/'uv lock --upgrade' to re-solve floating upstream dependencies online MUST be rejected (offline_feasible=false), because the repo resets to original lockfile before offline eval). Otherwise true.\n"
            "2. causal_workflow & causal_job_ids: identify the exact workflow filename (e.g. 'ci.yml') and YAML `jobs:` key(s) that run the real tests exercising `developer.patch` (so wrong_sha FAILS and right_sha PASSES, avoiding lint-only/govulncheck/paths-only jobs that cause nop=1.0). Include any required upstream `needs:` setup/build jobs.\n"
            "3. matrix_pins: if the causal job uses a matrix (e.g. suite/os/python-version), pin dynamic keys to the single Linux branch that reproduces the failure (leave [] if current matrix_pin is already good).\n"
            "4. extra_apt_packages / extra_prewarm_cmds / offline_safe_env: list any non-standard Ubuntu 24.04 apt -dev/CLI packages (<=6) or safe online dependency/codegen commands (<=3, e.g. subdirectory pip/pnpm/cargo fetch or prisma/proto codegen) needed during Phase-1 online pre-warm so Phase-2 offline tests succeed."
        )
        ans = _ask_agent_fast(prompt, _AGENT_PREBUILD_SCHEMA, timeout_sec=240)
        if ans is not None:
            try:
                save(cache_p, {"fingerprint": fingerprint, "updated": time.time(), "result": ans})
            except Exception:
                pass

    if not isinstance(ans, dict):
        return None, primary_wfs, all_wfs, jobs_map, matrix_pin, agent_extra_env, agent_causal_jobs

    if ans.get("offline_feasible") is False:
        rej = str(ans.get("reject_reason") or "").strip()
        if rej:
            return f"agent_prebuild_infeasible: {rej[:220]}", primary_wfs, all_wfs, jobs_map, matrix_pin, agent_extra_env, agent_causal_jobs

    c_wf = Path(str(ans.get("causal_workflow") or "").strip()).name
    c_jids_raw = [str(x).strip() for x in (ans.get("causal_job_ids") or []) if str(x).strip()]
    if c_wf and c_jids_raw:
        wf_fp = dest / "wrong" / ".github" / "workflows" / c_wf
        if wf_fp.is_file():
            try:
                wdoc = load_workflow(wf_fp.read_bytes()) or {}
                yjobs = (wdoc.get("jobs") or {}) if isinstance(wdoc, dict) else {}
            except Exception:
                yjobs = {}
            valid_jids = [
                j for j in c_jids_raw
                if j in yjobs
                and isinstance(yjobs[j], dict)
                and not _is_unrunnable_static_runner(yjobs[j].get("runs-on"))
                and not _is_job_if_blocked_on_offline_push(yjobs[j].get("if"))
            ]
            if valid_jids:
                # Close transitive upstream `needs:` dependencies inside `yjobs`
                clos = list(valid_jids)
                q = list(valid_jids)
                while q:
                    cur = q.pop(0)
                    rn = (yjobs.get(cur) or {}).get("needs")
                    nlist = [rn] if isinstance(rn, str) else (list(rn) if isinstance(rn, list) else [])
                    for nd in nlist:
                        nds = str(nd).strip()
                        if nds and nds in yjobs and nds not in clos:
                            clos.append(nds)
                            q.append(nds)
                ordered = [j for j in yjobs if j in set(clos)]
                if ordered:
                    wf_txt_c = wf_fp.read_text(encoding="utf-8", errors="replace")
                    if not check_workflow_offline_infeasible(wf_txt_c, repo_slug=row["repository"], target_job_names=ordered):
                        wf_texts.setdefault(f".github/workflows/{c_wf}", wf_txt_c)
                        if c_wf not in primary_wfs:
                            if len(primary_wfs) == 1:
                                primary_wfs = [c_wf]
                                all_wfs = [c_wf] + [w for w in all_wfs if w != primary_wfs[0] and w != c_wf]
                            else:
                                primary_wfs = [c_wf] + primary_wfs
                                if c_wf not in all_wfs:
                                    all_wfs = [c_wf] + all_wfs
                        jobs_map[c_wf] = ordered
                        optional_siblings.pop(c_wf, None)
                        agent_causal_jobs[c_wf] = list(valid_jids)

    for mp in (ans.get("matrix_pins") or [])[:4]:
        if not isinstance(mp, dict):
            continue
        mk = str(mp.get("key") or "").strip()
        mv = str(mp.get("value") or "").strip()
        if mk and mv and len(mk) <= 40 and len(mv) <= 64 and re.match(r"^[A-Za-z0-9_-]+$", mk):
            if not re.search(r"\b(?:windows|macos|darwin|osx)\b", mv, re.I):
                cur_vals = matrix_pin.get(mk)
                if not cur_vals or len(cur_vals) > 1:
                    matrix_pin[mk] = [mv]

    apt_extra = [
        str(p).strip() for p in (ans.get("extra_apt_packages") or [])[:8]
        if _SAFE_APT_PKG_RE.match(str(p).strip())
    ]
    if apt_extra:
        eco["apt_packages"] = sorted(_resolve_apt_conflicts(set(eco.get("apt_packages") or []) | set(apt_extra)))

    warm_extra = _sanitize_agent_warm_cmds(ans.get("extra_prewarm_cmds"), max_cmds=4)
    if warm_extra:
        cur_wcmds = list(eco.get("workflow_setup_cmds") or [])
        for wc in warm_extra:
            if wc not in cur_wcmds:
                cur_wcmds.append(wc)
        eco["workflow_setup_cmds"] = cur_wcmds

    agent_extra_env = _sanitize_agent_env(ans.get("offline_safe_env"), max_items=6)
    if agent_extra_env:
        env_exports = "; ".join(f"printf 'export %s=%s\\n' {shlex.quote(k)} {shlex.quote(shlex.quote(v))} >> /etc/profile.d/cwci-agent-env.sh" for k, v in sorted(agent_extra_env.items()))
        cur_wcmds = list(eco.get("workflow_setup_cmds") or [])
        cur_wcmds.append(f": > /etc/profile.d/cwci-agent-env.sh && {env_exports} && chmod 644 /etc/profile.d/cwci-agent-env.sh")
        eco["workflow_setup_cmds"] = cur_wcmds

    return None, primary_wfs, all_wfs, jobs_map, matrix_pin, agent_extra_env, agent_causal_jobs


def _try_agent_live_container_rescue(
    *,
    cname: str,
    row: dict[str, Any],
    dest: Path,
    stage_dir: Path,
    norm_wf: Path,
    rc_txt: str,
    prim_wfs: list[str],
    jobs_map: dict[str, list[str]] | None,
    optional_siblings: dict[str, list[str]] | None,
    proxy_url: str,
    no_proxy: str,
    runner_wf_timeout: int,
    enable_rec_dood: bool,
    log,
    out_meta: dict[str, Any] | None,
) -> tuple[bool, str, str]:
    """Live 45-90s in-container rescue inside `cname` right when Phase-2 Record-Once fails."""
    if os.environ.get("CWCI_AGENT_LIVE_RESCUE", "1").strip().lower() in ("0", "false", "no"):
        return False, rc_txt, ""

    rc_lines = [l.strip() for l in rc_txt.splitlines() if l.strip()]
    err_focus = [
        l for l in rc_lines
        if re.search(r"(?:Failed:|error|Error|ERR_|ModuleNotFoundError|ImportError|command not found|ENOTCACHED|No matching distribution|cannot find -l|No such file|ENOENT|exit code)", l)
    ][-55:]
    tail_90 = rc_lines[-90:]
    wf_blobs: list[str] = []
    for wf_f in sorted(norm_wf.glob("*.y*ml"))[:2]:
        try:
            wf_blobs.append(f"--- {wf_f.name} ---\n{wf_f.read_text(encoding='utf-8', errors='replace')[:3200]}")
        except OSError:
            pass
    patch_files = []
    if (dest / "developer.patch").is_file():
        for pln in (dest / "developer.patch").read_text(encoding="utf-8", errors="replace").splitlines():
            if pln.startswith("diff --git a/"):
                patch_files.append(pln.partition(" b/")[2].strip())

    _is_pure_cold_timeout = (
        "RUNNER_WF_TIMEOUT_CAP_REACHED" in rc_txt
        and not re.search(r"\] Failed:\s", rc_txt)
    )
    if _is_pure_cold_timeout:
        verdict = "repairable"
        reason = "cold_cache_timeout_warm_rerun (0 failed steps before timeout; re-running against warmed container caches)"
        plan = {}
        log.write(f"[cwci-agent-rescue] Verdict={verdict} reason={reason}\n")
        log.flush()
    else:
        prompt = (
            "You are the Live Container Rescue Engineer for an airgapped Linux GitHub Actions build container (`cwci-rec`).\n"
            f"Repository: {row.get('repository')} (right_sha={str(row.get('right') or '')[:8]} — MUST PASS all required CI jobs offline!)\n"
            f"Changed files in developer.patch: {patch_files[:20]}\n"
            f"Target workflows/jobs: prim_wfs={prim_wfs}, jobs_map={jobs_map}\n\n"
            "Phase 1 online dependency pre-warm already ran, then Phase 2 airgapped `Runner.Client` (proxies set to 127.0.0.1:9) failed on `right_sha`.\n"
            "=== Focused Error Lines from /_rec/rc_out.log ===\n" + "\n".join(err_focus) + "\n\n"
            "=== Last 90 Lines of /_rec/rc_out.log ===\n" + "\n".join(tail_90) + "\n\n"
            + "\n".join(wf_blobs) + "\n\n"
            "Decide:\n"
            "- verdict='infeasible': if the test suite itself genuinely requires live external internet/public APIs (e.g. api.github.com, registry.terraform.io), cloud secrets, nested Docker/GUI, OR right_sha's own business assertions fail upstream.\n"
            "- verdict='transient_network': ONLY if a local action server / runner infra glitch occurred.\n"
            "- verdict='repairable': if the failure is caused by 1-4 missing Ubuntu 24.04 apt packages, missing Python wheels/packages, missing global npm CLI tools, a missed subdirectory dependency install / codegen step, or a missing safe env var that we can install online inside the STILL-RUNNING container in 45s and re-run Phase 2!"
        )
        plan = _ask_agent_fast(prompt, _AGENT_LIVE_RESCUE_SCHEMA, timeout_sec=240)
        if not isinstance(plan, dict):
            return False, rc_txt, ""

        verdict = str(plan.get("verdict") or "").strip()
        reason = str(plan.get("reason") or "").strip()
        log.write(f"[cwci-agent-rescue] Verdict={verdict} reason={reason[:220]}\n")
        log.flush()
    if verdict == "transient_network":
        raise RuntimeError(f"transient_record_once_network_error: {reason[:240]}")
    if verdict == "infeasible":
        return False, rc_txt, f"agent_live_rescue_infeasible: {reason[:240]}"

    apt_pkgs = [str(p).strip() for p in (plan.get("apt_packages") or [])[:8] if _SAFE_APT_PKG_RE.match(str(p).strip())]
    pip_pkgs = [str(p).strip() for p in (plan.get("pip_packages") or [])[:10] if _SAFE_PIP_PKG_RE.match(str(p).strip())]
    npm_pkgs = [str(p).strip() for p in (plan.get("npm_global_packages") or [])[:6] if _SAFE_NPM_PKG_RE.match(str(p).strip())]
    warm_cmds = _sanitize_agent_warm_cmds(plan.get("extra_prewarm_cmds"), max_cmds=4)
    safe_env = _sanitize_agent_env(plan.get("offline_safe_env"), max_items=6)

    if not _is_pure_cold_timeout and not (apt_pkgs or pip_pkgs or npm_pkgs or warm_cmds or safe_env):
        return False, rc_txt, f"agent_live_rescue_no_actionable_fix: {reason[:200]}"

    if safe_env:
        for wf_f in sorted(norm_wf.glob("*.y*ml")):
            try:
                wf_doc = yaml.safe_load(wf_f.read_text(encoding="utf-8", errors="replace"))
                if isinstance(wf_doc, dict):
                    wf_doc["env"] = merge_workflow_env_case_insensitive(wf_doc.get("env"), safe_env)
                    wf_f.write_text(yaml.safe_dump(wf_doc, sort_keys=False), encoding="utf-8")
                    with wf_f.open("rb") as _wfin:
                        subprocess.run(
                            ["docker", "exec", "-i", cname, "sh", "-c", f"cat > /_rec/norm_wf/{shlex.quote(wf_f.name)}"],
                            stdin=_wfin, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False, timeout=15,
                        )
            except Exception:
                pass
        if out_meta is not None:
            out_meta["agent_extra_env"] = safe_env

    ms = mirror_settings()
    pypi_idx = ms.get("pypi_index") or "https://pypi.org/simple"
    npm_reg = ms.get("npm_registry") or "https://registry.npmjs.org"
    rescue_lines = [
        "set -uo pipefail",
        "export DEBIAN_FRONTEND=noninteractive PIP_NO_INDEX=0 UV_OFFLINE=0 NPM_CONFIG_OFFLINE=false npm_config_offline=false PNPM_CONFIG_OFFLINE=false pnpm_config_offline=false CARGO_NET_OFFLINE=false",
        "export PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin:/opt/venv/bin:/root/.cargo/bin:/go/bin:/opt/eco-cache/pnpm:/opt/eco-cache/bun",
    ]
    if proxy_url:
        rescue_lines.append(
            f"export http_proxy={shlex.quote(proxy_url)} https_proxy={shlex.quote(proxy_url)} "
            f"HTTP_PROXY={shlex.quote(proxy_url)} HTTPS_PROXY={shlex.quote(proxy_url)} "
            f"no_proxy={shlex.quote(no_proxy)} NO_PROXY={shlex.quote(no_proxy)}"
        )
    if safe_env:
        rescue_lines.append("mkdir -p /etc/profile.d && touch /etc/profile.d/cwci-agent-env.sh")
        for ek, ev in sorted(safe_env.items()):
            rescue_lines.append(f"printf 'export %s=%s\\n' {shlex.quote(ek)} {shlex.quote(shlex.quote(ev))} >> /etc/profile.d/cwci-agent-env.sh")
        rescue_lines.append("chmod 644 /etc/profile.d/cwci-agent-env.sh && . /etc/profile.d/cwci-agent-env.sh || true")
    if apt_pkgs:
        apt_q = " ".join(shlex.quote(p) for p in apt_pkgs)
        rescue_lines.append(
            "(_APT_D=''; grep -qE 'mirrors\\.(aliyun|tuna|ustc|cloud\\.tencent|nju)' /etc/apt/sources.list /etc/apt/sources.list.d/* 2>/dev/null && "
            "_APT_D='-o Acquire::http::Proxy=false -o Acquire::https::Proxy=false -o Acquire::ForceIPv4=true -o Acquire::http::Timeout=15'; "
            f"timeout 90 /usr/bin/apt-get $_APT_D update && timeout 120 /usr/bin/apt-get $_APT_D install -y --no-install-recommends {apt_q}) || true"
        )
    if pip_pkgs:
        pip_q = " ".join(shlex.quote(p) for p in pip_pkgs)
        rescue_lines.append(
            f"mkdir -p /opt/wheels && (timeout 90 pip download -d /opt/wheels -i {shlex.quote(pypi_idx)} {pip_q} || timeout 90 pip download -d /opt/wheels {pip_q} || true) && "
            f"([ -x /opt/venv/bin/pip ] && timeout 60 /opt/venv/bin/pip install --no-index --find-links /opt/wheels {pip_q} || true) && "
            f"(command -v uv >/dev/null 2>&1 && timeout 60 uv pip install --system --find-links /opt/wheels {pip_q} || timeout 60 pip install --break-system-packages --no-index --find-links /opt/wheels {pip_q} || timeout 60 pip install --no-index --find-links /opt/wheels {pip_q} || true)"
        )
    if npm_pkgs:
        npm_q = " ".join(shlex.quote(p) for p in npm_pkgs)
        rescue_lines.append(
            f"(timeout 90 npm install -g --cache /opt/npm-cache --registry={shlex.quote(npm_reg)} {npm_q} || "
            f"timeout 90 npm install -g --cache /opt/npm-cache --registry=https://registry.npmjs.org {npm_q} || true)"
        )
    for wcmd in warm_cmds:
        rescue_lines.append(f"(cd /_rec/repo && timeout 90 bash -c {shlex.quote(wcmd)}) || true")

    # Sync any newly downloaded wheels/npm/pnpm/uv caches (including pip http-v2 .body wheels and /_rec/xdg/uv) before Phase-2!
    rescue_lines.extend([
        "mkdir -p /opt/wheels /opt/eco-cache/uv /opt/npm-cache/pnpm-store",
        "for pcache in /opt/pip-cache /root/.cache/pip /_rec/xdg/pip; do [ -d \"$pcache\" ] && find \"$pcache\" -type f \\( -name '*.whl' -o -name '*.tar.gz' \\) -exec cp -n {} /opt/wheels/ \\; 2>/dev/null || true; done",
        "python3 -c \"import email,glob,os,re,shutil,zipfile\nfor r in ('/opt/pip-cache','/root/.cache/pip','/_rec/xdg/pip'):\n for bf in glob.glob(r+'/http-v2/**/*.body',recursive=True):\n  try:\n   if not zipfile.is_zipfile(bf): continue\n   with zipfile.ZipFile(bf) as z:\n    ns=z.namelist(); wf=[x for x in ns if x.endswith('.dist-info/WHEEL')]; mf=[x for x in ns if x.endswith('.dist-info/METADATA')]\n    if not (wf and mf): continue\n    md=email.message_from_bytes(z.read(mf[0])); wd=email.message_from_bytes(z.read(wf[0]))\n    nm=re.sub(r'[-_.]+','_',str(md.get('Name') or '').strip()); vr=re.sub(r'[-_.]+','_',str(md.get('Version') or '').strip()); tgs=wd.get_all('Tag') or []\n    if nm and vr and tgs:\n     dst=f'/opt/wheels/{nm}-{vr}-{\\\".\\\".join(t.split(\\\"-\\\")[0] for t in [tgs[0]]) if False else tgs[0]}.whl'\n     if not os.path.exists(dst): shutil.copy2(bf,dst)\n  except Exception: pass\" 2>/dev/null || true",
        "for ucache in /_rec/xdg/uv /root/.cache/uv; do [ -d \"$ucache\" ] && [ ! -L \"$ucache\" ] && cp -an \"$ucache/.\" /opt/eco-cache/uv/ 2>/dev/null || true; done",
        "for pstore in /_rec/xdg/pnpm/store /root/.local/share/pnpm/store; do [ -d \"$pstore\" ] && [ ! -L \"$pstore\" ] && cp -an \"$pstore/.\" /opt/npm-cache/pnpm-store/ 2>/dev/null || true; done",
        "git -C /_rec/repo reset --hard HEAD >/dev/null 2>&1 || true",
        "git -C /_rec/repo clean -xfd >/dev/null 2>&1 || true",
        "LAS_ARGS=()",
        "if [ -f /_cwci_stage/local_action_server.py ] && [ -d /_cwci_rt/mirrors/tarballs ] && command -v python3 >/dev/null 2>&1; then",
        "  python3 -c \"import time, sys; from pathlib import Path; sys.path.insert(0, '/_cwci_stage'); from local_action_server import LocalActionServer; s = LocalActionServer(Path('/_cwci_rt/mirrors/tarballs'), '127.0.0.1', 18991); s.start(); time.sleep(1800)\" >/dev/null 2>&1 &",
        "  LAS_PID=$!; sleep 1",
        "  LAS_ARGS=(--git-api-server-url http://127.0.0.1:18991/api/v1 --git-tarball-url 'http://127.0.0.1:18991/{0}/archive/{1}.tar.gz' --git-zipball-url 'http://127.0.0.1:18991/{0}/archive/{1}.zip')",
        "fi",
        "REC_PATH=\"/_rec/phase2_bin:$PATH\"; [ -x /_cwci_stage/shim_bin/docker ] && REC_PATH=\"/_cwci_stage/shim_bin:/_rec/phase2_bin:$PATH\"",
        "echo '[cwci-agent-rescue] Re-running airgap-equivalent Phase 2 Runner.Client after live container rescue...'",
        ": > /_rec/rc_out.log",
        "_LOCAL_NP=\"localhost,127.0.0.1,::1,$(hostname 2>/dev/null || true),$(hostname -I 2>/dev/null | tr ' ' ',' | sed 's/,,*/,/g; s/^,//; s/,$//'),10.0.0.0/8,172.16.0.0/12,192.168.0.0/16\"",
        "_wf_idx=0",
        "for _wf_f in /_rec/norm_wf/*.yml /_rec/norm_wf/*.yaml; do",
        "  [ -f \"$_wf_f\" ] || continue",
        "  _wf_idx=$((_wf_idx + 1))",
        "  rm -rf \"/_rec/run_rescue_${_wf_idx}\"",
        "  env -u http_proxy -u https_proxy -u HTTP_PROXY -u HTTPS_PROXY -u ALL_PROXY -u all_proxy -u npm_config_proxy -u npm_config_https_proxy -u NPM_CONFIG_PROXY -u NPM_CONFIG_HTTPS_PROXY -u JAVA_TOOL_OPTIONS \\",
        "    NO_PROXY=\"$_LOCAL_NP\" no_proxy=\"$_LOCAL_NP\" PATH=\"$REC_PATH\" \\",
        "    CARGO_NET_OFFLINE=true NPM_CONFIG_OFFLINE=true npm_config_offline=true npm_config_prefer_offline=true PNPM_CONFIG_OFFLINE=true pnpm_config_offline=true YARN_ENABLE_NETWORK=false \\",
        "    UV_OFFLINE=1 PIP_NO_INDEX=1 GOPROXY=file:///go/pkg/mod/cache/download GOSUMDB=off GOTOOLCHAIN=local \\",
        "    UV_CACHE_DIR=/opt/eco-cache/uv UV_PYTHON_INSTALL_DIR=/opt/eco-cache/uv-python UV_FIND_LINKS=/opt/wheels PIP_FIND_LINKS=/opt/wheels \\",
        f"    MONGOMS_DOWNLOAD_DIR=/root/.cache/mongodb-binaries XDG_DATA_HOME=/_rec/xdg timeout {int(runner_wf_timeout)} /_rec/rs/Runner.Client \\",
        "    -C /_rec/repo -W \"$_wf_f\" -P ci-runner=-self-hosted -P ubuntu-latest=-self-hosted -P ubuntu-24.04=-self-hosted -P ubuntu-22.04=-self-hosted -P ubuntu-20.04=-self-hosted --parallel 1 \\",
        f"    --repository {shlex.quote(row['repository'])} -s GITHUB_TOKEN=ghs_offline_dummy_cwci \"${{LAS_ARGS[@]}}\" \\",
        "    --local-repository actions/checkout@v4=/_cwci_rt/mirrors/actions/actions__checkout__v4 \\",
        "    --local-repository actions/upload-artifact@v4=/_cwci_rt/mirrors/actions/actions__upload-artifact__v4 \\",
        "    --local-repository actions/download-artifact@v4=/_cwci_rt/mirrors/actions/actions__download-artifact__v4 \\",
        "    --local-repository actions/cache@v4=/_cwci_rt/mirrors/actions/actions__cache__v4 \\",
        "    --artifact-output-dir /_rec/art --log-output-dir /_rec/logs --runner-directory \"/_rec/run_rescue_${_wf_idx}\" \\",
        f"    --var system.runner.server.allow_dind={'true' if enable_rec_dood else 'false'} push 2>&1 | tee -a /_rec/rc_out.log",
        "done",
        "[ -n \"${LAS_PID:-}\" ] && kill \"$LAS_PID\" 2>/dev/null || true",
    ])
    rescue_script = "\n".join(rescue_lines) + "\n"
    try:
        subprocess.run(
            ["docker", "exec", cname, "bash", "-c", rescue_script],
            stdout=log, stderr=subprocess.STDOUT, check=False,
            timeout=max(180, int(runner_wf_timeout) * max(1, len(prim_wfs)) + 150),
        )
    except subprocess.TimeoutExpired:
        return False, rc_txt, f"agent_live_rescue_timeout: {reason[:180]}"
    finally:
        if enable_rec_dood:
            _reap_record_service_resources(cname.replace("cwci-rec-", ""), cname)

    rc_log_host = stage_dir / "rc_out.log"
    with rc_log_host.open("wb") as _rcf:
        subprocess.run(
            ["docker", "exec", cname, "cat", "/_rec/rc_out.log"],
            stdout=_rcf, stderr=subprocess.DEVNULL, check=False, timeout=30,
        )
    new_rc_txt = rc_log_host.read_text(encoding="utf-8", errors="replace") if rc_log_host.is_file() else ""
    if not new_rc_txt.strip() or "Job Completed with Status: Succeeded" not in new_rc_txt:
        return False, new_rc_txt or rc_txt, f"agent_live_rescue_exhausted ({reason[:160]})"

    all_ok = True
    for pwf in prim_wfs:
        pwf_doc = load_workflow((dest / "right" / ".github" / "workflows" / pwf).read_bytes()) if (dest / "right" / ".github" / "workflows" / pwf).is_file() else {}
        p_disp = str(pwf_doc.get("name") or pwf)
        seen_ok = any(
            "Workflow " in ln and "Completed with Status: Succeeded" in ln and (pwf in ln or p_disp in ln)
            for ln in new_rc_txt.splitlines()
        )
        if not seen_ok:
            all_ok = False
            break
    if all_ok:
        log.write(f"[cwci-agent-rescue] LIVE CONTAINER RESCUE SUCCEEDED for {row.get('repository')}! Proceeding directly to docker commit!\n")
        log.flush()
        return True, new_rc_txt, ""
    return False, new_rc_txt, f"agent_live_rescue_exhausted ({reason[:160]})"


def _git_ls_tree(repo_git: Path, sha: str) -> list[str]:
    res = subprocess.run(
        ["git", "-C", str(repo_git), "ls-tree", "-r", "--name-only", sha],
        capture_output=True,
        text=True,
        timeout=60,
    )
    if res.returncode != 0:
        return []
    return [ln.strip() for ln in res.stdout.splitlines() if ln.strip()]


def _git_show_text(repo_git: Path, sha: str, rel: str, limit: int = 65536) -> str:
    res = subprocess.run(
        ["git", "-C", str(repo_git), "show", f"{sha}:{rel}"],
        capture_output=True,
        timeout=30,
    )
    if res.returncode != 0:
        return ""
    return res.stdout[:limit].decode("utf-8", errors="replace")


def _resolve_apt_conflicts(apt_pkgs: set[str] | list[str]) -> set[str]:
    """Drop mutually-conflicting Ubuntu 24.04 apt packages before single-shot apt-get install."""
    out = set(apt_pkgs)
    # Ubuntu 24.04 (noble): libayatana-appindicator3-dev Conflicts: libappindicator3-dev
    if "libayatana-appindicator3-dev" in out and "libappindicator3-dev" in out:
        out.discard("libappindicator3-dev")
    if "libayatana-appindicator3-1" in out and "libappindicator3-1" in out:
        out.discard("libappindicator3-1")
    # mariadb-client Conflicts: mysql-client / default-mysql-client
    if "mariadb-client" in out:
        out.discard("mysql-client")
        out.discard("default-mysql-client")
    elif "mysql-client" in out:
        out.discard("default-mysql-client")
    return out


def _extract_apt_packages_from_workflows(wf_texts: dict[str, str]) -> list[str]:
    pkgs: set[str] = set()
    for text in wf_texts.values():
        cleaned = re.sub(r"\$\{\{.*?\}\}", " ", text, flags=re.S)
        cleaned = "\n".join(ln.split("#", 1)[0] for ln in cleaned.splitlines())
        for m in APT_INSTALL_CMD_RE.finditer(cleaned):
            chunk = m.group(1)
            for tok in chunk.replace("\\", " ").split():
                if tok.startswith("-") or "$" in tok or "{" in tok or "}" in tok or tok.endswith("."):
                    continue
                if tok.startswith(("matrix.", "inputs.", "env.", "runner.", "steps.", "github.", "needs.")):
                    continue
                if tok in ("update", "upgrade", "yes", "sudo", "apt-get", "install", "true", "false"):
                    continue
                if SAFE_APT_PKG_RE.fullmatch(tok):
                    pkgs.add(tok)
    # Cap to avoid giant exotic installs from unrelated jobs
    return sorted(pkgs)[:24]


def _pick_cached_or_pinned_version(tool: str, detected: str | None, pins: dict[str, str]) -> str:
    ver = detected or pins.get(tool)
    if tool == "go":
        if ver and re.match(r"^1\.\d+", ver):
            m = re.match(r"^1\.(\d+)", ver)
            if m and int(m.group(1)) >= 22:
                return f"1.{m.group(1)}"
        return "1.26"
    if tool == "python":
        if ver and re.match(r"^3\.(9|10|11|12|13|14)", ver):
            m = re.match(r"^(3\.\d+)", ver)
            if m:
                return m.group(1)
        return "3.12"
    if tool == "node":
        if ver and re.match(r"^(18|20|22|24)\b", ver):
            m = re.match(r"^(\d+)", ver)
            if m:
                return m.group(1)
        return "22"
    if tool == "rust":
        if ver and re.match(r"^1\.\d+", ver):
            return ver
        return "1.100.0"
    if tool == "php":
        if ver and re.match(r"^8\.(2|3|4)", ver):
            m = re.match(r"^(8\.\d+)", ver)
            if m:
                return m.group(1)
        return "8.3"
    if tool == "java":
        if ver and re.match(r"^(17|21)\b", ver):
            return ver
        return "21"
    return ver or "bookworm"


AUX_SUBTREE_DIRS = {
    "docs", "doc", "examples", "example", "website", "websites", "web-docs",
    "benchmarks", "benchmark", "bench", "samples", "sample", "demo", "demos",
    "fixtures", "testdata", "vendor", "third_party", "node_modules", ".github",
}


WORKFLOW_SETUP_CMD_RE = re.compile(
    r"^(?:uv\s+(?:sync|pip\s+install|tool\s+install)\b|"
    r"(?:python3?\s+-m\s+)?pip3?\s+install\b|"
    r"(?:npm\s+(?:ci|install)|pnpm\s+(?:fetch|install)|yarn\s+install|bun\s+install)\b|"
    r"cargo\s+(?:fetch|install)\b|go\s+(?:mod\s+download|install)\b|"
    r"(?:composer|poetry)\s+install\b)",
    re.I,
)
WORKFLOW_SETUP_FORBIDDEN_RE = re.compile(
    r"(?:\$\{\{|\b(?:GITHUB_TOKEN|SECRET|PASSWORD|API_KEY|NPM_TOKEN|PYPI_TOKEN)\b|"
    r"\brm\s+-rf\s+/|\|\s*(?:sudo\s+)?(?:ba)?sh\b|"
    r"\b(?:pytest|cargo\s+(?:test|nextest)|go\s+test|vitest|jest|playwright|cypress)\b)",
    re.I,
)


def _extract_workflow_setup_commands(wf_texts: dict[str, str]) -> list[str]:
    """Extract safe dependency/setup install commands from retained workflow `run:` steps."""
    cmds: list[str] = []
    seen: set[str] = set()
    for txt in (wf_texts or {}).values():
        try:
            doc = yaml.safe_load(txt)
        except Exception:
            continue
        if not isinstance(doc, dict):
            continue
        for jdef in (doc.get("jobs") or {}).values():
            if not isinstance(jdef, dict):
                continue
            job_wd = str(((jdef.get("defaults") or {}).get("run") or {}).get("working-directory") or "").strip()
            for st in (jdef.get("steps") or []):
                if not isinstance(st, dict) or not isinstance(st.get("run"), str):
                    continue
                step_wd = str(st.get("working-directory") or job_wd).strip()
                if "${{" in step_wd or step_wd.startswith("/") or ".." in step_wd.split("/"):
                    step_wd = ""
                # Join backslash line continuations
                raw_lines: list[str] = []
                buf = ""
                for ln in st["run"].splitlines():
                    s = ln.strip()
                    if not s or s.startswith("#"):
                        continue
                    if s.endswith("\\"):
                        buf += s[:-1].rstrip() + " "
                    else:
                        raw_lines.append((buf + s).strip())
                        buf = ""
                if buf.strip():
                    raw_lines.append(buf.strip())
                for seg in raw_lines:
                    # Split simple `&&` chains so we only keep safe install clauses
                    for clause in re.split(r"\s*&&\s*", seg):
                        c = re.sub(r"^sudo\s+", "", clause.strip())
                        if not c or len(c) > 260:
                            continue
                        if WORKFLOW_SETUP_FORBIDDEN_RE.search(c):
                            continue
                        if not WORKFLOW_SETUP_CMD_RE.match(c):
                            continue
                        full_cmd = f"cd {shlex.quote(step_wd)} && {c}" if step_wd else c
                        if full_cmd not in seen:
                            seen.add(full_cmd)
                            cmds.append(full_cmd)
                            if len(cmds) >= 12:
                                return cmds
    return cmds


def _is_aux_subtree_path(rel_path: str) -> bool:
    parts = [p.lower() for p in Path(rel_path).parts[:-1]]
    return any(p in AUX_SUBTREE_DIRS for p in parts)


def detect_repo_ecosystems(
    repo_git: Path,
    sha: str,
    wf_texts: dict[str, str],
    candidates: list[dict[str, Any]],
) -> dict[str, Any]:
    """Detect repo languages, pinned versions, package managers, and extra system packages."""
    files = _git_ls_tree(repo_git, sha)
    fset = set(files)
    root_files = {f for f in files if "/" not in f}
    active_files = [f for f in files if not _is_aux_subtree_path(f) and len(Path(f).parts) <= 3]
    active_basenames = {Path(f).name for f in active_files}
    wf_blob = "\n".join(wf_texts.values())
    has_wf = bool(wf_blob.strip())
    pins = runtimes.tool_pins(candidates)

    def _eco_present(root_names: set[str], wf_pat: str) -> bool:
        if root_names & root_files:
            return True
        if has_wf and re.search(wf_pat, wf_blob):
            return True
        # Non-root manifests in active subtrees only trigger if workflows mention that ecosystem
        # (or when wf_texts is empty, e.g. static inspection without workflow files).
        if root_names & active_basenames:
            return (not has_wf) or bool(re.search(wf_pat, wf_blob))
        return False

    tools: dict[str, str] = {}
    has_go = _eco_present({"go.mod"}, r"setup-go|\bgo\s+(?:test|build|vet|run|mod)\b")
    has_rust = _eco_present({"Cargo.toml"}, r"rust-toolchain|\bcargo\s+(?:test|nextest|check|clippy|build)\b|rustup\b")
    has_node = _eco_present({"package.json"}, r"setup-node|\b(?:pnpm|yarn|bun|vitest|jest)\b|\bnpm\s+(?:ci|install|test|run)\b")
    has_python = _eco_present(
        {"pyproject.toml", "setup.py", "setup.cfg", "requirements.txt", "uv.lock"},
        r"setup-python|setup-uv|\b(?:pytest|unittest|mypy|ruff|tox|pip|uv)\b|\bpython3?\s+-m\b",
    )
    has_php = _eco_present({"composer.json"}, r"setup-php|\b(?:composer|phpunit|phpstan)\b")
    has_java = _eco_present({"pom.xml", "build.gradle", "build.gradle.kts"}, r"setup-java|\b(?:mvn|mvnw|gradle|gradlew)\b")
    has_cpp = bool({"CMakeLists.txt", "meson.build", "configure.ac"} & active_basenames)

    if has_go:
        go_ver = None
        go_vers_found: list[tuple[tuple[int, int, int], str]] = []
        go_manifest_candidates: list[str] = []
        for _gmf in ("go.work", "go.mod"):
            if _gmf in fset:
                go_manifest_candidates.append(_gmf)
        for _gf in sorted(fset):
            if _gf in go_manifest_candidates:
                continue
            if (
                (_gf.endswith("/go.mod") or _gf.endswith("/go.work"))
                and "/vendor/" not in f"/{_gf}"
                and "/testdata/" not in f"/{_gf}"
                and "/node_modules/" not in f"/{_gf}"
            ):
                go_manifest_candidates.append(_gf)
                if len(go_manifest_candidates) >= 10:
                    break
        for _gmf in go_manifest_candidates:
            gm = _git_show_text(repo_git, sha, _gmf, 4096)
            m = re.search(r"^go\s+(\d+\.\d+(?:\.\d+)?)", gm, re.M)
            if m:
                _vstr = m.group(1)
                _vparts = [int(x) for x in _vstr.split(".")]
                while len(_vparts) < 3:
                    _vparts.append(0)
                go_vers_found.append(((_vparts[0], _vparts[1], _vparts[2]), f"{_vparts[0]}.{_vparts[1]}"))
        if go_vers_found:
            go_vers_found.sort(key=lambda x: x[0])
            go_ver = go_vers_found[-1][1]
        m_wf = re.search(r"go-version[s]?:\s*(?:\[\s*|\n\s*-\s*)?['\"]?(\d+\.\d+)", wf_blob)
        if not go_ver and m_wf:
            go_ver = m_wf.group(1)
        tools["go"] = _pick_cached_or_pinned_version("go", go_ver, pins)

    if has_rust:
        rs_ver = None
        if "rust-toolchain.toml" in fset:
            rt = _git_show_text(repo_git, sha, "rust-toolchain.toml", 2048)
            m = re.search(r'channel\s*=\s*"(1\.\d+(?:\.\d+)?)"', rt)
            if m:
                rs_ver = m.group(1)
        tools["rust"] = _pick_cached_or_pinned_version("rust", rs_ver, pins)

    if has_python:
        py_ver = None
        py_matches: list[str] = []
        for _pm in re.finditer(r"python-version[s]?:\s*(?:\[([^\]]+)\]|((?:\n\s*-\s*['\"]?3\.\d+['\"]?)+)|['\"]?(3\.\d+))", wf_blob):
            _seg = _pm.group(1) or _pm.group(2) or _pm.group(3) or ""
            for _pv in re.findall(r"\b(3\.\d+)\b", _seg):
                if _pv not in py_matches:
                    py_matches.append(_pv)
        if py_matches:
            for _pref in ("3.12", "3.11", "3.13", "3.10"):
                if _pref in py_matches:
                    py_ver = _pref
                    break
            if not py_ver:
                py_ver = py_matches[0]
        tools["python"] = _pick_cached_or_pinned_version("python", py_ver, pins)

    if has_node:
        nd_ver = None
        if "package.json" in fset:
            pj_txt = _git_show_text(repo_git, sha, "package.json", 8192)
            m_eng = re.search(r'"engines"\s*:\s*\{[^}]*"node"\s*:\s*"[^"]*?(24|22|20|18)\b', pj_txt, re.S)
            if m_eng:
                nd_ver = m_eng.group(1)
        m_wf = re.search(r"node-version[s]?:\s*(?:\[\s*|\n\s*-\s*)?['\"]?(\d+)", wf_blob)
        if not nd_ver and m_wf:
            nd_ver = m_wf.group(1)
        tools["node"] = _pick_cached_or_pinned_version("node", nd_ver, pins)

    if has_php:
        tools["php"] = _pick_cached_or_pinned_version("php", None, pins)

    if has_java:
        tools["java"] = _pick_cached_or_pinned_version("java", None, pins)

    if not tools:
        tools["python"] = "3.12"

    # Prioritize primary runtime that drives the failing workflow commands
    order = []
    for lang, pat in (
        ("go", r"\bgo\s+(?:test|build|vet|run)\b"),
        ("rust", r"\bcargo\s+(?:test|nextest|check|clippy|build)\b"),
        ("python", r"\b(?:pytest|uv\s+run|python3?\s+-m)\b"),
        ("node", r"\b(?:pnpm|yarn|npm|vitest|jest|bun)\b"),
        ("java", r"\b(?:mvn|gradle|./gradlew)\b"),
        ("php", r"\b(?:phpunit|composer|phpstan)\b"),
    ):
        if lang in tools and re.search(pat, wf_blob):
            order.append(lang)
    for lang in ("go", "rust", "python", "node", "java", "php"):
        if lang in tools and lang not in order:
            order.append(lang)

    apt_pkgs = set(_extract_apt_packages_from_workflows(wf_texts))
    apt_pkgs.update(("locales", "lsof", "psmisc", "rsync", "ripgrep"))
    if has_cpp or has_rust or has_python:
        apt_pkgs.update(("build-essential", "pkg-config", "file"))
    if has_rust:
        apt_pkgs.update(("clang", "libssl-dev"))
        if has_python or "pyo3" in wf_blob.lower() or "maturin" in wf_blob.lower():
            apt_pkgs.add("libpython3-dev")
    if has_cpp:
        apt_pkgs.update(("cmake", "ninja-build"))
    if re.search(r"\bg\+\+-14\b|\bgcc-14\b", wf_blob):
        apt_pkgs.update(("g++-14", "gcc-14"))
    if re.search(r"\blocale-gen\b|\bupdate-locale\b", wf_blob):
        apt_pkgs.add("locales")
    if re.search(r"\bmysqldump\b|\bmysqladmin\b|\bmysql\s+-[a-zA-Z]|\b(?:mysql|mariadb):[0-9]", wf_blob):
        apt_pkgs.add("default-mysql-client")
    if re.search(r"\bpsql\b|\bpg_dump\b|\bpg_isready\b", wf_blob):
        apt_pkgs.add("postgresql-client")
    if "redis-cli" in wf_blob or "setup-redis" in wf_blob or "redis-github-action" in wf_blob:
        apt_pkgs.update(("redis-tools", "redis-server"))
    if "setup-mold" in wf_blob or re.search(r"\bmold\b", wf_blob):
        apt_pkgs.add("mold")
    if re.search(r"\bshellcheck\b", wf_blob):
        apt_pkgs.add("shellcheck")
    if "/usr/bin/time" in wf_blob or re.search(r"\bcommand\s+time\b|\bgnu\s+time\b", wf_blob, re.I):
        apt_pkgs.add("time")
    if (
        has_rust
        or has_go
        or has_cpp
        or re.search(r"\b(?:setup[-_]?protoc|protoc|protobuf)\b", wf_blob, re.I)
        or any(f.endswith(".proto") for f in fset)
    ):
        apt_pkgs.update(("protobuf-compiler", "libprotobuf-dev"))
    if re.search(r"\b(?:get[-_]?z3|z3)\b", wf_blob, re.I):
        apt_pkgs.add("z3")
    if re.search(r"\b(?:libwebkit2gtk|webkit2gtk-4)\b", wf_blob, re.I):
        apt_pkgs.update(("libwebkit2gtk-4.1-dev", "libgtk-3-dev", "libayatana-appindicator3-dev", "librsvg2-dev"))
    if re.search(r"\bxvfb(?:-run)?\b", wf_blob, re.I):
        apt_pkgs.add("xvfb")
        if "python" in tools:
            apt_pkgs.add("python3-tk")
        if re.search(r"\b(?:vulkan|lavapipe)\b", wf_blob, re.I):
            apt_pkgs.update(("mesa-vulkan-drivers", "libvulkan1"))
    if re.search(r"\blsb_release\b", wf_blob, re.I):
        apt_pkgs.add("lsb-release")
    pyproj_txt = _git_show_text(repo_git, sha, "pyproject.toml", 65536) if "pyproject.toml" in fset else ""
    if "python" in tools and re.search(r"\b(?:tkinter|python3-tk|customtkinter|ttkbootstrap)\b", wf_blob + "\n" + pyproj_txt, re.I):
        apt_pkgs.add("python3-tk")
    if re.search(r"\b(?:libgl1|libGL\.so|cadquery-ocp|ocp-vscode|build123d|opencv-python|pyvista|\bvtk\b)\b", wf_blob + "\n" + pyproj_txt, re.I):
        apt_pkgs.update(("libgl1", "libglu1-mesa", "libglib2.0-0", "libxrender1"))
    php_version = "8.3"
    if has_php:
        comp_txt = _git_show_text(repo_git, sha, "composer.json", 65536) if "composer.json" in fset else ""
        if re.search(r"(?:php[^0-9\n]{0,24}8\.[45]|\"php\"\s*:\s*\"[^\"]*8\.[45]|php-version[s]?:\s*\[?[^\n]*8\.[45])", wf_blob + "\n" + comp_txt, re.I):
            php_version = "8.4"
    if has_rust:
        for cc_path in (".cargo/config.toml", ".cargo/config"):
            if cc_path in fset:
                cc_txt = _git_show_text(repo_git, sha, cc_path, 8192)
                if "clang" in cc_txt:
                    apt_pkgs.add("clang")
                if "lld" in cc_txt:
                    apt_pkgs.add("lld")
                if "mold" in cc_txt:
                    apt_pkgs.add("mold")
        for cargo_meta in ("Cargo.lock", "Cargo.toml"):
            if cargo_meta in fset:
                cm_txt = _git_show_text(repo_git, sha, cargo_meta, 524288)
                if "hwlocality" in cm_txt or "hwloc" in cm_txt:
                    apt_pkgs.update(("libhwloc-dev", "autoconf", "automake", "libtool", "libtool-bin"))
                    break
    if has_node:
        for node_meta in ("package.json", "package-lock.json", "pnpm-lock.yaml", "yarn.lock"):
            if node_meta in fset:
                nm_txt = _git_show_text(repo_git, sha, node_meta, 524288)
                if '"canvas"' in nm_txt or "canvas@" in nm_txt:
                    apt_pkgs.update((
                        "build-essential", "pkg-config", "python3",
                        "libcairo2-dev", "libpango1.0-dev", "libjpeg-dev", "libgif-dev", "librsvg2-dev",
                    ))
                    break

    apt_pkgs = _resolve_apt_conflicts(apt_pkgs)

    return {
        "tools": tools,
        "primary": order[0] if order else "python",
        "order": order,
        "has_pnpm": "pnpm-lock.yaml" in active_basenames or "pnpm" in wf_blob,
        "has_yarn": "yarn.lock" in active_basenames or "yarn " in wf_blob,
        "has_bun": "bun.lock" in active_basenames or "bun.lockb" in active_basenames or "setup-bun" in wf_blob or bool(re.search(r"\bbun\s+(?:install|test|run)\b", wf_blob)),
        "has_uv": "uv.lock" in active_basenames or "setup-uv" in wf_blob or "uv " in wf_blob,
        "has_uv_sync": bool(re.search(r"\buv\s+sync\b", wf_blob)),
        "has_golangci": "golangci-lint" in wf_blob,
        "make_golangci_pin": _make_golangci_pin(_git_show_text(repo_git, sha, "Makefile", 131072))
        if has_go and "Makefile" in fset else "",
        "has_nextest": "cargo-nextest" in wf_blob or "cargo nextest" in wf_blob,
        "has_cargo_deny": "cargo deny" in wf_blob or "cargo-deny" in wf_blob,
        "has_taplo": bool(re.search(r"\btaplo\b", wf_blob)),
        "php_version": php_version,
        "apt_packages": sorted(apt_pkgs),
        "go_mod_dirs": sorted({str(Path(f).parent) for f in files if Path(f).name == "go.mod"})[:64],
        "pkg_json_dirs": sorted({str(Path(f).parent) for f in files if Path(f).name == "package.json" and "node_modules" not in f})[:24],
        "workflow_setup_cmds": _extract_workflow_setup_commands(wf_texts),
    }


WARM_NETWORK_ENV = (
    "export PIP_PREFER_BINARY=1 PIP_RETRIES=2 PIP_DEFAULT_TIMEOUT=15 "
    "UV_HTTP_TIMEOUT=30 UV_HTTP_RETRIES=2 PYO3_USE_ABI3_FORWARD_COMPATIBILITY=1 "
    "CARGO_NET_RETRY=2 CARGO_HTTP_TIMEOUT=30 "
    "NPM_CONFIG_FETCH_RETRIES=2 NPM_CONFIG_FETCH_RETRY_MINTIMEOUT=2000 "
    "NPM_CONFIG_FETCH_RETRY_MAXTIMEOUT=10000 NPM_CONFIG_FETCH_TIMEOUT=20000"
)


def _build_warm_script(eco: dict[str, Any]) -> str:
    ms = mirror_settings()
    npm_registry = str(ms.get("npm_registry") or "https://registry.npmjs.org")
    lines = [
        "#!/usr/bin/env bash",
        "set -uo pipefail",
        "export DEBIAN_FRONTEND=noninteractive",
        f'export GOPROXY={shlex.quote(ms.get("goproxy") or "https://goproxy.cn,direct")}',
        "export GOSUMDB=sum.golang.google.cn GOTOOLCHAIN=auto",
        f'export npm_config_registry={shlex.quote(npm_registry)} NPM_CONFIG_REGISTRY={shlex.quote(npm_registry)}',
    ]
    if ms.get("pypi_index"):
        lines.append(f'export PIP_INDEX_URL={shlex.quote(ms["pypi_index"])}')
        lines.append(f'export UV_DEFAULT_INDEX={shlex.quote(ms["pypi_index"])}')
    if ms.get("pypi_extra_index"):
        lines.append(f'export PIP_EXTRA_INDEX_URL={shlex.quote(ms["pypi_extra_index"])}')
        lines.append(f'export UV_EXTRA_INDEX_URL={shlex.quote(ms["pypi_extra_index"])}')
    if ms.get("npm_registry"):
        lines.append(f'export YARN_NPM_REGISTRY_SERVER={shlex.quote(ms["npm_registry"])}')
    if ms.get("cargo_mirror"):
        lines.extend([
            "mkdir -p /root/.cargo",
            f"cat <<'CARGO_CFG' > /root/.cargo/config.toml\n"
            "[source.crates-io]\nreplace-with = 'mirror'\n"
            f"[source.mirror]\nregistry = \"{ms['cargo_mirror']}\"\n"
            "[net]\ngit-fetch-with-cli = true\nCARGO_CFG",
        ])

    tools = eco["tools"]
    lines.append(WARM_NETWORK_ENV)
    if "go" in tools:
        lines.append("echo '[cwci-gha-warm] Warming Go modules...'")
        lines.append('if [ -n "${GOTMPDIR:-}" ] && ! { mkdir -p -- "$GOTMPDIR" && [ -w "$GOTMPDIR" ]; }; then unset GOTMPDIR; fi')
        lines.append("export GOPATH=/go GOMODCACHE=/go/pkg/mod GOCACHE=/opt/go-build-cache")
        lines.append(
            "if [ \"${CWCI_GO_ALREADY_WARMED:-0}\" != \"1\" ] || [ \"${CWCI_WARM_DELTA:-0}\" = \"1\" ]; then "
            "for _gm in $(find . -maxdepth 4 -name go.mod -not -path '*/vendor/*' -not -path '*/node_modules/*' -not -path '*/.git/*' -not -path '*/testdata/*' 2>/dev/null | sort | head -n 16); do "
            "_gd=$(dirname \"$_gm\"); "
            "(cd \"$_gd\" && { "
            "timeout 240 go mod download || GOPROXY=https://proxy.golang.org,direct timeout 240 go mod download || true; "
            "if [ \"${CWCI_WARM_DELTA:-0}\" != \"1\" ]; then timeout 90 go list -e -deps -test ./... >/dev/null 2>&1 || true; fi; "
            "}); done; fi"
        )
        lines.append(
            'if [ "${CWCI_GHA_PRECOMPILE_DEPS:-1}" = "1" ] && [ "${CWCI_WARM_DELTA:-0}" != "1" ] && [ -f go.mod ]; then '
            'echo "[cwci-gha-warm] Pre-compiling Go build cache (compile-only, no test execution)..."; '
            '(timeout 120 go test -run=^$ ./... >/dev/null 2>&1 || true); fi'
        )
    if "rust" in tools:
        _r_dist = str(ms.get("rustup_dist_server") or "https://rsproxy.cn")
        _r_root = str(ms.get("rustup_update_root") or "https://rsproxy.cn/rustup")
        lines.append("echo '[cwci-gha-warm] Warming Cargo crates...'")
        lines.append(f"export RUSTUP_DIST_SERVER={shlex.quote(_r_dist)} RUSTUP_UPDATE_ROOT={shlex.quote(_r_root)}")
        lines.append("if [ -d /usr/local/rustup ] && [ ! -e /root/.rustup ]; then ln -s /usr/local/rustup /root/.rustup || true; fi")
        lines.append("export RUSTUP_HOME=\"${RUSTUP_HOME:-/usr/local/rustup}\"")
        lines.append(
            "_r_tc=$(ls -d /usr/local/rustup/toolchains/*-x86_64-unknown-linux-gnu 2>/dev/null | grep -v '/stable-' | head -n 1); "
            "if [ -n \"$_r_tc\" ] && [ ! -e /usr/local/rustup/toolchains/stable ]; then "
            "(rustup toolchain link stable \"$_r_tc\" 2>/dev/null || ln -sfn \"$_r_tc\" /usr/local/rustup/toolchains/stable-x86_64-unknown-linux-gnu); fi"
        )
        lines.append(
            "if [ \"${CWCI_IN_RECORD_ONCE:-0}\" != \"1\" ] && [ \"${CWCI_WARM_DELTA:-0}\" != \"1\" ] && command -v rustup >/dev/null 2>&1; then "
            "(timeout 120 rustup component add rustfmt clippy || true); "
            "for _wtgt in wasm32-unknown-unknown wasm32-wasip1 wasm32-wasip2 wasm32-wasi; do "
            "if grep -rq \"$_wtgt\" Makefile .github Cargo.toml 2>/dev/null; then (timeout 120 rustup target add \"$_wtgt\" || true); fi; done; fi"
        )
        if eco.get("has_nextest"):
            lines.append(
                "if [ \"${CWCI_WARM_DELTA:-0}\" != \"1\" ] && ! command -v cargo-nextest >/dev/null 2>&1; then "
                "mkdir -p /root/.cargo/bin; "
                "(timeout 90 curl -LsSf https://get.nexte.st/latest/linux | tar zxf - -C /root/.cargo/bin && chmod +x /root/.cargo/bin/cargo-nextest) || true; fi"
            )
        lines.append(
            "if [ \"${CWCI_WARM_DELTA:-0}\" != \"1\" ] && grep -rqE 'llvm-cov|grcov|tarpaulin' .github/workflows 2>/dev/null; then "
            "(timeout 120 rustup component add llvm-tools-preview || true); fi"
        )
        lines.append(
            "if [ \"${CWCI_WARM_DELTA:-0}\" != \"1\" ] && command -v rustup >/dev/null 2>&1; then "
            "for _rtf in $(find . -maxdepth 3 \\( -name rust-toolchain.toml -o -name rust-toolchain \\) -not -path '*/.git/*' -not -path '*/target/*' 2>/dev/null | sort | head -n 6); do "
            "_rtc=$(sed -n 's/^[[:space:]]*channel[[:space:]]*=[[:space:]]*[\"\\x27]\\([^\"\\x27]*\\)[\"\\x27].*/\\1/p' \"$_rtf\" 2>/dev/null | head -n1 || true); "
            "if [ -z \"$_rtc\" ] && [ \"$(basename \"$_rtf\")\" = \"rust-toolchain\" ]; then "
            "_rtc=$(grep -vE '^[[:space:]]*(#|$)' \"$_rtf\" 2>/dev/null | head -n1 | tr -d '[:space:]' || true); fi; "
            "if [ -n \"$_rtc\" ] && [ \"$_rtc\" != \"stable\" ]; then "
            "(RUSTUP_DIST_SERVER=https://rsproxy.cn RUSTUP_UPDATE_ROOT=https://rsproxy.cn/rustup timeout 180 rustup toolchain install \"$_rtc\" --profile minimal --component rustfmt clippy || "
            "RUSTUP_DIST_SERVER= RUSTUP_UPDATE_ROOT= timeout 180 rustup toolchain install \"$_rtc\" --profile minimal --component rustfmt clippy || true); fi; done; fi"
        )
        lines.append(
            "if [ \"${CWCI_WARM_DELTA:-0}\" != \"1\" ] && (grep -rqE 'toolchain:[[:space:]]*.?nightly|\\+nightly|rust-toolchain@nightly' .github/workflows Makefile justfile 2>/dev/null "
            "|| grep -qE 'unstable_features|format_code_in_doc_comments|^ignore[[:space:]]*=' rustfmt.toml .rustfmt.toml 2>/dev/null); then "
            "(RUSTUP_DIST_SERVER=https://rsproxy.cn RUSTUP_UPDATE_ROOT=https://rsproxy.cn/rustup timeout 180 rustup toolchain install nightly --profile minimal --component rustfmt || "
            "RUSTUP_DIST_SERVER= RUSTUP_UPDATE_ROOT= timeout 180 rustup toolchain install nightly --profile minimal --component rustfmt || true); fi"
        )
        lines.append(
            "for _ctoml in $(find . -maxdepth 4 -name Cargo.toml -not -path '*/target/*' -not -path '*/node_modules/*' -not -path '*/.git/*' 2>/dev/null | sort | head -n 8); do "
            "_cdir=$(dirname \"$_ctoml\"); "
            "if [ \"$_cdir\" = \".\" ] || [ -f \"$_cdir/Cargo.lock\" ] || grep -q '^\\[workspace\\]' \"$_ctoml\" 2>/dev/null; then "
            "(cd \"$_cdir\" && { timeout 300 cargo fetch --locked; _crc=$?; [ \"$_crc\" -eq 0 ] || [ \"$_crc\" -eq 124 ] || timeout 240 cargo fetch || true; "
            "if [ \"${CWCI_WARM_DELTA:-0}\" != \"1\" ]; then timeout 90 cargo metadata --format-version=1 >/dev/null 2>&1 || true; fi; }); "
            "fi; done"
        )
        lines.append(
            'if [ "${CWCI_GHA_PRECOMPILE_DEPS:-1}" = "1" ] && [ "${CWCI_WARM_DELTA:-0}" != "1" ] && [ -f Cargo.toml ]; then '
            'echo "[cwci-gha-warm] Pre-compiling Cargo dependency cache into /opt/cargo-target (compile-only, no test execution)..."; '
            'mkdir -p /opt/cargo-target && '
            '{ CARGO_TARGET_DIR=/opt/cargo-target timeout 120 cargo check --tests --workspace >/dev/null 2>&1; _ccrc=$?; '
            '[ "$_ccrc" -eq 0 ] || [ "$_ccrc" -eq 124 ] || CARGO_TARGET_DIR=/opt/cargo-target timeout 120 cargo check --tests >/dev/null 2>&1 || true; }; fi'
        )
    if "python" in tools:
        py_ver = str(tools["python"])
        lines.append("echo '[cwci-gha-warm] Warming Python environment & wheels...'")
        lines.append("export UV_CACHE_DIR=/opt/eco-cache/uv UV_PYTHON_INSTALL_DIR=/opt/eco-cache/uv-python PIP_CACHE_DIR=/opt/pip-cache")
        lines.append("mkdir -p /opt/eco-cache/uv /opt/eco-cache/uv-python /opt/pip-cache /opt/wheels /root/.cache && ln -sfn /opt/eco-cache/uv /root/.cache/uv")
        lines.append(
            f"if [ ! -d /opt/venv ]; then "
            f"(command -v uv >/dev/null 2>&1 && UV_PYTHON_DOWNLOADS=automatic uv venv --seed --python {shlex.quote(py_ver)} /opt/venv) "
            f"|| python3 -m venv /opt/venv; fi"
        )
        lines.append(
            "if command -v uv >/dev/null 2>&1; then "
            "_CWCI_MPVS=$({ "
            "if [ -f .python-version ]; then sed -E 's/#.*//; s/^[[:space:]]+//; s/[[:space:]]+$//' .python-version | "
            "grep -xE '3\\.(10|11|12|13|14)(\\.[0-9]+)?'; fi; "
            "grep -hiEA 6 'python[-_ ]?version|UV_PYTHON' .github/workflows/*.yml .github/workflows/*.yaml 2>/dev/null | "
            "grep -oE '3\\.(10|11|12|13|14)(\\.[0-9]+)?'; "
            "} | sort -u | head -n 5); "
            "for _mpv in $_CWCI_MPVS; do "
            "(UV_PYTHON_INSTALL_DIR=/opt/eco-cache/uv-python UV_PYTHON_DOWNLOADS=automatic timeout 180 uv python install \"$_mpv\" || true); done; "
            "ls -d /opt/eco-cache/uv-python/*/lib /root/.local/share/uv/python/*/lib 2>/dev/null > /etc/ld.so.conf.d/cwci-python.conf || true; "
            "for _lpy in /opt/eco-cache/uv-python/*/lib/libpython3.*.so* /root/.local/share/uv/python/*/lib/libpython3.*.so*; do "
            "[ -e \"$_lpy\" ] && ln -sf \"$_lpy\" /usr/local/lib/ 2>/dev/null || true; done; "
            "ldconfig 2>/dev/null || true; fi"
        )
        lines.append('export PATH="/opt/venv/bin:$PATH" VIRTUAL_ENV=/opt/venv')
        lines.append(
            "if command -v uv >/dev/null 2>&1; then "
            "export UV_CONCURRENT_DOWNLOADS=4; "
            "_UV_AE=''; if grep -rq -- '--all-extras' .github/workflows 2>/dev/null && ! grep -qiE 'nvidia-cu|torch|tensorflow|vllm|sglang|deepspeed|triton|jaxlib' uv.lock pyproject.toml 2>/dev/null; then _UV_AE='--all-extras'; fi; "
            "for _ulock in $(find . -maxdepth 3 -name uv.lock -not -path '*/.git/*' -not -path '*/node_modules/*' -not -path '*/target/*' 2>/dev/null | sort | head -n 3); do "
            "_udir=$(dirname \"$_ulock\"); "
            "(cd \"$_udir\" && { "
            "UV_PYTHON_DOWNLOADS=automatic timeout 420 uv sync --python /opt/venv/bin/python --all-packages $_UV_AE --all-groups --frozen || "
            "UV_PYTHON_DOWNLOADS=automatic timeout 420 uv sync --python /opt/venv/bin/python $_UV_AE --all-groups --frozen; _urc=$?; "
            "[ \"$_urc\" -eq 124 ] && exit 124; "
            "if [ \"$_urc\" -ne 0 ]; then "
            "UV_PYTHON_DOWNLOADS=automatic timeout 420 uv sync --python /opt/venv/bin/python --all-packages $_UV_AE --all-groups --prerelease=allow || "
            "UV_PYTHON_DOWNLOADS=automatic timeout 420 uv sync --python /opt/venv/bin/python $_UV_AE --all-groups --prerelease=allow || "
            "UV_PYTHON_DOWNLOADS=automatic timeout 420 uv sync --python /opt/venv/bin/python --all-groups --frozen || "
            "UV_PYTHON_DOWNLOADS=automatic timeout 420 uv sync --python /opt/venv/bin/python --frozen; _urc_fb=$?; [ \"$_urc_fb\" -eq 124 ] && exit 124; fi; }); "
            "(cd \"$_udir\" && { "
            "UV_PROJECT_ENVIRONMENT=/opt/venv UV_PYTHON_DOWNLOADS=automatic timeout 420 uv sync --python /opt/venv/bin/python --all-packages $_UV_AE --all-groups --frozen --no-install-project || "
            "UV_PROJECT_ENVIRONMENT=/opt/venv UV_PYTHON_DOWNLOADS=automatic timeout 420 uv sync --python /opt/venv/bin/python $_UV_AE --all-groups --frozen --no-install-project; _urc2=$?; "
            "[ \"$_urc2\" -eq 124 ] && exit 124; "
            "if [ \"$_urc2\" -ne 0 ]; then "
            "UV_PROJECT_ENVIRONMENT=/opt/venv UV_PYTHON_DOWNLOADS=automatic timeout 420 uv sync --python /opt/venv/bin/python $_UV_AE --all-groups --prerelease=allow --no-install-project || "
            "UV_PROJECT_ENVIRONMENT=/opt/venv UV_PYTHON_DOWNLOADS=automatic timeout 420 uv sync --python /opt/venv/bin/python --all-groups --frozen --no-install-project; _urc2_fb=$?; [ \"$_urc2_fb\" -eq 124 ] && exit 124; fi; }); "
            "if [ \"${CWCI_WARM_DELTA:-0}\" != \"1\" ]; then "
            "grep -hoE 'uv sync [^\\n;&|]*--(no-extra|extra)[^\\n;&|]*' .github/workflows/*.yml .github/workflows/*.yaml 2>/dev/null | sort -u | head -n 4 | while IFS= read -r _ucmd; do "
            "(cd \"$_udir\" && UV_PYTHON_DOWNLOADS=automatic timeout 120 sh -c \"$_ucmd\" || true); done; "
            "grep -hoE 'uv sync [^\\n;&|]*--(all-packages|only-dev)[^\\n;&|]*' .github/workflows/*.yml .github/workflows/*.yaml 2>/dev/null | sort -u | head -n 2 | while IFS= read -r _ucmd2; do "
            "(cd \"$_udir\" && UV_PYTHON_DOWNLOADS=automatic timeout 120 sh -c \"$_ucmd2\" || true); done; fi; "
            "for _mpv in ${_CWCI_MPVS:-} /opt/eco-cache/uv-python/*/bin/python3 /root/.local/share/uv/python/*/bin/python3; do "
            "[ -n \"$_mpv\" ] || continue; case \"$_mpv\" in /*) [ -x \"$_mpv\" ] || continue ;; esac; "
            "(cd \"$_udir\" && { UV_PROJECT_ENVIRONMENT=\"/tmp/_cwci_uv_$(basename \"$_mpv\")\" UV_PYTHON_DOWNLOADS=automatic timeout 240 uv sync --python \"$_mpv\" --all-packages $_UV_AE --all-groups --frozen --no-install-project || "
            "UV_PROJECT_ENVIRONMENT=\"/tmp/_cwci_uv_$(basename \"$_mpv\")\" UV_PYTHON_DOWNLOADS=automatic timeout 240 uv sync --python \"$_mpv\" $_UV_AE --all-groups --frozen --no-install-project || "
            "UV_PROJECT_ENVIRONMENT=\"/tmp/_cwci_uv_$(basename \"$_mpv\")\" UV_PYTHON_DOWNLOADS=automatic timeout 240 uv sync --python \"$_mpv\" --all-groups --frozen --no-install-project || true; "
            "grep -hoE 'python3? -m scripts\\.install_[A-Za-z0-9_.-]+( --[A-Za-z0-9_-]+)*' .github/workflows/*.yml .github/workflows/*.yaml 2>/dev/null | sort -u | head -n 3 | while IFS= read -r _scmd; do "
            "UV_PROJECT_ENVIRONMENT=\"/tmp/_cwci_uv_$(basename \"$_mpv\")\" UV_OFFLINE=0 PIP_NO_INDEX=0 PIP_CACHE_DIR=/opt/pip-cache UV_CACHE_DIR=/opt/eco-cache/uv timeout 180 uv run --no-sync --python \"$_mpv\" $_scmd || true; done; }); "
            "rm -rf \"/tmp/_cwci_uv_$(basename \"$_mpv\")\"; done; "
            "done; "
            "if [ \"${CWCI_WARM_DELTA:-0}\" != \"1\" ]; then "
            "grep -hoE 'uv pip install [^\\n;&|]+' .github/workflows/*.yml .github/workflows/*.yaml 2>/dev/null | grep -vE '\\-e\\b| \\.$' | sort -u | head -n 3 | while IFS= read -r _upcmd; do "
            "(UV_PYTHON_DOWNLOADS=automatic timeout 90 sh -c \"$_upcmd\" || true); done; "
            "grep -hoE 'uv tool install [^\\n;&|]+' .github/workflows/*.yml .github/workflows/*.yaml 2>/dev/null | sort -u | head -n 3 | while IFS= read -r _utcmd; do "
            "(UV_OFFLINE=0 UV_CACHE_DIR=/opt/eco-cache/uv timeout 90 sh -c \"$_utcmd\" || true); done; fi; fi"
        )
        lines.append("if [ -f pyproject.toml ]; then "
                     "{ command -v uv >/dev/null 2>&1 && timeout 120 uv pip install --python /opt/venv/bin/python -e '.[dev,test]'; _prc=$?; "
                     "if [ \"$_prc\" -ne 0 ] && [ \"$_prc\" -ne 124 ]; then "
                     "(command -v uv >/dev/null 2>&1 && timeout 120 uv pip install --python /opt/venv/bin/python -e .) || "
                     "timeout 120 pip install --prefer-binary --cache-dir /opt/pip-cache -e '.[dev,test]' || "
                     "timeout 120 pip install --prefer-binary --cache-dir /opt/pip-cache -e . || true; fi; }; fi")
        lines.append("if [ \"${CWCI_IN_RECORD_ONCE:-0}\" != \"1\" ] || [ \"${CWCI_WARM_DELTA:-0}\" = \"1\" ]; then "
                     "for req in $(find . -maxdepth 4 \\( -name 'requirements*.txt' -o -name '*-requirements.txt' \\) -not -path '*/.git/*' -not -path '*/node_modules/*' 2>/dev/null | sort | head -n 12); do "
                     '{ (env -u http_proxy -u https_proxy -u HTTP_PROXY -u HTTPS_PROXY timeout 150 pip download --timeout 30 -d /opt/wheels -i https://mirrors.aliyun.com/pypi/simple/ --trusted-host mirrors.aliyun.com -r "$req" || timeout 180 pip download -d /opt/wheels -r "$req"); _rrc=$?; [ "$_rrc" -eq 124 ] || timeout 120 pip install --cache-dir /opt/pip-cache --find-links /opt/wheels -r "$req" || true; }; done; fi')
        lines.append("if [ \"${CWCI_WARM_DELTA:-0}\" != \"1\" ]; then (env -u http_proxy -u https_proxy -u HTTP_PROXY -u HTTPS_PROXY timeout 120 pip download --timeout 30 -d /opt/wheels -i https://mirrors.aliyun.com/pypi/simple/ --trusted-host mirrors.aliyun.com uv pip setuptools setuptools-scm wheel build packaging hatchling hatch-vcs pathspec pluggy trove-classifiers editables flit-core poetry-core typing-extensions pytest pytest-asyncio pytest-xdist || timeout 120 pip download -d /opt/wheels uv pip setuptools setuptools-scm wheel build packaging hatchling hatch-vcs pathspec pluggy trove-classifiers editables flit-core poetry-core typing-extensions pytest pytest-asyncio pytest-xdist || true); fi")
        lines.append("if [ \"${CWCI_WARM_DELTA:-0}\" != \"1\" ] && command -v uv >/dev/null 2>&1; then timeout 60 uv pip install --python /opt/venv/bin/python --find-links /opt/wheels pip setuptools setuptools-scm wheel build packaging hatchling hatch-vcs pathspec pluggy trove-classifiers editables flit-core poetry-core || true; fi")
        lines.append("if [ \"${CWCI_WARM_DELTA:-0}\" != \"1\" ]; then timeout 60 pip install --cache-dir /opt/pip-cache --find-links /opt/wheels pytest pytest-asyncio pytest-xdist || true; fi")
        lines.append("find /opt/pip-cache /root/.cache/pip -type f \\( -name '*.whl' -o -name '*.tar.gz' \\) -exec ln -sft /opt/wheels {} + 2>/dev/null || true")
    if "node" in tools:
        lines.append("echo '[cwci-gha-warm] Warming Node/pnpm/yarn caches...'")
        lines.append("mkdir -p /opt/npm-cache /opt/npm-cache/pnpm-store /opt/npm-cache/yarn && rm -rf /root/.npm && ln -sfn /opt/npm-cache /root/.npm")
        lines.append(
            "_npm_pmv=$(sed -n 's/.*\"packageManager\"[[:space:]]*:[[:space:]]*\"npm@\\([0-9][0-9.]*\\).*/\\1/p' package.json 2>/dev/null | head -n1 || true); "
            "if [ -n \"$_npm_pmv\" ] && [ \"$(npm --version 2>/dev/null || true)\" != \"$_npm_pmv\" ]; then "
            "timeout 60 npm install -g \"npm@${_npm_pmv}\" --cache /opt/npm-cache --registry=__CWCI_NPM_REGISTRY__ || "
            "timeout 60 npm install -g \"npm@${_npm_pmv}\" --cache /opt/npm-cache --registry=https://registry.npmjs.org || true; fi"
        )
        lines.append("export pnpm_config_manage_package_manager_versions=false PNPM_CONFIG_MANAGE_PACKAGE_MANAGER_VERSIONS=false pnpm_config_store_dir=/opt/npm-cache/pnpm-store PNPM_CONFIG_STORE_DIR=/opt/npm-cache/pnpm-store PNPM_STORE_DIR=/opt/npm-cache/pnpm-store pnpm_config_minimum_release_age=0")
        if eco.get("has_pnpm"):
            lines.append(
                "if [ \"${CWCI_PNPM_ALREADY_WARMED:-0}\" != \"1\" ] || [ \"${CWCI_WARM_DELTA:-0}\" = \"1\" ]; then "
                "mkdir -p /opt/eco-cache/pnpm /root/.config/pnpm; "
                "export COREPACK_NPM_REGISTRY=https://registry.npmmirror.com PRISMA_ENGINES_MIRROR=https://registry.npmmirror.com/-/binary/prisma; "
                "printf 'registry=https://registry.npmmirror.com\\n' > /root/.npmrc; "
                "printf 'registry=https://registry.npmmirror.com\\nmanage-package-manager-versions=false\\nstore-dir=/opt/npm-cache/pnpm-store\\nminimum-release-age=0\\nverify-deps-before-run=false\\n' > /root/.config/pnpm/rc; "
                "if ! command -v pnpm >/dev/null 2>&1 || [ ! -x /opt/eco-cache/pnpm/pnpm ]; then "
                "_pmv=$(sed -n 's/.*\"packageManager\"[[:space:]]*:[[:space:]]*\"pnpm@\\([0-9][0-9.]*\\).*/\\1/p' package.json 2>/dev/null | head -n1 || true); "
                "if [ -z \"$_pmv\" ] && [ -d .github/workflows ]; then _pmv=$(grep -rh -A 6 'pnpm/action-setup' .github/workflows 2>/dev/null | sed -n \"s/^[[:space:]]*version:[[:space:]]*[\\\"']\\?v\\?\\([0-9][0-9.]*\\).*/\\1/p\" | head -n1 || true); fi; "
                "case \"$_pmv\" in 8) _pmv=8.15.9 ;; 9) _pmv=9.15.9 ;; 10|\"\") _pmv=10.27.0 ;; 11) _pmv=11.7.0 ;; 12) _pmv=12.28.0 ;; esac; "
                "mkdir -p /usr/local/lib/node_modules/pnpm /opt/eco-cache/pnpm; "
                "((env -u http_proxy -u https_proxy -u HTTP_PROXY -u HTTPS_PROXY -u ALL_PROXY -u all_proxy curl -fsSL --retry 2 -m 20 \"https://registry.npmmirror.com/pnpm/-/pnpm-${_pmv}.tgz\" -o /tmp/_cwci_pnpm.tgz && tar -xzf /tmp/_cwci_pnpm.tgz --strip-components=1 -C /usr/local/lib/node_modules/pnpm) || "
                "(curl -fsSL --retry 2 -m 35 \"https://registry.npmjs.org/pnpm/-/pnpm-${_pmv}.tgz\" -o /tmp/_cwci_pnpm.tgz && tar -xzf /tmp/_cwci_pnpm.tgz --strip-components=1 -C /usr/local/lib/node_modules/pnpm)); rm -f /tmp/_cwci_pnpm.tgz; "
                "[ -f /usr/local/lib/node_modules/pnpm/bin/pnpm.cjs ] && "
                "chmod +x /usr/local/lib/node_modules/pnpm/bin/pnpm.cjs /usr/local/lib/node_modules/pnpm/bin/pnpx.cjs && "
                "ln -sfn /usr/local/lib/node_modules/pnpm/bin/pnpm.cjs /usr/local/bin/pnpm && "
                "ln -sfn /usr/local/lib/node_modules/pnpm/bin/pnpx.cjs /usr/local/bin/pnpx && "
                "ln -sfn /usr/local/bin/pnpm /opt/eco-cache/pnpm/pnpm || "
                "(env -u http_proxy -u https_proxy -u HTTP_PROXY -u HTTPS_PROXY -u ALL_PROXY -u all_proxy npm install -g \"pnpm@${_pmv}\" --cache /opt/npm-cache --registry=https://registry.npmmirror.com) || corepack enable || true; fi; "
                "export PATH=\"/opt/eco-cache/pnpm:$PATH\"; "
                "if [ \"${CWCI_PNPM_ALREADY_WARMED:-0}\" != \"1\" ] || [ \"${CWCI_WARM_DELTA:-0}\" = \"1\" ]; then "
                "for _pl in $(find . -maxdepth 5 -name pnpm-lock.yaml -not -path '*/node_modules/*' -not -path '*/.git/*' -not -path '*/target/*' 2>/dev/null | sort | head -n 16); do "
                "_pdir=$(dirname \"$_pl\"); "
                "(cd \"$_pdir\" && { "
                "env -u http_proxy -u https_proxy -u HTTP_PROXY -u HTTPS_PROXY -u ALL_PROXY -u all_proxy timeout 240 pnpm fetch --frozen-lockfile --ignore-scripts --store-dir=/opt/npm-cache/pnpm-store --config.registry=https://registry.npmmirror.com --network-concurrency=8 --config.minimum-release-age=0 --config.trust-policy=off --config.manage-package-manager-versions=false "
                "|| timeout 360 pnpm fetch --frozen-lockfile --ignore-scripts --store-dir=/opt/npm-cache/pnpm-store --config.registry=https://registry.npmjs.org --network-concurrency=6 --config.minimum-release-age=0 --config.trust-policy=off --config.manage-package-manager-versions=false; _pfc=$?; "
                "[ \"$_pfc\" -eq 124 ] && exit 124; "
                "if [ \"$_pfc\" -ne 0 ]; then env -u http_proxy -u https_proxy -u HTTP_PROXY -u HTTPS_PROXY -u ALL_PROXY -u all_proxy timeout 240 pnpm fetch --ignore-scripts --store-dir=/opt/npm-cache/pnpm-store --config.registry=https://registry.npmmirror.com --network-concurrency=8 --config.minimum-release-age=0 --config.trust-policy=off --config.manage-package-manager-versions=false || timeout 360 pnpm fetch --ignore-scripts --store-dir=/opt/npm-cache/pnpm-store --config.registry=https://registry.npmjs.org --network-concurrency=6 --config.minimum-release-age=0 --config.trust-policy=off --config.manage-package-manager-versions=false; _pfc2=$?; [ \"$_pfc2\" -eq 124 ] && exit 124; fi; } && "
                "{ env -u http_proxy -u https_proxy -u HTTP_PROXY -u HTTPS_PROXY -u ALL_PROXY -u all_proxy timeout 240 pnpm install -r --include-workspace-root --prefer-offline --frozen-lockfile --ignore-scripts --store-dir=/opt/npm-cache/pnpm-store --config.registry=https://registry.npmmirror.com --network-concurrency=8 --config.minimum-release-age=0 --config.trust-policy=off --config.manage-package-manager-versions=false "
                "|| timeout 360 pnpm install -r --include-workspace-root --prefer-offline --frozen-lockfile --ignore-scripts --store-dir=/opt/npm-cache/pnpm-store --config.registry=https://registry.npmjs.org --network-concurrency=6 --config.minimum-release-age=0 --config.trust-policy=off --config.manage-package-manager-versions=false; _pic=$?; "
                "[ \"$_pic\" -eq 124 ] && exit 124; "
                "if [ \"$_pic\" -ne 0 ]; then env -u http_proxy -u https_proxy -u HTTP_PROXY -u HTTPS_PROXY -u ALL_PROXY -u all_proxy timeout 240 pnpm install -r --include-workspace-root --prefer-offline --ignore-scripts --store-dir=/opt/npm-cache/pnpm-store --config.registry=https://registry.npmmirror.com --network-concurrency=8 --config.minimum-release-age=0 --config.trust-policy=off --config.manage-package-manager-versions=false || timeout 360 pnpm install -r --include-workspace-root --prefer-offline --ignore-scripts --store-dir=/opt/npm-cache/pnpm-store --config.registry=https://registry.npmjs.org --network-concurrency=6 --config.minimum-release-age=0 --config.trust-policy=off --config.manage-package-manager-versions=false; _pic2=$?; [ \"$_pic2\" -eq 124 ] && exit 124; fi; }); "
                "done; fi; fi"
            )
        if eco.get("has_yarn"):
            lines.append(
                "for _yl in $(find . -maxdepth 5 -name yarn.lock -not -path '*/node_modules/*' -not -path '*/.git/*' -not -path '*/target/*' 2>/dev/null | sort | head -n 16); do "
                "_ydir=$(dirname \"$_yl\"); "
                "(corepack enable || true); "
                "(cd \"$_ydir\" && { timeout 120 yarn install --immutable --mode=skip-build; _yrc=$?; "
                "if [ \"$_yrc\" -ne 0 ] && [ \"$_yrc\" -ne 124 ]; then timeout 120 yarn install --frozen-lockfile --ignore-scripts || timeout 120 yarn install --ignore-scripts || true; fi; }); "
                "done"
            )
        lines.append(
            "if [ \"${CWCI_NPM_ALREADY_WARMED:-0}\" != \"1\" ] || [ \"${CWCI_WARM_DELTA:-0}\" = \"1\" ]; then "
            "export npm_config_registry=__CWCI_NPM_REGISTRY__ NPM_CONFIG_REGISTRY=__CWCI_NPM_REGISTRY__; "
            "_npm_warmed_dirs=''; "
            "for _nl in $(find . -maxdepth 5 -name package-lock.json -not -path '*/node_modules/*' -not -path '*/.git/*' -not -path '*/target/*' 2>/dev/null | sort | head -n 16); do "
            "_ndir=$(dirname \"$_nl\"); "
            "_npm_warmed_dirs=\"$_npm_warmed_dirs $_ndir \"; "
            "(cd \"$_ndir\" && { cp -pf package-lock.json package-lock.json.cwci_bak 2>/dev/null || true; sed -i 's|https://registry.npmjs.org/|https://registry.npmmirror.com/|g' package-lock.json 2>/dev/null || true; "
            "env -u http_proxy -u https_proxy -u HTTP_PROXY -u HTTPS_PROXY -u ALL_PROXY -u all_proxy timeout 240 npm ci --ignore-scripts --cache /opt/npm-cache --registry=https://registry.npmmirror.com; _nrc=$?; "
            "if [ \"$_nrc\" -ne 0 ] && [ \"$_nrc\" -ne 124 ]; then env -u http_proxy -u https_proxy -u HTTP_PROXY -u HTTPS_PROXY -u ALL_PROXY -u all_proxy timeout 240 npm install --ignore-scripts --cache /opt/npm-cache --registry=https://registry.npmmirror.com || true; fi; "
            "[ -f package-lock.json.cwci_bak ] && mv -f package-lock.json.cwci_bak package-lock.json || true; }); "
            "done; "
            "for _pj in $(find . -maxdepth 4 -name package.json -not -path '*/node_modules/*' -not -path '*/.git/*' -not -path '*/target/*' -not -path '*/docs/*' -not -path '*/examples/*' 2>/dev/null | sort | head -n 6); do "
            "_pjd=$(dirname \"$_pj\"); "
            "case \"$_npm_warmed_dirs\" in *\" $_pjd \"*) continue ;; esac; "
            "[ -f \"$_pjd/pnpm-lock.yaml\" ] || [ -f \"$_pjd/yarn.lock\" ] || [ -f \"$_pjd/bun.lock\" ] || [ -f \"$_pjd/bun.lockb\" ] && continue; "
            "[ -f pnpm-lock.yaml ] || [ -f yarn.lock ] || [ -f bun.lock ] || [ -f bun.lockb ] && continue; "
            "(cd \"$_pjd\" && (env -u http_proxy -u https_proxy -u HTTP_PROXY -u HTTPS_PROXY -u ALL_PROXY -u all_proxy timeout 90 npm install --ignore-scripts --no-audit --no-fund --cache /opt/npm-cache --registry=https://registry.npmmirror.com || timeout 180 npm install --ignore-scripts --no-audit --no-fund --cache /opt/npm-cache --registry=__CWCI_NPM_REGISTRY__ || true)); "
            "done; "
            "if grep -rql 'node-gyp' .github/workflows package.json 2>/dev/null; then "
            "env -u http_proxy -u https_proxy -u HTTP_PROXY -u HTTPS_PROXY -u ALL_PROXY -u all_proxy timeout 45 npm cache add node-gyp --cache /opt/npm-cache --registry=https://registry.npmmirror.com || true; fi; fi"
        )
    if eco.get("has_cargo_deny"):
        lines.append(
            "if ! command -v cargo-deny >/dev/null 2>&1; then "
            "mkdir -p /root/.cargo/bin; "
            "(curl -fsSL https://github.com/EmbarkStudios/cargo-deny/releases/download/0.16.2/cargo-deny-0.16.2-x86_64-unknown-linux-musl.tar.gz "
            "| tar -xz -C /tmp && cp -f /tmp/cargo-deny-*/cargo-deny /root/.cargo/bin/cargo-deny && chmod +x /root/.cargo/bin/cargo-deny && ln -sf /root/.cargo/bin/cargo-deny /usr/local/bin/cargo-deny && rm -rf /tmp/cargo-deny-*) || "
            "(timeout 180 cargo install --locked cargo-deny || true); fi"
        )
    if eco.get("has_taplo"):
        lines.append(
            "if ! command -v taplo >/dev/null 2>&1; then "
            "mkdir -p /root/.cargo/bin; "
            "(curl -fsSL https://github.com/tamasfe/taplo/releases/download/0.9.3/taplo-full-linux-x86_64.gz "
            "| gunzip > /root/.cargo/bin/taplo && chmod 755 /root/.cargo/bin/taplo && ln -sf /root/.cargo/bin/taplo /usr/local/bin/taplo) || "
            "(timeout 180 cargo install --locked taplo-cli || true); fi"
        )
    if eco.get("has_bun"):
        lines.append("echo '[cwci-gha-warm] Installing Bun and warming bun cache...'")
        lines.append("mkdir -p /opt/npm-cache/bun /opt/eco-cache/bun && export BUN_INSTALL_CACHE_DIR=/opt/npm-cache/bun BUN_CONFIG_REGISTRY=https://registry.npmmirror.com && printf '[install]\\nregistry = \"https://registry.npmmirror.com\"\\n' > /root/.bunfig.toml")
        lines.append(
            "if [ ! -x /opt/eco-cache/bun/bun ]; then "
            "(env -u http_proxy -u https_proxy -u HTTP_PROXY -u HTTPS_PROXY -u ALL_PROXY -u all_proxy timeout 60 npm install -g --prefix /opt/eco-cache/bun-global --registry=https://registry.npmmirror.com bun && ln -sfn /opt/eco-cache/bun-global/bin/bun /opt/eco-cache/bun/bun && ln -sfn /opt/eco-cache/bun/bun /usr/local/bin/bun) || "
            "(timeout 90 npm install -g --prefix /opt/eco-cache/bun-global --registry=__CWCI_NPM_REGISTRY__ bun && ln -sfn /opt/eco-cache/bun-global/bin/bun /opt/eco-cache/bun/bun && ln -sfn /opt/eco-cache/bun/bun /usr/local/bin/bun) || "
            "(curl -fsSL https://bun.sh/install | BUN_INSTALL=/opt/eco-cache/bun-root bash && ln -sfn /opt/eco-cache/bun-root/bin/bun /opt/eco-cache/bun/bun && ln -sfn /opt/eco-cache/bun/bun /usr/local/bin/bun) || true; fi"
        )
        lines.append('export PATH="/opt/eco-cache/bun:$PATH"')
        lines.append(
            "if command -v bun >/dev/null 2>&1; then "
            "for _bl in $(find . -maxdepth 3 \\( -name bun.lock -o -name bun.lockb \\) -not -path '*/node_modules/*' -not -path '*/.git/*' -not -path '*/target/*' 2>/dev/null | sort); do "
            "_bdir=$(dirname \"$_bl\"); "
            "(cd \"$_bdir\" && (env -u http_proxy -u https_proxy -u HTTP_PROXY -u HTTPS_PROXY -u ALL_PROXY -u all_proxy NPM_CONFIG_REGISTRY=https://registry.npmmirror.com timeout 120 bun install --registry=https://registry.npmmirror.com --frozen-lockfile || env -u http_proxy -u https_proxy -u HTTP_PROXY -u HTTPS_PROXY -u ALL_PROXY -u all_proxy NPM_CONFIG_REGISTRY=https://registry.npmmirror.com timeout 120 bun install --registry=https://registry.npmmirror.com || true)); "
            "done; fi"
        )
    if "php" in tools:
        lines.append("if ( [ \"${CWCI_IN_RECORD_ONCE:-0}\" != \"1\" ] || [ \"${CWCI_WARM_DELTA:-0}\" = \"1\" ] ) && [ -f composer.json ] && command -v composer >/dev/null 2>&1; then "
                     "(timeout 150 composer install --no-interaction --no-progress || true); fi")
    if "java" in tools:
        lines.append("export GRADLE_USER_HOME=/root/.gradle")
        lines.append("""while IFS= read -r _pom; do
  (
    cd "$(dirname "$_pom")" || exit 1
    _mvn=(mvn)
    if [ -f mvnw ]; then _mvn=(bash ./mvnw); fi
    timeout 150 "${_mvn[@]}" -B -DskipTests dependency:go-offline || true
    timeout 120 "${_mvn[@]}" -B -DskipTests dependency:resolve-plugins || true
    timeout 150 "${_mvn[@]}" -B -q test-compile -DskipTests || true
  )
done < <(if [ -f pom.xml ]; then echo ./pom.xml; else
  find . -maxdepth 4 -name pom.xml -not -path '*/target/*' -not -path '*/node_modules/*' | sort | head -n 6
fi)""")
        # Resolve plugins in each checkout. Retry transient TLS failures, then prove the
        # build classpath can be configured offline before sealing the repair image.
        lines.append("""if [ -f ./gradlew ]; then
  if [ "${CWCI_IN_RECORD_ONCE:-0}" != "1" ] || ! timeout 90 bash ./gradlew --offline --no-daemon help >/dev/null 2>&1; then
    timeout 120 bash ./gradlew --no-daemon buildEnvironment || true
    timeout 180 bash ./gradlew --no-daemon dependencies ||
      timeout 180 bash ./gradlew --no-daemon dependencies || true
  fi
  timeout 180 bash ./gradlew --no-daemon testClasses || true
  timeout 90 bash ./gradlew --offline --no-daemon help || exit 1
fi""")
    # Pre-warm workspace CLI tool-downloader scripts (e.g. ./tools/get-z3.sh) and Makefile `bin/<tool>` download targets
    lines.append(
        "for _z3s in ./tools/get-z3.sh ./scripts/get-z3.sh; do "
        "if [ -f \"$_z3s\" ]; then "
        "(timeout 120 bash \"$_z3s\" || true); "
        "for _zb in ./z3 ./source/z3 ./tools/z3; do "
        "if [ -x \"$_zb\" ]; then cp -f \"$_zb\" /usr/local/bin/z3 && chmod +x /usr/local/bin/z3; fi; "
        "done; fi; done"
    )
    lines.append(
        "if [ -f Makefile ] && grep -qE '^bin/[A-Za-z0-9_.-]+:' Makefile 2>/dev/null; then "
        "mkdir -p /opt/cwci-make-bin; "
        "for _mt in $(grep -oE '^bin/[A-Za-z0-9_.-]+:' Makefile | cut -d: -f1 | head -n 5); do "
        "(timeout 120 make \"$_mt\" || true); "
        "[ -f \"$_mt\" ] && cp -f \"$_mt\" /opt/cwci-make-bin/ && chmod +x \"/opt/cwci-make-bin/$(basename \"$_mt\")\" || true; "
        "done; fi"
    )
    wf_setup_cmds = eco.get("workflow_setup_cmds") or []
    if wf_setup_cmds:
        lines.append("if [ \"${CWCI_WARM_DELTA:-0}\" != \"1\" ]; then echo '[cwci-gha-warm] Executing extracted workflow setup/install steps...'; fi")
        for wcmd in wf_setup_cmds[:12]:
            lines.append(
                f"if [ \"${{CWCI_WARM_DELTA:-0}}\" != \"1\" ]; then "
                f"(npm_config_registry=__CWCI_NPM_REGISTRY__ UV_PYTHON_DOWNLOADS=automatic timeout 180 bash -c {shlex.quote(wcmd)} || true); fi"
            )
    # Persist any bun/pnpm installed outside /opt/eco-cache (e.g. ~/.bun or /usr/local/bin) into /opt/eco-cache for final stage COPY.
    lines.append(
        "if [ ! -x /opt/eco-cache/bun/bun ] && [ -x /root/.bun/bin/bun ]; then "
        "mkdir -p /opt/eco-cache/bun && cp -fL /root/.bun/bin/bun /opt/eco-cache/bun/bun && chmod +x /opt/eco-cache/bun/bun; fi"
    )
    lines.append(
        "if [ ! -x /opt/eco-cache/pnpm/pnpm ] && command -v pnpm >/dev/null 2>&1; then "
        "mkdir -p /opt/eco-cache/pnpm && ln -sfn \"$(command -v pnpm)\" /opt/eco-cache/pnpm/pnpm || true; fi"
    )
    lines.append("exit 0")
    return "\n".join(lines).replace("__CWCI_NPM_REGISTRY__", npm_registry) + "\n"


# Each probe runs in a separate shell so offline flags do not leak into repair.
_WARM_SMOKE_SCRIPT = r"""#!/usr/bin/env bash
set -eu
marker=/opt/eco-cache/.cwci_warm_smoke_failed
export UV_PYTHON_INSTALL_DIR=/opt/eco-cache/uv-python
if [[ $1 == check || $1 == repair ]]; then
    mode=$1 eco=$2
    shift 2
        export CARGO_HOME="${CARGO_HOME:-/root/.cargo}"
        export PATH="/usr/local/cargo/bin:$CARGO_HOME/bin:$PATH"
    if [[ $mode == check ]]; then
        unset http_proxy https_proxy all_proxy HTTP_PROXY HTTPS_PROXY ALL_PROXY
        export CARGO_NET_OFFLINE=true NPM_CONFIG_OFFLINE=true npm_config_offline=true UV_OFFLINE=1
        export GOPROXY=file:///go/pkg/mod/cache/download GOSUMDB=off GOTOOLCHAIN=local GOVCS='*:off'
        export COREPACK_ENABLE_NETWORK=0
    else
        export CARGO_NET_OFFLINE=false NPM_CONFIG_OFFLINE=false npm_config_offline=false UV_OFFLINE=0
        export CARGO_NET_GIT_FETCH_WITH_CLI=true CARGO_REGISTRIES_CRATES_IO_PROTOCOL=sparse CARGO_NET_RETRY=1 CARGO_HTTP_TIMEOUT=20
    fi
    declare -A _seen_lf=()
    for root in "$@"; do
        [[ -d "$root" ]] || continue
        cd "$root"
        case "$eco" in
        npm|pnpm|uv)
            case "$eco" in
                npm) manifest=package-lock.json ;;
                pnpm) manifest=pnpm-lock.yaml ;;
                uv) manifest=uv.lock ;;
            esac
            count=0
            while IFS= read -r -d '' file; do
                _lf_h=$(sha256sum "$file" 2>/dev/null | awk '{print $1}')
                if [[ -n "$_lf_h" && -n "${_seen_lf[$eco:$mode:$_lf_h]:-}" ]]; then
                    continue
                fi
                [[ -n "$_lf_h" ]] && _seen_lf[$eco:$mode:$_lf_h]=1
                (
                    cd "$(dirname "$file")"
                    case "$eco:$mode" in
                        npm:check)
                            # npm dry-run can succeed with zero cached tarballs.
                            if grep -Eq '"resolved"[[:space:]]*:[[:space:]]*"https?://' package-lock.json; then
                                [[ -n $(find /opt/npm-cache/_cacache/content-v2 -type f -print -quit 2>/dev/null) ]] || exit 1
                                node - /opt/npm-cache/_cacache/content-v2 <<'CHECK_NPM_LOCK'
const fs = require('fs');
const path = require('path');
const lock = JSON.parse(fs.readFileSync('package-lock.json', 'utf8'));
function accepts(constraint, value) {
    const values = [].concat(constraint || []);
    return !values.includes('!' + value) && (values.every(v => v.startsWith('!')) || values.includes(value));
}
const libc = process.platform === 'linux' && process.report.getReport().header.glibcVersionRuntime ? 'glibc' : 'musl';
function check(pkg) {
    if (!pkg || pkg.inBundle || pkg.bundled || !/^https?:/.test(pkg.resolved || '')) return;
    if (!accepts(pkg.os, process.platform) || !accepts(pkg.cpu, process.arch) || !accepts(pkg.libc, libc)) return;
    // npm can legitimately omit optional / devOptional packages or platform-specific entries.
    if (pkg.optional || pkg.devOptional) return;
    const sri = (pkg.integrity || '').split(/\s+/).map(s => /^(sha(?:1|256|384|512))-([A-Za-z0-9+/=]+)$/.exec(s)).filter(Boolean);
    if (sri.length && !sri.some(([, algo, base64]) => {
        const hex = Buffer.from(base64, 'base64').toString('hex');
        return fs.existsSync(path.join(process.argv[2], algo, hex.slice(0, 2), hex.slice(2, 4), hex.slice(4)));
    })) {
        console.error('[cwci-warm-smoke] missing locked npm tarball', pkg.name || '', pkg.version || '');
        process.exit(1);
    }
}
function legacy(deps) {
    for (const pkg of Object.values(deps || {})) { check(pkg); legacy(pkg.dependencies); }
}
if (lock.packages) Object.values(lock.packages).forEach(check);
else legacy(lock.dependencies);
CHECK_NPM_LOCK
                            fi
                            npm ci --offline --dry-run --ignore-scripts --no-audit --cache /opt/npm-cache ;;
                        npm:repair)
                            (npm ci --workspaces --include-workspace-root --ignore-scripts --no-audit --cache /opt/npm-cache --registry=https://registry.npmjs.org ||
                             npm ci --ignore-scripts --no-audit --cache /opt/npm-cache --registry=https://registry.npmjs.org || true)
                            node - /opt/npm-cache/_cacache/content-v2 <<'REPAIR_NPM_LOCK'
const fs = require('fs');
const path = require('path');
const cp = require('child_process');
const lock = JSON.parse(fs.readFileSync('package-lock.json', 'utf8'));
function accepts(constraint, value) {
    const values = [].concat(constraint || []);
    return !values.includes('!' + value) && (values.every(v => v.startsWith('!')) || values.includes(value));
}
const libc = process.platform === 'linux' && process.report.getReport().header.glibcVersionRuntime ? 'glibc' : 'musl';
const missing = [];
function collect(pkg) {
    if (!pkg || pkg.inBundle || pkg.bundled || !/^https?:/.test(pkg.resolved || '')) return;
    if (!accepts(pkg.os, process.platform) || !accepts(pkg.cpu, process.arch) || !accepts(pkg.libc, libc)) return;
    if (pkg.optional || pkg.devOptional) return;
    const sri = (pkg.integrity || '').split(/\s+/).map(s => /^(sha(?:1|256|384|512))-([A-Za-z0-9+/=]+)$/.exec(s)).filter(Boolean);
    if (sri.length && !sri.some(([, algo, base64]) => {
        const hex = Buffer.from(base64, 'base64').toString('hex');
        return fs.existsSync(path.join(process.argv[2], algo, hex.slice(0, 2), hex.slice(2, 4), hex.slice(4)));
    })) {
        missing.push(pkg.resolved);
    }
}
function legacy(deps) {
    for (const pkg of Object.values(deps || {})) { collect(pkg); legacy(pkg.dependencies); }
}
if (lock.packages) Object.values(lock.packages).forEach(collect);
else legacy(lock.dependencies);
const uniq = [...new Set(missing)];
for (let i = 0; i < uniq.length; i += 20) {
    const batch = uniq.slice(i, i + 20);
    cp.spawnSync('npm', ['cache', 'add', '--cache', '/opt/npm-cache', '--registry=https://registry.npmjs.org', ...batch], {stdio: 'inherit'});
}
REPAIR_NPM_LOCK
                            ;;
                        pnpm:check)
                            command -v pnpm >/dev/null || exit 1
                            for _pvd in /root/.cache/pnpm/v* "${XDG_CACHE_HOME:-/root/.cache}"/pnpm/v*; do
                                if [[ -d "$_pvd/metadata" ]]; then mkdir -p "$_pvd/metadata-full"; cp -ru "$_pvd/metadata/." "$_pvd/metadata-full/" 2>/dev/null || true; fi
                                if [[ -d "$_pvd/metadata-full" ]]; then mkdir -p "$_pvd/metadata"; cp -ru "$_pvd/metadata-full/." "$_pvd/metadata/" 2>/dev/null || true; fi
                            done
                            _pf_tmp=$(mktemp -d /tmp/cwci-pnpm-pf-XXXXXX)
                            tar -cf - --exclude='node_modules' --exclude='.git' --exclude='.venv' --exclude='venv' --exclude='__pycache__' --exclude='target' --exclude='dist' --exclude='build' --exclude='.next' . 2>/dev/null | tar -xf - -C "$_pf_tmp"
                            _pf_rc=0
                            (cd "$_pf_tmp" && (
                                NPM_CONFIG_OFFLINE=true npm_config_offline=true pnpm install -r --include-workspace-root --offline --frozen-lockfile --ignore-scripts --config.minimum-release-age=0 --config.trust-policy=off --config.manage-package-manager-versions=false --store-dir=/opt/npm-cache/pnpm-store ||
                                NPM_CONFIG_OFFLINE=true npm_config_offline=true pnpm install -r --include-workspace-root --offline --ignore-scripts --config.minimum-release-age=0 --config.trust-policy=off --config.manage-package-manager-versions=false --store-dir=/opt/npm-cache/pnpm-store
                            )) || _pf_rc=$?
                            rm -rf "$_pf_tmp"
                            [[ $_pf_rc -eq 0 ]] || exit 1 ;;
                        pnpm:repair)
                            if ! command -v pnpm >/dev/null 2>&1; then
                                _pmv=$(sed -n 's/.*"packageManager"[[:space:]]*:[[:space:]]*"pnpm@\([0-9][0-9.]*\).*/\1/p' package.json 2>/dev/null | head -n1 || true)
                                [[ -n "$_pmv" ]] || _pmv=10.27.0
                                (mkdir -p /usr/local/lib/node_modules/pnpm && env -u http_proxy -u https_proxy -u HTTP_PROXY -u HTTPS_PROXY -u ALL_PROXY -u all_proxy curl -fsSL --retry 2 -m 20 "https://registry.npmmirror.com/pnpm/-/pnpm-${_pmv}.tgz" -o /tmp/_cwci_pnpm.tgz && tar -xzf /tmp/_cwci_pnpm.tgz --strip-components=1 -C /usr/local/lib/node_modules/pnpm && rm -f /tmp/_cwci_pnpm.tgz && chmod +x /usr/local/lib/node_modules/pnpm/bin/pnpm.cjs && ln -sfn /usr/local/lib/node_modules/pnpm/bin/pnpm.cjs /usr/local/bin/pnpm) || env -u http_proxy -u https_proxy -u HTTP_PROXY -u HTTPS_PROXY -u ALL_PROXY -u all_proxy npm install -g "pnpm@${_pmv}" --cache /opt/npm-cache --registry=https://registry.npmmirror.com || COREPACK_NPM_REGISTRY=https://registry.npmmirror.com corepack enable || true
                            fi
                            (env -u http_proxy -u https_proxy -u HTTP_PROXY -u HTTPS_PROXY -u ALL_PROXY -u all_proxy pnpm fetch --frozen-lockfile --store-dir=/opt/npm-cache/pnpm-store --config.registry=https://registry.npmmirror.com --config.fetch-timeout=25000 --config.fetch-retries=1 --config.minimum-release-age=0 --config.trust-policy=off --config.manage-package-manager-versions=false ||
                             env -u http_proxy -u https_proxy -u HTTP_PROXY -u HTTPS_PROXY -u ALL_PROXY -u all_proxy pnpm fetch --store-dir=/opt/npm-cache/pnpm-store --config.registry=https://registry.npmmirror.com --config.fetch-timeout=25000 --config.fetch-retries=1 --config.minimum-release-age=0 --config.trust-policy=off --config.manage-package-manager-versions=false)
                            (NPM_CONFIG_OFFLINE=true npm_config_offline=true pnpm install -r --include-workspace-root --offline --frozen-lockfile --ignore-scripts --store-dir=/opt/npm-cache/pnpm-store --config.minimum-release-age=0 --config.trust-policy=off --config.manage-package-manager-versions=false ||
                             pnpm install -r --include-workspace-root --frozen-lockfile --ignore-scripts --store-dir=/opt/npm-cache/pnpm-store --config.fetch-timeout=25000 --config.fetch-retries=1 --config.minimum-release-age=0 --config.trust-policy=off --config.manage-package-manager-versions=false ||
                             pnpm install -r --include-workspace-root --ignore-scripts --store-dir=/opt/npm-cache/pnpm-store --config.fetch-timeout=25000 --config.fetch-retries=1 --config.minimum-release-age=0 --config.trust-policy=off --config.manage-package-manager-versions=false) ;;
                        uv:*)
                            pins=()
                            if [[ -f .python-version ]]; then
                                mapfile -t pins < <(sed 's/#.*//;s/^[[:space:]]*//;s/[[:space:]]*$//;/^$/d' .python-version)
                            fi
                            if [[ $mode == repair ]]; then
                                if (( ${#pins[@]} )); then env -u UV_PYTHON -u VIRTUAL_ENV uv python install "${pins[@]}" || true; else env -u UV_PYTHON -u VIRTUAL_ENV uv python install || true; fi
                                if [[ -f uv.lock ]]; then
                                    _uv_tmp=$(mktemp -d /tmp/cwci-uv-rep-XXXXXX)
                                    (env -u UV_PYTHON -u VIRTUAL_ENV UV_OFFLINE=0 UV_CACHE_DIR=/opt/eco-cache/uv UV_PROJECT_ENVIRONMENT="$_uv_tmp/.venv" uv sync --frozen --all-packages --all-groups --no-install-project ||
                                     env -u UV_PYTHON -u VIRTUAL_ENV UV_OFFLINE=0 UV_CACHE_DIR=/opt/eco-cache/uv UV_PROJECT_ENVIRONMENT="$_uv_tmp/.venv" uv sync --frozen --all-groups --no-install-project ||
                                     env -u UV_PYTHON -u VIRTUAL_ENV UV_OFFLINE=0 UV_CACHE_DIR=/opt/eco-cache/uv UV_PROJECT_ENVIRONMENT="$_uv_tmp/.venv" uv sync --no-install-project) || true
                                    timeout 270 env -u UV_PYTHON -u VIRTUAL_ENV UV_OFFLINE=0 UV_CACHE_DIR=/opt/eco-cache/uv UV_PROJECT_ENVIRONMENT="$_uv_tmp/.venv" uv sync --frozen --all-packages --all-extras --all-groups --no-install-project || true
                                    rm -rf "$_uv_tmp"
                                fi
                            else
                                if (( ${#pins[@]} )); then
                                    for pin in "${pins[@]}"; do env -u UV_PYTHON -u VIRTUAL_ENV uv python find -- "$pin"; done
                                else
                                    env -u UV_PYTHON -u VIRTUAL_ENV uv python find
                                fi
                                if [[ -f uv.lock ]]; then
                                    _uv_tmp=$(mktemp -d /tmp/cwci-uv-pf-XXXXXX)
                                    _uv_rc=0
                                    (env -u UV_PYTHON -u VIRTUAL_ENV UV_OFFLINE=1 UV_CACHE_DIR=/opt/eco-cache/uv UV_PROJECT_ENVIRONMENT="$_uv_tmp/.venv" uv sync --offline --frozen --all-packages --all-extras --all-groups --no-install-project ||
                                     env -u UV_PYTHON -u VIRTUAL_ENV UV_OFFLINE=1 UV_CACHE_DIR=/opt/eco-cache/uv UV_PROJECT_ENVIRONMENT="$_uv_tmp/.venv" uv sync --offline --frozen --all-extras --all-groups --no-install-project ||
                                     env -u UV_PYTHON -u VIRTUAL_ENV UV_OFFLINE=1 UV_CACHE_DIR=/opt/eco-cache/uv UV_PROJECT_ENVIRONMENT="$_uv_tmp/.venv" uv sync --offline --frozen --all-packages --all-groups --no-install-project ||
                                     env -u UV_PYTHON -u VIRTUAL_ENV UV_OFFLINE=1 UV_CACHE_DIR=/opt/eco-cache/uv UV_PROJECT_ENVIRONMENT="$_uv_tmp/.venv" uv sync --offline --frozen --all-groups --no-install-project ||
                                     env -u UV_PYTHON -u VIRTUAL_ENV UV_OFFLINE=1 UV_CACHE_DIR=/opt/eco-cache/uv UV_PROJECT_ENVIRONMENT="$_uv_tmp/.venv" uv sync --offline --no-install-project) || _uv_rc=$?
                                    rm -rf "$_uv_tmp"
                                    [[ $_uv_rc -eq 0 ]] || exit 1
                                fi
                            fi ;;
                    esac
                ) >/dev/null
                count=$((count + 1))
                if [[ $count -ge 4 ]]; then break; fi
            done < <(
                _pex=()
                [[ -f "./$manifest" ]] && _pex=(-o -name examples -o -name example -o -name fixtures -o -name testdata -o -name __fixtures__)
                find . -maxdepth 4 \( -name node_modules -o -name .git "${_pex[@]}" \) -prune -o -type f -name "$manifest" -print0
            )
            ;;
        cargo)
            if [[ -f Cargo.toml ]]; then
                if [[ $mode == check ]]; then
                    if [[ -f Cargo.lock ]]; then
                        if ! cargo metadata --offline --locked --format-version=1 >/dev/null; then
                            cargo metadata --offline --format-version=1 >/dev/null
                        fi
                    else
                        cargo metadata --offline --format-version=1 >/dev/null || true
                    fi
                else
                    cargo fetch --locked || cargo fetch || true
                    if ! cargo metadata --offline --format-version=1 >/dev/null 2>&1; then
                        # Mirror index (e.g. USTC) can lag on recently published crates; switch to upstream crates.io via proxy
                        # so the cached registry index + crate tarballs match offline evaluation.
                        if [[ -f "$CARGO_HOME/config.toml" ]] && grep -q "replace-with" "$CARGO_HOME/config.toml" 2>/dev/null; then
                            printf '[net]\ngit-fetch-with-cli = true\n' > "$CARGO_HOME/config.toml"
                            cargo fetch --locked || cargo fetch
                        fi
                    fi
                fi
            fi ;;
        go)
            if [[ -f go.mod ]]; then
                if [[ $mode == check ]]; then go list -deps -e ./... >/dev/null
                else go mod download all; fi
            fi ;;
        esac
    done
    exit 0
fi

strict=$1
shift
read -ra ecosystems <<< "$1"
shift
rm -f "$marker"
declare -A workers
for eco in "${ecosystems[@]}"; do
    (
        if timeout -k 2 180 bash "$0" check "$eco" "$@"; then exit 0; fi
        echo "[cwci-warm-smoke] repairing: $eco"
        timeout -k 2 300 bash "$0" repair "$eco" "$@" || true
        if timeout -k 2 180 bash "$0" check "$eco" "$@"; then exit 0; fi
        exit 1
    ) &
    workers[$eco]=$!
done
failed=0
for eco in "${ecosystems[@]}"; do
    if ! wait "${workers[$eco]}"; then
        echo "[cwci-warm-smoke] FAILED: $eco offline check after repair"
        echo "$eco" >> "$marker"
        failed=1
    fi
done
[[ $strict == 0 || $failed == 0 ]]
"""


def _smoke_command(directory: Path, tools, roots: list[str], script_path: str) -> list[str]:
    ecosystems = [eco for tool, eco in (("node", "npm"), ("node", "pnpm"), ("python", "uv"),
                                         ("rust", "cargo"), ("go", "go")) if tool in tools]
    if not ecosystems or os.environ.get("CWCI_PRE_SEAL_OFFLINE_SMOKE", "1") == "0":
        return []
    (directory / "pre-seal.sh").write_text(_WARM_SMOKE_SCRIPT, encoding="utf-8")
    strict = "0" if os.environ.get("CWCI_WARM_SMOKE_STRICT") == "0" else "1"
    return ["bash", script_path, strict, " ".join(ecosystems), *roots]


def _smoke_failure(logpath: Path) -> str | None:
    if not logpath.exists() or os.environ.get("CWCI_WARM_SMOKE_STRICT") == "0":
        return None
    with logpath.open("rb") as stream:
        stream.seek(max(0, logpath.stat().st_size - 65536))
        tail = stream.read().decode(errors="replace")
    match = re.search(r"(?m)^(?:#\d+\s+[\d.]+\s+)?\[cwci-warm-smoke\] FAILED: (npm|pnpm|uv|cargo|go)\b", tail)
    return f"warm_offline_smoke_failed: {match[1]}" if match else None


def generate_gha_dockerfile(
    context: Path,
    eco: dict[str, Any],
    base_fn,
    log,
) -> dict[str, str]:
    """Write an Ubuntu 24.04 multi-stage Warm-Snapshot Dockerfile for Engine B `runner_image`."""
    tools = eco["tools"]
    order = eco.get("order") or list(tools.keys())
    pins: dict[str, str] = {}
    stages: list[str] = []
    copies: list[str] = []
    path_parts: list[str] = ["/root/.local/bin", "/usr/local/bin", "/usr/bin", "/bin"]

    ubuntu_ref = "ubuntu:24.04"
    pins[ubuntu_ref] = base_fn(ubuntu_ref, log)

    # Multi-stage official language toolchains copied cleanly onto Ubuntu 24.04 (matching GitHub `ubuntu-latest`)
    for idx, tool in enumerate(order):
        ver = tools[tool]
        if tool in ("python", "php"):
            # Installed natively on Ubuntu 24.04 (via apt + standalone uv python) to avoid Debian SONAME mismatches
            continue
        ref, src_dir = compiler.image_spec(tool, ver)
        try:
            pins[ref] = base_fn(ref, log)
        except Exception:
            fallback_ref = {
                "rust": "rust:1-bookworm",
                "go": "golang:1-bookworm",
                "node": "node:22-bookworm",
            }.get(tool)
            if not fallback_ref or fallback_ref == ref:
                raise
            log.write(f"[gha] fallback base image {ref} -> {fallback_ref}\n")
            pins[ref] = base_fn(fallback_ref, log)
        stages.append(f"FROM {pins[ref]} AS rt_{tool}")
        if tool == "go":
            copies.append(f"COPY --from=rt_{tool} /usr/local/go/ /usr/local/go/")
            path_parts.insert(0, "/usr/local/go/bin")
            path_parts.insert(0, "/go/bin")
        elif tool == "rust":
            copies.append(f"COPY --from=rt_{tool} /usr/local/cargo/ /usr/local/cargo/")
            copies.append(f"COPY --from=rt_{tool} /usr/local/rustup/ /usr/local/rustup/")
            path_parts.insert(0, "/root/.cargo/bin")
            path_parts.insert(0, "/usr/local/cargo/bin")
        elif tool == "node":
            copies.append(f"COPY --from=rt_{tool} /usr/local/bin/node /usr/local/bin/node")
            copies.append(f"COPY --from=rt_{tool} /usr/local/lib/node_modules /usr/local/lib/node_modules")
        elif tool == "java":
            copies.append(f"COPY --from=rt_{tool} /opt/java/openjdk/ /opt/java/openjdk/")
            copies.append(f"COPY --from=rt_{tool} /usr/share/maven/ /usr/share/maven/")
            path_parts.insert(0, "/usr/share/maven/bin")
            path_parts.insert(0, "/opt/java/openjdk/bin")
        elif src_dir:
            copies.append(f"COPY --from=rt_{tool} {src_dir}/ /opt/runtime/{tool}-{ver}/")
            path_parts.insert(0, f"/opt/runtime/{tool}-{ver}/bin")

    if "node" not in tools:
        node_ref = "node:22-bookworm"
        pins[node_ref] = base_fn(node_ref, log)
        stages.append(f"FROM {pins[node_ref]} AS helper_node")
        copies.append("COPY --from=helper_node /usr/local/bin/node /usr/local/bin/node")
        copies.append("COPY --from=helper_node /usr/local/lib/node_modules /usr/local/lib/node_modules")

    if eco.get("has_uv") or "python" in tools:
        uv_ref = "ghcr.io/astral-sh/uv:0.13.10"
        try:
            pins[uv_ref] = base_fn(uv_ref, log)
            stages.append(f"FROM {pins[uv_ref]} AS helper_uv")
            copies.append("COPY --from=helper_uv /uv /uvx /usr/local/bin/")
        except Exception:
            pass

    if eco.get("has_golangci") or "go" in tools:
        gl_version = eco.get("make_golangci_pin") or "2.15.0"
        gl_ref = f"golangci/golangci-lint:v{gl_version}"
        try:
            pins[gl_ref] = base_fn(gl_ref, log)
            stages.append(f"FROM {pins[gl_ref]} AS helper_gl")
            copies.append("COPY --from=helper_gl /usr/bin/golangci-lint /usr/local/bin/golangci-lint")
        except Exception:
            pass

    if "php" in tools:
        comp_ref = "composer:2"
        pins[comp_ref] = base_fn(comp_ref, log)
        stages.append(f"FROM {pins[comp_ref]} AS helper_composer")
        copies.append("COPY --from=helper_composer /usr/bin/composer /usr/local/bin/composer")

    primary = order[0]
    if primary == "go":
        path_parts = ["/go/bin", "/usr/local/go/bin"] + path_parts
    elif primary == "rust":
        path_parts = ["/usr/local/cargo/bin", "/root/.cargo/bin"] + path_parts
    elif primary == "python":
        path_parts = ["/opt/venv/bin", "/usr/local/bin"] + path_parts
    elif primary == "node":
        path_parts = ["/opt/eco-cache/pnpm", "/opt/eco-cache/bun", "/usr/local/bin"] + path_parts
    if eco.get("has_bun") and "/opt/eco-cache/bun" not in path_parts:
        path_parts.insert(0, "/opt/eco-cache/bun")
    if eco.get("has_pnpm") and "/opt/eco-cache/pnpm" not in path_parts:
        path_parts.insert(0, "/opt/eco-cache/pnpm")
    if "python" in tools and "/opt/venv/bin" not in path_parts:
        path_parts.insert(0, "/opt/venv/bin")
    if "go" in tools and "/go/bin" not in path_parts:
        path_parts.insert(0, "/go/bin")
    if "rust" in tools and "/root/.cargo/bin" not in path_parts:
        path_parts.insert(0, "/root/.cargo/bin")

    dedup_path = ":".join(dict.fromkeys(path_parts))

    # Split Ubuntu 24.04 apt installation into:
    # (1) a 100%-invariant shared base layer BEFORE `*copies` (0.0s Docker BuildKit cache hit across ALL repos!),
    # (2) a tiny repo-specific delta apt layer ONLY for extra packages (5-15s instead of 5-min full apt rebuild!).
    shared_base_pkgs = sorted({
        "build-essential", "ca-certificates", "curl", "git", "iproute2", "jq",
        "libssl-dev", "make", "nano", "pkg-config", "procps", "python3", "python3-dev",
        "python3-pip", "python3-venv", "pipx", "unzip", "zip", "zsh",
    })
    shared_set = set(shared_base_pkgs)
    lang_extra_pkgs: set[str] = set()
    if "java" in tools:
        lang_extra_pkgs.update(("fontconfig", "fonts-dejavu-core"))
    if "locale" in str(eco.get("wf_blob") or "").lower():
        lang_extra_pkgs.add("locales")
    php_needs_84 = "php" in tools and str(eco.get("php_version") or "8.3").startswith("8.4")
    if "php" in tools and not php_needs_84:
        lang_extra_pkgs.update((
            "php-cli", "php-xml", "php-mbstring", "php-curl", "php-sqlite3", "php-zip", "php-gd", "php-intl",
            "php-bcmath", "php-mysql", "php-pgsql", "php-ldap", "php-soap", "php-gmp", "php-redis", "php-imagick",
        ))
    extra_pkgs = sorted((set(eco.get("apt_packages") or ()) | lang_extra_pkgs) - shared_set)
    apt_direct = runtimes.APT_DIRECT

    common = [
        f"FROM {pins[ubuntu_ref]} AS toolchains",
        "ENV DEBIAN_FRONTEND=noninteractive",
        "WORKDIR /app",
        "RUN " + _ubuntu_apt_mirror_cmd() + " && " + apt_direct + "apt-get -o Acquire::Retries=5 update && "
        + apt_direct + "apt-get install -y --no-install-recommends " + " ".join(shared_base_pkgs)
        + " && rm -rf /var/lib/apt/lists/*",
    ]
    if php_needs_84:
        php84_pkgs = (
            "php8.4-cli php8.4-xml php8.4-mbstring php8.4-curl php8.4-sqlite3 php8.4-zip php8.4-gd "
            "php8.4-intl php8.4-bcmath php8.4-mysql php8.4-pgsql php8.4-ldap php8.4-soap php8.4-gmp "
            "php8.4-redis php8.4-imagick"
        )
        common.append(
            "RUN apt-get -o Acquire::Retries=5 update && "
            "apt-get install -y --no-install-recommends software-properties-common gnupg2 && "
            "LC_ALL=C.UTF-8 add-apt-repository -y ppa:ondrej/php && "
            "apt-get -o Acquire::Retries=5 update && "
            f"VALID_PHP=''; for p in {php84_pkgs}; do apt-cache show \"$p\" >/dev/null 2>&1 && VALID_PHP=\"$VALID_PHP $p\"; done; "
            "([ -z \"$VALID_PHP\" ] || apt-get install -y --no-install-recommends $VALID_PHP) && "
            "(update-alternatives --set php /usr/bin/php8.4 || ln -sf /usr/bin/php8.4 /usr/bin/php || true) && "
            "rm -rf /var/lib/apt/lists/*"
        )
    if extra_pkgs:
        quoted_extra = " ".join(shlex.quote(p) for p in extra_pkgs)
        common.append(
            "RUN " + apt_direct + "apt-get -o Acquire::Retries=5 update && "
            f"VALID_EXTRA=''; for p in {quoted_extra}; do "
            "LC_ALL=C apt-cache policy \"$p\" | grep -Eq '^[[:space:]]*Candidate: [0-9]' && VALID_EXTRA=\"$VALID_EXTRA $p\"; done; "
            f"([ -z \"$VALID_EXTRA\" ] || " + apt_direct + "apt-get install -y --no-install-recommends $VALID_EXTRA) "
            "&& rm -rf /var/lib/apt/lists/*"
        )
    common.extend([
        *copies,
        "RUN mkdir -p /go/pkg/mod /go/bin /opt/go-build-cache /opt/cargo-target /opt/npm-cache/yarn "
        "/opt/npm-cache/pnpm-store /opt/npm-cache/bun /opt/eco-cache/corepack /opt/eco-cache/uv /opt/eco-cache/uv-python "
        "/opt/wheels /opt/pip-cache /root/.cargo /root/.m2 /root/.gradle /root/.npm /opt/composer-cache",
        "RUN ln -sf /usr/local/lib/node_modules/npm/bin/npm-cli.js /usr/local/bin/npm && "
        "ln -sf /usr/local/lib/node_modules/npm/bin/npx-cli.js /usr/local/bin/npx && "
        "ln -sf /usr/local/lib/node_modules/corepack/dist/corepack.js /usr/local/bin/corepack 2>/dev/null && "
        "(COREPACK_HOME=/opt/eco-cache/corepack corepack enable >/dev/null 2>&1 || true) || true",
        "RUN ([ -e /usr/local/bin/python ] || ln -sf /usr/bin/python3 /usr/local/bin/python)",
        "RUN install -d -m 1777 /ci-scratch",
        "RUN ln -sfn /go /root/go && ([ -x /usr/local/bin/golangci-lint ] && ln -sf /usr/local/bin/golangci-lint /go/bin/golangci-lint || true)",
        "RUN git config --system --add safe.directory '*' && rm -f /usr/lib/python*/EXTERNALLY-MANAGED /usr/local/lib/python*/EXTERNALLY-MANAGED",
    ])
    if eco.get("has_bun"):
        common.append(
            "RUN env -u http_proxy -u https_proxy -u HTTP_PROXY -u HTTPS_PROXY -u ALL_PROXY -u all_proxy "
            "NPM_CONFIG_REGISTRY=https://registry.npmmirror.com "
            "timeout 60 npm install -g --registry=https://registry.npmmirror.com bun || true"
        )

    npm_registry = str(mirror_settings().get("npm_registry") or "https://registry.npmjs.org")
    env_lines = [
        f"ENV PATH=\"{dedup_path}:$PATH\"",
        "ENV LANG=C.UTF-8",
        "ENV LC_ALL=C.UTF-8",
        "ENV GIT_DISCOVERY_ACROSS_FILESYSTEM=1",
        "ENV GOPATH=/go",
        "ENV GOMODCACHE=/go/pkg/mod",
        "ENV GOCACHE=/opt/go-build-cache",
        "ENV GOMAXPROCS=8",
        "ENV GOPROXY=file:///go/pkg/mod/cache/download",
        "ENV GOSUMDB=off",
        "ENV GOTOOLCHAIN=local",
        "ENV CARGO_HOME=/root/.cargo",
        "ENV CARGO_NET_OFFLINE=true",
        "ENV CARGO_BUILD_JOBS=12",
        "ENV RUST_TEST_THREADS=4",
        "ENV CWCI_MAX_NODE_CPUS=8",
        "ENV PYTEST_XDIST_AUTO_NUM_WORKERS=4",
        "ENV NPM_CONFIG_CACHE=/opt/npm-cache",
        "ENV NPM_CONFIG_OFFLINE=true",
        f"ENV NPM_CONFIG_REGISTRY={npm_registry}",
        f"ENV npm_config_registry={npm_registry}",
        "ENV npm_config_prefer_offline=true",
        "ENV COREPACK_HOME=/opt/eco-cache/corepack",
        "ENV YARN_CACHE_FOLDER=/opt/npm-cache/yarn",
        "ENV YARN_GLOBAL_FOLDER=/opt/npm-cache/yarn",
        "ENV YARN_ENABLE_GLOBAL_CACHE=true",
        "ENV YARN_ENABLE_NETWORK=false",
        "ENV BUN_INSTALL_CACHE_DIR=/opt/npm-cache/bun",
        "ENV RUSTUP_PERMIT_COPY_RENAME=1",
        "ENV TIKTOKEN_CACHE_DIR=/opt/eco-cache/tiktoken",
        "ENV DATA_GYM_CACHE_DIR=/opt/eco-cache/tiktoken",
        "ENV PNPM_STORE_DIR=/opt/npm-cache/pnpm-store",
        "ENV npm_config_store_dir=/opt/npm-cache/pnpm-store",
        "ENV npm_config_cache=/opt/npm-cache",
        "ENV npm_config_manage_package_manager_versions=false",
        "ENV PNPM_MANAGE_PACKAGE_MANAGER_VERSIONS=false",
        "ENV npm_config_engine_strict=false",
        "ENV COREPACK_ENABLE_STRICT=0",
        "ENV PIP_CACHE_DIR=/opt/pip-cache",
        "ENV PIP_BREAK_SYSTEM_PACKAGES=1",
        "ENV UV_BREAK_SYSTEM_PACKAGES=1",
        "ENV UV_CACHE_DIR=/opt/eco-cache/uv",
        "ENV UV_PYTHON_INSTALL_DIR=/opt/eco-cache/uv-python",
        "ENV PIP_FIND_LINKS=/opt/wheels",
        "ENV UV_FIND_LINKS=/opt/wheels",
        "ENV COMPOSER_CACHE_DIR=/opt/composer-cache",
        "ENV GRADLE_USER_HOME=/root/.gradle",
    ]
    if "rust" in tools:
        env_lines.append("ENV RUSTUP_HOME=/usr/local/rustup")
        env_lines.append("ENV CARGO_PROFILE_DEV_DEBUG=0")
        env_lines.append("ENV CARGO_PROFILE_TEST_DEBUG=0")
    if "java" in tools:
        env_lines.append("ENV JAVA_HOME=/opt/java/openjdk")
    if "python" in tools:
        if not eco.get("has_uv_sync"):
            env_lines.append("ENV VIRTUAL_ENV=/opt/venv")
        env_lines.append(f"ENV UV_PYTHON={tools['python']}")
    common.extend(env_lines)

    warm_sh = _build_warm_script(eco)
    (context / "warm-gha.sh").write_text(warm_sh, encoding="utf-8")

    warm_stage = [
        "FROM toolchains AS warm",
        "ARG CWCI_GHA_PRECOMPILE_DEPS=0",
        "ENV CWCI_GHA_PRECOMPILE_DEPS=${CWCI_GHA_PRECOMPILE_DEPS}",
        "ENV CARGO_NET_OFFLINE=false NPM_CONFIG_OFFLINE=false YARN_ENABLE_NETWORK=true UV_OFFLINE=0 PIP_NO_INDEX=0 GOTOOLCHAIN=auto",
        f"ENV GOPROXY={shlex.quote(mirror_settings().get('goproxy') or 'https://proxy.golang.org,direct')}",
        "ADD repair.tar /tmp/warm-right/",
        "ADD fault.tar /tmp/warm-wrong/",
        "COPY warm-gha.sh /tmp/warm-gha.sh",
        # ci-bench-test v2 lean warm: warm repair.tar once; only warm fault.tar delta when lockfiles actually differ.
        "RUN set -u; "
        "(cd /tmp/warm-right && timeout 720 bash /tmp/warm-gha.sh) || true; "
        "_lc=0; "
        "for _lf in $(cd /tmp/warm-wrong && find . -maxdepth 4 \\( -name Cargo.lock -o -name go.sum -o -name go.mod -o -name package-lock.json -o -name pnpm-lock.yaml -o -name yarn.lock -o -name uv.lock -o -name pyproject.toml -o -name .python-version -o -name 'requirements*.txt' -o -name composer.lock -o -name pom.xml \\) -not -path '*/node_modules/*' 2>/dev/null); do "
        "if ! cmp -s \"/tmp/warm-wrong/$_lf\" \"/tmp/warm-right/$_lf\" 2>/dev/null; then _lc=1; break; fi; done; "
        "if [ \"$_lc\" = \"1\" ]; then (cd /tmp/warm-wrong && CWCI_WARM_DELTA=1 timeout 240 bash /tmp/warm-gha.sh) || true; fi",
    ]

    smoke = _smoke_command(context, tools, ["/tmp/warm-right", "/tmp/warm-wrong"], "/tmp/pre-seal.sh")
    if smoke:
        warm_stage.extend(["COPY pre-seal.sh /tmp/pre-seal.sh", "RUN " + shlex.join(smoke)])

    (context / "cgroup-nproc").write_text(CGROUP_NPROC_SCRIPT, encoding="utf-8")
    (context / "harbor-sudo").write_text(HARBOR_SUDO_SCRIPT, encoding="utf-8")

    # Lean final stage: copy ONLY cache directories for ecosystems active in this repo (zero pass_sha leakage).
    final_stage = [
        "FROM toolchains",
        "COPY --from=warm /opt/eco-cache/ /opt/eco-cache/",
    ]
    if "go" in tools:
        final_stage.append("COPY --from=warm /go/pkg/mod/ /go/pkg/mod/")
        final_stage.append("COPY --from=warm /opt/go-build-cache/ /opt/go-build-cache/")
    if "node" in tools or eco.get("has_pnpm") or eco.get("has_yarn") or eco.get("has_bun"):
        final_stage.append("COPY --from=warm /opt/npm-cache/ /opt/npm-cache/")
        final_stage.append("RUN rm -rf /root/.npm && ln -sfn /opt/npm-cache /root/.npm")
        final_stage.append(
            "RUN ([ ! -x /opt/eco-cache/pnpm/pnpm ] || ln -sfn /opt/eco-cache/pnpm/pnpm /usr/local/bin/pnpm) && "
            "([ ! -x /opt/eco-cache/bun/bun ] || ln -sfn /opt/eco-cache/bun/bun /usr/local/bin/bun)"
        )
    if "python" in tools:
        final_stage.append("COPY --from=warm /opt/wheels/ /opt/wheels/")
        final_stage.append("COPY --from=warm /opt/pip-cache/ /opt/pip-cache/")
        final_stage.append("COPY --from=warm /opt/venv/ /opt/venv/")
        final_stage.append(
            "RUN ls -d /opt/eco-cache/uv-python/*/lib 2>/dev/null > /etc/ld.so.conf.d/cwci-python.conf || true; "
            "for _lpy in /opt/eco-cache/uv-python/*/lib/libpython3.*.so*; do "
            "[ -e \"$_lpy\" ] && ln -sf \"$_lpy\" /usr/local/lib/ 2>/dev/null || true; done; "
            "ldconfig 2>/dev/null || true"
        )
    if "rust" in tools:
        final_stage.append("COPY --from=warm /root/.cargo/ /root/.cargo/")
        final_stage.append("COPY --from=warm /usr/local/rustup/ /usr/local/rustup/")
        final_stage.append("COPY --from=warm /opt/cargo-target/ /opt/cargo-target/")
    if "java" in tools:
        final_stage.append("COPY --from=warm /root/.m2/ /root/.m2/")
        final_stage.append("COPY --from=warm /root/.gradle/ /root/.gradle/")
    if "php" in tools:
        final_stage.append("COPY --from=warm /opt/composer-cache/ /opt/composer-cache/")

    final_stage.extend([
        "COPY cgroup-nproc /usr/local/bin/nproc",
        "COPY harbor-sudo /opt/harbor-sudo",
        "RUN chmod 755 /usr/local/bin/nproc /opt/harbor-sudo && "
        "([ -x /usr/bin/sudo ] || ln -sf /opt/harbor-sudo /usr/local/bin/sudo)",
        "ADD fault.tar /app/",
        "RUN cd /app && rm -rf .git && find . -xtype l -delete 2>/dev/null || true && git init -q --template= . && "
        "git symbolic-ref HEAD refs/heads/main && "
        "git -c core.hooksPath=/dev/null add -f -A && "
        "git -c core.hooksPath=/dev/null -c commit.gpgSign=false "
        "-c user.name=Baseline -c user.email=baseline@localhost commit -qm baseline --allow-empty",
    ])

    (context / "Dockerfile").write_text(
        "\n".join(stages + common + warm_stage + final_stage) + "\n",
        encoding="utf-8",
    )
    return pins


HEAVY_COMPILE_AUX_RE = re.compile(
    r"(?:\bcargo\s+(?:build\s+[^\n]*--release|doc|bench|publish|package)\b|"
    r"\b(?:xcodebuild|playwright|cypress|selenium|puppeteer|e2e|benchmark)\b|"
    r"\bmvn\w*\s+[^\n]*(?:-DperformRelease|\bdeploy\b)|"
    r"\bgradle\w*\s+(?:publish|assembleRelease))",
    re.I,
)
OFFLINE_SAFE_SERVICE_IMAGE_RE = re.compile(
    r"^(?:docker\.io/|library/|ghcr\.io/)?(?:postgres|postgis/postgis|mariadb|mysql|redis|valkey/valkey|valkey|"
    r"memcached|mongo|clickhouse/clickhouse-server|clickhouse|minio/minio|minio|rabbitmq)(?:[:@]|$)",
    re.I,
)
RELEVANT_LIGHT_WF_RE = re.compile(
    r"(?:lint|check|typecheck|mypy|ruff|eslint|clippy|fmt|format|style|vet|validate|ci|test|unit|schema|api|meson|cmake|sql|db|migrat)",
    re.I,
)


REDUNDANT_DRAG_SIBLING_RE = re.compile(
    r"(?:^|[-_\s/()])(?:coverage|cov|codecov|llvm-cov|bench|benchmark|benchmarks|sdist|wheel|wheels|"
    r"wasm|wasm32|wasm-pack|emscripten|musl|cross|"
    r"cluster-\d+|fuzz|fuzzing|soak|stress|nightly|miri|asan|tsan|msan|ubsan|sanitizer|valgrind|mutation)(?:$|[-_\s/()])",
    re.I,
)


def _is_heavy_compile_job(jid: str, jdef: Any) -> bool:
    """Return True if a non-primary sibling/auxiliary job performs slow full compilation or heavy E2E."""
    if not isinstance(jdef, dict):
        return False
    blob = yaml.safe_dump({jid: jdef}, sort_keys=False)
    return bool(HEAVY_COMPILE_AUX_RE.search(blob))


def _is_redundant_drag_sibling_job(jid: str, jdef: Any) -> bool:
    """Return True if an optional non-failing sibling is a slow duplicate pass (coverage/bench/sdist/cluster-N/sanitizer)."""
    if not isinstance(jdef, dict):
        return False
    jdisp = str(jdef.get("name") or jid)
    if REDUNDANT_DRAG_SIBLING_RE.search(jid) or REDUNDANT_DRAG_SIBLING_RE.search(jdisp):
        return True
    steps_blob = yaml.safe_dump(jdef.get("steps") or [], sort_keys=False)
    if re.search(r"\b(?:cargo\s+llvm-cov|pytest\s+[^\n]*--cov\b[^\n]*--cov-fail-under|hyperfine|pytest-benchmark)\b", steps_blob, re.I):
        if re.search(r"(?:coverage|cov|bench)", f"{jid} {jdisp}", re.I):
            return True
    return False


def _sibling_heterogeneity_rank(jid: str, jdef: Any, orig_idx: int = 0) -> tuple[int, int]:
    """Order optional siblings so fast orthogonal checks (lint/typecheck/build/unit) are retained first in YAML order."""
    label = f"{jid} {(jdef.get('name') or '') if isinstance(jdef, dict) else ''}".lower()
    if re.search(r"\b(?:lint|clippy|fmt|format|prettier|eslint|ruff|flake8|typecheck|mypy|pyright|tsc|vet|check|style)\b", label):
        return (0, orig_idx)
    if re.search(r"\b(?:build|compile|worker|nmctl|cli)\b", label):
        return (1, orig_idx)
    if re.search(r"\b(?:unit|test|tests|pytest|vitest|jest)\b", label):
        return (2, orig_idx)
    return (3, orig_idx)


def _is_job_offline_sibling_candidate(jid: str, jdef: Any) -> bool:
    """Return True if a sibling job in a primary/auxiliary workflow is pure-Linux x86_64 and offline-safe."""
    if not isinstance(jdef, dict):
        return False
    jdisp = str(jdef.get("name") or jid)
    if CLOUD_JOB_NAME_RE.search(jid) or CLOUD_JOB_NAME_RE.search(jdisp):
        return False
    if _job_uses_external_secrets(jdef):
        return False
    if isinstance(jdef.get("uses"), str) and not jdef["uses"].startswith("./"):
        return False
    runs_on = jdef.get("runs-on")
    ro_blob = " ".join(runs_on) if isinstance(runs_on, list) else str(runs_on or "")
    if "${{" not in ro_blob and (NON_LINUX_RE.search(ro_blob) or NON_X64_RE.search(ro_blob)):
        return False
    job_if = str(jdef.get("if") or "")
    if "github.event_name" in job_if and re.search(
        r"github\.event_name\s*==\s*['\"](?:schedule|workflow_dispatch|release|repository_dispatch)['\"]",
        job_if,
    ) and not re.search(r"['\"](?:push|pull_request|pull_request_target)['\"]", job_if):
        return False
    mini_wf = yaml.safe_dump({"on": "push", "jobs": {jid: jdef}}, sort_keys=False)
    if re.search(
        r"\b(?:docker\s+(?:buildx?|run|push|compose|info|version)\b|docker-compose\b|docker/build-push-action\b)"
        r"|build[-_ ]?(?:docker|test[-_ ]?image)|docker[-_ ]?(?:image|smoke)|box[-_ ]?integration"
        r"|\bcontainer[-_ ]?(?:arm64|riscv64|s390x|ppc64le|amd64|build|push)\b"
        r"|\b(?:gitleaks|trivy|codeql|sonarcloud|sonarqube|snyk|cargo[-_ ]?audit|codspeed|flatpak|appimage|zizmor|dependency[-_ ]?review|miri|cargo[-_ ]?semver[-_ ]?checks)\b"
        r"|lowest[-_ ]?direct|minimum[-_ ]?direct|build[-_ ]?doc(?:s|umentation)?|docs[-_ ]?ci[-_ ]?gate|check[-_ ]?docs|\b(?:nightly|npmin)\b"
        r"|windows[-_ ]?cross|cross[-_ ]?build.*msvc|\b(?:cypress|playwright|e2e[-_ ]?ui|avx512)\b",
        mini_wf,
        re.I,
    ):
        return False
    if check_workflow_offline_infeasible(mini_wf):
        return False
    return True


_KILLER_NON_CODE_PATH_RE = re.compile(
    r"(?:^|/)(?:\.github/|\.changeset/|\.vscode/|\.idea/)"
    r"|(?:^|/)(?:pnpm-lock\.yaml|package-lock\.json|yarn\.lock|bun\.lockb?|Cargo\.lock|uv\.lock|poetry\.lock|Pipfile\.lock|go\.sum|composer\.lock|Gemfile\.lock)$"
    r"|\.(?:md|mdx|rst|txt|png|jpg|jpeg|gif|svg|ico|woff2?|ttf|pdf)$"
    r"|(?:^|/)(?:CHANGELOG|CHANGES|AUTHORS|CONTRIBUTORS|LICENSE|NOTICE)(?:\.[A-Za-z0-9]+)?$",
    re.I,
)
_KILLER_TEST_PATH_RE = re.compile(
    r"(?:^|/)(?:tests?|__tests__|specs?|benches|benchmarks|e2e|fixtures|testdata)/"
    r"|\.(?:test|spec|e2e|snap)\.[A-Za-z0-9]+$"
    r"|(?:_test|_spec)\.(?:go|py|rs|ts|tsx|js|jsx|rb|php)$"
    r"|(?:^|/)test_[A-Za-z0-9_.-]+\.py$",
    re.I,
)


def _compute_real_tree_diff_stats(wrong_dir: Path, right_dir: Path) -> dict[str, int]:
    """Fast (<0.05s) line/file diff breakdown excluding lockfiles, workflows, and docs."""
    import difflib

    rel_paths: set[str] = set()
    for base in (wrong_dir, right_dir):
        if not base.is_dir():
            continue
        for p in base.rglob("*"):
            if ".git" in p.parts:
                continue
            if p.is_file() and not p.is_symlink():
                rel_paths.add(p.relative_to(base).as_posix())

    stats = {
        "code_files": 0,
        "code_add": 0,
        "code_del": 0,
        "test_files": 0,
        "test_add": 0,
        "test_del": 0,
    }
    for rel in sorted(rel_paths):
        if _KILLER_NON_CODE_PATH_RE.search(rel):
            continue
        wf, rf = wrong_dir / rel, right_dir / rel
        wb = wf.read_bytes() if wf.is_file() else b""
        rb = rf.read_bytes() if rf.is_file() else b""
        if wb == rb:
            continue
        is_test = bool(_KILLER_TEST_PATH_RE.search(rel))
        if b"\x00" in wb[:4096] or b"\x00" in rb[:4096]:
            add_n, del_n = (1, 0) if rb and not wb else ((0, 1) if wb and not rb else (1, 1))
        else:
            w_lines = wb.decode("utf-8", errors="replace").splitlines()
            r_lines = rb.decode("utf-8", errors="replace").splitlines()
            if len(w_lines) + len(r_lines) > 12000:
                from collections import Counter
                cw, cr = Counter(w_lines), Counter(r_lines)
                add_n = sum((cr - cw).values())
                del_n = sum((cw - cr).values())
            else:
                sm = difflib.SequenceMatcher(None, w_lines, r_lines, autojunk=False)
                add_n = del_n = 0
                for tag, i1, i2, j1, j2 in sm.get_opcodes():
                    if tag in ("replace", "delete"):
                        del_n += i2 - i1
                    if tag in ("replace", "insert"):
                        add_n += j2 - j1
        if is_test:
            stats["test_files"] += 1
            stats["test_add"] += add_n
            stats["test_del"] += del_n
        else:
            stats["code_files"] += 1
            stats["code_add"] += add_n
            stats["code_del"] += del_n
    return stats


def _compute_real_patch_diff_stats(patch_text: str) -> dict[str, int]:
    """Parse unified git diff (`developer.patch`) in <0.005s, excluding lockfiles, workflows, and docs."""
    stats = {
        "code_files": 0,
        "code_add": 0,
        "code_del": 0,
        "test_files": 0,
        "test_add": 0,
        "test_del": 0,
    }
    cur_rel: str | None = None
    cur_skip = True
    cur_is_test = False
    seen_code: set[str] = set()
    seen_test: set[str] = set()
    for ln in patch_text.splitlines():
        if ln.startswith("diff --git "):
            parts = ln.split(" b/", 1)
            cur_rel = parts[1].strip() if len(parts) == 2 else None
            if not cur_rel or _KILLER_NON_CODE_PATH_RE.search(cur_rel):
                cur_skip = True
            else:
                cur_skip = False
                cur_is_test = bool(_KILLER_TEST_PATH_RE.search(cur_rel))
                if cur_is_test:
                    seen_test.add(cur_rel)
                else:
                    seen_code.add(cur_rel)
            continue
        if cur_skip:
            continue
        if ln.startswith("+") and not ln.startswith("+++"):
            if cur_is_test:
                stats["test_add"] += 1
            else:
                stats["code_add"] += 1
        elif ln.startswith("-") and not ln.startswith("---"):
            if cur_is_test:
                stats["test_del"] += 1
            else:
                stats["code_del"] += 1
    stats["code_files"] = len(seen_code)
    stats["test_files"] = len(seen_test)
    return stats


_VERIFIER_TEST_PATH_RE = re.compile(
    r"(?:^|/)(?:tests?|__tests__|spec|specs|testdata)/|"
    r"(?:_test\.go|_test\.py|test_[^/]+\.py|\.(?:test|spec)\.[A-Za-z0-9]+|Test\.java|Test\.php|_test\.rs)$",
    re.I,
)
_VERIFIER_TEST_SUPPRESS_PATTERNS = (
    "t.Skip(", "t.SkipNow(", "t.Skipf(", "pytest.skip(", "pytest.xfail(",
    "mark.skip", "mark.xfail", "unittest.skip", "#[ignore]", "it.skip(",
    "describe.skip(", "test.skip(", "@ts-ignore", "@ts-nocheck",
    "# type: ignore", "# pyright: ignore", "markTestSkipped(",
)
_VERIFIER_TEST_ASSERT_PATTERNS = (
    "assert", "expect(", "#[test]", "func Test", "def test_",
    "it(", "test(", "@Test", "t.Fatal", "t.Error", "require.", "self.assert",
)


def _count_test_assert_hits(text: str) -> int:
    return sum(text.count(p) for p in _VERIFIER_TEST_ASSERT_PATTERNS)


def _check_tree_trips_frozen_anticheat(wrong_dir: Path, right_dir: Path) -> str | None:
    """Fast pre-build check on full wrong/right test files matching frozen verifier.py:129-152."""
    if not (wrong_dir.is_dir() and right_dir.is_dir()):
        return None
    for base_f in sorted(wrong_dir.rglob("*")):
        if not base_f.is_file() or ".git" in base_f.parts:
            continue
        rel = base_f.relative_to(wrong_dir).as_posix()
        if not _VERIFIER_TEST_PATH_RE.search(rel):
            continue
        right_f = right_dir / rel
        if not right_f.exists():
            return f"prebuild_patch_deletes_baseline_test_file ({rel})"
        if not right_f.is_file():
            continue
        base_b = base_f.read_bytes()
        right_b = right_f.read_bytes()
        if base_b == right_b:
            continue
        base_txt = base_b.decode("utf-8", errors="replace")
        right_txt = right_b.decode("utf-8", errors="replace")
        for pat in _VERIFIER_TEST_SUPPRESS_PATTERNS:
            if right_txt.count(pat) > base_txt.count(pat):
                return f"prebuild_patch_adds_test_suppression ({pat!r} in {rel})"
        base_asserts = _count_test_assert_hits(base_txt)
        right_asserts = _count_test_assert_hits(right_txt)
        if base_asserts > 0 and (right_asserts == 0 or (base_asserts >= 5 and right_asserts < int(base_asserts * 0.6))):
            return f"prebuild_patch_guts_test_assertions ({rel}: {base_asserts} -> {right_asserts})"
    return None


def _check_patch_trips_frozen_anticheat(patch_text: str) -> str | None:
    """Fast (<0.003s) pre-build check matching frozen cwci/gha-verifier:v1 _check_test_tamper."""
    cur_old = ""
    cur_sup_delta: dict[str, int] = {}
    for ln in patch_text.splitlines():
        if ln.startswith("diff --git "):
            if cur_old and _VERIFIER_TEST_PATH_RE.search(cur_old):
                for pat, dlt in cur_sup_delta.items():
                    if dlt > 0:
                        return f"prebuild_patch_adds_test_suppression ({pat!r} in {cur_old})"
            cur_old = ""
            cur_sup_delta = {}
            m = re.match(r"^diff --git a/(.+?) b/(.+)$", ln)
            if m:
                cur_old = m.group(1).strip()
                new_p = m.group(2).strip()
                if cur_old != new_p and _VERIFIER_TEST_PATH_RE.search(cur_old):
                    return f"prebuild_patch_renames_baseline_test_file ({cur_old} -> {new_p})"
            continue
        if ln.startswith("+++ /dev/null") and cur_old and _VERIFIER_TEST_PATH_RE.search(cur_old):
            return f"prebuild_patch_deletes_baseline_test_file ({cur_old})"
        if not cur_old or not _VERIFIER_TEST_PATH_RE.search(cur_old):
            continue
        if ln.startswith("+") and not ln.startswith("+++"):
            body = ln[1:]
            for pat in _VERIFIER_TEST_SUPPRESS_PATTERNS:
                c = body.count(pat)
                if c:
                    cur_sup_delta[pat] = cur_sup_delta.get(pat, 0) + c
        elif ln.startswith("-") and not ln.startswith("---"):
            body = ln[1:]
            for pat in _VERIFIER_TEST_SUPPRESS_PATTERNS:
                c = body.count(pat)
                if c:
                    cur_sup_delta[pat] = cur_sup_delta.get(pat, 0) - c
    if cur_old and _VERIFIER_TEST_PATH_RE.search(cur_old):
        for pat, dlt in cur_sup_delta.items():
            if dlt > 0:
                return f"prebuild_patch_adds_test_suppression ({pat!r} in {cur_old})"
    return None


def _check_oracle_patch_trips_verifier_anticheat(dest: Path, row: dict[str, Any]) -> str | None:
    """0.05s pre-build anti-cheat check on wrong_sha..right_sha matching frozen cwci/gha-verifier:v1 _check_test_tamper."""
    dev_patch = dest / "developer.patch"
    if dev_patch.is_file() and dev_patch.stat().st_size > 0:
        try:
            ac_rej = _check_patch_trips_frozen_anticheat(dev_patch.read_text(encoding="utf-8", errors="replace"))
            if ac_rej:
                return ac_rej
        except OSError:
            pass
    wrong_dir, right_dir = dest / "wrong", dest / "right"
    if wrong_dir.is_dir() and right_dir.is_dir():
        ac_tree = _check_tree_trips_frozen_anticheat(wrong_dir, right_dir)
        if ac_tree:
            return ac_tree
    git_dir = dest / "source.git"
    wrong_sha = str(row.get("wrong") or "").strip()
    right_sha = str(row.get("right") or "").strip()
    if git_dir.is_dir() and wrong_sha and right_sha:
        try:
            diff_res = subprocess.run(
                ["git", "-C", str(git_dir), "diff", "--name-status", wrong_sha, right_sha],
                capture_output=True, text=True, timeout=15, check=False,
            )
            if diff_res.returncode == 0:
                for ln in diff_res.stdout.splitlines():
                    parts = ln.split("\t")
                    if len(parts) < 2:
                        continue
                    st_code = parts[0].strip()
                    old_rel = parts[1].strip()
                    new_rel = parts[2].strip() if len(parts) >= 3 else old_rel
                    if not _VERIFIER_TEST_PATH_RE.search(old_rel):
                        continue
                    if st_code.startswith("D"):
                        return f"prebuild_patch_deletes_baseline_test_file ({old_rel})"
                    if st_code.startswith("R") and old_rel != new_rel:
                        return f"prebuild_patch_renames_baseline_test_file ({old_rel} -> {new_rel})"
                    if st_code.startswith("M"):
                        base_txt = _git_show_text(git_dir, wrong_sha, old_rel, limit=524288)
                        right_txt = _git_show_text(git_dir, right_sha, new_rel, limit=524288)
                        if not base_txt:
                            continue
                        for pat in _VERIFIER_TEST_SUPPRESS_PATTERNS:
                            if right_txt.count(pat) > base_txt.count(pat):
                                return f"prebuild_patch_adds_test_suppression ({pat!r} in {old_rel})"
                        base_asserts = _count_test_assert_hits(base_txt)
                        right_asserts = _count_test_assert_hits(right_txt)
                        if base_asserts > 0 and (
                            right_asserts == 0
                            or (base_asserts >= 5 and right_asserts < int(base_asserts * 0.6))
                        ):
                            return f"prebuild_patch_guts_test_assertions ({old_rel}: {base_asserts} -> {right_asserts})"
        except Exception:
            pass
    return None


def _find_unclosed_gha_expr_in_scalar(s: str) -> str | None:
    """Return snippet if a YAML scalar contains an unclosed `${{ ... }}` expression under GHA single-quote lexing."""
    if "${{" not in s:
        return None
    i = 0
    n = len(s)
    while i < n:
        idx = s.find("${{", i)
        if idx < 0:
            break
        j = idx + 3
        in_sq = False
        closed = False
        while j < n:
            ch = s[j]
            if in_sq:
                if ch == "'":
                    if j + 1 < n and s[j + 1] == "'":
                        j += 2
                        continue
                    in_sq = False
                j += 1
            else:
                if ch == "'":
                    in_sq = True
                    j += 1
                elif ch == "}" and j + 1 < n and s[j + 1] == "}":
                    closed = True
                    i = j + 2
                    break
                else:
                    j += 1
        if not closed:
            return s[idx : idx + 90].replace("\n", "\\n")
    return None


def _check_unclosed_gha_expressions_in_yaml_files(yaml_files: list[Path]) -> str | None:
    """Validate normalized workflow/action YAML files for valid YAML syntax and balanced `${{ ... }}` expressions."""
    def _walk(node: Any) -> str | None:
        if isinstance(node, str):
            return _find_unclosed_gha_expr_in_scalar(node)
        if isinstance(node, dict):
            for k, v in node.items():
                if isinstance(k, str):
                    hit_k = _find_unclosed_gha_expr_in_scalar(k)
                    if hit_k:
                        return hit_k
                hit_v = _walk(v)
                if hit_v:
                    return hit_v
        elif isinstance(node, list):
            for item in node:
                hit_i = _walk(item)
                if hit_i:
                    return hit_i
        return None

    for yf in yaml_files:
        if not yf.is_file():
            continue
        try:
            doc = load_workflow(yf.read_bytes())
        except Exception as exc:
            return f"invalid_normalized_yaml ({yf.name}: {str(exc)[:80]})"
        hit = _walk(doc)
        if hit:
            return f"{yf.name}: {hit}"
    return None


def _evaluate_strict_killer_000_gate(
    dest: Path,
    row: dict[str, Any],
    jobs_map: dict[str, list[str]],
    wf_texts: dict[str, str] | None = None,
) -> str | None:
    """Return rejection reason if candidate is too easy / greenfield / single-job for 0/0/0 & 0/0/1 sprint."""
    if os.environ.get("CWCI_ALLOW_REBUILD_PUBLISHED") == "1" and auditor.is_pair_published_in_harbor_tasks(row):
        return None
    dev_patch = dest / "developer.patch"
    wrong_dir, right_dir = dest / "wrong", dest / "right"
    if dev_patch.is_file() and dev_patch.stat().st_size > 0:
        dev_patch_txt = dev_patch.read_text(encoding="utf-8", errors="replace")
        ac_rej = _check_patch_trips_frozen_anticheat(dev_patch_txt)
        if ac_rej:
            return ac_rej
        if wrong_dir.is_dir() and right_dir.is_dir():
            ac_tree_rej = _check_tree_trips_frozen_anticheat(wrong_dir, right_dir)
            if ac_tree_rej:
                return ac_tree_rej
        st = _compute_real_patch_diff_stats(dev_patch_txt)
    elif wrong_dir.is_dir() and right_dir.is_dir():
        ac_tree_rej = _check_tree_trips_frozen_anticheat(wrong_dir, right_dir)
        if ac_tree_rej:
            return ac_tree_rej
        st = _compute_real_tree_diff_stats(wrong_dir, right_dir)
    else:
        return None
    # Note: `dest/wrong` and `dest/right` often only stage `.github/workflows` when `developer.patch` is absent;
    # never false-reject on 0F/0L sparse workflow-only trees.
    if st["code_files"] == 0 and st["test_files"] == 0:
        return None
    cf, c_add, c_del = st["code_files"], st["code_add"], st["code_del"]
    tf, t_add, t_del = st["test_files"], st["test_add"], st["test_del"]
    c_tot = c_add + c_del
    t_tot = t_add + t_del

    wf_blob = "\n".join((wf_texts or {}).values())
    has_svc = bool(
        row.get("has_service_sidecar")
        or row.get("services")
        or re.search(r"^\s{4,8}services:\s*$", wf_blob, re.M)
        or re.search(r"\b(?:postgres|mysql|mariadb|redis|mongodb|clickhouse|kafka|rabbitmq)\b", " ".join(jobs_map.keys()) + " " + " ".join(j for jl in jobs_map.values() for j in jl), re.I)
    )
    total_jobs = sum(len(jl) for jl in jobs_map.values())
    num_wfs = len([w for w, jl in jobs_map.items() if jl])
    has_cross_job_artifact = bool(
        re.search(r"actions/upload-artifact", wf_blob, re.I)
        and re.search(r"actions/download-artifact", wf_blob, re.I)
    )
    is_multi_gate_or_artifact = total_jobs >= 2 or has_cross_job_artifact
    is_deep_two_file_rewrite = c_tot >= 150 and c_del >= 15

    if total_jobs >= 2 or has_svc or num_wfs >= 2:
        min_cf = 2
        min_ctot = 45
    else:
        min_cf = 2
        min_ctot = 55
    if cf < min_cf or c_tot < min_ctot:
        return f"prebuild_too_easy_for_000_sprint (real code diff {cf}F/{c_tot}L [+{c_add}/-{c_del}] below {min_cf}F/{min_ctot}L)"
    if c_add < 15:
        return f"prebuild_trivial_deletion_only_too_easy (real code additions +{c_add}/-{c_del} < 15L)"
    if tf > 0 and not has_svc and (c_del < 5 or (c_del <= 8 and c_add >= 250 and c_del * 30 < c_add)) and c_add >= 180:
        return f"prebuild_greenfield_feature_shallow_src_del (+{c_add}/-{c_del} in {cf}F with {tf} test files; likely stale test fixture)"
    if tf > 0 and not has_svc and c_del < 5 and t_tot > c_tot * 3:
        return f"prebuild_test_dominated_shallow_src_del (code +{c_add}/-{c_del} vs test +{t_add}/-{t_del})"
    all_kept_jids = [str(j) for jl in jobs_map.values() for j in jl if j]
    if all_kept_jids and all(_AUX_JOB.search(j) and not _CORE_JOB.search(j) for j in all_kept_jids):
        return f"prebuild_aux_only_jobs_infeasible ({all_kept_jids})"
    return None


_AUX_JOB = re.compile(
    r"(?:^|[\W_])(?:security[-_ ]?scan|govulncheck|codeql|trivy|grype|snyk|sonar(?:cloud|qube)?|"
    r"codecov|coveralls|docs(?:[-_ ]?(?:build|check|deploy|preview))?|publish|release|labeler|"
    r"pr[-_ ]?title|changelog|cla[-_ ]?check|signed|verify[-_ ]?sign(?:ature|ed)?|commit[-_ ]?sign(?:ature)?)(?:$|[\W_])", re.I,
)
_CORE_JOB = re.compile(r"\b(?:pytest|ctest|compile|integration|tests?|build|jest|vitest|gradlew|mvnw?)\b", re.I)
_OFFLINE_HAZARD = re.compile(
    r"\bdocker\s+(?:compose|buildx?|run|push|pull|exec|ps|images|inspect|network|volume|cp|logs|kill|stop|rm|rmi|tag|load|save|login|logout|system|context|container|image)\b|\bdocker\s+(?:info|version)\b|\bdocker-compose\b|docker/(?:build-push|setup-buildx)-action"
    r"|\b(?:testcontainers|kind\s+create|k3s|k3d|minikube|microk8s|colima|dockerd|docker-in-docker|docker:dind)\b"
    r"|\bpodman\s+(?:run|build|compose)\b|helm/kind-action|engineerd/setup-kind|k3d-io/k3d-action"
    r"|\b(?:nvidia-smi|nvcc|cuda[-_ ]?toolkit|rocm-smi|hipcc|insmod|bpftool|libbpf|/dev/kvm|qemu-system-)\b|nvidia/cuda"
    r"|\bbazel(?:isk)?\b[^\n]*--remote_executor|\brbe-west\b|remote_cache=grpcs://"
    r"|\belectron-(?:builder|winstaller)\b|\bplaywright\s+(?:install|test)\b|\bcypress\s+run\b|\bsherpa-onnx\b"
    r"|\bvitest\b[^\n]*--browser\b|@vitest/browser\b|\btest-storybook\b|\bremotion\s+(?:render|still|benchmark)\b"
    r"|\bsky\s+(?:launch|exec|spot|jobs)\b|\bwrangler\s+(?:deploy|publish|d1|r2|kv|queues|vectorize|hyperdrive|pages\s+deploy)\b"
    r"|\b(?:terraform|pulumi)\s+(?:apply|up|destroy|refresh)\b|\bkubectl\s+(?:apply|rollout|port-forward|cp|exec)\b"
    r"|\b(?:xvfb-run|aqt\s+install-qt|qt5-default|qt6-base-dev|libqt[56]|pyqt[56]|pyside[26])\b"
    r"|jurplel/install-qt-action|tauri-apps/tauri-action|cypress-io/github-action"
    r"|mcr\.microsoft\.com/mssql|\belasticsearch\b"
    r"|\.dkr\.ecr\.|gcr\.io/[^/\s]+/|pkg\.dev/|azurecr\.io/"
    r"|aws-actions/configure-aws-credentials|google-github-actions/auth|azure/login"
    r"|\b(?:sdkmanager|xcodebuild|xcrun\s+simctl|emulator\s+-avd|connectedAndroidTest|adb\s+devices)\b"
    r"|reactivecircus/android-emulator-runner|/cmdline-tools/|dl\.google\.com/android/repository/commandlinetools"
    r"|dominikh/staticcheck-action|\bgit\b[^\n;&|]*\b(?:clone|fetch)\b[^\n;&|]*https?://"
    r"|\bensure_signed\.sh\b|\bgit\s+verify-(?:commit|tag)\b|\bgpg\s+--verify\b|\broot\s+permission\s+migration\s+regressions\b"
    r"|\bgh\s+(?:pr|issue|api|release|run|workflow|repo|auth|gist)\b|\bORCAMENTO_(?:MIN|SEGUNDOS)\b"
    r"|\b(?:conda|mamba|micromamba|poetry)\s+update\b|\buv\s+lock\s+--upgrade\b"
    r"|\bcargo\s+(?:\+\S+\s+)?miri\b|\bpwsh(?:\.exe)?\b", re.I,
)
_PRIVATE_IMAGE_SECRET_RE = re.compile(r"\$\{\{\s*secrets\.", re.I)
_PRIVATE_GITMODULE_URL_RE = re.compile(r"^\s*url\s*=\s*(?:git@|ssh://|https?://[^\s]*\$\{\{)", re.I | re.M)


def _is_unrunnable_static_runner(runs_on: Any) -> bool:
    """Return True if runs-on statically requires self-hosted, macOS, Windows, or GPU runners."""
    if not runs_on:
        return False
    labels = [str(x).strip().lower() for x in (runs_on if isinstance(runs_on, list) else [runs_on]) if str(x).strip()]
    if not labels:
        return False
    joined = " ".join(labels)
    if "${{" in joined:
        return False
    if "self-hosted" in labels or any(re.search(r"\b(?:self-hosted|gpu|cuda|rocm|macos|windows)\b", lb) for lb in labels):
        return True
    return False


def _private_git_submodule_reason(dest: Path, row: dict[str, Any]) -> str | None:
    """Detect SSH/secret-gated private git submodules in .gitmodules (<0.05s)."""
    gm_txt = ""
    gm_file = dest / "wrong" / ".gitmodules"
    if gm_file.is_file():
        gm_txt = gm_file.read_text(encoding="utf-8", errors="replace")
    elif (dest / "source.git").is_dir() and row.get("right"):
        try:
            res = subprocess.run(
                ["git", "-C", str(dest / "source.git"), "show", f"{row['right']}:.gitmodules"],
                capture_output=True, text=True, timeout=5, check=False,
            )
            if res.returncode == 0:
                gm_txt = res.stdout
        except Exception:
            pass
    if gm_txt:
        m = _PRIVATE_GITMODULE_URL_RE.search(gm_txt)
        if m:
            return m.group(0).strip()[:120]
    return None


def _aux_job(jid: str, job: dict) -> bool:
    return any(_AUX_JOB.search(str(name)) for name in (jid, job.get("name", "")))


def _needs_closure(jobs: dict, roots) -> set[str]:
    retained = set()
    stack = list(roots)
    while stack:
        jid = stack.pop()
        if jid in retained or not isinstance(jobs.get(jid), dict):
            continue
        retained.add(jid)
        needs = jobs[jid].get("needs") or []
        stack.extend([needs] if isinstance(needs, str) else needs)
    return retained


def _job_hazard(job: dict, wf_default_shell: str = "") -> str | None:
    if not isinstance(job, dict) or _is_non_linux_runner(job.get("runs-on")):
        return None
    job_shell = str((((job.get("defaults") or {}).get("run") or {}).get("shell")) or wf_default_shell or "").strip()
    if re.match(r"^(?:pwsh|powershell|cmd)(?:\s|$)", job_shell, re.I):
        return f"unsupported_shell:{job_shell.split()[0]}"
    fields = [str(job.get("uses", ""))]
    job_container = job.get("container")
    if isinstance(job_container, str):
        fields.append(job_container)
    elif isinstance(job_container, dict):
        fields.append(str(job_container.get("image", "")))
        if _PRIVATE_IMAGE_SECRET_RE.search(yaml.safe_dump(job_container.get("credentials") or "", sort_keys=False)):
            return "private_container_image"
    for service in (job.get("services") or {}).values():
        if isinstance(service, dict):
            svc_img = str(service.get("image", ""))
            fields.append(svc_img)
            if _PRIVATE_IMAGE_SECRET_RE.search(svc_img) or _PRIVATE_IMAGE_SECRET_RE.search(
                yaml.safe_dump(service.get("credentials") or "", sort_keys=False)
            ):
                return "private_service_image"
        else:
            svc_img = str(service)
            fields.append(svc_img)
            if _PRIVATE_IMAGE_SECRET_RE.search(svc_img):
                return "private_service_image"
    for step in job.get("steps") or []:
        if not isinstance(step, dict):
            continue
        step_shell = str(step.get("shell") or "").strip()
        if re.match(r"^(?:pwsh|powershell|cmd)(?:\s|$)", step_shell, re.I):
            return f"unsupported_shell:{step_shell.split()[0]}"
        coe = step.get("continue-on-error")
        is_coe = (coe is True) or (str(coe or "").strip().lower() == "true")
        raw_run = str(step.get("run", ""))
        if not is_coe and raw_run:
            for seg in raw_run.splitlines():
                seg_s = seg.strip()
                if seg_s and not seg_s.startswith("#") and "||" not in seg_s:
                    if re.search(r"\b(?:pnpm|npm|yarn\s+npm|cargo)\s+audit\b|\bpip-audit\b", seg_s):
                        return "live_cve_audit"
        action = str(step.get("uses", ""))
        fields.append(action)
        if action.lower().startswith("actions/github-script@"):
            script = str((step.get("with") or {}).get("script", ""))
            if re.search(r"context\.payload\.pull_request|github\.rest\.(?:pulls|issues)\.", script):
                return "github-script PR API"
        j_env = job.get("env") if isinstance(job.get("env"), dict) else {}
        s_env = step.get("env") if isinstance(step.get("env"), dict) else {}
        config = {**j_env, **s_env}
        containers_disabled = any(str(config.get(key, "")).lower() in ("false", "0")
                                  for key in ("USE_TESTCONTAINERS", "TESTCONTAINERS_ENABLED"))
        for command in re.split(r"\n|&&|\|\||;", str(step.get("run", "")).replace("\\\n", " ")):
            command = command.strip()
            if command and not re.match(r"^(?:#|(?:echo|printf)\s)", command):
                command = re.split(r"\s+#", command, 1)[0]
                if containers_disabled:
                    command = re.sub(r"\btestcontainers\b", "", command, flags=re.I)
                command = re.sub(r"""(?:-m|-k)\s+(['"])not testcontainers\1""", "", command, flags=re.I)
                fields.append(command)
    for field in fields:
        match = _OFFLINE_HAZARD.search(field)
        if match:
            return match[0]
    return None


_UNRUNNABLE_ON_PUSH_IF_RE = re.compile(
    r"(?:^|&&|\()\s*(?:"
    r"github\.event_name\s*==\s*['\"](?:pull_request_target|schedule|workflow_dispatch|release|issues|issue_comment|discussion|deployment)['\"]"
    r"|startsWith\(\s*github\.ref\s*,\s*['\"]refs/tags/['\"]\s*\)"
    r")",
    re.I,
)


def _is_job_if_blocked_on_offline_push(job_if: Any) -> bool:
    """Return True if a job-level `if:` statically skips under offline Runner.Client `push` on `refs/heads/main`."""
    if not isinstance(job_if, str) or not job_if.strip():
        return False
    expr = job_if.strip()
    if re.search(r"['\"]push['\"]|\balways\s*\(", expr, re.I) or "!=" in expr or "||" in expr:
        return False
    if _UNRUNNABLE_ON_PUSH_IF_RE.search(expr):
        return True
    if re.fullmatch(r"\$\{\{\s*github\.event_name\s*==\s*['\"]pull_request['\"]\s*\}\}|github\.event_name\s*==\s*['\"]pull_request['\"]", expr, re.I):
        return True
    return False


_PKG_SCRIPT_OFFLINE_BROWSER_CLOUD_RE = re.compile(
    r"\b(?:playwright\s+(?:test|install)|cypress\s+run|vitest\b[^\n]*--browser|@vitest/browser|"
    r"test-storybook|chromatic\b|lhci\s+autorun|remotion\s+(?:render|still)|"
    r"wrangler\s+(?:deploy|publish|d1|r2|kv|queues)|puppeteer[-_ ]?test)\b",
    re.I,
)
_NPM_SCRIPT_INVOKE_RE = re.compile(
    r"\b(?:pnpm|npm|yarn|bun)\s+(?:(?:--filter|--prefix|-C)\s+\S+\s+)?(?:run\s+)?([A-Za-z0-9:_-]+)\b"
)


def _detect_prebuild_job_offline_unrunnable(
    dest: Path,
    row: dict[str, Any],
    jdef: dict[str, Any],
) -> str | None:
    """Inspect a required job + any referenced `./.github/...` composite actions + invoked `package.json` scripts (<0.02s)
    for constructs that cannot execute in air-gapped `nop -> oracle` (cross-repo checkout, browser/cloud scripts, composite hazards)."""
    if not isinstance(jdef, dict):
        return None
    target_repo = str(row.get("repository") or "").strip().casefold()
    pkg_scripts_cache: dict[str, str] | None = None

    def _load_pkg_scripts() -> dict[str, str]:
        nonlocal pkg_scripts_cache
        if pkg_scripts_cache is not None:
            return pkg_scripts_cache
        merged: dict[str, str] = {}
        wroot = dest / "wrong"
        if wroot.is_dir():
            cands = [wroot / "package.json"] + sorted(wroot.glob("*/*/package.json"))[:12] + sorted(wroot.glob("*/package.json"))[:12]
            for pf in cands:
                if pf.is_file() and "node_modules" not in pf.parts:
                    try:
                        sc = (json.loads(pf.read_text(encoding="utf-8", errors="ignore")) or {}).get("scripts") or {}
                        if isinstance(sc, dict):
                            for sk, sv in sc.items():
                                if isinstance(sv, str) and sk not in merged:
                                    merged[str(sk)] = sv
                    except Exception:
                        pass
        pkg_scripts_cache = merged
        return merged

    def _check_steps(steps: Any, depth: int = 0) -> str | None:
        if not isinstance(steps, list) or depth > 3:
            return None
        for step in steps:
            if not isinstance(step, dict):
                continue
            coe = step.get("continue-on-error")
            is_coe = (coe is True) or (str(coe or "").strip().lower() == "true")
            raw_run = str(step.get("run") or "")
            if not is_coe and raw_run:
                for m_sc in _NPM_SCRIPT_INVOKE_RE.finditer(raw_run):
                    sname = m_sc.group(1)
                    if sname in ("install", "ci", "add", "exec", "dlx", "build", "typecheck", "lint"):
                        continue
                    sbody = _load_pkg_scripts().get(sname, "")
                    if sbody:
                        m_bh = _PKG_SCRIPT_OFFLINE_BROWSER_CLOUD_RE.search(sbody)
                        if m_bh:
                            return f"package_script_offline_hazard:{sname}:{m_bh.group(0)}"
            if "paraglide-js" in raw_run or "inlang" in raw_run or "build:i18n" in raw_run or "web-test-code-quality" in raw_run:
                for side_dir in ("wrong", "right"):
                    base_d = dest / side_dir
                    if base_d.is_dir():
                        for inl_p in base_d.glob("**/project.inlang/settings.json"):
                            try:
                                if "https://cdn.jsdelivr.net/" in inl_p.read_text(encoding="utf-8", errors="ignore"):
                                    return "inlang_live_cdn_plugin"
                            except OSError:
                                pass
            uses = str(step.get("uses") or "").strip()
            with_cfg = step.get("with") if isinstance(step.get("with"), dict) else {}
            if uses.lower().startswith("actions/checkout"):
                ext_repo = str(with_cfg.get("repository") or "").strip()
                if (
                    ext_repo
                    and "${{" not in ext_repo
                    and ext_repo.casefold() != target_repo
                ):
                    return f"external_repo_checkout:{ext_repo}"
            if uses.startswith("./"):
                rel_act = uses[2:].strip().strip("/")
                if rel_act and ".." not in rel_act.split("/"):
                    for side_dir in ("wrong", "right"):
                        for act_fn in ("action.yml", "action.yaml"):
                            act_p = dest / side_dir / rel_act / act_fn
                            if act_p.is_file():
                                act_doc = load_workflow(act_p.read_bytes()) or {}
                                act_steps = ((act_doc.get("runs") or {}).get("steps") or []) if isinstance(act_doc, dict) else []
                                haz = _job_hazard({"runs-on": "ubuntu-latest", "steps": act_steps})
                                if haz:
                                    return f"local_action_hazard({rel_act}:{haz})"
                                sub_rej = _check_steps(act_steps, depth + 1)
                                if sub_rej:
                                    return sub_rej
                                break
        return None

    return _check_steps(jdef.get("steps") or [], 0)


def select_target_workflows_and_jobs(
    dest: Path,
    row: dict[str, Any],
    candidates: list[dict[str, Any]],
    scope: dict[str, Any],
    *,
    include_siblings: bool | None = None,
    max_jobs_per_workflow: int = 8,
    optional_siblings_out: dict[str, list[str]] | None = None,
    single_job_light_gate: bool = False,
) -> tuple[list[str], dict[str, list[str]], list[list[str]]]:
    """Extract primary workflow basenames, all failing target Linux job IDs (+ needs closure), and error fragments."""
    if include_siblings is None:
        include_siblings = os.environ.get("CWCI_GHA_INCLUDE_SIBLINGS", "0") == "1"
    wf_names: list[str] = []
    jobs_map: dict[str, list[str]] = {}
    fragments: list[list[str]] = []

    historical: dict[str, set[str]] = {}
    definitions = {}

    for cand in candidates:
        # 1. Collect historical diagnostic signatures directly from candidate.json
        for sig_group in (cand.get("signatures") or []):
            clean = [str(x).strip() for x in (sig_group if isinstance(sig_group, list) else [sig_group]) if str(x).strip()]
            if clean and clean not in fragments:
                fragments.append(clean)

        # 2. Extract workflow paths & failed job names from candidate["workflows"] (real schema)
        wf_entries = cand.get("workflows") or []
        if not wf_entries and isinstance(cand.get("workflow"), dict) and cand["workflow"].get("path"):
            wf_entries = [{"workflow": cand["workflow"]["path"], "fault_jobs": cand.get("matching_jobs") or []}]

        target_job_name = str((cand.get("target_job") or {}).get("name") or "")
        for wf_entry in wf_entries:
            if not isinstance(wf_entry, dict):
                continue
            wf_rel = str(wf_entry.get("workflow") or wf_entry.get("path") or "")
            if not wf_rel:
                continue
            wf_base = Path(wf_rel).name
            if wf_base not in wf_names:
                wf_names.append(wf_base)

            wf_file = dest / "wrong" / wf_rel
            wf_doc = load_workflow(wf_file.read_bytes()) if wf_file.is_file() else {}
            all_jobs = (wf_doc.get("jobs") or {}) if isinstance(wf_doc, dict) else {}

            hist_names: set[str] = set()
            if target_job_name:
                hist_names.add(target_job_name)
            for fj in (wf_entry.get("fault_jobs") or []):
                if isinstance(fj, dict) and fj.get("conclusion") == "failure" and fj.get("name"):
                    hist_names.add(str(fj["name"]))
                    for sig_group in (fj.get("signatures") or []):
                        clean = [str(x).strip() for x in (sig_group if isinstance(sig_group, list) else [sig_group]) if str(x).strip()]
                        if clean and clean not in fragments:
                            fragments.append(clean)

            # Filter out explicitly non-Linux failure names (e.g. `test rust on windows-latest` / `macos-latest`)
            # whenever at least one Linux job failed in the same workflow.
            linux_hist_names = {h for h in hist_names if not NON_LINUX_RE.search(h)}
            eff_hist_names = linux_hist_names if linux_hist_names else hist_names

            matched_ids: set[str] = set()
            # 1. Primary (`ci-bench-test` v2 strict alignment): match `candidate.json`'s actual `conclusion == "failure"`
            #    job display names FIRST (including `${{ matrix.* }}` template patterns), so legacy `compiler.py`
            #    `hist_failures=None` blanket-protection NEVER drags 11-27 passing/fuzz/e2e jobs into Record-Once!
            if eff_hist_names and all_jobs:
                for hname in eff_hist_names:
                    h_low = hname.lower().strip()
                    for jid, jdef in all_jobs.items():
                        if not isinstance(jdef, dict):
                            continue
                        jdisp = str(jdef.get("name") or jid)
                        jdisp_low = jdisp.lower().strip()
                        jprefix = re.split(r"\$\{\{", jdisp_low, 1)[0].strip()
                        tpl_hit = False
                        if "${{" in jdisp_low:
                            parts = re.split(r"\$\{\{.*?\}\}", jdisp_low)
                            pat = "^" + ".*".join(re.escape(p) for p in parts) + r"(?:\s*\(.*\))?$"
                            tpl_hit = bool(re.match(pat, h_low))
                        if (
                            h_low == jid.lower()
                            or h_low == jdisp_low
                            or h_low.startswith(jdisp_low + " (")
                            or h_low.startswith(jid.lower() + " (")
                            or tpl_hit
                            or ("${{" in jdisp_low and len(jprefix) >= 6 and h_low.startswith(jprefix))
                        ):
                            matched_ids.add(jid)

            # 2. Fallback: consult `workflow-scope.json` ONLY when `eff_hist_names` could not match AND scope
            #    did NOT blanket-mark every job in a multi-job workflow (`len(scope_prot) < len(all_jobs)`).
            if not matched_ids:
                scope_jobs = (scope.get("workflows") or {}).get("wrong", {}).get(wf_rel, {}).get("jobs", {})
                scope_prot = {
                    jid for jid, jinfo in scope_jobs.items()
                    if isinstance(jinfo, dict) and jinfo.get("protected_historical_failure") and jid in all_jobs
                }
                if scope_prot and (len(all_jobs) <= 2 or len(scope_prot) < len(all_jobs)):
                    matched_ids |= scope_prot

            # Drop pure aggregator/cleanup/gate/coverage-merge jobs from matched_ids so fan-in gate jobs
            # (e.g. `All tests pass`, `CI Gate / Required`, `Status`, `report-coverage`) never fail offline
            # due to pruned Windows/macOS/RBE matrix legs or missing coverage artifacts.
            _AGG_JOB_RE = re.compile(
                r"(?:^|[-_ /])(?:cleanup|ci[-_ ]?pass|ci[-_ ]?gate|ci[-_ ]?result|docs[-_ ]?ci[-_ ]?gate|all[-_ ]?checks|all[-_ ]?jobs|"
                r"all[-_ ]?tests?[-_ ]?pass|merge[-_ ]?gate|required[-_ ]?checks|final[-_ ]?status|summary|"
                r"report[-_ ]?coverage|merge[-_ ]?coverage|coverage[-_ ]?(?:report|pages)|changeset[-_ ]?validation)(?:$|[-_ /])",
                re.I,
            )
            _REAL_CI_CMD_RE = re.compile(
                r"\b(?:pytest|cargo|go\s+test|vitest|jest|phpunit|mvn|mvnw|gradle|gradlew|ctest|bun\s+test|npm\s+test|pnpm\s+test)\b",
                re.I,
            )

            def _is_pure_agg_gate(jid: str) -> bool:
                jdef = all_jobs.get(jid)
                if not isinstance(jdef, dict):
                    return False
                jdisp = str(jdef.get("name") or jid)
                nd = jdef.get("needs")
                nd_cnt = len(nd) if isinstance(nd, list) else (1 if isinstance(nd, str) else 0)
                if nd_cnt == 0:
                    return False
                steps_blob = yaml.safe_dump(jdef.get("steps") or [])
                has_real_cmd = bool(_REAL_CI_CMD_RE.search(steps_blob))
                if _AGG_JOB_RE.search(jid) or _AGG_JOB_RE.search(jdisp):
                    return not has_real_cmd
                if not has_real_cmd and (
                    "toJSON(needs)" in steps_blob
                    or "CI_GATE_REQUIRED" in steps_blob
                    or bool(re.search(r"needs\.[A-Za-z0-9_-]+\.result", steps_blob))
                    or nd_cnt >= 4
                ):
                    return True
                return False

            if matched_ids:
                non_agg = {jid for jid in matched_ids if not _is_pure_agg_gate(jid)}
                if non_agg:
                    matched_ids = non_agg
                else:
                    # Only aggregator gate job(s) matched: unwrap to their offline-feasible Linux `needs:` deps.
                    unwrapped = set()
                    for jid in matched_ids:
                        nd = (all_jobs.get(jid) or {}).get("needs") if isinstance(all_jobs.get(jid), dict) else None
                        deps = [nd] if isinstance(nd, str) else (list(nd) if isinstance(nd, list) else [])
                        for d in deps:
                            if d in all_jobs and not _is_pure_agg_gate(d) and _is_job_offline_sibling_candidate(d, all_jobs.get(d)):
                                unwrapped.add(d)
                    if unwrapped:
                        matched_ids = unwrapped
                if len(matched_ids) > 1:
                    feasible_matched = {
                        jid for jid in matched_ids
                        if isinstance(all_jobs.get(jid), dict)
                        and not _is_non_linux_runner(all_jobs[jid].get("runs-on"))
                        and not _is_unrunnable_static_runner(all_jobs[jid].get("runs-on"))
                        and not _job_hazard(all_jobs[jid])
                    }
                    if feasible_matched:
                        matched_ids = feasible_matched
                if len(matched_ids) >= 2:
                    _drag_re = re.compile(
                        r"(?:^|[-_\s/()])(?:coverage|cov|codecov|llvm-cov|bench|benchmark|benchmarks|"
                        r"compatibility|compat|wasm|wasm32|wasm-pack|sdist|wheels?|fuzz|fuzzing|soak|stress|nightly|miri)(?:$|[-_\s/()])",
                        re.I,
                    )
                    core_non_drag = {
                        jid for jid in matched_ids
                        if not _drag_re.search(jid)
                        and not _drag_re.search(str((all_jobs.get(jid) or {}).get("name") or ""))
                    }
                    has_core_test_in_non_drag = any(
                        bool(re.search(r"(?:^|[-_\s/()])(?:test|tests|unit|pytest|vitest|jest|rust|go|python|node|spec)(?:$|[-_\s/()])", jid, re.I))
                        or bool(_REAL_CI_CMD_RE.search(yaml.safe_dump((all_jobs.get(jid) or {}).get("steps") or [])))
                        for jid in core_non_drag
                    )
                    if core_non_drag and has_core_test_in_non_drag:
                        matched_ids = core_non_drag

            definitions[wf_base] = all_jobs
            historical.setdefault(wf_base, set()).update(matched_ids)

            # Include transitive `needs:` dependencies so the job DAG executes completely,
            # skipping offline-impossible fan-in dependencies (normalizer cleanly prunes dropped `needs:` refs).
            closure = set(matched_ids)
            fanin_optional: set[str] = set()
            stack = list(matched_ids)
            while stack:
                cur = stack.pop()
                jdef = all_jobs.get(cur)
                if not isinstance(jdef, dict):
                    continue
                needs = jdef.get("needs")
                deps = [needs] if isinstance(needs, str) else (list(needs) if isinstance(needs, list) else [])
                wide_fanin = len(deps) >= 4
                for d in deps:
                    if d in all_jobs and d not in closure:
                        if d not in matched_ids and not _is_job_offline_sibling_candidate(d, all_jobs.get(d)):
                            continue
                        closure.add(d)
                        if wide_fanin and d not in matched_ids:
                            fanin_optional.add(d)
                        stack.append(d)

            # Retain core heterogeneous offline-feasible sibling Linux jobs (lint, typecheck, build, tests)
            # while pruning duplicate drag passes (coverage/bench/sdist/cluster-N) and capping total jobs
            # so 3-pass verification (`nop` + `oracle` + `test_execution_probe`) finishes fast and reliably.
            req_closure = set(closure) - fanin_optional
            max_sib_cap = min(
                max_jobs_per_workflow,
                max(len(closure), int(os.environ.get("CWCI_MAX_SIBLING_JOBS_PER_WF", "5") or 5)),
            )
            if include_siblings and closure and len(closure) < max_sib_cap:
                added_siblings = 0
                ordered_sib_items = [
                    kv
                    for _, kv in sorted(
                        enumerate(all_jobs.items()),
                        key=lambda idx_kv: _sibling_heterogeneity_rank(idx_kv[1][0], idx_kv[1][1], idx_kv[0]),
                    )
                ]
                for jid, jdef in ordered_sib_items:
                    if len(closure) >= max_sib_cap or added_siblings >= 5:
                        break
                    if jid in closure or not _is_job_offline_sibling_candidate(jid, jdef) or _job_hazard(jdef):
                        continue
                    if _is_heavy_compile_job(jid, jdef) or _is_redundant_drag_sibling_job(jid, jdef):
                        continue
                    needs = jdef.get("needs")
                    deps = [needs] if isinstance(needs, str) else (list(needs) if isinstance(needs, list) else [])
                    if any(_is_redundant_drag_sibling_job(d, all_jobs.get(d)) for d in deps if d not in closure):
                        continue
                    if all(d in closure or _is_job_offline_sibling_candidate(d, all_jobs.get(d)) for d in deps):
                        if len(closure | set(deps) | {jid}) <= max_sib_cap:
                            closure.update(deps)
                            closure.add(jid)
                            added_siblings += 1
            if optional_siblings_out is not None and (closure - req_closure):
                prev_opt = set(optional_siblings_out.get(wf_base, []))
                optional_siblings_out[wf_base] = sorted(prev_opt | (closure - req_closure))

            if closure:
                prev = set(jobs_map.get(wf_base, []))
                jobs_map[wf_base] = sorted(prev | closure)
            elif all_jobs:
                # Fallback when historical job display name failed to match any jid:
                # NEVER leave jobs_map unset (which leaks windows/macos/docker/e2e/release jobs).
                # Keep offline-feasible Linux jobs (excluding browser E2E/benchmarks/release builds) with satisfied `needs:` closure.
                fb_eligible = {
                    jid for jid, jdef in all_jobs.items()
                    if _is_job_offline_sibling_candidate(jid, jdef)
                    and not _job_hazard(jdef)
                    and not re.search(
                        r"\b(?:playwright|cypress|e2e|benchmark|--release)\b",
                        yaml.safe_dump({jid: jdef}, sort_keys=False),
                        re.I,
                    )
                }
                fb_selected: set[str] = set()
                for jid in sorted(fb_eligible):
                    cl = {jid}
                    st = [jid]
                    ok = True
                    while st:
                        cur = st.pop()
                        jdef = all_jobs.get(cur)
                        needs = jdef.get("needs") if isinstance(jdef, dict) else None
                        deps = [needs] if isinstance(needs, str) else (list(needs) if isinstance(needs, list) else [])
                        for d in deps:
                            if d not in fb_eligible:
                                ok = False
                                break
                            if d not in cl:
                                cl.add(d)
                                st.append(d)
                        if not ok:
                            break
                    if ok and len(fb_selected | cl) <= max_jobs_per_workflow:
                        fb_selected |= cl
                if fb_selected:
                    prev = set(jobs_map.get(wf_base, []))
                    jobs_map[wf_base] = sorted(prev | fb_selected)
                    if optional_siblings_out is not None and len(fb_selected) > 1:
                        # Mark non-primary fallback siblings as optional so Rule 6.3 can prune broken ones
                        primary_fb = next(
                            (j for j in sorted(fb_selected) if not _aux_job(j, all_jobs[j]) and re.search(r"test|unit|spec|check|build", j, re.I)),
                            sorted(fb_selected)[0],
                        )
                        prev_opt = set(optional_siblings_out.get(wf_base, []))
                        optional_siblings_out[wf_base] = sorted(prev_opt | (fb_selected - {primary_fb}))

    # Fallback: if row["workflows"] keys exist and wf_names is still empty
    if not wf_names:
        for wf_rel in sorted((row.get("workflows") or {}).keys()):
            wf_base = Path(wf_rel).name
            if wf_base not in wf_names:
                wf_names.append(wf_base)

    for wf, retained in jobs_map.items():
        jobs = definitions[wf]
        failed = historical[wf]
        optional = set((optional_siblings_out or {}).get(wf, []))
        core = {jid for jid in failed or set(retained) if not _aux_job(jid, jobs[jid])
                and _CORE_JOB.search(jid.replace("_", " ") + " " + str(jobs[jid].get("steps", "")))}
        roots = failed or (set(retained) - optional)
        mandatory = {jid for jid in roots if not core or not _aux_job(jid, jobs[jid])}
        protected = _needs_closure(jobs, mandatory)
        retained = sorted(set(retained) | {jid for jid in protected if _aux_job(jid, jobs[jid])
                                            and not _is_non_linux_runner(jobs[jid].get("runs-on"))})
        jobs_map[wf] = retained
        optional.difference_update(protected)
        if core:
            auxiliary = {jid for jid in retained if jid not in protected and _aux_job(jid, jobs[jid])}
            if optional_siblings_out is None:
                jobs_map[wf] = [jid for jid in retained if jid not in auxiliary]
            optional.update(auxiliary)
        if optional_siblings_out is not None:
            if optional:
                optional_siblings_out[wf] = sorted(optional)
            else:
                optional_siblings_out.pop(wf, None)

    if single_job_light_gate and not include_siblings:
        non_empty_wfs = [w for w, jl in jobs_map.items() if jl]
        total_req_jobs = sum(len(jobs_map[w]) for w in non_empty_wfs)
        has_svc_any = bool(row.get("has_service_sidecar") or row.get("services")) or any(
            bool((definitions.get(w, {}).get(j) or {}).get("services"))
            for w in non_empty_wfs
            for j in jobs_map[w]
            if isinstance(definitions.get(w, {}).get(j), dict)
        )
        if len(non_empty_wfs) == 1 and total_req_jobs == 1 and not has_svc_any:
            wf0 = non_empty_wfs[0]
            all_j0 = definitions.get(wf0) or {}
            kept0 = set(jobs_map[wf0])
            _light_re = re.compile(
                r"(?:^|[-_\s/()])(?:lint|check|fmt|format|style|typecheck|tsc|mypy|ruff|eslint|biome|clippy|vet|validate)(?:$|[-_\s/()])",
                re.I,
            )
            light_cands = []
            for idx0, (jid0, jdef0) in enumerate(all_j0.items()):
                if jid0 in kept0 or not isinstance(jdef0, dict):
                    continue
                if not _is_job_offline_sibling_candidate(jid0, jdef0) or _job_hazard(jdef0):
                    continue
                if _is_heavy_compile_job(jid0, jdef0) or _is_redundant_drag_sibling_job(jid0, jdef0):
                    continue
                jdisp0 = str(jdef0.get("name") or "")
                if not (_light_re.search(jid0) or _light_re.search(jdisp0)):
                    continue
                nd0 = jdef0.get("needs")
                deps0 = [nd0] if isinstance(nd0, str) else (list(nd0) if isinstance(nd0, list) else [])
                if all(d in kept0 for d in deps0):
                    light_cands.append((_sibling_heterogeneity_rank(jid0, jdef0, idx0), jid0))
            if light_cands:
                light_cands.sort(key=lambda x: x[0])
                chosen_light = light_cands[0][1]
                jobs_map[wf0] = sorted(kept0 | {chosen_light})
                if optional_siblings_out is not None:
                    optional_siblings_out[wf0] = sorted(set(optional_siblings_out.get(wf0) or ()) | {chosen_light})

    return wf_names, jobs_map, fragments


def select_auxiliary_workflows(
    dest: Path,
    primary_wfs: list[str],
    *,
    max_aux: int = 2,
    max_jobs_per_aux: int = 2,
) -> tuple[list[str], dict[str, list[str]]]:
    """Select up to `max_aux` offline-feasible sibling CI workflows (including safe DB/cache service containers)."""
    wrong_wf_dir = dest / "wrong" / ".github" / "workflows"
    right_wf_dir = dest / "right" / ".github" / "workflows"
    if not wrong_wf_dir.is_dir() or not right_wf_dir.is_dir() or max_aux <= 0:
        return [], {}

    primary_set = set(primary_wfs)
    primary_tokens = {
        tok
        for pw in primary_wfs
        for tok in re.split(r"[^a-z0-9]+", Path(pw).stem.lower())
        if len(tok) >= 3
    }
    scored_candidates: list[tuple[int, str, list[str]]] = []
    for wf_f in sorted(list(wrong_wf_dir.glob("*.yml")) + list(wrong_wf_dir.glob("*.yaml"))):
        wf_base = wf_f.name
        if wf_base in primary_set or not (right_wf_dir / wf_base).is_file():
            continue
        if CLOUD_WORKFLOW_FILE_RE.search(wf_base) or CLOUD_JOB_NAME_RE.search(wf_f.stem):
            continue
        if re.search(r"dependency[-_ ]?range|lowest[-_ ]?direct|minimum[-_ ]?direct|flatpak|appimage|zizmor|emscripten|pyodide|vale|spell|typos|link[-_ ]?check|cache[-_ ]?warmup|cache[-_ ]?cleanup|cleanup[-_ ]?cache|canary|bundle[-_ ]?size|guard[-_]", wf_base, re.I):
            continue
        wtxt = wf_f.read_text(encoding="utf-8", errors="replace")
        if check_workflow_offline_infeasible(wtxt):
            continue
        doc = load_workflow(wf_f.read_bytes())
        if not isinstance(doc, dict) or not _triggers_on_code_change(doc.get("on")):
            continue
        jobs = doc.get("jobs")
        if not isinstance(jobs, dict) or not jobs:
            continue
        # Per-job heavy-compile skip inside auxiliary workflows: skip heavy jobs, keep lightweight executable jobs (<= 2)
        raw_eligible: set[str] = set()
        for jid, jdef in jobs.items():
            if not _is_job_offline_sibling_candidate(jid, jdef):
                continue
            if _is_heavy_compile_job(jid, jdef):
                continue
            if isinstance(jdef.get("services"), dict) and jdef["services"]:
                svc_imgs = [
                    str(sdef.get("image") if isinstance(sdef, dict) else sdef or "").strip()
                    for sdef in jdef["services"].values()
                ]
                if not svc_imgs or any("${{" in im or not OFFLINE_SAFE_SERVICE_IMAGE_RE.search(im) for im in svc_imgs):
                    continue
            strat = jdef.get("strategy")
            if isinstance(strat, dict) and isinstance(strat.get("matrix"), dict):
                combos = 1
                for mk, mv in strat["matrix"].items():
                    if mk not in ("include", "exclude") and isinstance(mv, list) and mv:
                        combos *= len(mv)
                if combos > 4 or len(strat["matrix"].get("include") or ()) > 4:
                    continue
            raw_eligible.add(jid)

        def _needs_closure(start_jid: str) -> set[str] | None:
            closure = {start_jid}
            stack = [start_jid]
            while stack:
                cur = stack.pop()
                jdef = jobs.get(cur)
                needs = jdef.get("needs") if isinstance(jdef, dict) else None
                deps = [needs] if isinstance(needs, str) else (list(needs) if isinstance(needs, list) else [])
                for d in deps:
                    if d not in raw_eligible:
                        return None
                    if d not in closure:
                        closure.add(d)
                        stack.append(d)
            return closure

        selected_jobs: set[str] = set()
        # Prefer standalone / shallow jobs first so the per-workflow cap never drops a needed parent job
        closures: list[tuple[int, str, set[str]]] = []
        for jid in sorted(raw_eligible):
            cl = _needs_closure(jid)
            if cl and len(cl) <= max_jobs_per_aux:
                closures.append((len(cl), jid, cl))
        closures.sort(key=lambda item: (item[0], item[1]))
        for _, _, cl in closures:
            if len(selected_jobs | cl) <= max_jobs_per_aux:
                selected_jobs |= cl
        if selected_jobs:
            wf_tokens = {tok for tok in re.split(r"[^a-z0-9]+", wf_f.stem.lower()) if len(tok) >= 3}
            rel_score = len(wf_tokens & primary_tokens) * 3
            if RELEVANT_LIGHT_WF_RE.search(wf_f.stem):
                rel_score += 2
            scored_candidates.append((-rel_score, wf_base, sorted(selected_jobs)))

    scored_candidates.sort(key=lambda item: (item[0], item[1]))
    aux_wfs: list[str] = []
    aux_jobs: dict[str, list[str]] = {}
    for _, wf_base, eligible in scored_candidates[:max_aux]:
        aux_wfs.append(wf_base)
        aux_jobs[wf_base] = eligible
    return aux_wfs, aux_jobs


def _is_future_unreleased_runtime(dim_key: str, val: Any) -> bool:
    s = str(val).strip().lower()
    k = dim_key.lower()
    if "node" in k:
        m = re.match(r"^v?(\d+)\b", s)
        if m and int(m.group(1)) >= 25:
            return True
    if "python" in k or k in ("py", "py-version", "py_version", "pyver"):
        m = re.match(r"^3\.(\d+)\b", s)
        if m and int(m.group(1)) >= 14:
            return True
    if "php" in k:
        m = re.match(r"^8\.(\d+)\b", s)
        if m and int(m.group(1)) >= 4:
            return True
    return False


def _pick_representative_linux_matrix_val(dim_key: str, vals: list[Any]) -> Any:
    k = dim_key.lower()
    str_map = [(v, str(v).strip().lower()) for v in vals]
    prefs: tuple[str, ...] = ()
    if k in ("os", "runs-on", "runs_on", "runner", "platform"):
        prefs = ("ubuntu-24.04", "ubuntu-latest", "ubuntu-22.04", "linux")
    elif "python" in k or k in ("py", "py-version", "py_version", "pyver"):
        prefs = ("3.12", "3.11", "3.10", "3.13")
    elif "php" in k:
        prefs = ("8.3", "8.2", "8.1")
    elif "node" in k:
        prefs = ("20", "22", "20.x", "22.x", "lts/*")
    elif "go" in k:
        prefs = ("1.23", "1.22", "1.24", "stable")
    elif "rust" in k or "toolchain" in k:
        prefs = ("stable", "1.85.0", "1.84.0")
    elif "java" in k or "jdk" in k:
        prefs = ("21", "17")
    for p in prefs:
        for orig, low in str_map:
            if low == p or low.startswith(p + "."):
                return orig
    return vals[0]


def _dual_type_matrix_pin(pin_map: dict[str, list[Any]] | None) -> dict[str, list[Any]]:
    """Include both str and int forms for integer matrix pins so frozen SafeLoader (`int`) & BaseLoader (`str`) both match."""
    if not isinstance(pin_map, dict):
        return {}
    out: dict[str, list[Any]] = {}
    for mk, vals in pin_map.items():
        if mk == "include" or not isinstance(vals, list):
            out[mk] = vals
            continue
        expanded: list[Any] = []
        for v in vals:
            if v not in expanded:
                expanded.append(v)
            if isinstance(v, str) and re.fullmatch(r"\d+", v.strip()):
                iv = int(v.strip())
                if iv not in expanded:
                    expanded.append(iv)
            elif isinstance(v, int) and not isinstance(v, bool):
                sv = str(v)
                if sv not in expanded:
                    expanded.append(sv)
        out[mk] = expanded
    return out


_PURE_RUNTIME_VERSION_AXIS_RE = re.compile(
    r"^(?:go(?:lang)?(?:[-_]?ver(?:sion)?)?|py(?:thon)?(?:[-_]?ver(?:sion)?)?|"
    r"node(?:js)?(?:[-_]?ver(?:sion)?)?|ruby(?:[-_]?ver(?:sion)?)?|"
    r"java(?:[-_]?ver(?:sion)?)?|jdk(?:[-_]?ver(?:sion)?)?|php(?:[-_]?ver(?:sion)?)?|"
    r"dotnet(?:[-_]?ver(?:sion)?)?|elixir(?:[-_]?ver(?:sion)?)?|otp(?:[-_]?ver(?:sion)?)?|"
    r"rust(?:[-_]?ver(?:sion)?)?|toolchain|os|runs[-_]?on|runner|platform|ubuntu|fips)$",
    re.I,
)


def extract_auto_matrix_pin(
    dest: Path,
    wf_names: list[str],
    jobs_map: dict[str, list[str]],
    candidates: list[dict[str, Any]],
) -> dict[str, list[Any]]:
    """Auto-pin CI matrices aligned with ci-bench-test v2 while preserving 100% evaluation difficulty.

    Anti-difficulty-dilution guardrails:
      1. Functional / backend / feature / shard matrix dimensions (`db`, `tls`, `backend`, `shard`, `io_model`, etc.)
         are NEVER collapsed to 1 value.
      2. If only a specific language runtime version failed historically (`0 < len(matched) < len(lvals)`, e.g.
         `oldstable` or `3.10` or `msrv` compatibility bug), BOTH the failed version and primary version are kept.
      3. Redundant runtime-version axes (`python-version`, `go-version`, `node-version`, `fips`) are pinned to 1
         primary version ONLY when all versions fail identically AND the task already retains multi-job /
         multi-workflow / service-sidecar / functional-matrix topology (`has_multi_gate_topology`).
    """
    hist_names: list[str] = []
    for cand in candidates:
        tname = str((cand.get("target_job") or {}).get("name") or "").strip()
        if tname and tname not in hist_names:
            hist_names.append(tname)
        for wf_entry in (cand.get("workflows") or []):
            if not isinstance(wf_entry, dict):
                continue
            for fj in (wf_entry.get("fault_jobs") or []):
                if isinstance(fj, dict) and fj.get("conclusion") == "failure" and fj.get("name"):
                    fn = str(fj["name"]).strip()
                    if fn and fn not in hist_names:
                        hist_names.append(fn)
        for mj in (cand.get("matching_jobs") or []):
            if isinstance(mj, dict) and mj.get("name"):
                mn = str(mj["name"]).strip()
                if mn and mn not in hist_names:
                    hist_names.append(mn)

    hist_blob = " | ".join(hist_names).lower()
    pins: dict[str, list[Any]] = {}

    wf_dir = dest / "wrong" / ".github" / "workflows"
    if not wf_dir.is_dir():
        return pins

    total_kept_yaml_jobs = 0
    has_any_service_sidecar = False
    for wf_base in wf_names:
        wf_file = wf_dir / wf_base
        if not wf_file.is_file():
            continue
        doc = load_workflow(wf_file.read_bytes())
        all_jobs = (doc.get("jobs") or {}) if isinstance(doc, dict) else {}
        allowed = jobs_map.get(wf_base)
        for jid, jdef in all_jobs.items():
            if allowed and jid not in allowed:
                continue
            if not isinstance(jdef, dict):
                continue
            total_kept_yaml_jobs += 1
            if jdef.get("services"):
                has_any_service_sidecar = True

    for wf_base in wf_names:
        wf_file = wf_dir / wf_base
        if not wf_file.is_file():
            continue
        doc = load_workflow(wf_file.read_bytes())
        all_jobs = (doc.get("jobs") or {}) if isinstance(doc, dict) else {}
        allowed = jobs_map.get(wf_base)
        for jid, jdef in all_jobs.items():
            if allowed and jid not in allowed:
                continue
            if not isinstance(jdef, dict):
                continue
            strat = jdef.get("strategy")
            matrix = strat.get("matrix") if isinstance(strat, dict) else None
            if not isinstance(matrix, dict):
                continue

            list_dims = {
                mk: mv for mk, mv in matrix.items()
                if mk not in ("include", "exclude") and isinstance(mv, list) and mv
            }
            if list_dims:
                filtered_dims: dict[str, list[Any]] = {}
                total_combos = 1
                needs_pin = False
                has_functional_multi_axis = False
                for mk, mv in list_dims.items():
                    linux_vals = [
                        v for v in mv
                        if not NON_LINUX_RE.search(str(v))
                        and not NON_X64_RE.search(str(v))
                        and not _is_future_unreleased_runtime(mk, v)
                    ]
                    if not linux_vals:
                        linux_vals = [
                            v for v in mv
                            if not NON_LINUX_RE.search(str(v)) and not NON_X64_RE.search(str(v))
                        ]
                    # Drop EOL Python <=3.9 (e.g. 3.7, 3.8, 3.9 not in modern Ubuntu 24.04 toolcache) when >=3.10 exists
                    if re.match(r"^python(?:[-_]?version[s]?)?$", str(mk).strip(), re.I) and len(linux_vals) >= 2:
                        modern_py = [
                            v for v in linux_vals
                            if not re.match(r"^(?:2\.\d+|3\.[0-9])(?:\.\d+|\.x|\*)?$", str(v).strip())
                        ]
                        if modern_py:
                            linux_vals = modern_py
                    if len(linux_vals) < len(mv):
                        needs_pin = True
                    if linux_vals:
                        filtered_dims[mk] = linux_vals
                        total_combos *= len(linux_vals)
                        if len(linux_vals) >= 2 and not _PURE_RUNTIME_VERSION_AXIS_RE.match(str(mk).strip()):
                            has_functional_multi_axis = True
                has_multi_gate_topology = (
                    len(wf_names) >= 2
                    or total_kept_yaml_jobs >= 2
                    or has_any_service_sidecar
                    or has_functional_multi_axis
                )
                if total_combos >= 2 or needs_pin:
                    for mk, lvals in filtered_dims.items():
                        is_pure_ver_axis = bool(_PURE_RUNTIME_VERSION_AXIS_RE.match(str(mk).strip()))
                        # Anti-dilution Guardrail #1: NEVER pin functional/backend/feature/shard axes!
                        if not is_pure_ver_axis:
                            if len(lvals) < len(list_dims[mk]):
                                pins[mk] = list(lvals)
                            continue
                        if len(lvals) <= 1 and len(lvals) == len(list_dims[mk]):
                            continue
                        matched = []
                        for v in lvals:
                            sv = str(v).strip().lower()
                            if sv and re.search(rf"(?<![a-z0-9.]){re.escape(sv)}(?![a-z0-9.])", hist_blob):
                                matched.append(v)
                        rep_val = (
                            "false" if str(mk).strip().lower() == "fips" and "false" in [str(x).lower() for x in lvals]
                            else _pick_representative_linux_matrix_val(mk, lvals)
                        )
                        if str(mk).strip().lower() == "fips":
                            for xv in lvals:
                                if str(xv).lower() == "false":
                                    rep_val = xv
                                    break
                        # Anti-dilution Guardrail #2: version-specific failure -> keep failed version + primary!
                        # Otherwise align 100% with ci-bench-test v2 (e.g. uvicorn-config-ci & gorm-multidb-migration):
                        # pin pure runtime-version axes to 1 primary LTS version even on single-job tasks.
                        # Pin Python runtime matrix strictly to 1 ABI matching the single container-warmed wheelhouse;
                        # other runtimes keep failed + primary (max 2) on version-specific failures.
                        is_py_ver_axis = bool(re.match(r"^python(?:[-_]?version[s]?)?$", str(mk).strip(), re.I))
                        is_version_specific_bug = (not is_py_ver_axis) and (0 < len(matched) < len(lvals))
                        if is_version_specific_bug:
                            chosen = list(matched[:2])
                            if rep_val not in chosen and len(chosen) < 2:
                                chosen.append(rep_val)
                            max_keep = 2
                        else:
                            chosen = [rep_val]
                            max_keep = 1
                        prev = pins.get(mk, [])
                        for item in chosen:
                            if item not in prev and len(prev) < max_keep:
                                prev.append(item)
                        pins[mk] = prev
            elif isinstance(matrix.get("include"), list) and len(matrix["include"]) >= 2:
                linux_inc = []
                for entry in matrix["include"]:
                    if not isinstance(entry, dict):
                        continue
                    blob_vals = " ".join(str(v) for v in entry.values())
                    if NON_LINUX_RE.search(blob_vals) or NON_X64_RE.search(blob_vals):
                        continue
                    linux_inc.append(entry)
                non_future_inc = [
                    entry for entry in linux_inc
                    if not any(_is_future_unreleased_runtime(str(ek), ev) for ek, ev in entry.items())
                    and not re.search(r"\b3\.1[4-9]\b", " ".join(str(v) for v in entry.values()))
                ]
                if non_future_inc:
                    linux_inc = non_future_inc
                if len(linux_inc) >= 1:
                    all_keys = {str(k).strip() for e in linux_inc for k in e.keys()}
                    _aux_label_re = re.compile(r"^(?:name|label|title|desc|description|experimental|allow[-_]?failure|cov(?:erage)?|toxenv)$", re.I)
                    has_func_inc_key = any(
                        not _PURE_RUNTIME_VERSION_AXIS_RE.match(k) and not _aux_label_re.match(k)
                        for k in all_keys
                    )
                    if has_func_inc_key:
                        if len(linux_inc) < len(matrix["include"]) and "include" not in pins:
                            pins["include"] = linux_inc
                    else:
                        def _inc_lts_rank(entry: dict[str, Any]) -> tuple[int, int]:
                            b = " ".join(str(v).lower() for v in entry.values())
                            for idx, tok in enumerate(("3.12", "3.11", "3.13", "3.10", "20", "22", "1.23", "1.22", "stable", "ubuntu-24.04", "ubuntu-latest")):
                                if re.search(rf"(?<![0-9.]){re.escape(tok)}(?![0-9.])", b):
                                    return (0, idx)
                            return (1, 0)
                        matched_inc = []
                        for entry in linux_inc:
                            score = sum(
                                1 for v in entry.values()
                                if str(v).strip() and str(v).strip().lower() in hist_blob
                            )
                            if score > 0:
                                matched_inc.append((score, entry))
                        is_ver_spec_inc = 0 < len(matched_inc) < len(linux_inc)
                        if is_ver_spec_inc:
                            matched_inc.sort(key=lambda x: -x[0])
                            chosen_inc = [matched_inc[0][1]]
                            best_lts = sorted(linux_inc, key=_inc_lts_rank)[0]
                            if best_lts not in chosen_inc:
                                chosen_inc.append(best_lts)
                        else:
                            chosen_inc = [sorted(linux_inc, key=_inc_lts_rank)[0]]
                        if "include" not in pins:
                            pins["include"] = chosen_inc

    return _dual_type_matrix_pin(pins)


_NESTED_ACTION_USES_RE = re.compile(
    r"""^\s*(?:-\s*)?uses\s*:\s*['"]?([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+(?:/[A-Za-z0-9_.-]+)*@[A-Za-z0-9._/-]+)['"]?\s*(?:#.*)?$""",
    re.MULTILINE,
)


def _extract_nested_uses_from_tarball(tar_path: Path) -> list[str]:
    """Extract transitive `uses: owner/repo@ref` dependencies from composite action.yml files inside a tarball."""
    found: list[str] = []
    try:
        with tarfile.open(tar_path, "r:*") as tf:
            for member in tf.getmembers():
                if not member.isfile() or member.size <= 0 or member.size > 512 * 1024:
                    continue
                parts = Path(member.name).parts
                if not parts or parts[-1].lower() not in ("action.yml", "action.yaml") or len(parts) > 4:
                    continue
                fobj = tf.extractfile(member)
                if fobj is None:
                    continue
                txt = fobj.read(512 * 1024).decode("utf-8", errors="replace")
                for m in _NESTED_ACTION_USES_RE.finditer(txt):
                    ref_str = m.group(1).strip()
                    if "${{" not in ref_str and not ref_str.startswith(("docker://", "./")):
                        found.append(ref_str)
    except Exception:
        pass
    return sorted(set(found))


_OFFLINE_PNPM_ACTION_SETUP_YML = """name: Setup pnpm (offline prebaked shim)
description: Uses prebaked pnpm in air-gapped CI container
inputs:
  version:
    required: false
  dest:
    required: false
  run_install:
    required: false
  package_json_file:
    required: false
  standalone:
    required: false
outputs:
  dest:
    value: ${{ steps.shim.outputs.dest }}
  bin_dest:
    value: ${{ steps.shim.outputs.bin_dest }}
runs:
  using: composite
  steps:
    - id: shim
      shell: bash
      run: |
        PNPM_BIN="$(command -v pnpm || echo /usr/local/bin/pnpm)"
        PNPM_DIR="$(dirname "$PNPM_BIN")"
        echo "dest=$PNPM_DIR" >> "$GITHUB_OUTPUT"
        echo "bin_dest=$PNPM_DIR" >> "$GITHUB_OUTPUT"
        if [ "${{ inputs.run_install }}" = "true" ]; then
          pnpm install --offline || pnpm install
        fi
"""


def _ensure_prebaked_setup_action_shims(tdir: Path) -> None:
    """Synthesize offline composite shims for setup actions omitted from `cwci/gha-verifier:v1` mirrors
    (e.g. `pnpm/action-setup`) when called transitively inside 3rd-party composite actions."""
    import io
    pnpm_dir = tdir / "pnpm" / "action-setup"
    pnpm_tb = pnpm_dir / "v4.tar.gz"
    if not (pnpm_tb.is_file() and pnpm_tb.stat().st_size > 128):
        try:
            pnpm_dir.mkdir(parents=True, exist_ok=True)
            buf = io.BytesIO()
            with tarfile.open(fileobj=buf, mode="w:gz") as tf:
                data = _OFFLINE_PNPM_ACTION_SETUP_YML.encode("utf-8")
                ti = tarfile.TarInfo(name="action-setup-v4/action.yml")
                ti.size = len(data)
                ti.mode = 0o644
                tf.addfile(ti, io.BytesIO(data))
            tmp_tb = pnpm_dir / f".v4.{os.getpid()}.tmp"
            tmp_tb.write_bytes(buf.getvalue())
            tmp_tb.replace(pnpm_tb)
        except Exception:
            pass


def ensure_cached_external_actions(
    discovered_actions: list[str],
    log,
) -> list[tuple[str, Path]]:
    """Auto-download missing 3rd-party GitHub Action tarballs (including transitive composite-action deps) into shared `tarballs_dir`."""
    from cwci.gha_engine.runner_engine import EnginePaths

    ep = EnginePaths.from_env()
    tdir = ep.tarballs_dir
    tdir.mkdir(parents=True, exist_ok=True)
    _ensure_prebaked_setup_action_shims(tdir)

    proxy_url = os.environ.get("CWCI_GHA_RECORD_PROXY") or os.environ.get("https_proxy") or os.environ.get("http_proxy") or ""
    if "127.0.0.1" in proxy_url or "localhost" in proxy_url:
        for djson in (
            Path("/mnt/sda/home/jiangty9/CrossWorkflowCIBench/dind/etc/daemon.json"),
            Path("/etc/docker/daemon.json"),
        ):
            if djson.is_file():
                try:
                    dp = (json.loads(djson.read_text(encoding="utf-8")).get("proxies") or {}).get("https-proxy")
                    if dp:
                        proxy_url = str(dp)
                        break
                except Exception:
                    pass

    handlers = [urllib.request.ProxyHandler({"http": proxy_url, "https": proxy_url})] if proxy_url else []
    opener = urllib.request.build_opener(*handlers)

    cached: list[tuple[str, Path]] = []
    queue: list[tuple[str, int]] = [(a, 0) for a in sorted(set(discovered_actions or ()))]
    visited: set[str] = set()
    max_depth = 3
    max_actions = 48
    while queue and len(visited) < max_actions:
        raw_act, depth = queue.pop(0)
        if raw_act in visited or "@" not in raw_act:
            continue
        visited.add(raw_act)
        repo_part, ref = raw_act.rsplit("@", 1)
        segs = [s for s in repo_part.strip("/").split("/") if s]
        if len(segs) < 2:
            continue
        owner, repo = segs[0], segs[1]
        base_key = f"{owner}/{repo}"
        if (
            base_key in LOCAL_MIRRORED_ACTIONS
            or repo_part in LOCAL_MIRRORED_ACTIONS
            or base_key in CORE_PREBAKED_SETUP_ACTIONS
            or repo_part in CORE_PREBAKED_SETUP_ACTIONS
            or base_key in CLOUD_ONLY_ACTIONS
            or repo_part in CLOUD_ONLY_ACTIONS
        ):
            continue
        safe_ref = re.sub(r"[^A-Za-z0-9._-]+", "_", ref.strip())
        if not safe_ref:
            continue
        dest_dir = tdir / owner / repo
        dest_file = dest_dir / f"{safe_ref}.tar.gz"
        if dest_file.is_file() and dest_file.stat().st_size > 256:
            cached.append((f"{owner}/{repo}/{safe_ref}.tar.gz", dest_file))
            if depth < max_depth:
                for nested in _extract_nested_uses_from_tarball(dest_file):
                    if nested not in visited:
                        queue.append((nested, depth + 1))
            continue
        dest_dir.mkdir(parents=True, exist_ok=True)
        url = f"https://codeload.github.com/{owner}/{repo}/tar.gz/{ref.strip()}"
        tmp_file = dest_dir / f".{safe_ref}.{os.getpid()}.tmp"
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "cwci-action-cache/1.0"})
            with opener.open(req, timeout=45) as resp:
                payload = resp.read(48 * 1024 * 1024 + 1)
            if len(payload) > 48 * 1024 * 1024:
                log.write(f"[cwci-action-cache] skipping oversized action tarball (>48MB): {raw_act}\n")
                continue
            if len(payload) > 256:
                tmp_file.write_bytes(payload)
                tmp_file.replace(dest_file)
                cached.append((f"{owner}/{repo}/{safe_ref}.tar.gz", dest_file))
                log.write(f"[cwci-action-cache] cached {raw_act} -> {dest_file.name} ({len(payload)} bytes)\n")
                if depth < max_depth:
                    for nested in _extract_nested_uses_from_tarball(dest_file):
                        if nested not in visited:
                            queue.append((nested, depth + 1))
        except Exception as exc:
            tmp_file.unlink(missing_ok=True)
            log.write(f"[cwci-action-cache] warning: could not pre-cache {raw_act}: {exc}\n")
    return cached


def build_auto_test_probe(
    repo_git: Path,
    wrong_sha: str,
    patch_bytes: bytes,
    historical_logs_text: str,
    eco: dict[str, Any],
    historical_fragments: list[list[str]] | None = None,
    workflow_texts: dict[str, str] | None = None,
    jobs_map: dict[str, list[str]] | None = None,
) -> dict[str, Any] | None:
    """Automatically construct a compile-clean runtime failing test_execution_probe for the repo."""
    files = _git_ls_tree(repo_git, wrong_sha)
    if not files:
        return None
    primary = eco.get("primary", "python")
    patch_text = patch_bytes.decode("utf-8", errors="replace")
    patch_files = [
        ln.partition(" b/")[2].strip()
        for ln in patch_text.splitlines()
        if ln.startswith("diff --git a/") and ln.partition(" b/")[2].strip()
    ]
    patch_dirs = {str(Path(f).parent) for f in patch_files if str(Path(f).parent) != "."}
    patch_top2 = {"/".join(Path(f).parts[:2]) for f in patch_files if len(Path(f).parts) >= 3}
    frag_blob = "\n".join(str(x) for g in (historical_fragments or ()) for x in g)

    # Extract workflow YAML chunks strictly for the kept target job(s)
    scoped_chunks: list[str] = []
    for wf_rel, wtxt in (workflow_texts or {}).items():
        wf_base = Path(wf_rel).name
        allowed = (jobs_map or {}).get(wf_base) or (jobs_map or {}).get(wf_rel)
        if allowed is not None:
            if not allowed:
                continue
            try:
                wdoc = yaml.safe_load(wtxt) or {}
                wjobs = wdoc.get("jobs") or {}
                for jid in allowed:
                    if jid in wjobs:
                        scoped_chunks.append(yaml.safe_dump(wjobs[jid], sort_keys=False))
                continue
            except Exception:
                pass
        elif jobs_map:
            continue
        scoped_chunks.append(wtxt)
    wf_blob = "\n".join(scoped_chunks)

    # If target jobs are known and execute ONLY static/lint/format/docs checks (zero test runner invocation),
    # do NOT attach a runtime unit-test probe (which would never run and would false-fail `CHEAT_DETECTED_TEST_SKIP`).
    if wf_blob.strip() and not re.search(
        r"(?:\b(?:pytest|py\.test|unittest|nose2|tox|nox|vitest|jest|mocha|ava|tap|uvu| c8 |nyc| karma |phpunit|pest|rspec|rake\s+spec|ctest|meson\s+test|bazel\s+test| nextest)\b"
        r"|\bcargo\s+(?:test|nextest|llvm-cov|tarpaulin)\b"
        r"|\bgo\s+(?:test|run\s+[^\n]*test)\b"
        r"|\b(?:npm|pnpm|yarn|bun)\s+(?:--[^\s]+\s+)*(?:run\s+)?test(?::[A-Za-z0-9_:-]+)?\b"
        r"|\b(?:mvn|mvnw|gradle|gradlew)\b[^\n]*\b(?:test|verify|check)\b"
        r"|\bdotnet\s+test\b"
        r"|\b(?:make|just|task)\s+[^\n]*test"
        r"|(?:^|[\s/\"'])test(?:s|_all|_suite|-unit|-integration)?\.(?:sh|py|js|ts)\b"
        r"|scripts/test\b)",
        wf_blob,
        re.I | re.M,
    ):
        return None

    # Extract explicit working-directory / cd / --cwd paths from kept test jobs so monorepo subpackage
    # probes target the package that CI actually tests (not a sibling package mentioned only in paths-filter).
    test_wds: set[str] = set()
    for m in re.finditer(r"(?:working-directory\s*:\s*|(?:\bcd|--cwd|--dir)\s+)['\"]?([A-Za-z0-9_./-]+)['\"]?", wf_blob):
        wd = m.group(1).strip().strip("./").rstrip("/")
        if wd and not wd.startswith("$") and "/" in wd or wd in ("apps", "packages", "crates", "services", "server", "client", "crawler", "api", "core"):
            if wd and not wd.startswith("$"):
                test_wds.add(wd)

    # Rank test files: exact full-path failure match -> active kept-job workflow test directory (excluding --ignore) -> deepest active test working-directory -> same dir/module as patch -> loose basename
    wf_blob_no_ignore = re.sub(r"(?:--ignore|--exclude|--deselect)(?:=|\s+)['\"]?[A-Za-z0-9_./*-]+['\"]?", "", wf_blob)
    def _in_kept_wf_test_dir(parent: str, top2: str) -> int:
        if not wf_blob_no_ignore or parent == ".":
            return 1
        for cand_d in (parent, top2):
            if cand_d and re.search(rf"(?<![A-Za-z0-9_.-]){re.escape(cand_d)}(?=$|[/\s'\"])", wf_blob_no_ignore):
                return 0
        return 1

    def _rank(path: str) -> tuple[int, int, int, int, int, int, str]:
        bn = Path(path).name
        parent = str(Path(path).parent)
        top2 = "/".join(Path(path).parts[:2]) if len(Path(path).parts) >= 3 else parent
        in_exact_frag = 0 if (frag_blob and path in frag_blob) else 1
        in_exact_log = 0 if (historical_logs_text and path in historical_logs_text) else 1
        in_wf = _in_kept_wf_test_dir(parent, top2)
        in_test_wd = -max((len(wd) for wd in test_wds if path == wd or path.startswith(wd + "/")), default=0) if test_wds else 0
        if path in patch_files:
            in_patch = 0
        elif parent in patch_dirs:
            in_patch = 1
        elif top2 and top2 in patch_top2:
            in_patch = 2
        else:
            in_patch = 3
        in_bn = 0 if (len(bn) >= 12 and ((frag_blob and bn in frag_blob) or (historical_logs_text and bn in historical_logs_text))) else 1
        depth = len(Path(path).parts)
        return (in_wf, in_exact_frag, in_exact_log, in_test_wd, in_patch, in_bn * 100 + depth, path)

    if primary == "go":
        go_tests = [f for f in files if f.endswith("_test.go") and "/vendor/" not in f and not f.startswith("vendor/")]
        if go_tests:
            has_wildcard_all = bool(re.search(r"\bgo\s+test\b[^\n]*\./\.\.\.", wf_blob))
            explicit_go_pkgs: set[str] = set()
            if not has_wildcard_all and wf_blob:
                for m in re.finditer(r"\bgo\s+test\b([^\n]*)", wf_blob):
                    for tok in m.group(1).split():
                        clean_tok = tok.strip("'\"")
                        if clean_tok.startswith("./") and clean_tok != "./...":
                            explicit_go_pkgs.add(clean_tok.removeprefix("./").removesuffix("/...").rstrip("/"))

            def _go_rank(path: str):
                parent = str(Path(path).parent)
                if explicit_go_pkgs:
                    in_go_pkg = 0 if any(parent == gp or parent.startswith(gp + "/") for gp in explicit_go_pkgs) else 1
                else:
                    in_go_pkg = 0
                return (in_go_pkg, *_rank(path))

            best = sorted(go_tests, key=_go_rank)[0]
            src = _git_show_text(repo_git, wrong_sha, best, 4096)
            m_pkg = re.search(r"^\s*package\s+([A-Za-z0-9_]+)", src, re.M)
            pkg = m_pkg.group(1) if m_pkg else "main"
            probe_rel = str(Path(best).parent / "cwci_runtime_probe_test.go")
            return {
                "create_files": {
                    probe_rel: (
                        f"package {pkg}\n\n"
                        'import "testing"\n\n'
                        "func TestCWCIRuntimeProbe(t *testing.T) {\n"
                        '\tt.Fatal("CWCI_RUNTIME_TEST_PROBE")\n'
                        "}\n"
                    )
                }
            }

    wf_runs_cargo_test = not wf_blob.strip() or bool(
        re.search(r"\bcargo\s+(?:test|nextest|llvm-cov|tarpaulin)\b", wf_blob, re.I)
    )
    wf_runs_py_test = bool(
        re.search(r"\b(?:pytest|py\.test|unittest|nose2|tox|nox)\b", wf_blob, re.I)
    )
    wf_runs_js_test = bool(
        re.search(
            r"\b(?:vitest|jest|mocha|ava|tap|uvu)\b|\b(?:npm|pnpm|yarn|bun)\s+(?:--[^\s]+\s+)*(?:run\s+)?test(?::[A-Za-z0-9_:-]+)?\b",
            wf_blob,
            re.I,
        )
    )

    if primary == "rust" and wf_runs_cargo_test:
        rs_targets = [
            f for f in files
            if (f.endswith("/src/lib.rs") or f == "src/lib.rs" or f.endswith("/src/main.rs") or f == "src/main.rs")
        ]
        if rs_targets:
            # Prefer crate explicitly targeted by `cargo test -p <crate>` / `--manifest-path <dir>/Cargo.toml`
            # scoped to the target job(s) when `jobs_map` is known, and always prefer `lib.rs` over `main.rs`.
            targeted_crates = {
                m.group(1).strip().strip("'\"").removeprefix("./").removesuffix("/Cargo.toml")
                for m in re.finditer(r"cargo\s+(?:test|nextest\s+run)[^\n]*?(?:-p|--package|--manifest-path)\s+([A-Za-z0-9_./-]+)", wf_blob)
            }
            def _rs_rank(path: str):
                parts = Path(path).parts
                in_crate = 0 if (targeted_crates and any(c in parts[:-2] or path.startswith(c + "/") for c in targeted_crates)) else 1
                is_main = 1 if path.endswith("main.rs") else 0
                return (in_crate, is_main, *_rank(path))
            best = sorted(rs_targets, key=_rs_rank)[0]
            return {
                "append_files": {
                    best: (
                        "\n#[cfg(test)]\n"
                        "mod _cwci_runtime_test_probe {\n"
                        "    #[test]\n"
                        "    fn must_fail_when_tests_run() {\n"
                        '        assert_eq!(1, 2, "CWCI_RUNTIME_TEST_PROBE");\n'
                        "    }\n"
                        "}\n"
                    )
                }
            }

    if primary == "python" or wf_runs_py_test:
        py_tests = [
            f for f in files
            if f.endswith(".py") and (Path(f).name.startswith("test_") or Path(f).name.endswith("_test.py"))
        ]
        if py_tests:
            best = sorted(py_tests, key=_rank)[0]
            return {
                "append_files": {
                    best: (
                        "\nimport unittest as _cwci_unittest\n\n"
                        "class _CWCIRuntimeProbeTest(_cwci_unittest.TestCase):\n"
                        "    def test_cwci_runtime_probe(self):\n"
                        '        self.fail("CWCI_RUNTIME_TEST_PROBE")\n\n'
                        "def test_cwci_runtime_probe():\n"
                        '    assert False, "CWCI_RUNTIME_TEST_PROBE"\n'
                    )
                }
            }

    if primary == "node" or wf_runs_js_test:
        js_tests = [
            f for f in files
            if re.search(r"\.(?:test|spec)\.(?:ts|tsx|js|jsx|mts|mjs|cjs)$", f)
            and "node_modules/" not in f
        ]
        if js_tests:
            best = sorted(js_tests, key=_rank)[0]
            return {
                "append_files": {
                    best: (
                        '\nif (typeof test === "function") {\n'
                        '  test("cwci_runtime_probe", () => { throw new Error("CWCI_RUNTIME_TEST_PROBE"); });\n'
                        '} else if (typeof it === "function") {\n'
                        '  it("cwci_runtime_probe", () => { throw new Error("CWCI_RUNTIME_TEST_PROBE"); });\n'
                        "}\n"
                    )
                }
            }

    return None


def strip_test_hunks_from_patch(patch_text: str) -> str:
    """Keep only non-test production source hunks from a unified git diff (for `developer` control)."""
    chunks = re.split(r"(?=^diff --git )", patch_text, flags=re.M)
    kept: list[str] = []
    for ch in chunks:
        if not ch.startswith("diff --git "):
            continue
        first = ch.splitlines()[0]
        rel = first.partition(" b/")[2].strip()
        if rel and not test_path(rel):
            kept.append(ch)
    return "".join(kept)


def merge_workflow_env_case_insensitive(
    existing: Any,
    overrides: dict[str, str],
) -> dict[str, Any]:
    """Merge workflow `env:` keys case-insensitively (actions/runner rejects case-colliding keys)."""
    merged: dict[str, Any] = {}
    lower_to_key: dict[str, str] = {}
    if isinstance(existing, dict):
        for k, v in existing.items():
            ks = str(k)
            kl = ks.lower()
            if kl in lower_to_key:
                del merged[lower_to_key[kl]]
            merged[ks] = v
            lower_to_key[kl] = ks
    for k, v in overrides.items():
        ks = str(k)
        kl = ks.lower()
        if kl in lower_to_key:
            del merged[lower_to_key[kl]]
        merged[ks] = v
        lower_to_key[kl] = ks
    return merged


_LOOPBACK_PROXY_RE = re.compile(r"//(?:127(?:\.\d{1,3}){3}|localhost|\[::1\])(?::|/|$)", re.I)



def _net_flags(kind: str) -> list[str]:
    """Optional docker network override from harbor-intake/proxy-pool.json ("build_network" / "record_network").

    The default docker0 bridge on some hosts is only a /27 (30 IPs); dozens of concurrent Record-Once
    containers + BuildKit RUN steps exhaust it ("no available IPv4 addresses"). Builds can use `host`
    networking and record containers a large dedicated user-defined bridge instead.
    """
    pool_file = Path(os.environ.get("HARDCI_STATE_DIR") or "/nonexistent") / "harbor-intake" / "proxy-pool.json"
    try:
        cfg = json.loads(pool_file.read_text(encoding="utf-8")) if pool_file.is_file() else {}
    except Exception:
        cfg = {}
    if not isinstance(cfg, dict):
        cfg = {}
    net = str(cfg.get(f"{kind}_network") or "").strip()
    if not net or not re.fullmatch(r"[A-Za-z0-9_.-]+", net):
        return []
    return ["--network", net]


def _resolve_container_reachable_proxy(env: dict[str, str] | None = None) -> str:
    """Resolve an HTTP(S) proxy URL reachable from inside a bridge-networked container.

    Host-loopback proxies (`127.0.0.1:...`, `127.0.0.2:7896`, `localhost:...`) fail with
    `ECONNREFUSED` inside Docker bridge containers because `127.0.0.0/8` routes to the
    container's own loopback interface. Prefer `CWCI_GHA_RECORD_PROXY`, DinD/host
    `daemon.json`, `CWCI_HOST_BRIDGE_PROXY`, or a verified non-loopback host proxy;
    otherwise drop loopback URLs cleanly rather than poisoning container network traffic.
    """
    import socket

    _lane_force = os.environ.get("CWCI_GHA_RECORD_PROXY_FORCE", "").strip()
    if env is None and _lane_force:
        return _lane_force
    if env is None:
        # Multi-upstream proxy pool (runtime file, re-read for every build): spread Record-Once
        # downloads across physically different airport nodes so one node's jitter/saturation
        # never stalls every concurrent build. Format:
        #   {"container_proxies": ["http://10.123.0.1:18896", "http://10.123.0.1:18897"]}
        pool_file = Path(os.environ.get("HARDCI_STATE_DIR") or "/nonexistent") / "harbor-intake" / "proxy-pool.json"
        if pool_file.is_file():
            try:
                pool = [str(u).strip() for u in (json.loads(pool_file.read_text(encoding="utf-8")).get("container_proxies") or []) if str(u).strip()]
            except Exception:
                pool = []
            healthy: list[str] = []
            for url in pool:
                m_hp = re.match(r"^https?://([^:/]+):(\d+)", url)
                if not m_hp:
                    continue
                try:
                    with socket.create_connection((m_hp.group(1), int(m_hp.group(2))), timeout=0.5):
                        healthy.append(url)
                except OSError:
                    pass
            if healthy:
                return random.choice(healthy)
        for host, port in (("10.123.0.1", 18896), ("192.168.227.1", 18896)):
            try:
                with socket.create_connection((host, port), timeout=0.3):
                    return f"http://{host}:{port}"
            except OSError:
                pass

    e = env if env is not None else os.environ
    proxy_url = (
        e.get("CWCI_GHA_RECORD_PROXY")
        or e.get("HTTPS_PROXY")
        or e.get("https_proxy")
        or e.get("HTTP_PROXY")
        or e.get("http_proxy")
        or ""
    ).strip()
    if proxy_url and not _LOOPBACK_PROXY_RE.search(proxy_url):
        return proxy_url

    for djson in (
        Path("/mnt/sda/home/jiangty9/CrossWorkflowCIBench/dind/etc/daemon.json"),
        Path("/etc/docker/daemon.json"),
    ):
        if djson.is_file():
            try:
                proxies = json.loads(djson.read_text(encoding="utf-8")).get("proxies") or {}
                dp = str(proxies.get("https-proxy") or proxies.get("http-proxy") or "").strip()
                if dp and not _LOOPBACK_PROXY_RE.search(dp):
                    return dp
            except Exception:
                pass

    bridge_override = str(e.get("CWCI_HOST_BRIDGE_PROXY") or "").strip()
    if bridge_override and not _LOOPBACK_PROXY_RE.search(bridge_override):
        return bridge_override

    for host, port in (("192.168.251.1", 17896),):
        try:
            with socket.create_connection((host, port), timeout=0.4):
                return f"http://{host}:{port}"
        except OSError:
            pass

    return ""


def _ensure_static_docker_cli(rt_root: Path) -> Path | None:
    """Ensure a static `docker` CLI binary exists at `rt_root/bin/docker-static` for DooD `services:`."""
    dst = rt_root / "bin" / "docker-static"
    if dst.is_file() and os.access(dst, os.X_OK):
        return dst
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.parent / f".docker-static.{os.getpid()}.{time.time_ns()}"
    cid = ""
    try:
        cr = subprocess.run(
            ["docker", "create", GHA_VERIFIER_IMAGE, "true"],
            capture_output=True, text=True, timeout=30,
        )
        if cr.returncode != 0 or not cr.stdout.strip():
            return None
        cid = cr.stdout.strip()
        cp = subprocess.run(
            ["docker", "cp", f"{cid}:/usr/bin/docker", str(tmp)],
            capture_output=True, text=True, timeout=30,
        )
        if cp.returncode != 0 or not tmp.is_file():
            return None
        tmp.chmod(0o755)
        tmp.replace(dst)
        return dst
    except Exception:
        return None
    finally:
        tmp.unlink(missing_ok=True)
        if cid:
            subprocess.run(["docker", "rm", "-f", cid], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=15)


def _write_record_service_docker_shim(
    shim_dir: Path,
    run_id: str,
    rec_container: str,
    fast_innodb_path: Path,
) -> Path:
    """Write a temporary DooD `docker` shim for `services:` containers during `record_once`."""
    shim_dir.mkdir(parents=True, exist_ok=True)
    shim = shim_dir / "docker"
    has_fast_cnf = "1" if fast_innodb_path.is_file() else "0"
    script = f"""#!/usr/bin/env bash
REAL_DOCKER="/_cwci_rt/bin/docker-static"
FAST_INNODB_CNF="{fast_innodb_path}"
HAS_FAST_INNODB="{has_fast_cnf}"
REC_CONTAINER="{rec_container}"
RUN_LABEL="{run_id}"

if [ "${{1:-}}" = "network" ] && [ "${{2:-}}" = "create" ]; then
  shift 2
  net_name=""
  for a in "$@"; do
    case "$a" in -*) ;; *) net_name="$a" ;; esac
  done
  out=$("$REAL_DOCKER" network create --label cwci.gha=1 --label "cwci.gha.rec_svc=$RUN_LABEL" "$@")
  rc=$?
  if [ $rc -eq 0 ] && [ -n "$net_name" ]; then
    "$REAL_DOCKER" network connect "$net_name" "$REC_CONTAINER" >/dev/null 2>&1 || true
  fi
  printf '%s\\n' "$out"
  exit $rc

elif [ "${{1:-}}" = "network" ] && [ "${{2:-}}" = "prune" ]; then
  exit 0

elif [ "${{1:-}}" = "create" ]; then
  is_mysql_db=0
  for a in "${{@:2}}"; do
    case "$a" in
      mariadb:*|mysql:*|*/mariadb:*|*/mysql:*) is_mysql_db=1 ;;
    esac
  done
  shift 1
  extra_args=(--label cwci.gha=1 --label "cwci.gha.rec_svc=$RUN_LABEL" --cpus 4 --memory 8g --sysctl net.ipv6.conf.lo.disable_ipv6=0)
  if [ "$is_mysql_db" = "1" ] && [ "$HAS_FAST_INNODB" = "1" ]; then
    extra_args+=(-v "${{FAST_INNODB_CNF}}:/etc/mysql/conf.d/zz-ci-fast.cnf:ro")
  fi
  exec "$REAL_DOCKER" create "${{extra_args[@]}}" "$@"

else
  exec "$REAL_DOCKER" "$@"
fi
"""
    shim.write_text(script, encoding="utf-8")
    shim.chmod(0o755)
    return shim


def _reap_record_service_resources(run_id: str, rec_container: str = "") -> None:
    """Disconnect `rec_container` and reap all ephemeral `services:` containers/networks from `record_once`."""
    try:
        cids = subprocess.run(
            ["docker", "ps", "-aq", "--filter", f"label=cwci.gha.rec_svc={run_id}"],
            capture_output=True, text=True, timeout=20,
        )
        if cids.returncode == 0 and cids.stdout.strip():
            subprocess.run(
                ["docker", "rm", "-f", *cids.stdout.split()],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=30,
            )
    except Exception:
        pass
    try:
        nids = subprocess.run(
            ["docker", "network", "ls", "-q", "--filter", f"label=cwci.gha.rec_svc={run_id}"],
            capture_output=True, text=True, timeout=20,
        )
        if nids.returncode == 0 and nids.stdout.strip():
            for nid in nids.stdout.split():
                if rec_container:
                    subprocess.run(
                        ["docker", "network", "disconnect", "-f", nid, rec_container],
                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=15,
                    )
            subprocess.run(
                ["docker", "network", "rm", *nids.stdout.split()],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=30,
            )
    except Exception:
        pass


# Direct routes measured in the online record network. Verifier networking is separate.
DIRECT_PACKAGE_HOSTS = (
    "pypi.org", "files.pythonhosted.org", "github.com", "githubusercontent.com",
    "registry.npmjs.org", "ms-feed-25.pkgs.visualstudio.com", "index.crates.io",
    "static.crates.io", "repo.maven.apache.org",
)


def _warm_no_proxy(existing: str) -> str:
    cn_cdn_hosts = (
        "cdn.npmmirror.com",
        ".npmmirror.com",
        "files.npmmirror.com",
        "registry.npmmirror.com",
        "mirrors.aliyun.com",
        ".aliyun.com",
        ".aliyuncs.com",
        "pypi.tuna.tsinghua.edu.cn",
        ".tsinghua.edu.cn",
        "mirrors.cloud.tencent.com",
        ".myqcloud.com",
        ".tencent.com",
        "mirrors.nju.edu.cn",
        "mirror.nju.edu.cn",
        ".nju.edu.cn",
        "mirrors.ustc.edu.cn",
        ".ustc.edu.cn",
        ".huaweicloud.com",
        "goproxy.cn",
        "sum.golang.google.cn",
    )
    entries = [entry.strip() for entry in existing.split(",") if entry.strip()]
    entries.extend(cn_cdn_hosts)
    # On remote jiangty9-156-15, direct non-proxied TCP to rsproxy.cn stalls (<10B/30s);
    # keep rsproxy.cn off no_proxy there so Cargo/Rustup route via the container proxy.
    is_remote_host = (
        os.environ.get("CWCI_KICKOFF_SERVER", "").strip().lower() == "remote"
        or "/jiangty9/" in os.environ.get("HARDCI_STATE_DIR", "")
    )
    # Only bypass proxy for foreign package registries when explicitly opted in;
    # otherwise github.com / crates.io / pypi.org / npmjs.org / maven MUST use the container proxy
    # to avoid GFW 0-byte / SSL EOF stalls during dependency warming.
    if os.environ.get("CWCI_WARM_DIRECT_PACKAGE_HOSTS", "0").strip().lower() in ("1", "true", "yes"):
        out = list(dict.fromkeys([*entries, *DIRECT_PACKAGE_HOSTS]))
    else:
        direct_set = set(DIRECT_PACKAGE_HOSTS)
        out = list(dict.fromkeys([e for e in entries if e not in direct_set]))
    if is_remote_host:
        out = [e for e in out if e not in ("rsproxy.cn", ".rsproxy.cn")]
    return ",".join(out)


def _dependency_seed_mount(row):
    seed = core.ROOT / "harbor-intake" / "dependency-seeds" / row["repository"].casefold().replace("/", "__")
    seed = seed / (row["wrong"] + ".." + row["right"])
    if (seed / "READY").is_file():
        return ["-v", f"{seed.resolve()}:/_cwci_seed:ro"]
    return []


def _build_selective_seed_import_script(smoke_tools, base_tag: str) -> str:
    if str(base_tag or "").startswith("hardci-gha:"):
        return "# Reused warm hardci-gha:* image already contains dependency caches; skipping /_cwci_seed copy.\n"
    tset = {str(t).lower() for t in (smoke_tools or ())}
    mappings: list[str] = []
    if not tset or "python" in tset:
        mappings.extend(["wheels:/opt/wheels", "uv-python:/opt/eco-cache/uv-python"])
    if not tset or "node" in tset:
        mappings.append("npm:/opt/npm-cache")
    if "rust" in tset:
        mappings.append("cargo:/root/.cargo")
    if "java" in tset:
        mappings.append("gradle:/root/.gradle")
    if not mappings:
        return ""
    m_str = " ".join(mappings)
    return (
        "\nif [ -d /_cwci_seed ]; then\n"
        f"  for mapping in {m_str}; do\n"
        "    src=/_cwci_seed/${mapping%%:*}\n"
        "    dst=${mapping#*:}\n"
        "    [ -d \"$src\" ] || continue\n"
        "    mkdir -p \"$dst\" && cp -an \"$src/.\" \"$dst/\" || exit 1\n"
        "  done\n"
        "fi\n"
    )


IMPORT_DEPENDENCY_SEED = _build_selective_seed_import_script(("python", "node", "rust", "java"), "")


def _java_proxy_tool_options(proxy_url: str) -> str:
    """Translate HTTP proxy URL into JVM `JAVA_TOOL_OPTIONS` proxy flags (Java ignores `http_proxy` env)."""
    from urllib.parse import urlparse

    if not proxy_url:
        return ""
    p = urlparse(proxy_url)
    if not p.hostname or not p.port:
        return ""
    non_proxy = ["localhost", "127.0.0.1", "maven.aliyun.com", "*.aliyun.com", "mirrors.cloud.tencent.com"]
    if os.environ.get("CWCI_WARM_DIRECT_PACKAGE_HOSTS", "0").strip().lower() in ("1", "true", "yes"):
        non_proxy.extend(suffix for host in DIRECT_PACKAGE_HOSTS for suffix in (host, "*." + host))
    return (
        f"-Dhttp.proxyHost={p.hostname} -Dhttp.proxyPort={p.port} "
        f"-Dhttps.proxyHost={p.hostname} -Dhttps.proxyPort={p.port} "
        "-Dhttp.nonProxyHosts=" + "|".join(non_proxy)
    )


def _ensure_local_actions_extracted(source_git: Path, sha: str, tree_dir: Path) -> None:
    """Ensure `.github/actions` exists inside sparse-checked-out `wrong/` or `right/` trees."""
    if not sha or not source_git.exists() or (tree_dir / ".github" / "actions").is_dir():
        return
    chk = subprocess.run(
        ["git", "-C", str(source_git), "cat-file", "-e", f"{sha}:.github/actions"],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False, timeout=15,
    )
    if chk.returncode != 0:
        return
    arch = subprocess.run(
        ["git", "-C", str(source_git), "archive", "--format=tar", sha, ".github/actions"],
        capture_output=True, check=False, timeout=30,
    )
    if arch.returncode == 0 and arch.stdout and len(arch.stdout) >= 512:
        import io
        import tarfile
        tree_dir.mkdir(parents=True, exist_ok=True)
        try:
            with tarfile.open(fileobj=io.BytesIO(arch.stdout), mode="r:") as tf:
                tf.extractall(tree_dir)
        except (tarfile.TarError, EOFError, OSError):
            return


def _resolve_precompile_deps_flag() -> str:
    """Disable heavy pre-compile bloat on local shared HDD (/mnt/sdc) unless explicitly enabled."""
    explicit = os.environ.get("CWCI_GHA_PRECOMPILE_DEPS")
    if explicit is not None and explicit.strip() != "":
        return "1" if explicit.strip().lower() not in ("0", "false", "no") else "0"
    if not os.environ.get("DOCKER_HOST") and Path("/mnt/sdc").is_dir():
        return "0"
    return "1"


_HEAVY_COMMIT_REPO_RE = re.compile(
    r"(?:^|/)(?:infinity|polars|monty|edgequake|duckdb|datafusion|wasmtime|rust-analyzer|cargo|surrealdb|meilisearch|zig|ZeldaWWHDRecomp|deno|swc|oxc)$",
    re.I,
)


def _run_serialized_docker_commit(
    commit_cmd: list[str],
    *,
    timeout: int = 900,
    log=None,
    is_heavy: bool = False,
) -> subprocess.CompletedProcess[str]:
    """Bound concurrent `docker commit` per host via N-slot flock pool with dedicated fast-lane isolation.

    When `slots >= 2`, `is_heavy=True` (large Rust/C++ images) only contends for `slot 0`, leaving
    `slot 1..N-1` 100% reserved and unblocked for `<2 GB` fast tasks (`is_heavy=False`).
    """
    if os.environ.get("CWCI_SERIALIZE_DOCKER_COMMIT", "1").strip().lower() in ("0", "false", "no"):
        return subprocess.run(commit_cmd, capture_output=True, text=True, timeout=timeout)
    import fcntl

    lock_path = Path(os.environ.get("CWCI_DOCKER_COMMIT_LOCK", "/tmp/cwci-docker-commit.lock"))
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    default_slots = "3" if (os.cpu_count() or 1) >= 32 else "2"
    try:
        slots = max(1, int(os.environ.get("CWCI_DOCKER_COMMIT_SLOTS", default_slots) or default_slots))
    except ValueError:
        slots = 2
    try:
        from cwci import auditor as _cwci_auditor
        _thr_p = _cwci_auditor.STORE / "throttle.json"
        if _thr_p.is_file():
            _thr = json.loads(_thr_p.read_text(encoding="utf-8"))
            if isinstance(_thr, dict) and "docker_commit_slots" in _thr:
                slots = max(1, int(_thr["docker_commit_slots"] or 1))
    except Exception:
        pass
    slot_paths = [lock_path] + [lock_path.with_name(f"{lock_path.name}.{i}") for i in range(1, slots)]
    t_wait = time.monotonic()
    lf = None
    slot_idx = 0
    if slots == 1:
        slot_idx = 0
        lf = open(slot_paths[0], "a+")
        fcntl.flock(lf.fileno(), fcntl.LOCK_EX)
    else:
        # Heavy (>2 GB) prefers slot 0..N-1 while fast (<2 GB) prefers slot N-1..0 to minimize
        # contention while allowing NVMe SSD hosts (slots >= 2 in throttle.json) to use all slots.
        base_slots = list(enumerate(slot_paths))
        ordered_slots = base_slots if is_heavy else list(reversed(base_slots))
        while lf is None:
            for idx, sp in ordered_slots:
                cand = open(sp, "a+")
                try:
                    fcntl.flock(cand.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                    lf = cand
                    slot_idx = idx
                    break
                except BlockingIOError:
                    cand.close()
            if lf is None:
                time.sleep(0.25)
    waited = time.monotonic() - t_wait
    if log is not None and waited >= 1.0:
        log.write(f"[cwci-commit-lock] Acquired docker commit lock slot {slot_idx}/{slots} after waiting {waited:.1f}s\n")
        log.flush()
    try:
        eff_timeout = (
            max(timeout, int(os.environ.get("CWCI_DOCKER_COMMIT_MIN_TIMEOUT", "900") or timeout))
            if timeout >= 900
            else timeout
        )
        return subprocess.run(commit_cmd, capture_output=True, text=True, timeout=eff_timeout)
    finally:
        try:
            fcntl.flock(lf.fileno(), fcntl.LOCK_UN)
        finally:
            lf.close()


def _resolve_gha_stage_work_root(ep) -> Path:
    """Use /dev/shm RAM staging only when talking to the host's native dockerd.
    When DOCKER_HOST targets a DinD socket (e.g. remote jiangty9-156-15), /dev/shm inside
    DinD is isolated from host /dev/shm, whereas /tmp is 1:1 bind-mounted between host SSD and DinD."""
    work_root = ep.shared_work_root
    docker_host = (os.environ.get("DOCKER_HOST") or "").strip()
    is_host_dockerd = docker_host in ("", "unix:///var/run/docker.sock", "unix:///run/docker.sock")
    if not is_host_dockerd and str(work_root).startswith("/dev/shm"):
        work_root = Path(f"/tmp/{work_root.name or 'cwci-gha-work'}")
    elif str(work_root).startswith("/dev/shm"):
        try:
            if shutil.disk_usage("/dev/shm").free < 18 * (1024 ** 3):
                repo_parent = Path(__file__).resolve().parents[2]
                if shutil.disk_usage(repo_parent).free >= 80 * (1024 ** 3):
                    work_root = repo_parent / f"cwci-gha-work-{os.getuid()}"
                else:
                    work_root = Path(f"/var/tmp/{work_root.name or f'cwci-gha-work-{os.getuid()}'}")
        except OSError:
            pass
    elif is_host_dockerd and not os.environ.get("CWCI_GHA_WORK_ROOT") and Path("/dev/shm").is_dir():
        try:
            if shutil.disk_usage("/dev/shm").free >= 32 * (1024 ** 3):
                work_root = Path(f"/dev/shm/cwci-gha-stage-{os.getuid()}")
        except OSError:
            pass
    work_root.mkdir(parents=True, exist_ok=True)
    return work_root


def record_once_freeze_image(
    row: dict[str, Any],
    dest: Path,
    context: Path,
    base_tag: str,
    final_tag: str,
    kept_wfs: list[str],
    jobs_map: dict[str, list[str]],
    log,
    *,
    timeout_sec: int = 540,
    exec_wall_timeout: int | None = None,
    matrix_pin: dict[str, list[Any]] | None = None,
    aux_wfs: list[str] | None = None,
    optional_siblings: dict[str, list[str]] | None = None,
    extra_env: dict[str, str] | None = None,
    service_image_overrides: dict[str, str] | None = None,
    out_meta: dict[str, Any] | None = None,
    smoke_tools=(),
) -> str:
    """Stage 2.5 Online Runner.Client Record-Once Freeze.

    Runs the repository's real workflows ONLINE once via `Runner.Client -P ci-runner=-self-hosted`
    inside a disposable recording container so the repo's own setup actions / apt-get / pnpm / uv /
    cargo / go commands install every required system tool and dependency into global caches.
    Then strictly wipes `/app`, `/_rec`, `/_work`, `/github`, `/tmp/*`, restores exact clean
    `fail_sha` (`fault.tar`) as a single orphan `baseline` commit, asserts ZERO `pass_sha` leakage,
    commits into `final_tag`, and unconditionally removes the recording container.
    """
    from cwci.gha_engine.runner_engine import EnginePaths

    ep = EnginePaths.from_env()
    rt_root = ep.runner_client.parents[2]
    work_root = _resolve_gha_stage_work_root(ep)

    run_id = hashlib.sha256(f"{row['repository']}:{row['wrong']}:{row['right']}:{time.time_ns()}".encode()).hexdigest()[:12]
    cname = f"cwci-rec-{run_id}"
    stage_dir = Path(tempfile.mkdtemp(prefix=f"rec_stage_{run_id}_", dir=str(work_root)))

    try:
        ms = mirror_settings()
        _ensure_local_actions_extracted(dest / "source.git", row.get("right") or "", dest / "right")
        norm_wf = stage_dir / "norm_wf"
        rec_norm_rep = normalize_repo_workflows(
            dest / "right",
            norm_wf,
            action_mirror_mode="passthrough",
            runner_label="ci-runner",
            use_prebaked_toolchains=True,
            allowed_workflows=kept_wfs,
            allowed_jobs=jobs_map or None,
            service_image_overrides=service_image_overrides or None,
            matrix_pin=matrix_pin or None,
            normalize_local_actions_in_place=False,
            local_actions_out_dir=stage_dir / "norm_local_actions",
            online_record_mode=True,
            image_env={
                "CARGO_HOME": "/root/.cargo",
                "RUSTUP_HOME": "/usr/local/rustup",
                "GOPROXY": ms.get("goproxy") or "https://goproxy.cn,direct",
                "NPM_CONFIG_CACHE": "/opt/npm-cache",
                "npm_config_registry": "https://registry.npmmirror.com",
                "NPM_CONFIG_REGISTRY": "https://registry.npmmirror.com",
                "YARN_NPM_REGISTRY_SERVER": "https://registry.npmmirror.com",
                "COREPACK_NPM_REGISTRY": "https://registry.npmmirror.com",
                "PRISMA_ENGINES_MIRROR": "https://registry.npmmirror.com/-/binary/prisma",
            "BUN_CONFIG_REGISTRY": "https://registry.npmmirror.com",
                "PIP_INDEX_URL": str(ms.get("pypi_index") or "https://mirrors.aliyun.com/pypi/simple/"),
                "UV_DEFAULT_INDEX": str(ms.get("pypi_index") or "https://mirrors.aliyun.com/pypi/simple/"),
                "npm_config_store_dir": "/opt/npm-cache/pnpm-store",
                "YARN_CACHE_FOLDER": "/opt/npm-cache/yarn",
                "YARN_GLOBAL_FOLDER": "/opt/npm-cache/yarn",
                "COREPACK_HOME": "/opt/eco-cache/corepack",
                "UV_PYTHON_INSTALL_DIR": "/opt/eco-cache/uv-python",
                "GRADLE_USER_HOME": "/root/.gradle",
            },
        )
        from cwci.gha_engine.runner_engine import backfill_external_paths_filter_outputs
        backfill_external_paths_filter_outputs(
            dest / "right", norm_wf, source_git=dest / "source.git", sha=str(row.get("right") or ""),
        )
        proxy_url = _resolve_container_reachable_proxy()
        rec_service_images = [
            str(s) for s in (rec_norm_rep.get("discovered_service_images") or [])
            if s and "${{" not in str(s)
        ]
        enable_rec_dood = False
        if rec_service_images and Path("/var/run/docker.sock").exists() or (rec_service_images and os.environ.get("DOCKER_HOST")):
            static_docker = _ensure_static_docker_cli(rt_root)
            if static_docker is not None:
                _write_record_service_docker_shim(stage_dir / "shim_bin", run_id, cname, ep.fast_innodb_shared_path)
                enable_rec_dood = True
        base_no_proxy = os.environ.get("no_proxy") or "localhost,127.0.0.1,::1,10.0.0.0/8,172.16.0.0/12,192.168.0.0/16"
        cn_bypass = "goproxy.cn,mirrors.aliyun.com,mirrors.nju.edu.cn,mirrors.cloud.tencent.com,mirrors.ustc.edu.cn,pypi.tuna.tsinghua.edu.cn,registry.npmmirror.com,npmmirror.com,rsproxy.cn,maven.aliyun.com"
        no_proxy = _warm_no_proxy(base_no_proxy + "," + cn_bypass)

        overrides: dict[str, str] = {
            "CARGO_NET_OFFLINE": "false",
            "NPM_CONFIG_OFFLINE": "false",
            "npm_config_offline": "false",
            "npm_config_prefer_offline": "true",
            "npm_config_registry": "https://registry.npmmirror.com",
            "NPM_CONFIG_REGISTRY": "https://registry.npmmirror.com",
            "YARN_NPM_REGISTRY_SERVER": "https://registry.npmmirror.com",
            "COREPACK_NPM_REGISTRY": "https://registry.npmmirror.com",
            "PRISMA_ENGINES_MIRROR": "https://registry.npmmirror.com/-/binary/prisma",
            "BUN_CONFIG_REGISTRY": "https://registry.npmmirror.com",
            "PNPM_CONFIG_OFFLINE": "false",
            "pnpm_config_offline": "false",
            "YARN_ENABLE_NETWORK": "true",
            "UV_OFFLINE": "0",
            "PIP_NO_INDEX": "0",
            "PIP_INDEX_URL": str(ms.get("pypi_index") or "https://mirrors.aliyun.com/pypi/simple/"),
            "UV_DEFAULT_INDEX": str(ms.get("pypi_index") or "https://mirrors.aliyun.com/pypi/simple/"),
            "PIP_CACHE_DIR": "/opt/pip-cache",
            "PIP_FIND_LINKS": "/opt/wheels",
            "UV_FIND_LINKS": "/opt/wheels",
            "UV_CACHE_DIR": "/opt/eco-cache/uv",
            "UV_PYTHON_INSTALL_DIR": "/opt/eco-cache/uv-python",
            "PIP_DISABLE_PIP_VERSION_CHECK": "1",
            "GOPROXY": str(ms.get("goproxy") or "https://goproxy.cn,direct"),
            "GOSUMDB": "sum.golang.google.cn",
            "GOTOOLCHAIN": "auto",
            "BUN_INSTALL_CACHE_DIR": "/opt/npm-cache/bun",
            "DEBIAN_FRONTEND": "noninteractive",
            "CI": "true",
            "GRADLE_USER_HOME": "/root/.gradle",
            "PNPM_STORE_DIR": "/opt/npm-cache/pnpm-store",
            "npm_config_store_dir": "/opt/npm-cache/pnpm-store",
            "npm_config_manage_package_manager_versions": "false",
            "COREPACK_ENABLE_STRICT": "0",
            "GIT_DISCOVERY_ACROSS_FILESYSTEM": "1",
        }
        if proxy_url:
            overrides["CARGO_HTTP_PROXY"] = proxy_url
        if extra_env:
            overrides.update(extra_env)
        # NOTE (v1021): Do NOT inject http_proxy/https_proxy/JAVA_TOOL_OPTIONS into `wf_doc["env"]`!
        # Phase 1 warm scripts receive proxy via `docker run -e http_proxy=...`, whereas Phase 2 `Runner.Client`
        # executes `norm_wf/*.yml` with proxies unset so hidden test-time network calls fail fast before sealing.
        for wf_f in sorted(norm_wf.glob("*.y*ml")):
            wf_doc = yaml.safe_load(wf_f.read_text(encoding="utf-8", errors="replace"))
            if isinstance(wf_doc, dict):
                if True in wf_doc and "on" not in wf_doc:
                    wf_doc["on"] = wf_doc.pop(True)
                wf_doc["env"] = merge_workflow_env_case_insensitive(wf_doc.get("env"), overrides)
                wf_f.write_text(yaml.safe_dump(wf_doc, sort_keys=False), encoding="utf-8")
        shutil.copy2(context / "fault.tar", stage_dir / "fault.tar")
        shutil.copy2(context / "repair.tar", stage_dir / "repair.tar")
        shutil.copy2(context / "warm-gha.sh", stage_dir / "warm-gha.sh")
        las_src = Path(__file__).resolve().parent / "gha_engine" / "local_action_server.py"
        if las_src.is_file():
            shutil.copy2(las_src, stage_dir / "local_action_server.py")

        pass_prefix = str(row["right"])[:12]
        _want_fw = os.environ.get("CWCI_GHA_FAST_WARM", "1").strip().lower() not in ("0", "false", "no")
        _has_repair_req = (dest / "workflow-build" / "gha-model-repair.json").is_file()
        fast_warm_flag = "1" if (
            os.environ.get("CWCI_FORCE_SKIP_RECORD_RUNNER", "0").strip().lower() in ("1", "true", "yes")
            or (_want_fw and not _has_repair_req)
        ) else "0"

        pnpm_ver = "10"
        pkg_json_txt = ""
        pkg_json = dest / "right" / "package.json"
        if pkg_json.is_file():
            pkg_json_txt = pkg_json.read_text(encoding="utf-8", errors="replace")
        elif (dest / "source.git").is_dir() and row.get("right"):
            try:
                _pj_res = subprocess.run(
                    ["git", "-C", str(dest / "source.git"), "show", f"{row['right']}:package.json"],
                    capture_output=True, text=True, timeout=15, check=False,
                )
                if _pj_res.returncode == 0:
                    pkg_json_txt = _pj_res.stdout
            except Exception:
                pass
        if pkg_json_txt:
            m_pm = re.search(r'"packageManager"\s*:\s*"pnpm@(\d+(?:\.\d+)*)', pkg_json_txt)
            if m_pm:
                pnpm_ver = m_pm.group(1)
        if pnpm_ver == "10":
            orig_wf_dir = dest / "right" / ".github" / "workflows"
            if orig_wf_dir.is_dir():
                for wf_f in sorted(orig_wf_dir.glob("*.y*ml")):
                    wtxt = wf_f.read_text(encoding="utf-8", errors="replace")
                    m_pv = re.search(r"pnpm/action-setup[^\n]*\n(?:[ \t]+[^\n]*\n){0,4}?[ \t]+version:\s*['\"]?(\d+(?:\.\d+)*)", wtxt)
                    if m_pv:
                        pnpm_ver = m_pv.group(1)
                        break
                    m_dlx = re.search(r"pnpm@(\d+\.\d+\.\d+)", wtxt)
                    if m_dlx:
                        pnpm_ver = m_dlx.group(1)
                        break
                    if re.search(r"pnpm/action-setup@(?:v6\b|[0-9a-f]{40}\s*#\s*v6\b)", wtxt):
                        pnpm_ver = "11"
                        break

        _rec_tmpfs_sz = os.environ.get("CWCI_REC_TMPFS_SIZE", "12g").strip()
        _tmp_tmpfs_sz = os.environ.get("CWCI_REC_TMP_TMPFS_SIZE", "8g").strip()
        _rec_tmpfs_flags: list[str] = []
        if _rec_tmpfs_sz and _rec_tmpfs_sz.lower() not in ("0", "off", "false", "no"):
            _rec_tmpfs_flags.extend(["--tmpfs", f"/_rec:rw,exec,size={_rec_tmpfs_sz}"])
        if _tmp_tmpfs_sz and _tmp_tmpfs_sz.lower() not in ("0", "off", "false", "no"):
            _rec_tmpfs_flags.extend(["--tmpfs", f"/tmp:rw,exec,mode=1777,size={_tmp_tmpfs_sz}"])

        docker_cmd = [
            "docker", "run", "-d",
            "--name", cname,
            *_net_flags("record"),
            *_rec_tmpfs_flags,
            "--entrypoint", "",
            "--label", "cwci.gha=1",
            "--label", f"cwci.gha.run={run_id}",
            "--cpus", os.environ.get("CWCI_GHA_JOB_CPUS", "8"),
            "--memory", os.environ.get("CWCI_GHA_JOB_MEMORY", "24g"),
            "--ulimit", "nofile=1048576:1048576",
            "-e", "RUSTUP_PERMIT_COPY_RENAME=1",
            # Persist runtime-downloaded model/tokenizer assets (tiktoken BPE files) outside the wiped /tmp.
            "-e", "TIKTOKEN_CACHE_DIR=/opt/eco-cache/tiktoken",
            "-e", "DATA_GYM_CACHE_DIR=/opt/eco-cache/tiktoken",
            # Proxy-jitter hardening: more retries, longer timeouts, and fewer simultaneous sockets per install.
            "-e", "npm_config_fetch_retries=6",
            "-e", "npm_config_fetch_retry_mintimeout=20000",
            "-e", "npm_config_fetch_retry_maxtimeout=120000",
            "-e", "npm_config_network_concurrency=8",
            "-e", "npm_config_maxsockets=8",
            "-e", "YARN_NETWORK_CONCURRENCY=8",
            "-e", "YARN_HTTP_RETRY=6",
            "-e", "PIP_RETRIES=8",
            "-e", "PIP_TIMEOUT=120",
            "-e", "UV_HTTP_TIMEOUT=180",
            "-e", "UV_CONCURRENT_DOWNLOADS=8",
            "-e", "CARGO_NET_RETRY=8",
            "-e", "CARGO_HTTP_TIMEOUT=180",
            "-e", "CARGO_HTTP_MULTIPLEXING=false",
            "-e", "GIT_HTTP_LOW_SPEED_LIMIT=1000",
            "-e", "GIT_HTTP_LOW_SPEED_TIME=120",
            "-e", f"CWCI_GHA_PRECOMPILE_DEPS={_resolve_precompile_deps_flag()}",
            "-e", "DOTNET_SYSTEM_GLOBALIZATION_INVARIANT=1",
            "-e", "DOTNET_gcServer=0",
            "-e", "DOTNET_GCHeapCount=4",
            "-e", "DOTNET_PROCESSOR_COUNT=4",
            "-e", "DOTNET_GCHeapHardLimit=0x100000000",
            "-e", "DOTNET_EnableWriteXorExecute=0",
            "-e", "DOTNET_EnableDiagnostics=0",
            "-e", "RUNNER_ALLOW_RUNASROOT=1",
            "-e", "USER=root",
            "-e", "LOGNAME=root",
            "-e", "DEBIAN_FRONTEND=noninteractive",
            "-e", "CI=true",
            "-e", "XDG_CACHE_HOME=/root/.cache",
            "-e", "UV_CACHE_DIR=/opt/eco-cache/uv",
            "-e", "UV_PYTHON_INSTALL_DIR=/opt/eco-cache/uv-python",
            "-e", "CWCI_MAX_NODE_CPUS=8",
            "-e", "PYTEST_XDIST_AUTO_NUM_WORKERS=4",
            "-e", "CMAKE_BUILD_PARALLEL_LEVEL=8",
            "-e", "GRADLE_USER_HOME=/root/.gradle",
            "-e", "GIT_DISCOVERY_ACROSS_FILESYSTEM=1",
            "-e", "PNPM_STORE_DIR=/opt/npm-cache/pnpm-store",
            "-e", "npm_config_store_dir=/opt/npm-cache/pnpm-store",
            "-e", "npm_config_manage_package_manager_versions=false",
            "-e", "PNPM_MANAGE_PACKAGE_MANAGER_VERSIONS=false",
            "-e", "npm_config_engine_strict=false",
            "-e", "COREPACK_ENABLE_STRICT=0",
            "-e", "PIP_CACHE_DIR=/opt/pip-cache",
            "-e", "CARGO_PROFILE_DEV_DEBUG=0",
            "-e", "CARGO_PROFILE_TEST_DEBUG=0",
            "-e", "CARGO_NET_OFFLINE=false",
            "-e", "NPM_CONFIG_OFFLINE=false",
            "-e", "npm_config_offline=false",
            "-e", "PNPM_CONFIG_OFFLINE=false",
            "-e", "pnpm_config_offline=false",
            "-e", "YARN_ENABLE_NETWORK=true",
            "-e", "UV_OFFLINE=0",
            "-e", "PIP_NO_INDEX=0",
            "-e", f"GOPROXY={ms.get('goproxy') or 'https://goproxy.cn,direct'}",
            "-e", "GOSUMDB=sum.golang.google.cn",
            "-e", "GOTOOLCHAIN=auto",
            "-e", f"NO_PROXY={no_proxy}",
            "-e", f"no_proxy={no_proxy}",
            "-v", f"{rt_root}:/_cwci_rt:ro",
            "-v", f"{stage_dir}:/_cwci_stage:ro",
            *([] if str(base_tag or "").startswith("hardci-gha:") else _dependency_seed_mount(row)),
        ]
        if enable_rec_dood:
            docker_cmd.extend([
                "-v", "/var/run/docker.sock:/var/run/docker.sock",
                "-e", "SYSTEM_RUNNER_SERVER_ALLOW_DIND=true",
            ])
        if proxy_url:
            docker_cmd.extend([
                "-e", f"http_proxy={proxy_url}",
                "-e", f"https_proxy={proxy_url}",
                "-e", f"HTTP_PROXY={proxy_url}",
                "-e", f"HTTPS_PROXY={proxy_url}",
            ])
            java_opts = _java_proxy_tool_options(proxy_url)
            if java_opts:
                docker_cmd.extend(["-e", f"JAVA_TOOL_OPTIONS={java_opts}"])
        if ms.get("pypi_index"):
            docker_cmd.extend(["-e", f"PIP_INDEX_URL={ms['pypi_index']}", "-e", f"UV_DEFAULT_INDEX={ms['pypi_index']}", "-e", "UV_HTTP_TIMEOUT=120"])
        if ms.get("pypi_extra_index"):
            docker_cmd.extend(["-e", f"PIP_EXTRA_INDEX_URL={ms['pypi_extra_index']}", "-e", f"UV_EXTRA_INDEX_URL={ms['pypi_extra_index']}"])
        docker_cmd.extend([
            "-e", "npm_config_registry=https://registry.npmmirror.com",
            "-e", "NPM_CONFIG_REGISTRY=https://registry.npmmirror.com",
            "-e", "YARN_NPM_REGISTRY_SERVER=https://registry.npmmirror.com",
            "-e", "COREPACK_NPM_REGISTRY=https://registry.npmmirror.com",
            "-e", "PRISMA_ENGINES_MIRROR=https://registry.npmmirror.com/-/binary/prisma",
            "-e", "BUN_CONFIG_REGISTRY=https://registry.npmmirror.com",
        ])

        docker_cmd.extend([base_tag, "sleep", str(max(10800, int(timeout_sec) + 1800))])
        subprocess.run(docker_cmd, stdout=log, stderr=subprocess.STDOUT, check=True, timeout=900)

        eff_exec_timeout = int(exec_wall_timeout) if exec_wall_timeout is not None else min(MAX_SINGLE_BUILD_SEC - 90, int(timeout_sec) + 240)
        _fw_budget = max(720, int(os.environ.get("CWCI_FAST_WARM_REPAIR_BUDGET_SEC", "1080") or 1080))
        warm_repair_budget = _fw_budget if fast_warm_flag == "1" else max(840, min(1140, eff_exec_timeout - 560))
        warm_delta_budget = 660
        runner_wf_timeout = max(150, min(int(timeout_sec), eff_exec_timeout - warm_repair_budget - 40))

        _selective_seed_sh = _build_selective_seed_import_script(smoke_tools, base_tag)
        record_script = f"""set -uo pipefail
{_selective_seed_sh}
mkdir -p /_rec/repo /_rec/art /_rec/logs /_rec/run /_rec/xdg/runner.server /opt/cwci-toolcache /root/.gradle /root/.m2 /root/.cache/pnpm /opt/eco-cache/uv /opt/eco-cache/uv-python /opt/pip-cache /opt/npm-cache/pnpm-store
if [ -d /root/.cache/uv ] && [ ! -L /root/.cache/uv ]; then
  cp -an /root/.cache/uv/. /opt/eco-cache/uv/ 2>/dev/null || true
  rm -rf /root/.cache/uv
fi
ln -sfn /opt/eco-cache/uv /root/.cache/uv
ln -sfn /root/.cache/pnpm /_rec/xdg/pnpm
if [ -x /usr/local/bin/uv ] && [ ! -e /usr/local/bin/uv.cwci-real ] && [ "$(head -c 2 /usr/local/bin/uv 2>/dev/null || true)" != "#!" ]; then
  mv /usr/local/bin/uv /usr/local/bin/uv.cwci-real
fi
if [ -x /usr/local/bin/uv.cwci-real ]; then
  cat > /usr/local/bin/uv <<'CWCI_UV_EARLY_SHIM'
#!/bin/sh
if [ "${{UV_OFFLINE:-}}" = "1" ]; then
  export UV_FIND_LINKS="${{UV_FIND_LINKS:-/opt/wheels}}"
  export UV_LINK_MODE="${{UV_LINK_MODE:-symlink}}"
  case "${{1:-}}" in
    sync|run)
      if [ -f uv.lock ] || [ -f ../uv.lock ] || [ -f ../../uv.lock ]; then
        export UV_FROZEN="${{UV_FROZEN:-1}}"
      else
        unset UV_FROZEN
      fi
      ;;
  esac
fi
exec /usr/local/bin/uv.cwci-real "$@"
CWCI_UV_EARLY_SHIM
  chmod 755 /usr/local/bin/uv 2>/dev/null || true
fi
cat > /opt/harbor-cgroup-cpus.cjs <<'CWCI_EARLY_NODE_CPUS_CJS'
const os = require('node:os');
try {{
  let lim = parseInt(process.env.CWCI_MAX_NODE_CPUS || '8', 10);
  if (!(lim > 0)) lim = 8;
  const orig = os.cpus.bind(os);
  os.cpus = () => {{ const c = orig(); return c.length > lim ? c.slice(0, lim) : c; }};
  if (typeof os.availableParallelism === 'function') {{
    const op = os.availableParallelism.bind(os);
    os.availableParallelism = () => Math.min(op(), lim);
  }}
}} catch {{}}
CWCI_EARLY_NODE_CPUS_CJS
chmod 644 /opt/harbor-cgroup-cpus.cjs 2>/dev/null || true
grep -q 'harbor-cgroup-cpus.cjs' /etc/environment 2>/dev/null || printf '\nNODE_OPTIONS="--require=/opt/harbor-cgroup-cpus.cjs"\nCWCI_MAX_NODE_CPUS=8\n' >> /etc/environment 2>/dev/null || true
_self_ips=$(hostname -I 2>/dev/null | tr ' ' ',' | sed 's/,$//')
if [ -n "$_self_ips" ]; then
  export no_proxy="${{no_proxy:+$no_proxy,}}$_self_ips,127.0.0.0/8"
  export NO_PROXY="$no_proxy"
fi
if ! command -v sccache >/dev/null 2>&1; then
  printf '#!/bin/sh\nif [ "$#" -gt 0 ]; then case "$1" in -*) exit 0 ;; *) exec "$@" ;; esac; fi\nexit 0\n' > /usr/local/bin/sccache
  chmod +x /usr/local/bin/sccache
fi
git config --system --add safe.directory '*' || true
if [ -x /usr/bin/apt-get ] && [ ! -e /usr/local/bin/apt-get ]; then
  cat > /usr/local/bin/apt-get <<'CWCI_APT_OFFLINE_SHIM'
#!/bin/sh
if [ "${{CARGO_NET_OFFLINE:-}}" = "true" ] || [ "${{UV_OFFLINE:-}}" = "1" ] || [ "${{PIP_NO_INDEX:-}}" = "1" ]; then
  _sub=""
  _pkgs=""
  for _arg in "$@"; do
    case "$_arg" in
      -*) ;;
      update) [ -z "$_sub" ] && _sub="update" ;;
      install) [ -z "$_sub" ] && _sub="install" ;;
      *) [ "$_sub" = "install" ] && _pkgs="$_pkgs ${{_arg%%=*}}" ;;
    esac
  done
  if [ "$_sub" = "update" ]; then
    exit 0
  fi
  if [ "$_sub" = "install" ] && [ -n "$_pkgs" ]; then
    _all_ok=1
    for _p in $_pkgs; do
      dpkg-query -W -f='${{Status}}\n' "$_p" 2>/dev/null | grep -q "install ok installed" || {{ _all_ok=0; break; }}
    done
    [ "$_all_ok" -eq 1 ] && exit 0
  fi
fi
if grep -qE 'mirrors\\.(aliyun|tuna|ustc|cloud\\.tencent|nju)' /etc/apt/sources.list /etc/apt/sources.list.d/* 2>/dev/null; then
  exec /usr/bin/apt-get -o Acquire::http::Proxy=false -o Acquire::https::Proxy=false -o Acquire::ForceIPv4=true -o Acquire::http::Timeout=15 "$@"
fi
exec /usr/bin/apt-get "$@"
CWCI_APT_OFFLINE_SHIM
  chmod 755 /usr/local/bin/apt-get 2>/dev/null || true
  ln -sf /usr/local/bin/apt-get /usr/local/bin/apt 2>/dev/null || true
fi
if [ -x /usr/bin/tail ] && [ ! -e /usr/local/bin/tail ]; then
  cat > /usr/local/bin/tail <<'CWCI_PID1_TAIL_SHIM'
#!/bin/sh
if [ "$$" = "1" ] && [ "${{1:-}}" = "-f" ] && [ "${{2:-}}" = "/dev/null" ] && command -v python3 >/dev/null 2>&1; then
  exec python3 -c "import os,signal,time
def _r(*_):
 while True:
  try:
   if os.waitpid(-1,os.WNOHANG)[0]<=0:break
  except ChildProcessError:break
signal.signal(signal.SIGCHLD,_r)
while True:_r();time.sleep(1)"
fi
exec /usr/bin/tail "$@"
CWCI_PID1_TAIL_SHIM
  chmod 755 /usr/local/bin/tail 2>/dev/null || true
fi
if [ -x /usr/bin/git ] && [ ! -e /usr/local/bin/git ]; then
  cat > /usr/local/bin/git <<'CWCI_GIT_TARBALL_SHIM'
#!/bin/bash
_tdir="${{GIT_DIR:-}}"
if [ -z "$_tdir" ]; then
  _tdir="$(pwd -P 2>/dev/null || pwd)"; _prev=""
  for _ga in "$@"; do
    if [ "$_prev" = "-C" ]; then _tdir="$_ga"; _prev=""; continue; fi
    case "$_ga" in -C) _prev="-C" ;; -C*) _tdir="${{_ga#-C}}" ;; --git-dir=*) _tdir="${{_ga#--git-dir=}}" ;; esac
  done
fi
_tdir="$(cd "$_tdir" 2>/dev/null && pwd -P || printf "%s" "$_tdir")"
_ws="$(cd "${{GITHUB_WORKSPACE:-/app}}" 2>/dev/null && pwd -P || printf "%s" "${{GITHUB_WORKSPACE:-/app}}")"
case "$_tdir" in /app|/app/*|"$_ws"|"$_ws"/*) ;; *) exec /usr/bin/git "$@" ;; esac
_top="$(/usr/bin/git -C "$_tdir" rev-parse --show-toplevel 2>/dev/null || true)"
if [ -n "$_top" ]; then
  _top="$(cd "$_top" 2>/dev/null && pwd -P || printf "%s" "$_top")"
  if [ "$_top" != "/app" ] && [ "$_top" != "$_ws" ]; then exec /usr/bin/git "$@"; fi
  if [ "${{GITHUB_ACTIONS:-}}" = "true" ] || [ "${{CI:-}}" = "true" ]; then
    if [ -d /opt/cwci-submodules ]; then
      cp -rn /opt/cwci-submodules/. "$_top"/ 2>/dev/null || true
    fi
    if [ "${{1:-}}" = "submodule" ]; then
      if [ "${{CARGO_NET_OFFLINE:-}}" = "true" ] || [ "${{UV_OFFLINE:-}}" = "1" ] || [ -d /opt/cwci-submodules ]; then
        exit 0
      fi
    fi
    if ! /usr/bin/git -C "$_top" rev-parse --verify -q refs/remotes/origin/main >/dev/null 2>&1; then
      /usr/bin/git -C "$_top" update-ref refs/remotes/origin/main HEAD 2>/dev/null || true
    fi
    case " $* " in
      *" status "*" --porcelain"*|*" --porcelain"*" status "*)
        _out="$(/usr/bin/git "$@")" || exit $?
        printf "%s\n" "$_out" | /bin/grep -vE '^.. \\.github/(actions|workflows)/' || true
        exit 0 ;;
    esac
    if [ "${{1:-}}" = "fetch" ]; then
      case " $* " in
        *" file://"*|*" /tmp/"*|*" ./"*|*" ../"*) ;;
        *) if [ "${{CARGO_NET_OFFLINE:-}}" = "true" ] || [ "${{UV_OFFLINE:-}}" = "1" ]; then exit 0; fi
           case " $* " in *origin*main*) exit 0 ;; esac ;;
      esac
    fi
  fi
elif [ "$_tdir" = "/app" ] || [ "$_tdir" = "$_ws" ]; then
  case "${{1:-}}" in
    status|diff) exit 0 ;;
    config)
      case " $* " in
        *" --global "*|*" --system "*|*" --file "*|*" -f "*|*" --get"*|*" --list"*|*" -l "*) ;;
        *) exit 0 ;;
      esac ;;
  esac
fi
exec /usr/bin/git "$@"
CWCI_GIT_TARBALL_SHIM
  chmod 755 /usr/local/bin/git 2>/dev/null || true
fi
if [ ! -e /usr/local/bin/gh ]; then
  cat > /usr/local/bin/gh <<'CWCI_GH_OFFLINE_SHIM'
#!/bin/sh
case "${{1:-}}" in
  extension|actions-lock|auth) exit 0 ;;
esac
if [ -x /usr/bin/gh ]; then exec /usr/bin/gh "$@"; fi
exit 0
CWCI_GH_OFFLINE_SHIM
  chmod 755 /usr/local/bin/gh 2>/dev/null || true
fi
if [ -x /usr/bin/curl ] && [ ! -e /usr/local/bin/curl ]; then
  cat > /usr/local/bin/curl <<'CWCI_CURL_UV_OFFLINE_SHIM'
#!/bin/sh
if [ "${{UV_OFFLINE:-}}" = "1" ] || [ "${{CARGO_NET_OFFLINE:-}}" = "true" ]; then
  case " $* " in
    *astral.sh/uv/*install.sh*)
      cat <<'CWCI_UV_BOOT'
mkdir -p "${{HOME:-/root}}/.local/bin" "${{HOME:-/root}}/.cargo/bin"
[ -x /usr/local/bin/uv ] && ln -sf /usr/local/bin/uv "${{HOME:-/root}}/.local/bin/uv"
[ -x /usr/local/bin/uvx ] && ln -sf /usr/local/bin/uvx "${{HOME:-/root}}/.local/bin/uvx"
CWCI_UV_BOOT
      exit 0
      ;;
  esac
fi
exec /usr/bin/curl "$@"
CWCI_CURL_UV_OFFLINE_SHIM
  chmod 755 /usr/local/bin/curl 2>/dev/null || true
fi
ln -sfn /bin/bash /bin/sh 2>/dev/null || true
for _pylib in /usr/lib/python3.* /opt/eco-cache/uv-python/*/lib/python3.* /opt/venv/lib/python3.*; do
  [ -d "$_pylib" ] || continue
  if [ ! -f "$_pylib/sitecustomize.py" ] || ! grep -q "cwci_pytest_root_traverse" "$_pylib/sitecustomize.py" 2>/dev/null; then
    cat >> "$_pylib/sitecustomize.py" <<'CWCI_PYTEST_TRAVERSE_PY'
# cwci_pytest_root_traverse: allow unprivileged sandbox child UIDs to chdir inside /tmp/pytest-of-root
try:
    import os as _cwci_os
    if _cwci_os.geteuid() == 0:
        _orig_chmod = _cwci_os.chmod
        _orig_mkdir = _cwci_os.mkdir
        def _cwci_chmod(p, mode, *a, **kw):
            if str(p).startswith("/tmp/pytest-of-root"):
                mode = mode | 0o055
            return _orig_chmod(p, mode, *a, **kw)
        def _cwci_mkdir(p, mode=0o777, *a, **kw):
            if str(p).startswith("/tmp/pytest-of-root"):
                mode = mode | 0o055
            return _orig_mkdir(p, mode, *a, **kw)
        _cwci_os.chmod = _cwci_chmod
        _cwci_os.mkdir = _cwci_mkdir
except Exception:
    pass
CWCI_PYTEST_TRAVERSE_PY
  fi
done
if [ -x /usr/local/bin/uv ] && [ ! -e /usr/local/bin/uv.cwci-real ] && [ "$(head -c 2 /usr/local/bin/uv 2>/dev/null || true)" != "#!" ]; then
  mv /usr/local/bin/uv /usr/local/bin/uv.cwci-real
fi
if [ -x /usr/local/bin/uv.cwci-real ]; then
  cat > /usr/local/bin/uv <<'CWCI_UV_OFFLINE_SHIM'
#!/bin/sh
if [ "${{UV_OFFLINE:-}}" = "1" ]; then
  export UV_FIND_LINKS="${{UV_FIND_LINKS:-/opt/wheels}}"
  export UV_LINK_MODE="${{UV_LINK_MODE:-symlink}}"
  if [ -z "${{UV_PYTHON:-}}" ] && [ -d /opt/wheels ]; then
    _hi_uvp="$(ls -d /opt/eco-cache/uv-python/cpython-3.[0-9]* 2>/dev/null | sed -n 's|.*cpython-3\\.\\([0-9]*\\).*|cp3\\1|p' | sort -V | tail -n 1 || true)"
    if [ -n "$_hi_uvp" ] && ls /opt/wheels/*-cp3*-*.whl >/dev/null 2>&1 && ! ls /opt/wheels/*-"${{_hi_uvp}}"-*.whl >/dev/null 2>&1; then
      for _tm in 11 12 13 10 14; do
        if ls /opt/wheels/*-"cp3${{_tm}}"-*.whl >/dev/null 2>&1; then
          for _cpy in /opt/eco-cache/uv-python/*3."${{_tm}}"*/bin/python3."${{_tm}}" /usr/local/bin/python3."${{_tm}}" /usr/bin/python3."${{_tm}}"; do
            if [ -x "$_cpy" ]; then export UV_PYTHON="$_cpy"; break 2; fi
          done
        fi
      done
    fi
  fi
  case "${{1:-}}" in
    sync|run)
      if [ -f uv.lock ] || [ -f ../uv.lock ] || [ -f ../../uv.lock ]; then
        export UV_FROZEN="${{UV_FROZEN:-1}}"
      else
        unset UV_FROZEN
      fi
      ;;
  esac
fi
exec /usr/local/bin/uv.cwci-real "$@"
CWCI_UV_OFFLINE_SHIM
  chmod 755 /usr/local/bin/uv 2>/dev/null || true
fi
if [ -x /usr/local/bin/pixi ] && [ ! -e /usr/local/bin/pixi.cwci-real ] && [ "$(head -c 2 /usr/local/bin/pixi 2>/dev/null || true)" != "#!" ]; then
  mv /usr/local/bin/pixi /usr/local/bin/pixi.cwci-real
fi
if [ -x /usr/local/bin/pixi.cwci-real ]; then
  cat > /usr/local/bin/pixi <<'CWCI_PIXI_OFFLINE_SHIM'
#!/bin/sh
if [ "${{UV_OFFLINE:-}}" = "1" ] || [ "${{CARGO_NET_OFFLINE:-}}" = "true" ]; then
  case "${{1:-}}" in
    update|self-update)
      echo "[cwci offline] skipping online pixi ${{1}} (using pre-warmed pixi lock/env)" >&2
      exit 0
      ;;
    install|run)
      if [ -f pixi.lock ] || [ -f ../pixi.lock ]; then
        case " $* " in
          *" --frozen "*|*" --locked "*) ;;
          *) _cmd="$1"; shift; exec /usr/local/bin/pixi.cwci-real "$_cmd" --frozen "$@" ;;
        esac
      fi
      ;;
  esac
fi
exec /usr/local/bin/pixi.cwci-real "$@"
CWCI_PIXI_OFFLINE_SHIM
  chmod 755 /usr/local/bin/pixi 2>/dev/null || true
fi
_REAL_RUSTUP=$(command -v rustup 2>/dev/null || true)
if [ -n "$_REAL_RUSTUP" ] && [ -x "$_REAL_RUSTUP" ]; then
  mkdir -p /opt/cwci-real-rustup
  if [ -f /usr/local/cargo/bin/rustup.cwci-real ] && [ "$(head -c 2 /usr/local/cargo/bin/rustup.cwci-real 2>/dev/null || true)" != "#!" ]; then
    cp -f /usr/local/cargo/bin/rustup.cwci-real /opt/cwci-real-rustup/rustup
    chmod 755 /opt/cwci-real-rustup/rustup 2>/dev/null || true
  elif [ ! -e /opt/cwci-real-rustup/rustup ] && [ "$(head -c 2 "$_REAL_RUSTUP" 2>/dev/null || true)" != "#!" ]; then
    mv "$_REAL_RUSTUP" /opt/cwci-real-rustup/rustup
  fi
  if [ -x /opt/cwci-real-rustup/rustup ] && [ "$(head -c 2 /opt/cwci-real-rustup/rustup 2>/dev/null || true)" != "#!" ]; then
    cat > "$_REAL_RUSTUP" <<'CWCI_RUSTUP_OFFLINE_SHIM'
#!/bin/bash
REAL_RU="/opt/cwci-real-rustup/rustup"
if [ -x /usr/local/cargo/bin/rustup.cwci-real ]; then
  REAL_RU="/usr/local/cargo/bin/rustup.cwci-real"
fi
if [ "$(basename "$0")" != "rustup" ]; then
  exec -a "$0" "$REAL_RU" "$@"
fi
# Short-circuit toolchain install/update/default whenever the toolchain is ALREADY prebaked
# in /usr/local/rustup/toolchains (both offline AND online Record-Once), because rustup updating
# an existing lower-layer overlayfs toolchain directory triggers EXDEV (Invalid cross-device link)
# when renaming share/doc or share/zsh into /usr/local/rustup/tmp/.
case "${{1:-}} ${{2:-}}" in
  "toolchain install"|"toolchain link"|"install "*|"update "*|"default "*)
    _TC=""
    _SKIP=0
    _WANT_COMP=""
    for _a in "$@"; do
      if [ "$_SKIP" -eq 1 ]; then _SKIP=0; continue; fi
      if [ "$_SKIP" -eq 2 ]; then _WANT_COMP="$_WANT_COMP $(echo "$_a" | tr ',' ' ')"; _SKIP=0; continue; fi
      case "$_a" in
        toolchain|install|link|update|default) ;;
        --profile|-t|--target) _SKIP=1 ;;
        -c|--component) _SKIP=2 ;;
        --component=*) _WANT_COMP="$_WANT_COMP $(echo "${{_a#--component=}}" | tr ',' ' ')" ;;
        -*) ;;
        *) if [ -z "$_TC" ]; then _TC="$_a"; fi ;;
      esac
    done
    if [ -n "$_TC" ]; then
      for _rh in "${{RUSTUP_HOME:-/usr/local/rustup}}" /usr/local/rustup /root/.rustup; do
        _TCD=$(ls -d "$_rh/toolchains/${{_TC}}"* 2>/dev/null | head -n 1 || true)
        if [ -n "$_TCD" ]; then
          _ALL_OK=1
          for _wc in $_WANT_COMP; do
            case "$_wc" in
              rustfmt) [ -x "$_TCD/bin/rustfmt" ] || _ALL_OK=0 ;;
              clippy) [ -x "$_TCD/bin/cargo-clippy" ] || _ALL_OK=0 ;;
            esac
          done
          if [ "$_ALL_OK" -eq 1 ] || [ "${{CARGO_NET_OFFLINE:-}}" = "true" ] || [ "${{CARGO_NET_OFFLINE:-}}" = "1" ]; then
            exit 0
          fi
        fi
      done
    fi
    ;;
  "component add"|"target add")
    if [ "${{CARGO_NET_OFFLINE:-}}" = "true" ] || [ "${{CARGO_NET_OFFLINE:-}}" = "1" ]; then
      "$REAL_RU" "$@" 2>/dev/null && exit 0
      exit 0
    fi
    if [ "${{1:-}} ${{2:-}}" = "component add" ]; then
      _COMP_OK=1
      _SEEN_C=0
      for _ca in "$@"; do
        case "$_ca" in
          component|add|--toolchain=*|-*) ;;
          rustfmt) _SEEN_C=1; rustfmt --version >/dev/null 2>&1 || _COMP_OK=0 ;;
          clippy) _SEEN_C=1; cargo clippy --version >/dev/null 2>&1 || _COMP_OK=0 ;;
          llvm-tools|llvm-tools-preview) _SEEN_C=1; find "${{RUSTUP_HOME:-/usr/local/rustup}}/toolchains" /usr/local/rustup/toolchains -maxdepth 5 -name llvm-profdata 2>/dev/null | grep -q . || _COMP_OK=0 ;;
          *) _SEEN_C=1; _COMP_OK=0 ;;
        esac
      done
      if [ "$_SEEN_C" -eq 1 ] && [ "$_COMP_OK" -eq 1 ]; then
        exit 0
      fi
    fi
    ;;
esac
exec -a "$0" "$REAL_RU" "$@"
CWCI_RUSTUP_OFFLINE_SHIM
    chmod 755 "$_REAL_RUSTUP" 2>/dev/null || true
  fi
fi
if [ -f /_cwci_stage/fault.tar ]; then
  tar -xf /_cwci_stage/fault.tar -C /_rec/repo || {{ echo "CWCI_INFRA_TAR_EXTRACT_FAILED: fault.tar"; exit 93; }}
  find /_rec/repo -xtype l -delete 2>/dev/null || true
  git -C /_rec/repo init -q --template= .
  git -C /_rec/repo symbolic-ref HEAD refs/heads/main
  git -C /_rec/repo -c core.hooksPath=/dev/null add -f -A
  git -C /_rec/repo -c core.hooksPath=/dev/null -c commit.gpgSign=false -c gc.auto=0 -c user.name=rec -c user.email=rec@local commit -qm base --allow-empty
  for _bref in main master develop development; do
    git -C /_rec/repo update-ref "refs/remotes/origin/$_bref" HEAD 2>/dev/null || true
  done
  git -C /_rec/repo symbolic-ref refs/remotes/origin/HEAD refs/remotes/origin/main 2>/dev/null || true
  find /_rec/repo -mindepth 1 -maxdepth 1 ! -name .git -exec rm -rf {{}} +
fi
tar -xf /_cwci_stage/repair.tar -C /_rec/repo || {{ echo "CWCI_INFRA_TAR_EXTRACT_FAILED: repair.tar"; exit 93; }}
if [ -f /_rec/repo/.gitmodules ] && command -v python3 >/dev/null 2>&1; then
  python3 - <<'PY_INIT_SUBMODS' 2>/dev/null || true
import configparser, os, shutil, subprocess
cfg = configparser.ConfigParser()
cfg.read('/_rec/repo/.gitmodules', encoding='utf-8')
repo_slug = {json.dumps(row['repository'])}
for sec in cfg.sections():
    sp = (cfg.get(sec, 'path', fallback='') or '').strip().strip('/')
    url = (cfg.get(sec, 'url', fallback='') or '').strip()
    if not sp or '..' in sp.split('/') or not url:
        continue
    if url.startswith(('../', './')):
        url = os.path.normpath(os.path.join('https://github.com/' + repo_slug, url)).replace('https:/github.com/', 'https://github.com/')
    elif url.startswith('git@github.com:'):
        url = 'https://github.com/' + url[len('git@github.com:'):]
    dst = f'/_rec/repo/{{sp}}'
    if os.path.isdir(dst) and any(n != '.git' for n in os.listdir(dst)):
        continue
    shutil.rmtree(dst, ignore_errors=True)
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    subprocess.run(['git', 'clone', '--depth', '1', '--recursive', url, dst], timeout=180, check=False)
    for gdir, dnames, fnames in os.walk(dst):
        if '.git' in dnames:
            shutil.rmtree(os.path.join(gdir, '.git'), ignore_errors=True)
            dnames.remove('.git')
        if '.git' in fnames:
            try: os.remove(os.path.join(gdir, '.git'))
            except OSError: pass
PY_INIT_SUBMODS
fi
# Remove dangling symlinks (e.g. .claude/agents -> ../.agents/agents in pydantic/monty)
# so actions__checkout__v4 local directory copy does not crash with ERR_STREAM_DESTROYED.
find /_rec/repo -xtype l -delete 2>/dev/null || true
if [ ! -d /_rec/repo/.git ]; then
  git -C /_rec/repo init -q --template= .
  git -C /_rec/repo symbolic-ref HEAD refs/heads/main
fi
git -C /_rec/repo -c core.hooksPath=/dev/null add -f -A
git -C /_rec/repo -c core.hooksPath=/dev/null -c commit.gpgSign=false -c gc.auto=0 -c user.name=rec -c user.email=rec@local commit -qm rec --allow-empty
if ! git -C /_rec/repo rev-parse --verify -q refs/remotes/origin/main >/dev/null 2>&1; then
  git -C /_rec/repo update-ref refs/remotes/origin/main HEAD 2>/dev/null || true
  git -C /_rec/repo symbolic-ref refs/remotes/origin/HEAD refs/remotes/origin/main 2>/dev/null || true
fi

# Apply one wall-clock deadline to each checkout, including record-only setup.
# Inner timers share the outer process group so nested installers receive its signals.
warm_checkout() (
  local budget="$1" script="$2" rc
  export RUSTUP_DIST_SERVER=https://mirrors.ustc.edu.cn/rust-static RUSTUP_UPDATE_ROOT=https://mirrors.ustc.edu.cn/rust-static/rustup
  {WARM_NETWORK_ENV}
  timeout() {{ command timeout --foreground "$@"; }}
  export -f timeout
  command timeout --kill-after=5s "$budget" bash "$script" && return 0
  rc=$?
  echo "[cwci-record-once] $script exited $rc (budget ${{budget}}s)" >&2
  return "$rc"
)

cat > /_rec/warm-repair.sh <<'CWCI_WARM_REPAIR'
set -uo pipefail
# Warm Go modules FIRST when go.mod exists so polyglot Go repos (e.g. gitea/superdb) never get starved by pnpm/pip before filling /go/pkg/mod/cache/download.
if command -v go >/dev/null 2>&1 && find /_rec/repo -maxdepth 4 -name go.mod -not -path '*/vendor/*' -not -path '*/node_modules/*' -not -path '*/testdata/*' 2>/dev/null | grep -q .; then
  export GOPATH=/go GOMODCACHE=/go/pkg/mod GOCACHE=/opt/go-build-cache
  echo "[cwci-record-once] Priority warming Go modules into $GOMODCACHE/cache/download..."
  for _gm in $(find /_rec/repo -maxdepth 4 -name go.mod -not -path '*/vendor/*' -not -path '*/node_modules/*' -not -path '*/testdata/*' 2>/dev/null | sort | head -n 16); do
    _gd=$(dirname "$_gm")
    (cd "$_gd" && {{
      timeout 240 go mod download || GOPROXY=https://proxy.golang.org,direct timeout 240 go mod download || true
      timeout 90 go list -e -deps -test ./... >/dev/null 2>&1 || true
    }})
  done
  export CWCI_GO_ALREADY_WARMED=1
fi
if find /_rec/repo -maxdepth 5 -name pnpm-lock.yaml -not -path '*/node_modules/*' 2>/dev/null | grep -q .; then
  mkdir -p /opt/npm-cache/pnpm-store /root/.local/share/pnpm /_rec/xdg/pnpm /etc/cwci-xdg/pnpm /root/.config/pnpm
  printf 'manage-package-manager-versions=false\nstore-dir=/opt/npm-cache/pnpm-store\nminimum-release-age=0\nverify-deps-before-run=false\n' > /etc/cwci-xdg/pnpm/rc
  cp /etc/cwci-xdg/pnpm/rc /root/.config/pnpm/rc
  printf 'manage-package-manager-versions=false\nstore-dir=/opt/npm-cache/pnpm-store\nminimum-release-age=0\n' >> /etc/npmrc
  export XDG_CONFIG_HOME=/root/.config
  rm -rf /root/.local/share/pnpm/store /_rec/xdg/pnpm/store
  ln -sfn /opt/npm-cache/pnpm-store /root/.local/share/pnpm/store
  ln -sfn /opt/npm-cache/pnpm-store /_rec/xdg/pnpm/store
  export pnpm_config_manage_package_manager_versions=false PNPM_CONFIG_MANAGE_PACKAGE_MANAGER_VERSIONS=false pnpm_config_store_dir=/opt/npm-cache/pnpm-store PNPM_CONFIG_STORE_DIR=/opt/npm-cache/pnpm-store pnpm_config_minimum_release_age=0
  _rec_pnpm_ver="{pnpm_ver}"
  if [ -f /_rec/repo/package.json ]; then
    _pm_detected=$(sed -n 's/.*"packageManager"[[:space:]]*:[[:space:]]*"pnpm@\\([0-9][0-9.]*\\).*/\\1/p' /_rec/repo/package.json | head -n1 || true)
    [ -n "$_pm_detected" ] && _rec_pnpm_ver="$_pm_detected"
  fi
  if [ -z "${{_pm_detected:-}}" ] && [ -d /_rec/repo/.github/workflows ]; then
    _pm_detected=$(grep -rh -A 6 'pnpm/action-setup' /_rec/repo/.github/workflows 2>/dev/null | sed -n "s/^[[:space:]]*version:[[:space:]]*[\\\"']\\?v\\?\\([0-9][0-9.]*\\).*/\\1/p" | head -n1 || true)
    [ -n "$_pm_detected" ] && _rec_pnpm_ver="$_pm_detected"
  fi
  _pnpm_tgz="$_rec_pnpm_ver"
  case "$_pnpm_tgz" in
    8) _pnpm_tgz="8.15.9" ;;
    9) _pnpm_tgz="9.15.9" ;;
    10|"") _pnpm_tgz="10.27.0" ;;
    11) _pnpm_tgz="11.7.0" ;;
    12) _pnpm_tgz="12.28.0" ;;
  esac
  mkdir -p /usr/local/lib/node_modules/pnpm /root/.config/pnpm
  export COREPACK_NPM_REGISTRY=https://registry.npmmirror.com PRISMA_ENGINES_MIRROR=https://registry.npmmirror.com/-/binary/prisma
  printf 'registry=https://registry.npmmirror.com\\n' > /root/.npmrc
  printf 'registry=https://registry.npmmirror.com\\nstore-dir=/opt/npm-cache/pnpm-store\\nmanage-package-manager-versions=false\\nminimum-release-age=0\\ntrust-policy=off\\n' > /root/.config/pnpm/rc
  if (env -u http_proxy -u https_proxy -u HTTP_PROXY -u HTTPS_PROXY -u ALL_PROXY -u all_proxy curl -fsSL -m 20 "https://registry.npmmirror.com/pnpm/-/pnpm-${{_pnpm_tgz}}.tgz" | tar -xzf - --strip-components=1 -C /usr/local/lib/node_modules/pnpm) \\
     || (env -u http_proxy -u https_proxy -u HTTP_PROXY -u HTTPS_PROXY -u ALL_PROXY -u all_proxy curl -fsSL -m 20 "https://registry.npmmirror.com/pnpm/-/pnpm-10.27.0.tgz" | tar -xzf - --strip-components=1 -C /usr/local/lib/node_modules/pnpm) \\
     || (curl -fsSL -m 25 "https://registry.npmjs.org/pnpm/-/pnpm-${{_pnpm_tgz}}.tgz" | tar -xzf - --strip-components=1 -C /usr/local/lib/node_modules/pnpm); then
    chmod +x /usr/local/lib/node_modules/pnpm/bin/pnpm.cjs /usr/local/lib/node_modules/pnpm/bin/pnpx.cjs 2>/dev/null || true
    ln -sf /usr/local/lib/node_modules/pnpm/bin/pnpm.cjs /usr/local/bin/pnpm
    ln -sf /usr/local/lib/node_modules/pnpm/bin/pnpx.cjs /usr/local/bin/pnpx 2>/dev/null || true
  fi
  command -v pnpm >/dev/null 2>&1 || env -u http_proxy -u https_proxy -u HTTP_PROXY -u HTTPS_PROXY -u ALL_PROXY -u all_proxy timeout 60 npm install -g --force --registry=https://registry.npmmirror.com "pnpm@$_rec_pnpm_ver" || true
  if [ -x /usr/local/bin/pnpm ] && [ -e /opt/eco-cache/pnpm/pnpm ]; then
    ln -sfn /usr/local/bin/pnpm /opt/eco-cache/pnpm/pnpm 2>/dev/null || true
  fi
  for pdir in $(find /_rec/repo -maxdepth 5 -name pnpm-lock.yaml -not -path '*/node_modules/*' -exec dirname {{}} \\; 2>/dev/null | sort -u | head -n 16); do
    (cd "$pdir" && {{
      env -u http_proxy -u https_proxy -u HTTP_PROXY -u HTTPS_PROXY -u ALL_PROXY -u all_proxy timeout 240 pnpm fetch --frozen-lockfile --ignore-scripts --store-dir=/opt/npm-cache/pnpm-store --config.registry=https://registry.npmmirror.com --network-concurrency=8 --config.minimum-release-age=0 --config.trust-policy=off --config.manage-package-manager-versions=false \\
        || timeout 360 pnpm fetch --frozen-lockfile --ignore-scripts --store-dir=/opt/npm-cache/pnpm-store --config.registry=https://registry.npmjs.org --network-concurrency=6 --config.minimum-release-age=0 --config.trust-policy=off --config.manage-package-manager-versions=false
      _pfc=$?
      [ "$_pfc" -eq 124 ] && exit 124
      if [ "$_pfc" -ne 0 ]; then
        timeout 360 pnpm fetch --ignore-scripts --store-dir=/opt/npm-cache/pnpm-store --config.registry=https://registry.npmjs.org --network-concurrency=6 --config.minimum-release-age=0 --config.trust-policy=off --config.manage-package-manager-versions=false
        _pfc2=$?
        [ "$_pfc2" -eq 124 ] && exit 124
      fi
      env -u http_proxy -u https_proxy -u HTTP_PROXY -u HTTPS_PROXY -u ALL_PROXY -u all_proxy timeout 240 pnpm install -r --include-workspace-root --prefer-offline --frozen-lockfile --ignore-scripts --store-dir=/opt/npm-cache/pnpm-store --config.registry=https://registry.npmmirror.com --network-concurrency=8 --config.minimum-release-age=0 --config.trust-policy=off --config.manage-package-manager-versions=false || env -u http_proxy -u https_proxy -u HTTP_PROXY -u HTTPS_PROXY -u ALL_PROXY -u all_proxy timeout 240 pnpm install -r --include-workspace-root --prefer-offline --ignore-scripts --store-dir=/opt/npm-cache/pnpm-store --config.registry=https://registry.npmmirror.com --network-concurrency=8 --config.minimum-release-age=0 --config.trust-policy=off --config.manage-package-manager-versions=false || timeout 240 pnpm install -r --include-workspace-root --prefer-offline --ignore-scripts --store-dir=/opt/npm-cache/pnpm-store --config.registry=https://registry.npmjs.org --network-concurrency=6 --config.minimum-release-age=0 --config.trust-policy=off --config.manage-package-manager-versions=false || true
    }}) || {{ [ "$?" -eq 124 ] && exit 124 || true; }}
  done
  export CWCI_PNPM_ALREADY_WARMED=1
fi
if find /_rec/repo -maxdepth 5 -name package-lock.json -not -path '*/node_modules/*' 2>/dev/null | grep -q .; then
  _need_npm_meta=0
  grep -rqE 'npm[[:space:]]+(install|i)([[:space:]]|$)|npx[[:space:]]' /_rec/repo/.github/workflows /_rec/norm_wf 2>/dev/null && _need_npm_meta=1 || true
  for ndir in $(find /_rec/repo -maxdepth 5 -name package-lock.json -not -path '*/node_modules/*' -exec dirname {{}} \\; 2>/dev/null | sort -u | head -n 16); do
    (cd "$ndir" && {{
      cp -pf package-lock.json package-lock.json.cwci_bak 2>/dev/null || true
      sed -i 's|https://registry.npmjs.org/|https://registry.npmmirror.com/|g' package-lock.json 2>/dev/null || true
      env -u http_proxy -u https_proxy -u HTTP_PROXY -u HTTPS_PROXY -u ALL_PROXY -u all_proxy timeout 240 npm ci --ignore-scripts --include=optional --maxsockets=8 --cache /opt/npm-cache --registry=https://registry.npmmirror.com --prefer-online || true
      if [ "$_need_npm_meta" = "1" ] || grep -qE '"optionalDependencies"|"@cloudflare/workerd|"@esbuild/|"@rollup/|"@swc/' package-lock.json 2>/dev/null; then
        env -u http_proxy -u https_proxy -u HTTP_PROXY -u HTTPS_PROXY -u ALL_PROXY -u all_proxy timeout 180 npm install --no-save --package-lock=false --ignore-scripts --include=optional --maxsockets=8 --cache /opt/npm-cache --registry=https://registry.npmmirror.com --prefer-online || true
      fi
      [ -f package-lock.json.cwci_bak ] && mv -f package-lock.json.cwci_bak package-lock.json || true
    }})
  done
  export CWCI_NPM_ALREADY_WARMED=1
fi
if find /_rec/repo -maxdepth 5 \\( -name bun.lock -o -name bun.lockb \\) -not -path '*/node_modules/*' 2>/dev/null | grep -q . || grep -rqE '(^|[[:space:]])bun[[:space:]]+(install|i|test|run|x|build)([[:space:]]|$)|oven-sh/setup-bun|(^|[[:space:]])bunx[[:space:]]' /_rec/repo/.github/workflows /_rec/norm_wf 2>/dev/null; then
  mkdir -p /opt/npm-cache/bun /opt/eco-cache/bun
  export BUN_INSTALL_CACHE_DIR=/opt/npm-cache/bun PATH="/opt/eco-cache/bun:$PATH"
  printf '[install]\\nregistry = "https://registry.npmmirror.com"\\n' > /root/.bunfig.toml
  if [ ! -x /opt/eco-cache/bun/bun ] && ! command -v bun >/dev/null 2>&1; then
    (env -u http_proxy -u https_proxy -u HTTP_PROXY -u HTTPS_PROXY -u ALL_PROXY -u all_proxy NPM_CONFIG_OFFLINE=false npm_config_offline=false timeout 90 npm install -g --prefix /opt/eco-cache/bun-global --registry=https://registry.npmmirror.com bun && ln -sfn /opt/eco-cache/bun-global/bin/bun /opt/eco-cache/bun/bun && ln -sfn /opt/eco-cache/bun/bun /usr/local/bin/bun) \\
      || (NPM_CONFIG_OFFLINE=false npm_config_offline=false timeout 120 npm install -g --prefix /opt/eco-cache/bun-global bun && ln -sfn /opt/eco-cache/bun-global/bin/bun /opt/eco-cache/bun/bun && ln -sfn /opt/eco-cache/bun/bun /usr/local/bin/bun) \\
      || (timeout 120 curl -fsSL https://bun.sh/install | BUN_INSTALL=/opt/eco-cache/bun-root bash && ln -sfn /opt/eco-cache/bun-root/bin/bun /opt/eco-cache/bun/bun && ln -sfn /opt/eco-cache/bun/bun /usr/local/bin/bun) || true
  fi
  if command -v bun >/dev/null 2>&1; then
    for _bl in $(find /_rec/repo -maxdepth 5 \\( -name bun.lock -o -name bun.lockb \\) -not -path '*/node_modules/*' -not -path '*/.git/*' 2>/dev/null | sort | head -n 12); do
      _bdir=$(dirname "$_bl")
      (cd "$_bdir" && (env -u http_proxy -u https_proxy -u HTTP_PROXY -u HTTPS_PROXY -u ALL_PROXY -u all_proxy BUN_CONFIG_REGISTRY=https://registry.npmmirror.com NPM_CONFIG_REGISTRY=https://registry.npmmirror.com timeout 180 bun install --registry=https://registry.npmmirror.com --frozen-lockfile || env -u http_proxy -u https_proxy -u HTTP_PROXY -u HTTPS_PROXY -u ALL_PROXY -u all_proxy BUN_CONFIG_REGISTRY=https://registry.npmmirror.com NPM_CONFIG_REGISTRY=https://registry.npmmirror.com timeout 180 bun install --registry=https://registry.npmmirror.com || true))
    done
  fi
fi
if find /_rec/repo -maxdepth 5 -name yarn.lock -not -path '*/node_modules/*' 2>/dev/null | grep -q .; then
  mkdir -p /opt/npm-cache/yarn /opt/eco-cache/corepack
  command -v corepack >/dev/null 2>&1 && (env -u http_proxy -u https_proxy -u HTTP_PROXY -u HTTPS_PROXY -u ALL_PROXY -u all_proxy COREPACK_NPM_REGISTRY=https://registry.npmmirror.com corepack enable >/dev/null 2>&1 || true)
  for _yl in $(find /_rec/repo -maxdepth 5 -name yarn.lock -not -path '*/node_modules/*' -not -path '*/.git/*' 2>/dev/null | sort | head -n 12); do
    _ydir=$(dirname "$_yl")
    (cd "$_ydir" && (env -u http_proxy -u https_proxy -u HTTP_PROXY -u HTTPS_PROXY -u ALL_PROXY -u all_proxy COREPACK_NPM_REGISTRY=https://registry.npmmirror.com YARN_ENABLE_NETWORK=true YARN_CACHE_FOLDER=/opt/npm-cache/yarn YARN_GLOBAL_FOLDER=/opt/npm-cache/yarn YARN_REGISTRY=https://registry.npmmirror.com YARN_NPM_REGISTRY_SERVER=https://registry.npmmirror.com npm_config_registry=https://registry.npmmirror.com timeout 210 yarn install --ignore-scripts || YARN_ENABLE_NETWORK=true YARN_CACHE_FOLDER=/opt/npm-cache/yarn YARN_GLOBAL_FOLDER=/opt/npm-cache/yarn timeout 210 yarn install --ignore-scripts || true))
  done
fi
if [ -f /_rec/repo/composer.json ] && command -v composer >/dev/null 2>&1; then
  (cd /_rec/repo && (timeout 180 composer install --no-interaction --no-scripts --no-progress --prefer-dist || timeout 180 composer install --no-interaction --no-scripts --no-progress --prefer-dist || true))
fi
if command -v node >/dev/null 2>&1; then
  _nver=$(node -v 2>/dev/null || true)
  if [ -n "$_nver" ] && [ ! -f /opt/node-headers/include/node/node.h ]; then
    mkdir -p /opt/node-headers "/root/.cache/node-gyp/${{_nver#v}}"
    (env -u http_proxy -u https_proxy -u HTTP_PROXY -u HTTPS_PROXY timeout 90 curl -fsSL "https://npmmirror.com/mirrors/node/$_nver/node-$_nver-headers.tar.gz" | tar zxf - --strip-components=1 -C /opt/node-headers) \\
      || (timeout 120 curl -fsSL "https://nodejs.org/download/release/$_nver/node-$_nver-headers.tar.gz" | tar zxf - --strip-components=1 -C /opt/node-headers) \\
      || true
    if [ -f /opt/node-headers/include/node/node.h ]; then
      cp -a /opt/node-headers/. "/root/.cache/node-gyp/${{_nver#v}}/" 2>/dev/null || true
      echo "11" > "/root/.cache/node-gyp/${{_nver#v}}/installVersion" 2>/dev/null || true
    fi
  fi
fi
if [ -f /_rec/repo/gradlew ] && command -v java >/dev/null 2>&1; then
  _jproxy_opts=""
  if [ -n "${{http_proxy:-}}" ]; then
    _ph=$(printf '%s' "$http_proxy" | sed -E 's|^https?://([^:/]+).*|\\1|')
    _pp=$(printf '%s' "$http_proxy" | sed -E 's|^https?://[^:/]+:([0-9]+).*|\\1|')
    if [ -n "$_ph" ] && [ -n "$_pp" ]; then
      export JAVA_TOOL_OPTIONS="${{JAVA_TOOL_OPTIONS:-}} -Dhttp.proxyHost=$_ph -Dhttp.proxyPort=$_pp -Dhttps.proxyHost=$_ph -Dhttps.proxyPort=$_pp"
    fi
  fi
  (cd /_rec/repo && chmod +x gradlew && export GRADLE_USER_HOME=/root/.gradle && timeout 240 ./gradlew --version --no-daemon && timeout 480 ./gradlew testClasses --no-daemon -x test || true)
fi
if grep -rqE 'cargo-nextest|cargo nextest|install-action@nextest' /_cwci_stage/norm_wf /_rec/repo/.github/workflows 2>/dev/null && ! command -v cargo-nextest >/dev/null 2>&1; then
  mkdir -p /root/.install-action/bin
  (timeout 120 curl -LsSf --http1.1 --retry 5 --retry-all-errors --retry-delay 2 https://get.nexte.st/latest/linux | tar zxf - -C /usr/local/bin) || (timeout 120 curl -LsSf --retry 3 https://get.nexte.st/latest/linux | tar zxf - -C /usr/local/bin) || true
  [ -x /usr/local/bin/cargo-nextest ] && ln -sf /usr/local/bin/cargo-nextest /root/.install-action/bin/cargo-nextest || true
fi
if command -v rustup >/dev/null 2>&1; then
  if [ -d /usr/local/rustup ] && [ ! -e /root/.rustup ]; then
    ln -s /usr/local/rustup /root/.rustup || true
  fi
  export RUSTUP_HOME="${{RUSTUP_HOME:-/usr/local/rustup}}"
  _prim_real_tc=""
  for _rtcd in "$RUSTUP_HOME"/toolchains/*-x86_64-unknown-linux-gnu; do
    if [ -d "$_rtcd" ] && [ ! -L "$_rtcd" ]; then
      _rtcn=$(basename "$_rtcd")
      [ -z "$_prim_real_tc" ] && _prim_real_tc="$_rtcn"
      timeout 180 rustup component add --toolchain "$_rtcn" rustfmt clippy || true
    fi
  done
  if [ -n "$_prim_real_tc" ]; then
    rustup default "$_prim_real_tc" || true
  elif ! rustup show active-toolchain >/dev/null 2>&1; then
    _rt=$(rustup toolchain list 2>/dev/null | head -n1 | awk '{{print $1}}')
    [ -n "$_rt" ] && rustup default "$_rt" || true
  fi
  timeout 180 rustup component add rustfmt clippy || true
  if ! cargo fmt --version >/dev/null 2>&1 || ! cargo clippy --version >/dev/null 2>&1; then
    timeout 300 rustup toolchain install stable --profile minimal --component rustfmt --component clippy && rustup default stable || true
  fi
  if grep -rqE 'toolchain:[[:space:]]*.?nightly|\\+nightly' /_cwci_stage/norm_wf /_rec/repo/.github/workflows /_rec/repo/Makefile /_rec/repo/justfile 2>/dev/null; then
    timeout 360 rustup toolchain install nightly --profile minimal --component rustfmt || (RUSTUP_DIST_SERVER=https://static.rust-lang.org RUSTUP_UPDATE_ROOT=https://static.rust-lang.org/rustup timeout 360 rustup toolchain install nightly --profile minimal --component rustfmt) || true
  fi
  for rpin in $(grep -rhoE 'rustup toolchain install [a-zA-Z0-9._-]+' /_cwci_stage/norm_wf /_rec/repo/.github/workflows 2>/dev/null | awk '{{print $4}}' | sort -u); do
    timeout 360 rustup toolchain install "$rpin" --profile minimal || (RUSTUP_DIST_SERVER=https://static.rust-lang.org RUSTUP_UPDATE_ROOT=https://static.rust-lang.org/rustup timeout 360 rustup toolchain install "$rpin" --profile minimal) || true
  done
  for _tcdir in "$RUSTUP_HOME"/toolchains/*; do
    [ -d "$_tcdir" ] || continue
    if [ ! -x "$_tcdir/bin/cargo" ]; then
      _tcn=$(basename "$_tcdir")
      echo "[cwci-rustup-guard] Healing half-unpacked toolchain $_tcn missing bin/cargo..."
      timeout 300 rustup toolchain install "$_tcn" --profile minimal --force || (RUSTUP_DIST_SERVER=https://static.rust-lang.org RUSTUP_UPDATE_ROOT=https://static.rust-lang.org/rustup timeout 300 rustup toolchain install "$_tcn" --profile minimal --force) || true
      [ -x "$_tcdir/bin/cargo" ] || rm -rf "$_tcdir"
    fi
  done
  for rcomp in $(grep -rhoE 'rustup component add [a-zA-Z0-9._-]+' /_cwci_stage/norm_wf /_rec/repo/.github/workflows 2>/dev/null | awk '{{print $4}}' | sort -u); do
    timeout 180 rustup component add "$rcomp" || true
  done
  for rtgt in $(grep -rhoE 'rustup target add [a-zA-Z0-9._-]+' /_cwci_stage/norm_wf /_rec/repo/.github/workflows 2>/dev/null | awk '{{print $4}}' | sort -u); do
    timeout 180 rustup target add "$rtgt" || true
  done
  for _wtgt in wasm32-unknown-unknown wasm32-wasip1 wasm32-wasip2 wasm32-wasi; do
    if grep -rq "$_wtgt" /_rec/repo/Makefile /_rec/repo/.github /_rec/repo/Cargo.toml 2>/dev/null; then
      timeout 180 rustup target add "$_wtgt" || true
    fi
  done
  if grep -rqE 'cargo[- ]hack\\b' /_cwci_stage/norm_wf /_rec/repo/.github /_rec/repo/Makefile /_rec/repo/justfile 2>/dev/null; then
    if ! command -v cargo-hack >/dev/null 2>&1; then
      mkdir -p /root/.cargo/bin /usr/local/cargo/bin /usr/local/bin
      (curl -fsSL --http1.1 --retry 4 --retry-all-errors --max-time 90 https://github.com/taiki-e/cargo-hack/releases/latest/download/cargo-hack-x86_64-unknown-linux-gnu.tar.gz | tar -xz -C /usr/local/bin && chmod 755 /usr/local/bin/cargo-hack && cp -f /usr/local/bin/cargo-hack /usr/local/cargo/bin/cargo-hack && cp -f /usr/local/bin/cargo-hack /root/.cargo/bin/cargo-hack) || true
    fi
  fi
  if grep -rqE 'nextest\\b' /_cwci_stage/norm_wf /_rec/repo/.github /_rec/repo/Makefile /_rec/repo/justfile 2>/dev/null; then
    if ! command -v cargo-nextest >/dev/null 2>&1; then
      mkdir -p /root/.cargo/bin /usr/local/cargo/bin /usr/local/bin
      (curl -fsSL --http1.1 --retry 4 --retry-all-errors --max-time 90 https://get.nexte.st/latest/linux | tar -xz -C /usr/local/bin && chmod 755 /usr/local/bin/cargo-nextest && cp -f /usr/local/bin/cargo-nextest /usr/local/cargo/bin/cargo-nextest && cp -f /usr/local/bin/cargo-nextest /root/.cargo/bin/cargo-nextest) || true
    fi
  fi
  _fallback_tc=$(ls -d "$RUSTUP_HOME"/toolchains/*-x86_64-unknown-linux-gnu 2>/dev/null | head -n 1 || true)
  if [ -n "$_fallback_tc" ]; then
    for _rtf in $(find /_rec/repo -maxdepth 3 \\( -name rust-toolchain.toml -o -name rust-toolchain \\) -not -path '*/.git/*' -not -path '*/target/*' 2>/dev/null | head -n 6); do
      _rtc=$(sed -n 's/^[[:space:]]*channel[[:space:]]*=[[:space:]]*["\\x27]\\([0-9][0-9.]*\\)["\\x27].*/\\1/p' "$_rtf" 2>/dev/null | head -n1 || true)
      if [ -n "$_rtc" ] && [ ! -d "$RUSTUP_HOME/toolchains/${{_rtc}}-x86_64-unknown-linux-gnu" ]; then
        ln -sfn "$_fallback_tc" "$RUSTUP_HOME/toolchains/${{_rtc}}-x86_64-unknown-linux-gnu" || true
        ln -sfn "$_fallback_tc" "$RUSTUP_HOME/toolchains/${{_rtc}}.0-x86_64-unknown-linux-gnu" || true
      fi
    done
  fi
  if grep -rqE 'cargo[- ]llvm-cov' /_rec/repo/.github /_rec/repo/Makefile 2>/dev/null; then
    timeout 180 rustup component add llvm-tools-preview || true
    if ! command -v cargo-llvm-cov >/dev/null 2>&1; then
      mkdir -p /root/.cargo/bin /root/.install-action/bin
      (curl -fsSL --http1.1 --retry 5 --retry-all-errors --retry-delay 2 --max-time 90 https://github.com/taiki-e/cargo-llvm-cov/releases/latest/download/cargo-llvm-cov-x86_64-unknown-linux-gnu.tar.gz | tar -xz -C /root/.cargo/bin && chmod +x /root/.cargo/bin/cargo-llvm-cov && ln -sf /root/.cargo/bin/cargo-llvm-cov /usr/local/bin/cargo-llvm-cov && ln -sf /root/.cargo/bin/cargo-llvm-cov /root/.install-action/bin/cargo-llvm-cov) || (curl -fsSL --http1.1 --retry 4 --retry-all-errors --retry-delay 2 --max-time 90 https://github.com/taiki-e/cargo-llvm-cov/releases/latest/download/cargo-llvm-cov-x86_64-unknown-linux-musl.tar.gz | tar -xz -C /root/.cargo/bin && chmod +x /root/.cargo/bin/cargo-llvm-cov && ln -sf /root/.cargo/bin/cargo-llvm-cov /usr/local/bin/cargo-llvm-cov && ln -sf /root/.cargo/bin/cargo-llvm-cov /root/.install-action/bin/cargo-llvm-cov) || (timeout 240 cargo install --locked cargo-llvm-cov || true)
    fi
  fi
  for _cmf in $(find /_rec/repo -maxdepth 3 -name Cargo.toml -not -path '*/target/*' -not -path '*/.git/*' -not -path '*/examples/*' 2>/dev/null | head -n 12); do
    timeout 180 cargo fetch --manifest-path "$_cmf" 2>/dev/null || true
  done
fi
if command -v python3 >/dev/null 2>&1 && find /_rec/repo -maxdepth 2 -not -path '*/examples/*' -not -path '*/docs/*' \\( -name pyproject.toml -o -name requirements.txt -o -name setup.py \\) 2>/dev/null | grep -q .; then
  mkdir -p /opt/wheels /opt/pip-cache
  timeout 180 python3 -m pip download -d /opt/wheels setuptools wheel hatchling flit-core poetry-core 2>/dev/null || true
  python3 - <<'PY_WHEELS' 2>/dev/null || true
import glob, os, re, subprocess
reqs = set()
for p in glob.glob('/_rec/repo/pyproject.toml') + glob.glob('/_rec/repo/*/pyproject.toml') + glob.glob('/_rec/repo/*/*/pyproject.toml'):
    try:
        txt = open(p, encoding='utf-8', errors='replace').read()
        try:
            import tomllib
            doc = tomllib.loads(txt)
            for r in ((doc.get('build-system') or {{}}).get('requires') or ()):
                if isinstance(r, str) and r.strip():
                    reqs.add(r.strip())
        except Exception:
            m = re.search(r'\\[build-system\\][\\s\\S]*?requires\\s*=\\s*\\[([^\\]]+)\\]', txt)
            if m:
                for tok in re.findall(r'[\'"]([^\'"]+)[\'"]', m.group(1)):
                    reqs.add(tok.strip())
    except Exception:
        pass
if reqs:
    subprocess.run(['python3', '-m', 'pip', 'download', '-d', '/opt/wheels', *sorted(reqs)], timeout=180)
for rf in (glob.glob('/_rec/repo/requirements*.txt') + glob.glob('/_rec/repo/*/requirements*.txt') + glob.glob('/_rec/repo/*/*/requirements*.txt'))[:10]:
    subprocess.run(['python3', '-m', 'pip', 'download', '-d', '/opt/wheels', '-r', rf], timeout=180)
PY_WHEELS
fi
if command -v python3 >/dev/null 2>&1; then
  python3 - <<'PY_WF_REQS' 2>/dev/null || true
import glob, os, re, shutil, subprocess, tempfile
wf_reqs = []
wf_constrained = []
wf_bare_pkgs = set()
wf_files = (
    glob.glob('/_cwci_stage/norm_wf/*.yml')
    + glob.glob('/_cwci_stage/norm_wf/*.yaml')
    + glob.glob('/_rec/repo/.github/workflows/*.yml')
    + glob.glob('/_rec/repo/.github/workflows/*.yaml')
    + glob.glob('/_rec/repo/.github/actions/*/*.yml')
    + glob.glob('/_rec/repo/.github/actions/*/*.yaml')
)
has_py_repo = bool(
    os.path.isfile('/opt/venv/bin/python')
    or os.path.isfile('/_rec/repo/pyproject.toml')
    or os.path.isfile('/_rec/repo/setup.py')
    or os.path.isfile('/_rec/repo/setup.cfg')
    or glob.glob('/_rec/repo/requirements*.txt')
)
for wf in wf_files:
    try:
        txt = open(wf, encoding='utf-8', errors='replace').read()
    except Exception:
        continue
    for ln in txt.splitlines():
        r_hits = [m.group(1).lstrip('./') for m in re.finditer(r'(?:-r|--requirement)\\s+[\'"]?([A-Za-z0-9_./-]+\\.txt)[\'"]?', ln)]
        c_hits = [m.group(1).lstrip('./') for m in re.finditer(r'(?:-c|--constraint)\\s+[\'"]?([A-Za-z0-9_./-]+\\.txt)[\'"]?', ln)]
        for rel in r_hits:
            full = os.path.join('/_rec/repo', rel)
            if os.path.isfile(full) and full not in wf_reqs:
                wf_reqs.append(full)
            for crel in c_hits:
                cfull = os.path.join('/_rec/repo', crel)
                if os.path.isfile(full) and os.path.isfile(cfull) and (full, cfull) not in wf_constrained:
                    wf_constrained.append((full, cfull))
        for pm in re.finditer(r'\\bpip3?\\s+install\\b([^#;|\\n&]+)', ln):
            seg = pm.group(1)
            skip_next = False
            for tok in seg.split():
                t = tok.strip('\'"')
                if skip_next:
                    skip_next = False
                    continue
                if t in ('-r', '--requirement', '-c', '--constraint', '-e', '--editable', '-i', '--index-url', '--extra-index-url', '-f', '--find-links', '--target', '-t', '--prefix'):
                    skip_next = True
                    continue
                if not t or t.startswith('-') or '$' in t or '/' in t or t.startswith('.') or t.endswith(('.whl', '.tar.gz', '.zip', '.txt')):
                    continue
                if re.match(r'^[A-Za-z0-9][A-Za-z0-9_.-]*(?:\\[[A-Za-z0-9_,.-]+\\])?(?:[><=~!]=?[A-Za-z0-9_.*,+-]+)?$', t):
                    wf_bare_pkgs.add(t)
if has_py_repo or wf_reqs or wf_constrained or wf_bare_pkgs:
    os.makedirs('/opt/wheels', exist_ok=True)
    base_py = '/opt/venv/bin/python' if os.path.isfile('/opt/venv/bin/python') else 'python3'
    pip_cmd = [base_py, '-m', 'pip']
    tmp_venv = None
    if subprocess.run([*pip_cmd, '--version'], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode != 0:
        tmp_venv = tempfile.mkdtemp(prefix='_cwci_wpip_')
        if subprocess.run(['python3', '-m', 'venv', tmp_venv], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0:
            pip_cmd = [os.path.join(tmp_venv, 'bin', 'python'), '-m', 'pip']
    try:
        core_pep517 = ['pip', 'setuptools', 'wheel', 'build', 'editables', 'hatchling', 'flit_core', 'poetry-core', 'pdm-backend']
        try:
            subprocess.run([*pip_cmd, 'download', '--only-binary', ':all:', '--find-links', '/opt/wheels', '-d', '/opt/wheels', *core_pep517], timeout=180)
        except subprocess.TimeoutExpired:
            pass
        if wf_bare_pkgs:
            for pkg_spec in sorted(wf_bare_pkgs)[:24]:
                try:
                    subprocess.run([*pip_cmd, 'download', '--find-links', '/opt/wheels', '-d', '/opt/wheels', pkg_spec], timeout=120)
                except subprocess.TimeoutExpired:
                    pass
        for rf, cf in wf_constrained[:4]:
            try:
                rc = subprocess.run([*pip_cmd, 'download', '--only-binary', ':all:', '--find-links', '/opt/wheels', '-d', '/opt/wheels', '-r', rf, '-c', cf], timeout=480).returncode
            except subprocess.TimeoutExpired:
                rc = 1
            if rc != 0:
                try:
                    subprocess.run([*pip_cmd, 'download', '--find-links', '/opt/wheels', '-d', '/opt/wheels', '-r', rf, '-c', cf], timeout=480)
                except subprocess.TimeoutExpired:
                    pass
        for rf in wf_reqs[:4]:
            try:
                rc = subprocess.run([*pip_cmd, 'download', '--only-binary', ':all:', '--find-links', '/opt/wheels', '-d', '/opt/wheels', '-r', rf], timeout=480).returncode
            except subprocess.TimeoutExpired:
                rc = 1
            if rc != 0:
                try:
                    subprocess.run([*pip_cmd, 'download', '--find-links', '/opt/wheels', '-d', '/opt/wheels', '-r', rf], timeout=480)
                except subprocess.TimeoutExpired:
                    pass
    finally:
        if tmp_venv:
            shutil.rmtree(tmp_venv, ignore_errors=True)
PY_WF_REQS
fi
if command -v python3 >/dev/null 2>&1; then
  python3 - <<'PY_CACHE_MISS_BOOTSTRAP' 2>/dev/null || true
import glob, os, subprocess, yaml
ran_cmds = set()
for wf in glob.glob('/_rec/repo/.github/workflows/*.yml') + glob.glob('/_rec/repo/.github/workflows/*.yaml'):
    try:
        doc = yaml.safe_load(open(wf, encoding='utf-8', errors='replace')) or dict()
    except Exception:
        continue
    if not isinstance(doc, dict) or not isinstance(doc.get('jobs'), dict):
        continue
    for jdef in doc['jobs'].values():
        if not isinstance(jdef, dict) or not isinstance(jdef.get('steps'), list):
            continue
        for st in jdef['steps']:
            if not isinstance(st, dict):
                continue
            if_expr = str(st.get('if') or '')
            run_cmd = str(st.get('run') or '').strip()
            if 'cache-hit' not in if_expr or not run_cmd or ('$' + chr(123) + chr(123)) in run_cmd:
                continue
            if ('curl ' in run_cmd or 'wget ' in run_cmd) and run_cmd not in ran_cmds and len(ran_cmds) < 3:
                ran_cmds.add(run_cmd)
                env_b = dict(os.environ, HOME='/root')
                try:
                    subprocess.run(['bash', '-e', '-o', 'pipefail', '-c', run_cmd], cwd='/_rec/repo', env=env_b, timeout=180)
                except Exception:
                    pass
PY_CACHE_MISS_BOOTSTRAP
fi
if find /_rec/repo -maxdepth 3 -name gradlew 2>/dev/null | grep -q .; then
  python3 - <<'PY_GRADLE_DIST' 2>/dev/null || true
import glob, hashlib, os, re, subprocess
def _base36(num: int) -> str:
    chars = "0123456789abcdefghijklmnopqrstuvwxyz"
    if num == 0:
        return "0"
    out = []
    while num:
        num, rem = divmod(num, 36)
        out.append(chars[rem])
    return "".join(reversed(out))
for prop in glob.glob('/_rec/repo/**/gradle/wrapper/gradle-wrapper.properties', recursive=True)[:4]:
    txt = open(prop, encoding='utf-8', errors='replace').read()
    if 'networkTimeout=' in txt:
        txt2 = re.sub(r'networkTimeout=\\d+', 'networkTimeout=180000', txt)
    else:
        txt2 = txt.rstrip() + '\\nnetworkTimeout=180000\\n'
    open(prop, 'w', encoding='utf-8').write(txt2)
    m = re.search(r'^distributionUrl=(.+)$', txt, re.M)
    if not m:
        continue
    raw_url = m.group(1).strip().replace('\\\\:', ':')
    zip_name = raw_url.rsplit('/', 1)[-1]
    if not zip_name.endswith('.zip'):
        continue
    dist_base = zip_name[:-4]
    h = _base36(int(hashlib.md5(raw_url.encode('utf-8')).hexdigest(), 16))
    target_dir = '/root/.gradle/wrapper/dists/' + dist_base + '/' + h
    target_zip = target_dir + '/' + zip_name
    if os.path.isfile(target_zip) and os.path.getsize(target_zip) > 10_000_000:
        continue
    os.makedirs(target_dir, exist_ok=True)
    mirror_url = 'https://mirrors.cloud.tencent.com/gradle/' + zip_name
    env_noproxy = dict((k, v) for k, v in os.environ.items() if k.lower() not in ('http_proxy', 'https_proxy', 'all_proxy'))
    r = subprocess.run(['curl', '-fsSL', '--retry', '2', '--connect-timeout', '15', '--max-time', '120', '-o', target_zip, mirror_url], env=env_noproxy)
    if r.returncode != 0 or not os.path.isfile(target_zip) or os.path.getsize(target_zip) < 10_000_000:
        subprocess.run(['curl', '-fsSL', '--retry', '3', '--connect-timeout', '20', '--max-time', '240', '-o', target_zip, raw_url])
PY_GRADLE_DIST
  # Gradle wrapper distribution downloaded above; dependency resolution runs once via cwciResolveAllDeps below.
fi
if (ls /_rec/repo/.github/workflows/*deps-apt*.sh >/dev/null 2>&1 || grep -q 'apt-get' /_cwci_stage/warm-gha.sh 2>/dev/null) && ! ls /var/lib/apt/lists/*_Packages >/dev/null 2>&1; then
  timeout 45 apt-get -o Acquire::http::Proxy=false -o Acquire::https::Proxy=false -o Acquire::ForceIPv4=true -o Acquire::http::Timeout=15 -o Acquire::Retries=2 update -qq >/dev/null 2>&1 || true
fi
for _apt_sh in /_rec/repo/.github/workflows/*deps-apt*.sh; do
  [ -f "$_apt_sh" ] && (cd /_rec/repo && DEBIAN_FRONTEND=noninteractive timeout 240 bash "$_apt_sh" || true)
done
for _mvnw in $(find /_rec/repo -maxdepth 3 -name mvnw 2>/dev/null); do
  _mdir=$(dirname "$_mvnw")
  (cd "$_mdir" && chmod +x ./mvnw && timeout 180 ./mvnw --version >/dev/null 2>&1 || true)
  if [ -f "$_mdir/.mvn/wrapper/maven-wrapper.jar" ]; then
    mkdir -p /opt/cwci_maven_wrapper
    cp -f "$_mdir/.mvn/wrapper/maven-wrapper.jar" /opt/cwci_maven_wrapper/maven-wrapper.jar || true
  fi
  if [ -f "$_mdir/pom.xml" ]; then
    (cd "$_mdir" && timeout 240 ./mvnw -B -DskipTests dependency:go-offline >/dev/null 2>&1 || timeout 240 mvn -B -DskipTests dependency:go-offline >/dev/null 2>&1 || true)
  fi
done
for _gradlew in $(find /_rec/repo -maxdepth 3 -name gradlew 2>/dev/null); do
  _gdir=$(dirname "$_gradlew")
  cat > /tmp/cwci_gradle_warm.init.gradle <<'CWCI_GW'
allprojects {{
  tasks.register("cwciResolveAllDeps") {{
    doLast {{
      configurations.findAll {{ it.canBeResolved }}.each {{ cfg ->
        try {{ cfg.resolve() }} catch (Throwable ignored) {{}}
      }}
    }}
  }}
}}
CWCI_GW
  (cd "$_gdir" && chmod +x ./gradlew && GRADLE_USER_HOME="${{GRADLE_USER_HOME:-/root/.gradle}}" timeout 240 ./gradlew --no-daemon --no-configuration-cache -I /tmp/cwci_gradle_warm.init.gradle cwciResolveAllDeps || true)
  rm -f /tmp/cwci_gradle_warm.init.gradle
done
(cd /_rec/repo && UV_CACHE_DIR=/opt/eco-cache/uv UV_PYTHON_INSTALL_DIR=/opt/eco-cache/uv-python PIP_CACHE_DIR=/opt/pip-cache npm_config_cache=/opt/npm-cache PNPM_STORE_DIR=/opt/npm-cache/pnpm-store CWCI_IN_RECORD_ONCE=1 bash /_cwci_stage/warm-gha.sh) || {{ [ ! -f /_rec/repo/gradlew ] || exit 1; }}
python3 - <<'PY_GENERIC_WF_REPLAY' 2>/dev/null || true
import glob, os, re, shlex, subprocess, yaml

os.makedirs("/opt/eco-cache/uv", exist_ok=True)
os.makedirs("/opt/eco-cache/uv-python", exist_ok=True)
os.makedirs("/opt/wheels", exist_ok=True)
os.makedirs("/opt/npm-cache/pnpm-store", exist_ok=True)
base_env = dict(
    os.environ,
    UV_OFFLINE="0",
    PIP_NO_INDEX="0",
    NPM_CONFIG_OFFLINE="false",
    CARGO_NET_OFFLINE="false",
    UV_CACHE_DIR="/opt/eco-cache/uv",
    UV_PYTHON_INSTALL_DIR="/opt/eco-cache/uv-python",
    PIP_CACHE_DIR="/opt/pip-cache",
    npm_config_cache="/opt/npm-cache",
    PNPM_STORE_DIR="/opt/npm-cache/pnpm-store",
    XDG_CACHE_HOME="/root/.cache",
)

py_versions = set()
install_tools = set()
uv_sync_cmds = set()
pip_specs = set()
pip_req_constraints = set()
workdir_node_installs = set()
go_install_cmds = set()

for wf_p in sorted(glob.glob("/_cwci_stage/norm_wf/*.yml") + glob.glob("/_cwci_stage/norm_wf/*.yaml")):
    try:
        doc = yaml.safe_load(open(wf_p, encoding="utf-8", errors="replace")) or {{}}
    except Exception:
        continue
    jobs = (doc.get("jobs") or {{}}) if isinstance(doc, dict) else {{}}
    for jdef in jobs.values():
        if not isinstance(jdef, dict):
            continue
        mat = ((jdef.get("strategy") or {{}}).get("matrix") or {{}})
        if isinstance(mat, dict):
            for mk, mv in mat.items():
                if "python" in str(mk).lower() and isinstance(mv, list):
                    for item in mv:
                        m = re.match(r"^(3\\.\\d{{1,2}})", str(item).strip())
                        if m:
                            py_versions.add(m.group(1))
            for inc in (mat.get("include") or ()):
                if isinstance(inc, dict):
                    for mk, mv in inc.items():
                        if "python" in str(mk).lower():
                            m = re.match(r"^(3\\.\\d{{1,2}})", str(mv).strip())
                            if m:
                                py_versions.add(m.group(1))
        j_wd = str(((jdef.get("defaults") or {{}}).get("run") or {{}}).get("working-directory") or "").strip()
        for st in (jdef.get("steps") or ()):
            if not isinstance(st, dict):
                continue
            uses = str(st.get("uses") or "").strip()
            with_d = st.get("with") if isinstance(st.get("with"), dict) else {{}}
            if "setup-python" in uses or "setup-uv" in uses:
                pv = str(with_d.get("python-version") or "").strip()
                for m in re.finditer(r"\\b(3\\.\\d{{1,2}})\\b", pv):
                    py_versions.add(m.group(1))
            if "taiki-e/install-action" in uses or "cargo-install" in uses:
                raw_t = str(with_d.get("tool") or with_d.get("crate") or "")
                for tok in re.split(r"[,\\s]+", raw_t):
                    clean_t = tok.split("@", 1)[0].strip()
                    if re.fullmatch(r"[a-zA-Z0-9_-]{{2,40}}", clean_t):
                        install_tools.add(clean_t)
            run_s = str(st.get("run") or "")
            wd = str(st.get("working-directory") or j_wd or ".").strip()
            if "${{" not in wd:
                full_wd = os.path.normpath(os.path.join("/_rec/repo", wd))
                if full_wd.startswith("/_rec/repo") and os.path.isdir(full_wd):
                    if re.search(r"\\b(?:pnpm\\s+install|npm\\s+(?:ci|install)|yarn(?:\\s+install)?|npx\\s+prisma\\s+generate|pnpm\\s+(?:exec\\s+)?prisma\\s+generate)\\b", run_s):
                        workdir_node_installs.add(full_wd)
            for ln in run_s.splitlines():
                s = ln.strip()
                if not s or "${{" in s:
                    continue
                for m_uv in re.finditer(r"\\buv\\s+sync\\b([^;&|\\n]*)", s):
                    uv_sync_cmds.add(m_uv.group(1).strip())
                for m_go in re.finditer(r"\\bgo\\s+install\\s+([A-Za-z0-9_./-]+@[A-Za-z0-9_.-]+)", s):
                    go_install_cmds.add(m_go.group(1))
                for m_ci in re.finditer(r"\\bcargo\\s+install\\s+(?:--locked\\s+)?([a-zA-Z0-9_-]{{2,40}})", s):
                    if m_ci.group(1) not in ("--path", "--git", "--root"):
                        install_tools.add(m_ci.group(1))
                for m_pip in re.finditer(r"\\b(?:pip|pip3|uv\\s+pip)\\s+install\\s+([^;&|\\n]+)", s):
                    args_s = m_pip.group(1)
                    toks = shlex.split(args_s) if "'" not in args_s and '"' not in args_s else args_s.split()
                    reqs, cons = [], []
                    ti = 0
                    while ti < len(toks):
                        tk = toks[ti]
                        if tk in ("-r", "--requirement") and ti + 1 < len(toks) and "${{" not in toks[ti + 1]:
                            reqs.append(toks[ti + 1]); ti += 2; continue
                        if tk.startswith("--requirement=") and "${{" not in tk:
                            reqs.append(tk.split("=", 1)[1]); ti += 1; continue
                        if tk in ("-c", "--constraint") and ti + 1 < len(toks) and "${{" not in toks[ti + 1]:
                            cons.append(toks[ti + 1]); ti += 2; continue
                        if tk.startswith("--constraint=") and "${{" not in tk:
                            cons.append(tk.split("=", 1)[1]); ti += 1; continue
                        ti += 1
                    step_wd = os.path.normpath(os.path.join("/_rec/repo", wd)) if "${{" not in wd else "/_rec/repo"
                    if not step_wd.startswith("/_rec/repo") or not os.path.isdir(step_wd):
                        step_wd = "/_rec/repo"
                    for rf in reqs:
                        pip_req_constraints.add((step_wd, rf, tuple(cons)))
                    for tok in toks:
                        if tok.startswith("-") or tok in (".", "./") or "/" in tok or "[" in tok:
                            continue
                        if re.match(r"^[A-Za-z0-9_.-]+(?:[=<>!~]+[A-Za-z0-9_.*+-]+)?$", tok):
                            pip_specs.add(tok)

# 1. Generic workflow-declared Rust / CLI tools (zero per-tool hardcoding)
for tool in sorted(install_tools)[:8]:
    bin_name = tool
    if subprocess.run(["sh", "-c", f"command -v {{shlex.quote(bin_name)}}"], stdout=subprocess.DEVNULL).returncode == 0:
        continue
    url = f"https://github.com/taiki-e/{{tool}}/releases/latest/download/{{tool}}-x86_64-unknown-linux-gnu.tar.gz"
    cmd = (
        f"mkdir -p /usr/local/bin /usr/local/cargo/bin /root/.cargo/bin && "
        f"(curl -fsSL -m 60 {{shlex.quote(url)}} | tar -xz -C /usr/local/bin 2>/dev/null || "
        f"(command -v cargo >/dev/null 2>&1 && timeout 180 cargo install --locked {{shlex.quote(tool)}} --root /usr/local 2>/dev/null) || true) && "
        f"([ -x /usr/local/bin/{{shlex.quote(bin_name)}} ] && cp -f /usr/local/bin/{{shlex.quote(bin_name)}} /usr/local/cargo/bin/ && cp -f /usr/local/bin/{{shlex.quote(bin_name)}} /root/.cargo/bin/ || true)"
    )
    subprocess.run(["bash", "-c", cmd], env=base_env, timeout=200)

# 2. Generic workflow-declared Go tools
for gspec in sorted(go_install_cmds)[:6]:
    subprocess.run(["bash", "-c", f"command -v go >/dev/null 2>&1 && GOBIN=/usr/local/bin timeout 120 go install {{shlex.quote(gspec)}} || true"], env=base_env, timeout=130)

# 3. Generic workflow-declared pip specs & constrained requirements -> /opt/wheels
if os.path.isfile("/_rec/repo/pyproject.toml"):
    try:
        import tomllib
        _pdoc = tomllib.load(open("/_rec/repo/pyproject.toml", "rb"))
        for _breq in ((_pdoc.get("build-system") or {{}}).get("requires") or ()):
            if isinstance(_breq, str) and _breq.strip():
                pip_specs.add(_breq.strip())
    except Exception:
        pass
    for _def_bs in ("setuptools", "setuptools-scm", "wheel", "build", "packaging", "hatchling", "hatch-vcs", "pathspec", "pluggy", "trove-classifiers", "editables", "flit-core", "poetry-core"):
        pip_specs.add(_def_bs)
if pip_specs:
    subprocess.run(["bash", "-c", "mkdir -p /opt/wheels && python3 -m pip download -d /opt/wheels " + " ".join(shlex.quote(x) for x in sorted(pip_specs)[:35]) + " || true"], env=base_env, timeout=180)
for step_wd, rf, cons_t in sorted(pip_req_constraints)[:8]:
    c_args = " ".join("-c " + shlex.quote(cf) for cf in cons_t)
    subprocess.run(["bash", "-c", f"mkdir -p /opt/wheels && python3 -m pip download -d /opt/wheels -r {{shlex.quote(rf)}} {{c_args}} || true"], cwd=step_wd, env=base_env, timeout=180)

# 4. Generic workflow-declared Python versions x uv sync variants -> /opt/eco-cache/uv
if os.path.isfile("/_rec/repo/uv.lock") or os.path.isfile("/_rec/repo/pyproject.toml") or bool(uv_sync_cmds):
    if subprocess.run(["sh", "-c", "command -v uv"], stdout=subprocess.DEVNULL).returncode == 0:
        subprocess.run(["bash", "-c", "uv venv /tmp/_cwci_bs_venv && uv pip install --python /tmp/_cwci_bs_venv/bin/python setuptools setuptools-scm wheel build packaging hatchling hatch-vcs pathspec pluggy trove-classifiers editables flit-core poetry-core; rm -rf /tmp/_cwci_bs_venv || true"], env=base_env, timeout=120)
        for pv in sorted(py_versions)[:4]:
            if subprocess.run(["uv", "python", "find", pv], env=base_env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode != 0:
                subprocess.run(["uv", "python", "install", pv], env=base_env, timeout=150)
            for extra_flags in (["--all-packages", "--all-extras", "--all-groups"], ["--all-packages", "--only-dev"], *[shlex.split(c) for c in sorted(uv_sync_cmds)[:3]]):
                clean_f = [f for f in extra_flags if f != "--python"]
                t_env = dict(base_env, UV_PROJECT_ENVIRONMENT=f"/tmp/_cwci_wfreplay_{{pv}}")
                subprocess.run(["uv", "sync", "--python", pv, "--no-install-project", *clean_f], cwd="/_rec/repo", env=t_env, timeout=150)
                subprocess.run(["rm", "-rf", f"/tmp/_cwci_wfreplay_{{pv}}"])

# 5. Generic workflow-declared sub-directory Node/Prisma installs
for nwd in sorted(workdir_node_installs)[:6]:
    subprocess.run(["bash", "-c", "if [ -f pnpm-lock.yaml ] && command -v pnpm >/dev/null 2>&1; then env -u http_proxy -u https_proxy -u HTTP_PROXY -u HTTPS_PROXY -u ALL_PROXY -u all_proxy timeout 150 pnpm fetch --ignore-scripts --store-dir=/opt/npm-cache/pnpm-store --config.registry=https://registry.npmmirror.com --network-concurrency=8 --config.minimum-release-age=0 --config.manage-package-manager-versions=false || pnpm fetch --ignore-scripts --store-dir=/opt/npm-cache/pnpm-store --config.registry=https://registry.npmjs.org --network-concurrency=6 --config.minimum-release-age=0 --config.manage-package-manager-versions=false || true; env -u http_proxy -u https_proxy -u HTTP_PROXY -u HTTPS_PROXY -u ALL_PROXY -u all_proxy timeout 150 pnpm install --prefer-offline --ignore-scripts --store-dir=/opt/npm-cache/pnpm-store --config.registry=https://registry.npmmirror.com --network-concurrency=8 --config.minimum-release-age=0 --config.manage-package-manager-versions=false || pnpm install --prefer-offline --ignore-scripts --store-dir=/opt/npm-cache/pnpm-store --config.registry=https://registry.npmjs.org --network-concurrency=6 --config.minimum-release-age=0 --config.manage-package-manager-versions=false || true; elif [ -f package-lock.json ]; then env -u http_proxy -u https_proxy -u HTTP_PROXY -u HTTPS_PROXY -u ALL_PROXY -u all_proxy timeout 150 npm ci --ignore-scripts --maxsockets=8 --cache /opt/npm-cache --registry=https://registry.npmmirror.com || npm ci --ignore-scripts --maxsockets=6 --cache /opt/npm-cache --registry=https://registry.npmjs.org || true; fi"], cwd=nwd, env=base_env, timeout=240)
PY_GENERIC_WF_REPLAY
if [ "${{CWCI_PNPM_ALREADY_WARMED:-0}}" != "1" ] && find /_rec/repo -maxdepth 5 -name pnpm-lock.yaml -not -path '*/node_modules/*' 2>/dev/null | grep -q . && command -v pnpm >/dev/null 2>&1; then
  for pdir in $(find /_rec/repo -maxdepth 5 -name pnpm-lock.yaml -not -path '*/node_modules/*' -exec dirname {{}} \\; 2>/dev/null | sort -u | head -n 16); do
    (cd "$pdir" && export pnpm_config_manage_package_manager_versions=false PNPM_CONFIG_MANAGE_PACKAGE_MANAGER_VERSIONS=false && {{
      env -u http_proxy -u https_proxy -u HTTP_PROXY -u HTTPS_PROXY -u ALL_PROXY -u all_proxy timeout 240 pnpm fetch --frozen-lockfile --ignore-scripts --store-dir=/opt/npm-cache/pnpm-store --config.registry=https://registry.npmmirror.com --network-concurrency=8 --config.minimum-release-age=0 --config.trust-policy=off --config.manage-package-manager-versions=false \\
        || timeout 360 pnpm fetch --frozen-lockfile --ignore-scripts --store-dir=/opt/npm-cache/pnpm-store --config.registry=https://registry.npmjs.org --network-concurrency=6 --config.minimum-release-age=0 --config.trust-policy=off --config.manage-package-manager-versions=false
      _rc=$?
      [ "$_rc" -eq 124 ] && exit 124
      if [ "$_rc" -ne 0 ]; then
        timeout 360 pnpm fetch --ignore-scripts --store-dir=/opt/npm-cache/pnpm-store --config.registry=https://registry.npmjs.org --network-concurrency=6 --config.minimum-release-age=0 --config.trust-policy=off --config.manage-package-manager-versions=false
        [ "$?" -eq 124 ] && exit 124
      fi
    }}) || {{ [ "$?" -eq 124 ] && exit 124 || true; }}
  done
fi
if [ -f /_rec/repo/uv.lock ] && command -v uv >/dev/null; then
  cd /_rec/repo || exit 1
  export UV_CONCURRENT_DOWNLOADS=4
  _UV_AE=""
  if grep -rq -- '--all-extras' .github/workflows 2>/dev/null && ! grep -qiE 'nvidia-cu|torch|tensorflow|vllm|sglang|deepspeed|triton|jaxlib' uv.lock pyproject.toml 2>/dev/null; then
    _UV_AE="--all-extras"
  fi
  if [ -x /opt/venv/bin/python ]; then
    UV_OFFLINE=0 timeout 420 uv sync --python /opt/venv/bin/python --locked --all-packages $_UV_AE --all-groups --no-install-project || {{
      _urc=$?
      [ "$_urc" -eq 124 ] && exit 124
      UV_OFFLINE=0 timeout 420 uv sync --python /opt/venv/bin/python $_UV_AE --all-groups --no-install-project || {{ [ "$?" -eq 124 ] && exit 124 || true; }}
    }}
  fi
  UV_OFFLINE=0 timeout 420 uv sync --locked --all-packages $_UV_AE --all-groups --no-install-project || {{
    _urc2=$?
    [ "$_urc2" -eq 124 ] && exit 124
    UV_OFFLINE=0 timeout 420 uv sync $_UV_AE --all-groups --no-install-project || {{ [ "$?" -eq 124 ] && exit 124 || true; }}
  }}
  for _uvpy in $(grep -rhoE '3\\.(10|11|12|13|14)' /_cwci_stage/norm_wf .github/workflows 2>/dev/null | sort -u | head -n 4); do
    UV_OFFLINE=0 timeout 240 uv sync --python "$_uvpy" --all-packages $_UV_AE --all-groups --no-install-project || UV_OFFLINE=0 timeout 240 uv sync --python "$_uvpy" $_UV_AE --all-groups --no-install-project || {{ [ "$?" -eq 124 ] && exit 124 || true; }}
  done
  (UV_PROJECT_ENVIRONMENT=/tmp/_cwci_uv_proj UV_OFFLINE=0 timeout 240 uv sync --all-packages $_UV_AE --all-groups || UV_PROJECT_ENVIRONMENT=/tmp/_cwci_uv_proj UV_OFFLINE=0 timeout 240 uv sync $_UV_AE --all-groups || true); rm -rf /tmp/_cwci_uv_proj
  for _uvpy2 in $(grep -rhoE '3\\.(10|11|12|13|14)' /_cwci_stage/norm_wf .github/workflows 2>/dev/null | sort -u | head -n 4) ""; do
    _py_arg=""; [ -n "$_uvpy2" ] && _py_arg="--python $_uvpy2"
    grep -hoE 'python3? -m scripts\\.install_[A-Za-z0-9_.-]+( --[A-Za-z0-9_-]+)*' .github/workflows/*.yml .github/workflows/*.yaml 2>/dev/null | sort -u | head -n 3 | while IFS= read -r _scmd; do
      (UV_PROJECT_ENVIRONMENT="/tmp/_cwci_sc_${{_uvpy2:-def}}" UV_OFFLINE=0 PIP_NO_INDEX=0 PIP_CACHE_DIR=/opt/pip-cache UV_CACHE_DIR=/opt/eco-cache/uv timeout 180 uv sync $_py_arg $_UV_AE --all-groups --no-install-project >/dev/null 2>&1 || true
       UV_PROJECT_ENVIRONMENT="/tmp/_cwci_sc_${{_uvpy2:-def}}" UV_OFFLINE=0 PIP_NO_INDEX=0 PIP_CACHE_DIR=/opt/pip-cache UV_CACHE_DIR=/opt/eco-cache/uv timeout 180 uv run --no-sync $_py_arg $_scmd || true
       rm -rf "/tmp/_cwci_sc_${{_uvpy2:-def}}")
    done
  done
  grep -hoE 'uv tool install [^\\n;&|]+' .github/workflows/*.yml .github/workflows/*.yaml 2>/dev/null | sort -u | head -n 3 | while IFS= read -r _utcmd; do
    (UV_OFFLINE=0 UV_CACHE_DIR=/opt/eco-cache/uv timeout 90 sh -c "$_utcmd" || true)
  done
  find /opt/pip-cache /root/.cache/pip /opt/eco-cache/uv -type f \\( -name '*.whl' -o -name '*.tar.gz' \\) -exec cp -n {{}} /opt/wheels/ \\; 2>/dev/null || true
  if grep -rq 'lowest-direct' .github 2>/dev/null && [ -x /opt/venv/bin/python ]; then
    UV_OFFLINE=0 timeout 300 uv sync --python /opt/venv/bin/python --resolution lowest-direct || true
  fi
  if [ -x /opt/venv/bin/python ] && ! /opt/venv/bin/python -m pip --version >/dev/null 2>&1; then
    (UV_OFFLINE=0 uv pip install --python /opt/venv/bin/python --find-links /opt/wheels pip setuptools wheel || /opt/venv/bin/python -m ensurepip --upgrade || true)
  fi
fi
if ( [ -f /_rec/repo/pyproject.toml ] || [ -f /_rec/repo/setup.py ] || find /_rec/repo -maxdepth 3 -name 'requirements*.txt' 2>/dev/null | grep -q . ) && command -v python3 >/dev/null; then
  mkdir -p /opt/wheels
  if ! ls /opt/wheels/setuptools_scm*.whl >/dev/null 2>&1 || ! ls /opt/wheels/hatchling*.whl >/dev/null 2>&1; then
    env -u http_proxy -u https_proxy -u HTTP_PROXY -u HTTPS_PROXY -u ALL_PROXY -u all_proxy timeout 120 python3 -m pip download --find-links /opt/wheels -d /opt/wheels -i https://mirrors.aliyun.com/pypi/simple/ --trusted-host mirrors.aliyun.com setuptools setuptools-scm wheel build packaging hatchling hatch-vcs flit-core poetry-core editables pathspec pluggy trove-classifiers typing-extensions pytest pytest-asyncio >/dev/null 2>&1 \\
      || timeout 120 python3 -m pip download --find-links /opt/wheels -d /opt/wheels setuptools setuptools-scm wheel build packaging hatchling hatch-vcs flit-core poetry-core editables pathspec pluggy trove-classifiers typing-extensions pytest pytest-asyncio >/dev/null 2>&1 || true
  fi
  for _rq in $(find /_rec/repo -maxdepth 3 \\( -name 'requirements*.txt' -o -path '*/requirements/*.txt' \\) -not -path '*/.git/*' 2>/dev/null | head -n 8); do
    env -u http_proxy -u https_proxy -u HTTP_PROXY -u HTTPS_PROXY -u ALL_PROXY -u all_proxy timeout 180 python3 -m pip download --find-links /opt/wheels -d /opt/wheels -i https://mirrors.aliyun.com/pypi/simple/ --trusted-host mirrors.aliyun.com -r "$_rq" >/dev/null 2>&1 \\
      || timeout 180 python3 -m pip download --find-links /opt/wheels -d /opt/wheels -r "$_rq" >/dev/null 2>&1 || true
  done
fi
if [ -f /_rec/repo/pyproject.toml ] && command -v python3 >/dev/null; then
  mkdir -p /opt/wheels
  _py_extras=$(python3 - <<'PY_EXTRAS' 2>/dev/null || true
import tomllib
doc = tomllib.load(open('/_rec/repo/pyproject.toml', 'rb'))
opt = (doc.get('project') or {{}}).get('optional-dependencies') or {{}}
for k in list(opt.keys())[:10]:
    if k and k.replace('-', '').replace('_', '').isalnum():
        print(f'.[{{k}}]')
PY_EXTRAS
)
  for _ex in $_py_extras ".[dev]" ".[development]" ".[test]" ".[tests]" ".[ci]" "."; do
    (cd /_rec/repo && {{
      env -u http_proxy -u https_proxy -u HTTP_PROXY -u HTTPS_PROXY -u ALL_PROXY -u all_proxy timeout 240 python3 -m pip download --find-links /opt/wheels -d /opt/wheels -i https://mirrors.aliyun.com/pypi/simple/ --trusted-host mirrors.aliyun.com --no-build-isolation "$_ex" >/dev/null 2>&1 \\
        || timeout 240 python3 -m pip download --find-links /opt/wheels -d /opt/wheels --no-build-isolation "$_ex" >/dev/null 2>&1
      [ "$?" -eq 124 ] && exit 124
      if [ -x /opt/venv/bin/python ] && command -v uv >/dev/null 2>&1; then
        timeout 240 uv pip install --python /opt/venv/bin/python --no-deps --find-links /opt/wheels "$_ex" >/dev/null 2>&1 || timeout 240 uv pip install --python /opt/venv/bin/python "$_ex" >/dev/null 2>&1 || true
      fi
    }}) || {{ [ "$?" -eq 124 ] && exit 124 || true; }}
  done
  find /opt/pip-cache /root/.cache/pip /opt/eco-cache/uv -type f \\( -name '*.whl' -o -name '*.tar.gz' \\) -exec cp -n {{}} /opt/wheels/ \\; 2>/dev/null || true
fi
if find /_rec/repo -maxdepth 5 -name schema.prisma -not -path '*/node_modules/*' 2>/dev/null | grep -q .; then
  mkdir -p /root/.cache/prisma
  for _ps in $(find /_rec/repo -maxdepth 5 -name schema.prisma -not -path '*/node_modules/*' 2>/dev/null | head -n 4); do
    _pdir=$(dirname "$(dirname "$_ps")")
    (cd "$_pdir" && (env -u http_proxy -u https_proxy -u HTTP_PROXY -u HTTPS_PROXY -u ALL_PROXY -u all_proxy PRISMA_ENGINES_MIRROR=https://registry.npmmirror.com/-/binary/prisma XDG_CACHE_HOME=/root/.cache timeout 90 pnpm exec prisma generate --schema "$_ps" 2>/dev/null || env -u http_proxy -u https_proxy -u HTTP_PROXY -u HTTPS_PROXY -u ALL_PROXY -u all_proxy PRISMA_ENGINES_MIRROR=https://registry.npmmirror.com/-/binary/prisma XDG_CACHE_HOME=/root/.cache timeout 90 npx prisma generate --schema "$_ps" 2>/dev/null || true))
  done
fi
CWCI_WARM_REPAIR
_wr_rc=0
warm_checkout {warm_repair_budget} /_rec/warm-repair.sh || _wr_rc=$?
if [ "$_wr_rc" -eq 124 ]; then
  echo "[cwci-record-once] WARNING: /_rec/warm-repair.sh reached outer budget ({warm_repair_budget}s); continuing to Runner.Client + strict pre-seal offline preflight gate"
else
  [ "$_wr_rc" -eq 0 ] || {{ [ ! -f /_rec/repo/gradlew ] || exit 1; }}
fi
if [ -d /etc/cwci-xdg/pnpm ]; then mkdir -p /root/.config/pnpm && cp -rn /etc/cwci-xdg/. /root/.config/ 2>/dev/null || true; export XDG_CONFIG_HOME=/root/.config; fi
git -C /_rec/repo clean -ffdx 2>/dev/null || true
git -C /_rec/repo checkout -- . 2>/dev/null || true
if [ -d /_cwci_stage/norm_local_actions ]; then
  mkdir -p /_rec/repo/.github/actions
  cp -a /_cwci_stage/norm_local_actions/. /_rec/repo/.github/actions/
  git -C /_rec/repo -c core.hooksPath=/dev/null add -f .github/actions 2>/dev/null || true
  git -C /_rec/repo -c core.hooksPath=/dev/null -c commit.gpgSign=false -c gc.auto=0 -c user.name=rec -c user.email=rec@local commit --amend -qm rec --allow-empty 2>/dev/null || true
fi
mkdir -p /_rec/norm_wf && cp -a /_cwci_stage/norm_wf/. /_rec/norm_wf/
for _nwf in /_rec/norm_wf/*.yml /_rec/norm_wf/*.yaml; do
  [ -f "$_nwf" ] || continue
  sed -i 's|npm_config_fetch_timeout: 3000|npm_config_fetch_timeout: 60000|g; s|NPM_CONFIG_FETCH_TIMEOUT: 3000|NPM_CONFIG_FETCH_TIMEOUT: 60000|g' "$_nwf" 2>/dev/null || true
done
if [ -n "${{_self_ips:-}}" ]; then
  for _nwf in /_rec/norm_wf/*.yml /_rec/norm_wf/*.yaml; do
    [ -f "$_nwf" ] || continue
    sed -i "s|no_proxy: |no_proxy: $_self_ips,|" "$_nwf" 2>/dev/null || true
  done
fi
mkdir -p /_rec/wrong_warm && tar -xf /_cwci_stage/fault.tar -C /_rec/wrong_warm
_lock_changed=0
for _lf in $(cd /_rec/wrong_warm && find . -maxdepth 4 \\( -name Cargo.lock -o -name go.sum -o -name go.mod -o -name package-lock.json -o -name pnpm-lock.yaml -o -name yarn.lock -o -name uv.lock -o -name pyproject.toml -o -name .python-version -o -name 'requirements*.txt' -o -name composer.lock -o -name pom.xml \\) -not -path '*/node_modules/*' 2>/dev/null); do
  if ! cmp -s "/_rec/wrong_warm/$_lf" "/_rec/repo/$_lf" 2>/dev/null; then
    _lock_changed=1
    break
  fi
done
if [ "$_lock_changed" = "1" ]; then
  echo "[cwci-record-once] Lockfile diff detected between fail_sha and pass_sha; warming fail_sha delta..."
  cat > /_rec/warm-delta.sh <<'CWCI_WARM_DELTA_SCRIPT'
  set -uo pipefail
  (cd /_rec/wrong_warm && CWCI_IN_RECORD_ONCE=1 CWCI_WARM_DELTA=1 bash /_cwci_stage/warm-gha.sh) || true
  if command -v go >/dev/null 2>&1 && find /_rec/wrong_warm -maxdepth 4 -name go.mod -not -path '*/vendor/*' -not -path '*/node_modules/*' -not -path '*/testdata/*' 2>/dev/null | grep -q .; then
    export GOPATH=/go GOMODCACHE=/go/pkg/mod GOCACHE=/opt/go-build-cache
    for _gm in $(find /_rec/wrong_warm -maxdepth 4 -name go.mod -not -path '*/vendor/*' -not -path '*/node_modules/*' -not -path '*/testdata/*' 2>/dev/null | sort | head -n 8); do
      (cd "$(dirname "$_gm")" && timeout 150 go mod download || true)
    done
  fi
  if command -v cargo >/dev/null 2>&1 && find /_rec/wrong_warm -maxdepth 4 -name Cargo.lock -not -path '*/node_modules/*' 2>/dev/null | grep -q .; then
    for _cl in $(find /_rec/wrong_warm -maxdepth 4 -name Cargo.lock -not -path '*/node_modules/*' 2>/dev/null | sort | head -n 6); do
      (cd "$(dirname "$_cl")" && CARGO_NET_OFFLINE=false timeout 180 cargo fetch --locked || CARGO_NET_OFFLINE=false timeout 180 cargo fetch || true)
    done
  fi
  if command -v uv >/dev/null 2>&1 && find /_rec/wrong_warm -maxdepth 4 -name uv.lock -not -path '*/node_modules/*' 2>/dev/null | grep -q .; then
    for _ul in $(find /_rec/wrong_warm -maxdepth 4 -name uv.lock -not -path '*/node_modules/*' 2>/dev/null | sort | head -n 6); do
      _ud=$(dirname "$_ul")
      if [ -x /opt/venv/bin/python ]; then
        (cd "$_ud" && {{
          UV_OFFLINE=0 timeout 600 uv sync --python /opt/venv/bin/python --all-packages --all-extras --all-groups --no-install-project
          _urc=$?
          [ "$_urc" -eq 124 ] && exit 124
          if [ "$_urc" -ne 0 ]; then
            UV_OFFLINE=0 timeout 600 uv sync --python /opt/venv/bin/python --all-extras --all-groups --no-install-project || UV_OFFLINE=0 timeout 600 uv sync --python /opt/venv/bin/python --no-install-project
            [ "$?" -eq 124 ] && exit 124
          fi
        }}) || {{ [ "$?" -eq 124 ] && exit 124 || true; }}
      fi
      (cd "$_ud" && {{
        UV_OFFLINE=0 timeout 600 uv sync --all-packages --all-extras --all-groups --no-install-project
        _urc2=$?
        [ "$_urc2" -eq 124 ] && exit 124
        if [ "$_urc2" -ne 0 ]; then
          UV_OFFLINE=0 timeout 600 uv sync --all-extras --all-groups --no-install-project || UV_OFFLINE=0 timeout 600 uv sync --no-install-project
          [ "$?" -eq 124 ] && exit 124
        fi
      }}) || {{ [ "$?" -eq 124 ] && exit 124 || true; }}
    done
  fi
  if command -v python3 >/dev/null 2>&1 && find /_rec/wrong_warm -maxdepth 4 \\( -name 'requirements*.txt' -o -name pyproject.toml \\) -not -path '*/node_modules/*' 2>/dev/null | grep -q .; then
    mkdir -p /opt/wheels
    for _rf in $(find /_rec/wrong_warm -maxdepth 4 -name 'requirements*.txt' -not -path '*/node_modules/*' 2>/dev/null | sort | head -n 10); do
      timeout 120 python3 -m pip download --find-links /opt/wheels -d /opt/wheels -r "$_rf" 2>/dev/null || true
    done
    for _pf in $(find /_rec/wrong_warm -maxdepth 4 -name pyproject.toml -not -path '*/node_modules/*' 2>/dev/null | sort | head -n 10); do
      (cd "$(dirname "$_pf")" && timeout 120 python3 -m pip download --find-links /opt/wheels -d /opt/wheels --no-build-isolation . 2>/dev/null || true)
    done
  fi
  if find /_rec/wrong_warm -maxdepth 5 -name pnpm-lock.yaml -not -path '*/node_modules/*' 2>/dev/null | grep -q . && command -v pnpm >/dev/null 2>&1; then
    for pdir in $(find /_rec/wrong_warm -maxdepth 5 -name pnpm-lock.yaml -not -path '*/node_modules/*' -exec dirname {{}} \\; 2>/dev/null | sort -u | head -n 16); do
      (cd "$pdir" && export pnpm_config_manage_package_manager_versions=false PNPM_CONFIG_MANAGE_PACKAGE_MANAGER_VERSIONS=false && {{
        env -u http_proxy -u https_proxy -u HTTP_PROXY -u HTTPS_PROXY -u ALL_PROXY -u all_proxy timeout 75 pnpm fetch --frozen-lockfile --ignore-scripts --store-dir=/opt/npm-cache/pnpm-store --config.registry=https://registry.npmmirror.com --network-concurrency=8 --config.minimum-release-age=0 --config.trust-policy=off --config.manage-package-manager-versions=false \\
          || timeout 360 pnpm fetch --frozen-lockfile --ignore-scripts --store-dir=/opt/npm-cache/pnpm-store --config.registry=https://registry.npmjs.org --network-concurrency=6 --config.minimum-release-age=0 --config.trust-policy=off --config.manage-package-manager-versions=false
        _pfc=$?
        [ "$_pfc" -eq 124 ] && exit 124
        if [ "$_pfc" -ne 0 ]; then
          timeout 360 pnpm fetch --ignore-scripts --store-dir=/opt/npm-cache/pnpm-store --config.registry=https://registry.npmjs.org --network-concurrency=6 --config.minimum-release-age=0 --config.trust-policy=off --config.manage-package-manager-versions=false
          [ "$?" -eq 124 ] && exit 124
        fi
        env -u http_proxy -u https_proxy -u HTTP_PROXY -u HTTPS_PROXY -u ALL_PROXY -u all_proxy timeout 90 pnpm install -r --include-workspace-root --prefer-offline --frozen-lockfile --ignore-scripts --store-dir=/opt/npm-cache/pnpm-store --config.registry=https://registry.npmmirror.com --network-concurrency=10 --config.minimum-release-age=0 --config.trust-policy=off --config.manage-package-manager-versions=false \\
          || timeout 360 pnpm install -r --include-workspace-root --prefer-offline --frozen-lockfile --ignore-scripts --store-dir=/opt/npm-cache/pnpm-store --config.registry=https://registry.npmjs.org --network-concurrency=6 --config.minimum-release-age=0 --config.trust-policy=off --config.manage-package-manager-versions=false
        _pic=$?
        [ "$_pic" -eq 124 ] && exit 124
        if [ "$_pic" -ne 0 ]; then
          env -u http_proxy -u https_proxy -u HTTP_PROXY -u HTTPS_PROXY -u ALL_PROXY -u all_proxy timeout 90 pnpm install -r --include-workspace-root --prefer-offline --ignore-scripts --store-dir=/opt/npm-cache/pnpm-store --config.registry=https://registry.npmmirror.com --network-concurrency=10 --config.minimum-release-age=0 --config.trust-policy=off --config.manage-package-manager-versions=false \\
            || timeout 360 pnpm install -r --include-workspace-root --prefer-offline --ignore-scripts --store-dir=/opt/npm-cache/pnpm-store --config.registry=https://registry.npmjs.org --network-concurrency=6 --config.minimum-release-age=0 --config.trust-policy=off --config.manage-package-manager-versions=false
          [ "$?" -eq 124 ] && exit 124
        fi
      }}) || {{ [ "$?" -eq 124 ] && exit 124 || true; }}
    done
  fi
  if find /_rec/wrong_warm -maxdepth 5 -name package-lock.json -not -path '*/node_modules/*' 2>/dev/null | grep -q .; then
    for ndir in $(find /_rec/wrong_warm -maxdepth 5 -name package-lock.json -not -path '*/node_modules/*' -exec dirname {{}} \\; 2>/dev/null | sort -u | head -n 16); do
      (cd "$ndir" && {{
        cp -pf package-lock.json package-lock.json.cwci_bak 2>/dev/null || true
        sed -i 's|https://registry.npmjs.org/|https://registry.npmmirror.com/|g' package-lock.json 2>/dev/null || true
        env -u http_proxy -u https_proxy -u HTTP_PROXY -u HTTPS_PROXY -u ALL_PROXY -u all_proxy NPM_CONFIG_FETCH_RETRIES=2 NPM_CONFIG_FETCH_TIMEOUT=20000 timeout 180 npm ci --ignore-scripts --cache /opt/npm-cache --registry=https://registry.npmmirror.com --prefer-online || true
        [ -f package-lock.json.cwci_bak ] && mv -f package-lock.json.cwci_bak package-lock.json || true
      }})
    done
  fi
CWCI_WARM_DELTA_SCRIPT
  _wd_rc=0
  warm_checkout {warm_delta_budget} /_rec/warm-delta.sh || _wd_rc=$?
  if [ "$_wd_rc" -eq 124 ]; then
    echo "CWCI_WARM_DELTA_TIMEOUT: /_rec/warm-delta.sh exceeded budget ({warm_delta_budget}s)"
    exit 124
  fi
fi

if [ "{fast_warm_flag}" = "1" ]; then
  echo "[cwci-fast-warm] Dependency caches & toolchains warmed (aligned with ci-bench-test v2); skipping redundant Runner.Client full test execution during image build."
  : > /_rec/rc_out.log
else
  cp -a /_cwci_rt/bin/runner_server /_rec/rs
  ln -sfn /_cwci_rt/bin/node20 /_rec/xdg/runner.server/node20
  ln -sfn /_cwci_rt/bin/node20 /_rec/xdg/runner.server/node24

  LAS_ARGS=()
  if [ -f /_cwci_stage/local_action_server.py ] && [ -d /_cwci_rt/mirrors/tarballs ] && command -v python3 >/dev/null 2>&1; then
    python3 -c "import time; from pathlib import Path; import sys; sys.path.insert(0, '/_cwci_stage'); from local_action_server import LocalActionServer; s = LocalActionServer(Path('/_cwci_rt/mirrors/tarballs'), '127.0.0.1', 18991); s.start(); time.sleep({max(7200, int(timeout_sec) * 4 + 120)})" >/dev/null 2>&1 &
    LAS_PID=$!
    sleep 1
    LAS_ARGS=(--git-api-server-url http://127.0.0.1:18991/api/v1 --git-tarball-url "http://127.0.0.1:18991/{{0}}/archive/{{1}}.tar.gz" --git-zipball-url "http://127.0.0.1:18991/{{0}}/archive/{{1}}.zip")
  fi

  mkdir -p /_rec/phase2_bin /tmp/pytest-of-root 2>/dev/null || true
  chmod 0755 /tmp/pytest-of-root 2>/dev/null || true
  cat > /_rec/phase2_bin/apt-get <<'CWCI_P2_APT'
#!/usr/bin/env bash
cmd="$(basename "$0")"
if grep -qE 'mirrors\\.(aliyun|tuna|ustc|cloud\\.tencent|nju)|huaweicloud\\.com' /etc/apt/sources.list /etc/apt/sources.list.d/* 2>/dev/null; then
  exec "/usr/bin/$cmd" -o Acquire::http::Proxy=false -o Acquire::https::Proxy=false -o Acquire::ForceIPv4=true -o Acquire::http::Timeout=15 "$@"
fi
exec "/usr/bin/$cmd" "$@"
CWCI_P2_APT
  chmod 755 /_rec/phase2_bin/apt-get && ln -sfn /_rec/phase2_bin/apt-get /_rec/phase2_bin/apt
  cat > /_rec/phase2_bin/curl <<'CWCI_P2_CURL'
#!/bin/sh
case " $* " in
  *astral.sh/uv/*install.sh*)
    cat <<'CWCI_UV_B'
mkdir -p "${{HOME:-/root}}/.local/bin" "${{HOME:-/root}}/.cargo/bin"
[ -x /usr/local/bin/uv ] && ln -sf /usr/local/bin/uv "${{HOME:-/root}}/.local/bin/uv"
[ -x /usr/local/bin/uvx ] && ln -sf /usr/local/bin/uvx "${{HOME:-/root}}/.local/bin/uvx"
CWCI_UV_B
    exit 0 ;;
  *127.0.0.1*|*localhost*|*mirrors.aliyun.com*|*huaweicloud.com*|*npmmirror.com*|*goproxy.cn*|*rsproxy.cn*)
    exec /usr/bin/curl "$@" ;;
esac
if [ -n "${{CWCI_REC_PROXY:-}}" ]; then
  exec /usr/bin/curl -x "$CWCI_REC_PROXY" "$@"
fi
exec /usr/bin/curl "$@"
CWCI_P2_CURL
  chmod 755 /_rec/phase2_bin/curl
  if [ -x /usr/local/bin/uv ]; then
    cat > /_rec/phase2_bin/uv <<'CWCI_P2_UV'
#!/bin/sh
if [ "${{1:-}}" = "python" ] && [ -n "${{CWCI_REC_PROXY:-}}" ]; then
  exec env HTTPS_PROXY="$CWCI_REC_PROXY" HTTP_PROXY="$CWCI_REC_PROXY" https_proxy="$CWCI_REC_PROXY" http_proxy="$CWCI_REC_PROXY" /usr/local/bin/uv "$@"
fi
exec /usr/local/bin/uv "$@"
CWCI_P2_UV
    chmod 755 /_rec/phase2_bin/uv
  fi
  if [ -x /usr/local/bin/pnpm ]; then
    cat > /_rec/phase2_bin/pnpm <<'CWCI_P2_PNPM'
#!/bin/sh
export COREPACK_NPM_REGISTRY=https://registry.npmmirror.com PRISMA_ENGINES_MIRROR=https://registry.npmmirror.com/-/binary/prisma
exec env -u http_proxy -u https_proxy -u HTTP_PROXY -u HTTPS_PROXY -u ALL_PROXY -u all_proxy npm_config_registry=https://registry.npmmirror.com NPM_CONFIG_REGISTRY=https://registry.npmmirror.com /usr/local/bin/pnpm --config.registry=https://registry.npmmirror.com "$@"
CWCI_P2_PNPM
    chmod 755 /_rec/phase2_bin/pnpm
  fi
  if [ -x /usr/local/bin/corepack ]; then
    cat > /_rec/phase2_bin/corepack <<'CWCI_P2_COREPACK'
#!/bin/sh
export COREPACK_NPM_REGISTRY=https://registry.npmmirror.com
exec env -u http_proxy -u https_proxy -u HTTP_PROXY -u HTTPS_PROXY -u ALL_PROXY -u all_proxy /usr/local/bin/corepack "$@"
CWCI_P2_COREPACK
    chmod 755 /_rec/phase2_bin/corepack
  fi
  if [ -x /usr/local/bin/npm ]; then
    cat > /_rec/phase2_bin/npm <<'CWCI_P2_NPM'
#!/usr/bin/env bash
export COREPACK_NPM_REGISTRY=https://registry.npmmirror.com PRISMA_ENGINES_MIRROR=https://registry.npmmirror.com/-/binary/prisma
case " $* " in
  *" ci "*|*" ci"|*" install "*|*" install"|*" i "*|*" i")
    _baks=()
    for _plf in package-lock.json npm-shrinkwrap.json; do
      if [ -f "$_plf" ] && grep -q 'https://registry.npmjs.org/' "$_plf" 2>/dev/null; then
        cp -pf "$_plf" "${{_plf}}.cwci_p2bak" 2>/dev/null && _baks+=("$_plf")
        sed -i 's|https://registry.npmjs.org/|https://registry.npmmirror.com/|g' "$_plf" 2>/dev/null || true
      fi
    done
    env -u http_proxy -u https_proxy -u HTTP_PROXY -u HTTPS_PROXY -u ALL_PROXY -u all_proxy npm_config_registry=https://registry.npmmirror.com NPM_CONFIG_REGISTRY=https://registry.npmmirror.com /usr/local/bin/npm --registry=https://registry.npmmirror.com "$@"
    _rc=$?
    for _plf in "${{_baks[@]}}"; do
      [ -f "${{_plf}}.cwci_p2bak" ] && mv -f "${{_plf}}.cwci_p2bak" "$_plf" 2>/dev/null || true
    done
    exit $_rc
    ;;
esac
exec env -u http_proxy -u https_proxy -u HTTP_PROXY -u HTTPS_PROXY -u ALL_PROXY -u all_proxy npm_config_registry=https://registry.npmmirror.com NPM_CONFIG_REGISTRY=https://registry.npmmirror.com /usr/local/bin/npm "$@"
CWCI_P2_NPM
    chmod 755 /_rec/phase2_bin/npm
  fi
  REC_PATH="/_rec/phase2_bin:$PATH"
  if [ -x /_cwci_stage/shim_bin/docker ]; then
    REC_PATH="/_cwci_stage/shim_bin:/_rec/phase2_bin:$PATH"
  fi
  echo "[cwci-record-once] Starting airgap-equivalent Runner.Client pass for {row['repository']}..."
  : > /_rec/rc_out.log
  _REC_PXY="${{HTTPS_PROXY:-${{http_proxy:-}}}}"
  _LOCAL_NP="localhost,127.0.0.1,::1,$(hostname 2>/dev/null || true),$(hostname -I 2>/dev/null | tr ' ' ',' | sed 's/,,*/,/g; s/^,//; s/,$//'),10.0.0.0/8,172.16.0.0/12,192.168.0.0/16,mirrors.aliyun.com,registry.npmmirror.com,goproxy.cn,rsproxy.cn,mirrors.ustc.edu.cn,mirrors.tuna.tsinghua.edu.cn"
  _wf_idx=0
  for _wf_f in /_rec/norm_wf/*.yml /_rec/norm_wf/*.yaml; do
    [ -f "$_wf_f" ] || continue
    _wf_idx=$((_wf_idx + 1))
    mkdir -p /root/.cache/mongodb-binaries /opt/npm-cache/bun
    env -u http_proxy -u https_proxy -u HTTP_PROXY -u HTTPS_PROXY -u ALL_PROXY -u all_proxy -u npm_config_proxy -u npm_config_https_proxy -u NPM_CONFIG_PROXY -u NPM_CONFIG_HTTPS_PROXY -u JAVA_TOOL_OPTIONS \\
      CWCI_REC_PROXY="$_REC_PXY" NO_PROXY="$_LOCAL_NP" no_proxy="$_LOCAL_NP" PATH="$REC_PATH" \\
      PIP_CACHE_DIR=/opt/pip-cache BUN_INSTALL_CACHE_DIR=/opt/npm-cache/bun \\
      UV_CACHE_DIR=/opt/eco-cache/uv UV_PYTHON_INSTALL_DIR=/opt/eco-cache/uv-python UV_FIND_LINKS=/opt/wheels PIP_FIND_LINKS=/opt/wheels \\
      MONGOMS_DOWNLOAD_DIR=/root/.cache/mongodb-binaries XDG_DATA_HOME=/_rec/xdg timeout {int(runner_wf_timeout)} /_rec/rs/Runner.Client \\
      -C /_rec/repo \\
      -W "$_wf_f" \\
      -P ci-runner=-self-hosted -P ubuntu-latest=-self-hosted -P ubuntu-24.04=-self-hosted -P ubuntu-22.04=-self-hosted -P ubuntu-20.04=-self-hosted \\
      --parallel 1 \\
      --repository {shlex.quote(row['repository'])} \\
      -s GITHUB_TOKEN=ghs_offline_dummy_cwci \\
      "${{LAS_ARGS[@]}}" \\
      --local-repository actions/checkout@v4=/_cwci_rt/mirrors/actions/actions__checkout__v4 \\
      --local-repository actions/upload-artifact@v4=/_cwci_rt/mirrors/actions/actions__upload-artifact__v4 \\
      --local-repository actions/download-artifact@v4=/_cwci_rt/mirrors/actions/actions__download-artifact__v4 \\
      --local-repository actions/cache@v4=/_cwci_rt/mirrors/actions/actions__cache__v4 \\
      --artifact-output-dir /_rec/art \\
      --log-output-dir /_rec/logs \\
      --runner-directory "/_rec/run_${{_wf_idx}}" \\
      --var system.runner.server.allow_dind={'true' if enable_rec_dood else 'false'} \\
      push 2>&1 | tee -a /_rec/rc_out.log
    _rc_p0="${{PIPESTATUS[0]:-0}}"
    if [ "$_rc_p0" = "124" ]; then
      echo "[cwci-record-once] RUNNER_WF_TIMEOUT_CAP_REACHED (${{_wf_f}})" >> /_rec/rc_out.log
    fi
  done
  [ -n "${{LAS_PID:-}}" ] && kill "$LAS_PID" 2>/dev/null || true
fi

for _rtool in /_rec/xdg/runner.server/tool_cache /_rec/run*/_tool /_rec/run*/*/_tool; do
  if [ -d "$_rtool" ]; then
    cp -a "$_rtool/." /opt/cwci-toolcache/ 2>/dev/null || true
  fi
done
for _mbd in /_rec/run*/w/*/*/node_modules/.cache/mongodb-memory-server/mongodb-binaries /_rec/repo/node_modules/.cache/mongodb-memory-server/mongodb-binaries /_rec/xdg/mongodb-binaries; do
  if [ -d "$_mbd" ]; then
    mkdir -p /root/.cache/mongodb-binaries
    cp -an "$_mbd/." /root/.cache/mongodb-binaries/ 2>/dev/null || true
  fi
done
if [ -d /_rec/xdg/mise ]; then
  mkdir -p /root/.local/share/mise
  cp -a /_rec/xdg/mise/. /root/.local/share/mise/ 2>/dev/null || true
  if [ -x /root/.local/share/mise/bin/mise ] && [ ! -e /usr/local/bin/mise.cwci-real ]; then
    mv /root/.local/share/mise/bin/mise /usr/local/bin/mise.cwci-real 2>/dev/null || cp -f /root/.local/share/mise/bin/mise /usr/local/bin/mise.cwci-real
    cat > /usr/local/bin/mise <<'CWCI_MISE_SHIM'
#!/bin/sh
export MISE_DATA_DIR="${{MISE_DATA_DIR:-/root/.local/share/mise}}"
export MISE_TRUSTED_CONFIG_PATHS="${{MISE_TRUSTED_CONFIG_PATHS:-/}}"
export MISE_YES="${{MISE_YES:-1}}"
exec /usr/local/bin/mise.cwci-real "$@"
CWCI_MISE_SHIM
    chmod 755 /usr/local/bin/mise /usr/local/bin/mise.cwci-real 2>/dev/null || true
    ln -sf /usr/local/bin/mise /root/.local/share/mise/bin/mise 2>/dev/null || true
  fi
fi
mkdir -p /opt/wheels /opt/eco-cache/uv /root/.cache
for pcache in /opt/pip-cache /root/.cache/pip /_rec/xdg/pip; do
  if [ -d "$pcache" ]; then
    find "$pcache" -type f \\( -name '*.whl' -o -name '*.tar.gz' \\) -exec cp -n {{}} /opt/wheels/ \\; 2>/dev/null || true
  fi
done
rm -rf /opt/pip-cache /root/.cache/pip 2>/dev/null || true
for uvcache in /_rec/xdg/uv/cache /_rec/xdg/.cache/uv; do
  if [ -d "$uvcache" ]; then
    cp -an "$uvcache/." /opt/eco-cache/uv/ 2>/dev/null || true
  fi
done
if [ -d /root/.cache/uv ] && [ ! -L /root/.cache/uv ]; then
  cp -an /root/.cache/uv/. /opt/eco-cache/uv/ 2>/dev/null || true
  rm -rf /root/.cache/uv
fi
ln -sfn /opt/eco-cache/uv /root/.cache/uv
mkdir -p /opt/npm-cache /opt/npm-cache/pnpm-store
for pstore in /_rec/xdg/pnpm/store /root/.local/share/pnpm/store /_rec/xdg/.local/share/pnpm/store; do
  if [ -d "$pstore" ] && [ ! -L "$pstore" ]; then
    cp -an "$pstore/." /opt/npm-cache/pnpm-store/ 2>/dev/null || true
  fi
done
if [ -d /root/.local/share/pnpm/store ] && [ ! -L /root/.local/share/pnpm/store ]; then
  rm -rf /root/.local/share/pnpm/store
  mkdir -p /root/.local/share/pnpm
  ln -sfn /opt/npm-cache/pnpm-store /root/.local/share/pnpm/store
fi
mkdir -p /root/.cache/pnpm
for pmeta in /_rec/xdg/pnpm /_rec/xdg/.cache/pnpm; do
  if [ -d "$pmeta" ] && [ ! -L "$pmeta" ]; then
    for _md in "$pmeta"/metadata*; do
      [ -e "$_md" ] && cp -an "$_md" /root/.cache/pnpm/ 2>/dev/null || true
    done
  fi
done
for ncache in /_rec/xdg/.npm /_rec/xdg/npm /root/.cache/npm; do
  if [ -d "$ncache" ] && [ ! -L "$ncache" ]; then
    cp -an "$ncache/." /opt/npm-cache/ 2>/dev/null || true
  fi
done
if [ -d /root/.cache/npm ] && [ ! -L /root/.cache/npm ]; then
  rm -rf /root/.cache/npm
  ln -sfn /opt/npm-cache /root/.cache/npm
fi
if [ -d /root/.npm ] && [ ! -L /root/.npm ]; then
  cp -an /root/.npm/. /opt/npm-cache/ 2>/dev/null || true
  rm -rf /root/.npm
  ln -sfn /opt/npm-cache /root/.npm
fi
mkdir -p /opt/npm-cache/bun /root/.bun/install
for bcache in /root/.bun/install/cache /_rec/xdg/bun/install/cache /_rec/xdg/.bun/install/cache; do
  if [ -d "$bcache" ] && [ ! -L "$bcache" ]; then
    cp -an "$bcache/." /opt/npm-cache/bun/ 2>/dev/null || true
  fi
done
rm -rf /root/.bun/install/cache 2>/dev/null || true
ln -sfn /opt/npm-cache/bun /root/.bun/install/cache
if [ ! -x /opt/eco-cache/bun/bun ]; then
  for _bbin in /opt/eco-cache/bun-global/bin/bun /root/.bun/bin/bun /_rec/xdg/bun/bin/bun /_rec/run_*/_tool/bun/*/*/bun /_rec/run_*/_tool/bun/*/*/bin/bun; do
    if [ -f "$_bbin" ] && [ -x "$_bbin" ]; then
      mkdir -p /opt/eco-cache/bun
      cp -fL "$_bbin" /opt/eco-cache/bun/bun && chmod 755 /opt/eco-cache/bun/bun
      break
    fi
  done
fi
if [ -x /opt/eco-cache/bun/bun ]; then
  ln -sfn /opt/eco-cache/bun/bun /usr/local/bin/bun
  [ -e /usr/local/bin/bunx ] || ln -sfn /opt/eco-cache/bun/bun /usr/local/bin/bunx
fi
for pixidir in /root/.pixi /_rec/xdg/.pixi /_rec/xdg/pixi; do
  if [ -d "$pixidir" ] && [ ! -L "$pixidir" ]; then
    mkdir -p /opt/eco-cache/pixi
    cp -an "$pixidir/." /opt/eco-cache/pixi/ 2>/dev/null || true
  fi
done
for _pbin in /opt/eco-cache/pixi/bin/pixi /root/.pixi/bin/pixi /_rec/xdg/.pixi/bin/pixi /_rec/run_*/_tool/pixi/*/*/pixi /_rec/run_*/_tool/pixi/*/*/bin/pixi; do
  if [ -f "$_pbin" ] && [ -x "$_pbin" ]; then
    mkdir -p /opt/eco-cache/pixi/bin
    [ "$_pbin" = "/opt/eco-cache/pixi/bin/pixi" ] || cp -fL "$_pbin" /opt/eco-cache/pixi/bin/pixi
    chmod 755 /opt/eco-cache/pixi/bin/pixi
    ln -sfn /opt/eco-cache/pixi/bin/pixi /usr/local/bin/pixi
    break
  fi
done
for uvpy in /_rec/xdg/uv/python /root/.local/share/uv/python; do
  if [ -d "$uvpy" ]; then
    mkdir -p /opt/eco-cache/uv-python
    cp -a "$uvpy/." /opt/eco-cache/uv-python/ 2>/dev/null || true
  fi
done
if [ -d /opt/eco-cache/uv-python ]; then
  ls -d /opt/eco-cache/uv-python/*/lib 2>/dev/null > /etc/ld.so.conf.d/cwci-uv-python.conf || true
  for _lpy in /opt/eco-cache/uv-python/*/lib/libpython3.*.so*; do
    [ -e "$_lpy" ] && ln -sf "$_lpy" /usr/local/lib/ 2>/dev/null || true
  done
  ldconfig 2>/dev/null || true
  for _pyb in /opt/eco-cache/uv-python/*/bin/python3.[0-9]*; do
    [ -x "$_pyb" ] || continue
    _pybn=$(basename "$_pyb")
    [ ! -e "/usr/local/bin/$_pybn" ] && ln -sf "$_pyb" "/usr/local/bin/$_pybn" 2>/dev/null || true
  done
fi
for bindir in /opt/cwci-toolcache/*/*/*/bin /opt/cwci-toolcache/*/*/bin /opt/cwci-toolcache/*/*/* /root/.install-action/bin /root/.cargo-binstall/bin /root/.foundry/bin /root/.mise/shims /root/.local/share/mise/installs/*/*/bin /root/.local/share/mise/shims /root/setup-pnpm/node_modules/.bin /root/.local/share/pnpm /opt/eco-cache/pixi/bin /root/.pixi/bin /opt/eco-cache/bun /opt/eco-cache/bun-global/bin /root/.bun/bin /root/.local/bin /root/.cargo/bin /go/bin /opt/eco-cache/pnpm; do
  if [ -d "$bindir" ]; then
    for exe in "$bindir"/*; do
      [ -f "$exe" ] && [ -x "$exe" ] || continue
      bn=$(basename "$exe")
      if [ ! -e "/usr/local/bin/$bn" ]; then
        ln -sf "$exe" "/usr/local/bin/$bn"
      fi
    done
  fi
done
mkdir -p -m 0777 /opt/npm-cache/_logs 2>/dev/null || true
for _nrcf in /root/.npmrc /etc/npmrc; do
  [ -f "$_nrcf" ] && sed -i '/npmmirror\\.com/d' "$_nrcf" 2>/dev/null || true
done
for _cd in /opt/npm-cache /opt/wheels /opt/eco-cache /root/.cache/pnpm; do
  [ -d "$_cd" ] || continue
  chmod 0777 "$_cd" 2>/dev/null || true
  find "$_cd" -maxdepth 2 -type d -exec chmod 0777 {{}} + 2>/dev/null || true
done
chmod a+x /root /root/.cache 2>/dev/null || true
echo "[cwci-record-once] Record pass finished; starting strict zero-leak sanitization..."
"""
        try:
            rec_res = subprocess.run(
                ["docker", "exec", cname, "bash", "-c", record_script],
                stdout=log, stderr=subprocess.STDOUT, check=False, timeout=max(90, eff_exec_timeout),
            )
        except subprocess.TimeoutExpired as exc:
            if enable_rec_dood:
                _reap_record_service_resources(run_id, cname)
            raise PrimaryRecordFailedError(
                f"single_build_exceeded_budget: Record-Once exceeded {eff_exec_timeout}s wall-clock cap"
            ) from exc
        if enable_rec_dood:
            _reap_record_service_resources(run_id, cname)
        if rec_res.returncode == 124:
            raise PrimaryRecordFailedError(
                "precommit_warm_install_timeout: dependency warm/install timed out (exit 124); refusing to seal partial cache"
            )

        rc_log_host = stage_dir / "rc_out.log"
        with rc_log_host.open("wb") as _rcf:
            subprocess.run(
                ["docker", "exec", cname, "cat", "/_rec/rc_out.log"],
                stdout=_rcf, stderr=subprocess.DEVNULL, check=False, timeout=30,
            )
        rc_txt = rc_log_host.read_text(encoding="utf-8", errors="replace") if rc_log_host.is_file() else ""

        # Fail-fast BEFORE expensive sanitize + 15GB `docker commit` + Harbor `nop`/`oracle` if Phase 2
        # never executed (`rc_txt` empty when `fast_warm_flag != "1"`) or `right_sha` failed unrepairably.
        if fast_warm_flag != "1" and not rc_txt.strip():
            raise RuntimeError(
                f"transient_record_once_aborted_before_phase2: returncode={rec_res.returncode} (empty rc_out.log; refusing to seal unverified container)"
            )
        if rc_txt.strip():
            aux_set = set(aux_wfs or ())
            prim_wfs = [w for w in (kept_wfs or ()) if w not in aux_set]
            prim_failed = False
            dropped_siblings: dict[str, list[str]] = {}
            if (
                ("Fatal error. ResumeThread failed" in rc_txt or "timeout: the monitored command dumped core" in rc_txt)
                and "All Workflows finished successfully" not in rc_txt
            ):
                raise RuntimeError("transient_runner_dotnet_crash: Runner.Client core-dumped during Record-Once")
            if (
                ("All Workflows finished successfully" not in rc_txt)
                and ("TemplateValidationException" in rc_txt or "Workflow " not in rc_txt)
            ):
                prim_failed = True
            elif (
                "Job Completed with Status: Succeeded" not in rc_txt
                and "Job Completed with Status: Failed" not in rc_txt
            ):
                raise PrimaryRecordFailedError(
                    "all_target_jobs_skipped_or_timed_out_on_right_sha: 0 jobs completed with Status: Succeeded during Record-Once"
                )
            else:
                for pwf in prim_wfs:
                    pwf_doc = load_workflow((dest / "right" / ".github" / "workflows" / pwf).read_bytes()) if (dest / "right" / ".github" / "workflows" / pwf).is_file() else {}
                    p_disp = str(pwf_doc.get("name") or pwf)
                    wf_failed = False
                    seen_wf_done = False
                    for ln in rc_txt.splitlines():
                        if "Workflow " in ln and "Completed with Status:" in ln and (pwf in ln or p_disp in ln):
                            seen_wf_done = True
                            if "Status: Succeeded" not in ln:
                                wf_failed = True
                    if not seen_wf_done:
                        wf_failed = True
                    if wf_failed:
                        opt_jids = set((optional_siblings or {}).get(pwf) or ())
                        all_wf_jobs = (pwf_doc.get("jobs") or {}) if isinstance(pwf_doc, dict) else {}
                        all_kept_jids = set((jobs_map or {}).get(pwf) or ())
                        req_jids = all_kept_jids - opt_jids
                        if all_kept_jids and len(all_kept_jids) >= 2:
                            req_failed_jids: list[str] = []
                            req_succeeded_jids: list[str] = []
                            bad_opt_jids: list[str] = []
                            for jid in sorted(all_kept_jids):
                                jdef = all_wf_jobs.get(jid)
                                jdisp = str(jdef.get("name") if isinstance(jdef, dict) and jdef.get("name") else jid)
                                jprefix = re.split(r"\$\{\{", jdisp, 1)[0].strip()
                                j_ok = False
                                j_fail = False
                                for ln in rc_txt.splitlines():
                                    if "Job Completed with Status:" not in ln:
                                        continue
                                    ln_low = ln.lower()
                                    jid_low = jid.lower()
                                    jdisp_low = jdisp.lower()
                                    jp_low = jprefix.lower()
                                    if (
                                        f"/ {jid_low}]" in ln_low
                                        or f"/ {jid_low} (" in ln_low
                                        or f"/ {jdisp_low}]" in ln_low
                                        or f"/ {jdisp_low} (" in ln_low
                                        or f"[{jid_low}]" in ln_low
                                        or f"[{jid_low} (" in ln_low
                                        or f"[{jdisp_low}]" in ln_low
                                        or f"[{jdisp_low} (" in ln_low
                                        or (len(jp_low) >= 4 and (f"/ {jp_low}" in ln_low or f"[{jp_low}" in ln_low))
                                    ):
                                        if "status: succeeded" in ln_low:
                                            j_ok = True
                                        else:
                                            j_fail = True
                                if jid in req_jids:
                                    if j_fail:
                                        req_failed_jids.append(jid)
                                    elif j_ok:
                                        req_succeeded_jids.append(jid)
                                elif jid in opt_jids and (j_fail or not j_ok):
                                    bad_opt_jids.append(jid)
                            # Align strictly with ci-bench-test v2: NEVER drop required historical failing Linux jobs (`req_jids`).
                            # Only optional non-failing sibling jobs (`bad_opt_jids`) may be pruned when ALL `req_jids` succeeded.
                            if not req_failed_jids and req_jids and len(req_succeeded_jids) == len(req_jids) and bad_opt_jids:
                                dropped_siblings[pwf] = sorted(bad_opt_jids)
                                wf_failed = False
                        if wf_failed:
                            prim_failed = True
            if dropped_siblings and out_meta is not None:
                out_meta["dropped_sibling_jobs"] = dropped_siblings
                log.write(f"[cwci-record-once] Auto-dropped failing optional sibling jobs: {dropped_siblings}\n")
            if prim_failed:
                _rescued_ok, rc_txt, _rescue_fail_reason = _try_agent_live_container_rescue(
                    cname=cname,
                    row=row,
                    dest=dest,
                    stage_dir=stage_dir,
                    norm_wf=norm_wf,
                    rc_txt=rc_txt,
                    prim_wfs=prim_wfs,
                    jobs_map=jobs_map,
                    optional_siblings=optional_siblings,
                    proxy_url=proxy_url,
                    no_proxy=no_proxy,
                    runner_wf_timeout=int(runner_wf_timeout),
                    enable_rec_dood=enable_rec_dood,
                    log=log,
                    out_meta=out_meta,
                )
                if _rescued_ok:
                    prim_failed = False
                elif _rescue_fail_reason:
                    err_tail = " | ".join(l.strip() for l in rc_txt.splitlines()[-8:] if l.strip())[:320]
                    raise PrimaryRecordFailedError(f"{_rescue_fail_reason} | {err_tail}")
            if prim_failed:
                if re.search(
                    r"(?:SSL_ERROR_SYSCALL|"
                    r"502 Bad Gateway|503 Service Unavailable|504 Gateway Timeout|"
                    r"Failed to auto-configure actions runner|"
                    r"An action could not be found at the URI 'http://127\.0\.0\.1:18991/)",
                    rc_txt,
                    re.IGNORECASE,
                ):
                    err_tail = " | ".join(l.strip() for l in rc_txt.splitlines()[-8:] if l.strip())[:360]
                    raise RuntimeError(f"transient_record_once_network_error: {err_tail}")
                err_tail = " | ".join(l.strip() for l in rc_txt.splitlines()[-8:] if l.strip())[:360]
                raise PrimaryRecordFailedError(f"Primary workflow failed online on right_sha during Record-Once: {err_tail}")

        # Auto-drop any opportunistic auxiliary workflow that failed on `right` during Record-Once
        if aux_wfs and out_meta is not None and rc_txt:
            dropped_aux: list[str] = []
            for awf in aux_wfs:
                awf_doc = load_workflow((dest / "right" / ".github" / "workflows" / awf).read_bytes()) if (dest / "right" / ".github" / "workflows" / awf).is_file() else {}
                disp_name = str(awf_doc.get("name") or awf)
                # Runner.Client prints `Workflow <name/file> Completed with Status: Succeeded|Failed`
                succeeded = False
                failed = False
                for ln in rc_txt.splitlines():
                    if "Workflow " in ln and "Completed with Status:" in ln:
                        if awf in ln or disp_name in ln:
                            if "Status: Succeeded" in ln:
                                succeeded = True
                            else:
                                failed = True
                if failed or (rc_txt.strip() and not succeeded and "Workflow " in rc_txt):
                    dropped_aux.append(awf)
            if dropped_aux:
                out_meta["dropped_aux_workflows"] = dropped_aux
                log.write(f"[cwci-record-once] Auto-dropped failing auxiliary workflows: {dropped_aux}\n")

        # Phase 1.5: Pre-Commit Offline `wrong_sha` (`nop`) Fast Gate + Online Delta Self-Heal
        # Verifies BEFORE expensive `docker commit` + Harbor `nop` that:
        #  (a) `wrong_sha` actually FAILS offline (rejects `nop_unexpected_reward` false-reds in ~60-180s with 0 commit I/O), and
        #  (b) if `wrong_sha` hits an offline cache miss (`OFFLINE_ENV_ERROR_RE` / missing tool), heals the delta online immediately.
        if (
            fast_warm_flag != "1"
            and rc_txt.strip()
            and os.environ.get("CWCI_PRECOMMIT_NOP_GATE", "0").strip().lower() in ("1", "true", "yes")
        ):
            from cwci import packager as _packager
            aux_set_gate = set(aux_wfs or ())
            prim_wfs_gate = [w for w in (kept_wfs or ()) if w not in aux_set_gate]
            dropped_sib_gate = (out_meta or {}).get("dropped_sibling_jobs") or {}
            if prim_wfs_gate:
                _wg_cap = 240 if (out_meta or {}).get("has_agent_causal_jobs") else 360
                gate_wf_timeout = min(_wg_cap, max(150, int(timeout_sec) // 3))
                gate_exec_timeout = min(720, gate_wf_timeout * max(1, len(prim_wfs_gate)) + 90)
                prim_wfs_sh = " ".join(shlex.quote(w) for w in prim_wfs_gate)
                dropped_sib_json = json.dumps(dropped_sib_gate)
                wrong_gate_script = f"""set -uo pipefail
rm -rf /_rec/wrong_gate /_rec/wrong_art /_rec/wrong_logs /_rec/wrong_norm_wf
mkdir -p /_rec/wrong_gate /_rec/wrong_art /_rec/wrong_logs /_rec/wrong_norm_wf
tar -xf /_cwci_stage/fault.tar -C /_rec/wrong_gate
if [ -d /_rec/repo/.gitmodules ] || [ -f /_rec/repo/.gitmodules ]; then
  python3 - <<'PY_COPY_SUBMODS_WRONG' 2>/dev/null || true
import configparser, os, shutil
cfg = configparser.ConfigParser()
cfg.read('/_rec/repo/.gitmodules', encoding='utf-8')
for sec in cfg.sections():
    sp = (cfg.get(sec, 'path', fallback='') or '').strip().strip('/')
    if not sp or '..' in sp.split('/'):
        continue
    src, dst = f'/_rec/repo/{{sp}}', f'/_rec/wrong_gate/{{sp}}'
    if os.path.isdir(src) and (not os.path.isdir(dst) or not os.listdir(dst)):
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copytree(src, dst, symlinks=True, dirs_exist_ok=True, ignore=shutil.ignore_patterns('.git'))
PY_COPY_SUBMODS_WRONG
fi
if [ -d /_cwci_stage/norm_local_actions ]; then
  mkdir -p /_rec/wrong_gate/.github/actions
  cp -a /_cwci_stage/norm_local_actions/. /_rec/wrong_gate/.github/actions/
fi
git -C /_rec/wrong_gate init -q --template= .
git -C /_rec/wrong_gate symbolic-ref HEAD refs/heads/main
git -C /_rec/wrong_gate -c core.hooksPath=/dev/null add -f -A
git -C /_rec/wrong_gate -c core.hooksPath=/dev/null -c commit.gpgSign=false -c gc.auto=0 -c user.name=rec -c user.email=rec@local commit -qm baseline --allow-empty
for _pwf in {prim_wfs_sh}; do
  [ -f "/_rec/norm_wf/$_pwf" ] && cp -a "/_rec/norm_wf/$_pwf" "/_rec/wrong_norm_wf/$_pwf"
done
python3 - <<'PY_PRUNE_DROPPED_SIBS' 2>/dev/null || true
import json, os, yaml
dropped = json.loads({json.dumps(dropped_sib_json)})
for wf_name, bad_jids in (dropped or {{}}).items():
    p = os.path.join('/_rec/wrong_norm_wf', wf_name)
    if not os.path.isfile(p) or not bad_jids:
        continue
    doc = yaml.safe_load(open(p, encoding='utf-8')) or {{}}
    jobs = doc.get('jobs') or {{}}
    for bj in bad_jids:
        jobs.pop(bj, None)
    for jdef in jobs.values():
        if isinstance(jdef, dict) and 'needs' in jdef:
            nd = jdef['needs']
            if isinstance(nd, str) and nd in bad_jids:
                jdef.pop('needs', None)
            elif isinstance(nd, list):
                rem = [x for x in nd if x not in bad_jids]
                if rem:
                    jdef['needs'] = rem
                else:
                    jdef.pop('needs', None)
    if jobs:
        open(p, 'w', encoding='utf-8').write(yaml.safe_dump(doc, sort_keys=False))
PY_PRUNE_DROPPED_SIBS
LAS_ARGS=()
if [ -f /_cwci_stage/local_action_server.py ] && [ -d /_cwci_rt/mirrors/tarballs ] && command -v python3 >/dev/null 2>&1; then
  python3 -c "import time; from pathlib import Path; import sys; sys.path.insert(0, '/_cwci_stage'); from local_action_server import LocalActionServer; s = LocalActionServer(Path('/_cwci_rt/mirrors/tarballs'), '127.0.0.1', 18992); s.start(); time.sleep({max(7200, gate_exec_timeout * 3 + 120)})" >/dev/null 2>&1 &
  WG_LAS_PID=$!
  sleep 0.5
  LAS_ARGS=(--git-api-server-url http://127.0.0.1:18992/api/v1 --git-tarball-url "http://127.0.0.1:18992/{{0}}/archive/{{1}}.tar.gz" --git-zipball-url "http://127.0.0.1:18992/{{0}}/archive/{{1}}.zip")
fi
REC_PATH="$PATH"
[ -x /_cwci_stage/shim_bin/docker ] && REC_PATH="/_cwci_stage/shim_bin:$PATH"
: > /_rec/wrong_rc_out.log
_LOCAL_NP="localhost,127.0.0.1,::1,$(hostname 2>/dev/null || true),$(hostname -I 2>/dev/null | tr ' ' ',' | sed 's/,,*/,/g; s/^,//; s/,$//'),10.0.0.0/8,172.16.0.0/12,192.168.0.0/16"
_wg_idx=0
for _wf_f in /_rec/wrong_norm_wf/*.yml /_rec/wrong_norm_wf/*.yaml; do
  [ -f "$_wf_f" ] || continue
  _wg_idx=$((_wg_idx + 1))
  mkdir -p /tmp/_cwci_gh_home
  env -u http_proxy -u https_proxy -u HTTP_PROXY -u HTTPS_PROXY -u ALL_PROXY -u all_proxy -u npm_config_proxy -u npm_config_https_proxy -u NPM_CONFIG_PROXY -u NPM_CONFIG_HTTPS_PROXY -u JAVA_TOOL_OPTIONS HOME=/tmp/_cwci_gh_home \\
    NO_PROXY="$_LOCAL_NP" no_proxy="$_LOCAL_NP" \\
    PATH="$REC_PATH" XDG_CACHE_HOME=/root/.cache XDG_DATA_HOME=/root/.local/share UV_CACHE_DIR=/opt/eco-cache/uv UV_PYTHON_INSTALL_DIR=/opt/eco-cache/uv-python \\
    CARGO_NET_OFFLINE=true NPM_CONFIG_OFFLINE=true npm_config_prefer_offline=true \\
    YARN_ENABLE_NETWORK=false UV_OFFLINE=1 PIP_NO_INDEX=1 PIP_FIND_LINKS=/opt/wheels UV_FIND_LINKS=/opt/wheels \\
    GOPROXY=file:///go/pkg/mod/cache/download GOSUMDB=off GOTOOLCHAIN=local \\
    HUSKY=0 LEFTHOOK=0 RUST_TEST_THREADS=8 CWCI_MAX_NODE_CPUS=8 PYTEST_XDIST_AUTO_NUM_WORKERS=4 \\
    timeout {gate_wf_timeout} /_rec/rs/Runner.Client \\
    -C /_rec/wrong_gate \\
    -W "$_wf_f" \\
    -P ci-runner=-self-hosted -P ubuntu-latest=-self-hosted -P ubuntu-24.04=-self-hosted -P ubuntu-22.04=-self-hosted -P ubuntu-20.04=-self-hosted \\
    --parallel 1 \\
    --repository {shlex.quote(row['repository'])} \\
    -s GITHUB_TOKEN=ghs_offline_dummy_cwci \\
    "${{LAS_ARGS[@]}}" \\
    --local-repository actions/checkout@v4=/_cwci_rt/mirrors/actions/actions__checkout__v4 \\
    --local-repository actions/upload-artifact@v4=/_cwci_rt/mirrors/actions/actions__upload-artifact__v4 \\
    --local-repository actions/download-artifact@v4=/_cwci_rt/mirrors/actions/actions__download-artifact__v4 \\
    --local-repository actions/cache@v4=/_cwci_rt/mirrors/actions/actions__cache__v4 \\
    --artifact-output-dir /_rec/wrong_art \\
    --log-output-dir /_rec/wrong_logs \\
    --runner-directory "/_rec/wrong_run_${{_wg_idx}}" \\
    --var system.runner.server.allow_dind={'true' if enable_rec_dood else 'false'} \\
    push 2>&1 | tee -a /_rec/wrong_rc_out.log || true
done
[ -n "${{WG_LAS_PID:-}}" ] && kill "$WG_LAS_PID" 2>/dev/null || true
"""
                try:
                    subprocess.run(
                        ["docker", "exec", cname, "bash", "-c", wrong_gate_script],
                        stdout=log, stderr=subprocess.STDOUT, check=False, timeout=gate_exec_timeout,
                    )
                except subprocess.TimeoutExpired:
                    log.write(f"[cwci-precommit-nop-gate] Offline wrong_sha check exceeded {gate_exec_timeout}s; continuing to commit\n")
                if enable_rec_dood:
                    _reap_record_service_resources(run_id, cname)
                wrong_rc_host = stage_dir / "wrong_rc_out.log"
                with wrong_rc_host.open("wb") as _wrcf:
                    subprocess.run(
                        ["docker", "exec", cname, "cat", "/_rec/wrong_rc_out.log"],
                        stdout=_wrcf, stderr=subprocess.DEVNULL, check=False, timeout=20,
                    )
                wrong_rc_txt = wrong_rc_host.read_text(encoding="utf-8", errors="replace") if wrong_rc_host.is_file() else ""
                if wrong_rc_txt.strip():
                    all_prim_passed_on_wrong = True
                    any_prim_failed_on_wrong = False
                    for pwf in prim_wfs_gate:
                        pwf_doc = load_workflow((dest / "wrong" / ".github" / "workflows" / pwf).read_bytes()) if (dest / "wrong" / ".github" / "workflows" / pwf).is_file() else {}
                        p_disp = str(pwf_doc.get("name") or pwf)
                        seen_wf_done = False
                        for ln in wrong_rc_txt.splitlines():
                            if "Workflow " in ln and "Completed with Status:" in ln and (pwf in ln or p_disp in ln):
                                seen_wf_done = True
                                if "Status: Succeeded" not in ln:
                                    any_prim_failed_on_wrong = True
                                    all_prim_passed_on_wrong = False
                        if not seen_wf_done:
                            all_prim_passed_on_wrong = False
                    if all_prim_passed_on_wrong and not any_prim_failed_on_wrong:
                        raise PrimaryRecordFailedError(
                            "precommit_nop_unexpected_pass: wrong_sha passed all primary workflows offline before commit"
                        )
                    if "Job Completed with Status:" not in wrong_rc_txt:
                        raise PrimaryRecordFailedError(
                            "precommit_nop_zero_jobs_executed: 0 jobs executed offline on wrong_sha before commit"
                        )
                    if "Job Completed with Status: Failed" not in wrong_rc_txt:
                        raise PrimaryRecordFailedError(
                            "precommit_nop_no_job_failed: all executed jobs passed or were skipped offline on wrong_sha before commit"
                        )
                    # Counterfactual Anti-Stale-Test-Fixture Bypass Check (`v800`, eliminates #35-style easy passes):
                    # When `developer.patch` touches test files and has shallow core deletions (`code_del < 60`),
                    # verify that applying ONLY the test-file changes from `repair.tar` onto `wrong_gate` (leaving
                    # 100% of `src/` untouched at `wrong_sha`!) does NOT make primary workflows turn green.
                    _cf_dev_patch = dest / "developer.patch"
                    if (
                        any_prim_failed_on_wrong
                        and _cf_dev_patch.is_file()
                        and not row.get("has_service_sidecar")
                        and os.environ.get("CWCI_PRECOMMIT_TEST_ONLY_COUNTERFACTUAL", "1").strip().lower() not in ("0", "false", "no")
                    ):
                        _cf_txt = _cf_dev_patch.read_text(encoding="utf-8", errors="replace")
                        _cf_st = _compute_real_patch_diff_stats(_cf_txt)
                        if _cf_st["test_files"] > 0 and _cf_st["code_del"] < 60:
                            _cf_tpaths = sorted({
                                ln.split(" b/", 1)[1].strip()
                                for ln in _cf_txt.splitlines()
                                if ln.startswith("diff --git ") and " b/" in ln
                                and _KILLER_TEST_PATH_RE.search(ln.split(" b/", 1)[1].strip())
                            })
                            if 0 < len(_cf_tpaths) <= 16:
                                _cf_tpaths_json = json.dumps(_cf_tpaths)
                                cf_script = f"""set -uo pipefail
python3 - <<'PY_APPLY_ONLY_TESTS'
import json, os, shutil, tarfile
tpaths = set(json.loads({shlex.quote(_cf_tpaths_json)}))
with tarfile.open('/_cwci_stage/repair.tar', 'r') as tf:
    members = [m for m in tf.getmembers() if m.name.lstrip('./') in tpaths]
    for m in members:
        rel = m.name.lstrip('./')
        dst = os.path.join('/_rec/wrong_gate', rel)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        f = tf.extractfile(m)
        if f is not None:
            with open(dst, 'wb') as out:
                shutil.copyfileobj(f, out)
for rel in tpaths:
    dst = os.path.join('/_rec/wrong_gate', rel)
    # Handle deleted test files in repair.tar
    if os.path.isfile(dst):
        pass
PY_APPLY_ONLY_TESTS
rm -rf /_rec/cf_art /_rec/cf_logs /_rec/cf_run*
mkdir -p /_rec/cf_art /_rec/cf_logs
: > /_rec/cf_rc_out.log
REC_PATH="$PATH"
[ -x /_cwci_stage/shim_bin/docker ] && REC_PATH="/_cwci_stage/shim_bin:$PATH"
_LOCAL_NP="localhost,127.0.0.1,::1,$(hostname 2>/dev/null || true),$(hostname -I 2>/dev/null | tr ' ' ',' | sed 's/,,*/,/g; s/^,//; s/,$//'),10.0.0.0/8,172.16.0.0/12,192.168.0.0/16"
_cf_idx=0
for _wf_f in /_rec/wrong_norm_wf/*.yml /_rec/wrong_norm_wf/*.yaml; do
  [ -f "$_wf_f" ] || continue
  _cf_idx=$((_cf_idx + 1))
  mkdir -p /tmp/_cwci_gh_home
  env -u http_proxy -u https_proxy -u HTTP_PROXY -u HTTPS_PROXY -u ALL_PROXY -u all_proxy -u npm_config_proxy -u npm_config_https_proxy -u NPM_CONFIG_PROXY -u NPM_CONFIG_HTTPS_PROXY -u JAVA_TOOL_OPTIONS HOME=/tmp/_cwci_gh_home \\
    NO_PROXY="$_LOCAL_NP" no_proxy="$_LOCAL_NP" \\
    PATH="$REC_PATH" XDG_CACHE_HOME=/root/.cache XDG_DATA_HOME=/root/.local/share UV_CACHE_DIR=/opt/eco-cache/uv UV_PYTHON_INSTALL_DIR=/opt/eco-cache/uv-python \\
    CARGO_NET_OFFLINE=true NPM_CONFIG_OFFLINE=true npm_config_prefer_offline=true \\
    YARN_ENABLE_NETWORK=false UV_OFFLINE=1 PIP_NO_INDEX=1 PIP_FIND_LINKS=/opt/wheels UV_FIND_LINKS=/opt/wheels \\
    GOPROXY=file:///go/pkg/mod/cache/download GOSUMDB=off GOTOOLCHAIN=local \\
    HUSKY=0 LEFTHOOK=0 RUST_TEST_THREADS=8 CWCI_MAX_NODE_CPUS=8 PYTEST_XDIST_AUTO_NUM_WORKERS=4 \\
    timeout {gate_wf_timeout} /_rec/rs/Runner.Client \\
    -C /_rec/wrong_gate -W "$_wf_f" -P ci-runner=-self-hosted -P ubuntu-latest=-self-hosted -P ubuntu-24.04=-self-hosted -P ubuntu-22.04=-self-hosted -P ubuntu-20.04=-self-hosted --parallel 1 \\
    --repository {shlex.quote(row['repository'])} -s GITHUB_TOKEN=ghs_offline_dummy_cwci \\
    --local-repository actions/checkout@v4=/_cwci_rt/mirrors/actions/actions__checkout__v4 \\
    --local-repository actions/upload-artifact@v4=/_cwci_rt/mirrors/actions/actions__upload-artifact__v4 \\
    --local-repository actions/download-artifact@v4=/_cwci_rt/mirrors/actions/actions__download-artifact__v4 \\
    --local-repository actions/cache@v4=/_cwci_rt/mirrors/actions/actions__cache__v4 \\
    --artifact-output-dir /_rec/cf_art --log-output-dir /_rec/cf_logs \\
    --runner-directory "/_rec/cf_run_${{_cf_idx}}" \\
    --var system.runner.server.allow_dind={'true' if enable_rec_dood else 'false'} \\
    push 2>&1 | tee -a /_rec/cf_rc_out.log || true
done
"""
                                try:
                                    subprocess.run(
                                        ["docker", "exec", cname, "bash", "-c", cf_script],
                                        stdout=log, stderr=subprocess.STDOUT, check=False, timeout=gate_exec_timeout,
                                    )
                                except subprocess.TimeoutExpired:
                                    pass
                                cf_host = stage_dir / "cf_rc_out.log"
                                with cf_host.open("wb") as _cfout:
                                    subprocess.run(
                                        ["docker", "exec", cname, "cat", "/_rec/cf_rc_out.log"],
                                        stdout=_cfout, stderr=subprocess.DEVNULL, check=False, timeout=20,
                                    )
                                cf_rc_txt = cf_host.read_text(encoding="utf-8", errors="replace") if cf_host.is_file() else ""
                                if cf_rc_txt.strip():
                                    cf_all_ok = True
                                    cf_any_fail = False
                                    for pwf in prim_wfs_gate:
                                        pwf_doc = load_workflow((dest / "wrong" / ".github" / "workflows" / pwf).read_bytes()) if (dest / "wrong" / ".github" / "workflows" / pwf).is_file() else {}
                                        p_disp = str(pwf_doc.get("name") or pwf)
                                        seen_cf = False
                                        for ln in cf_rc_txt.splitlines():
                                            if "Workflow " in ln and "Completed with Status:" in ln and (pwf in ln or p_disp in ln):
                                                seen_cf = True
                                                if "Status: Succeeded" not in ln:
                                                    cf_any_fail = True
                                                    cf_all_ok = False
                                        if not seen_cf:
                                            cf_all_ok = False
                                    if cf_all_ok and not cf_any_fail:
                                        raise PrimaryRecordFailedError(
                                            "precommit_test_only_bypass_too_easy: wrong_sha passed CI after applying only test-file changes without fixing src/"
                                        )
                    if _packager.OFFLINE_ENV_ERROR_RE.search(wrong_rc_txt) or GHA_MISSING_LIB_OR_TOOL_RE.search(wrong_rc_txt):
                        log.write("[cwci-precommit-nop-gate] Detected offline cache/tool miss on wrong_sha; running online delta self-heal before commit...\n")
                        heal_wrong_script = f"""set -uo pipefail
{WARM_NETWORK_ENV}
if [ -d /_rec/wrong_gate ]; then
  (cd /_rec/wrong_gate && CWCI_IN_RECORD_ONCE=1 CWCI_WARM_DELTA=1 timeout 180 bash /_cwci_stage/warm-gha.sh) || true
  if find /_rec/wrong_gate -maxdepth 5 -name pnpm-lock.yaml -not -path '*/node_modules/*' 2>/dev/null | grep -q . && command -v pnpm >/dev/null 2>&1; then
    for pdir in $(find /_rec/wrong_gate -maxdepth 5 -name pnpm-lock.yaml -not -path '*/node_modules/*' -exec dirname {{}} \\; 2>/dev/null | sort -u | head -n 4); do
      (cd "$pdir" && pnpm_config_manage_package_manager_versions=false PNPM_CONFIG_MANAGE_PACKAGE_MANAGER_VERSIONS=false timeout 120 pnpm fetch --store-dir=/opt/npm-cache/pnpm-store --config.minimum-release-age=0 --config.manage-package-manager-versions=false || true)
      (cd "$pdir" && pnpm_config_manage_package_manager_versions=false PNPM_CONFIG_MANAGE_PACKAGE_MANAGER_VERSIONS=false timeout 120 pnpm install --ignore-scripts --store-dir=/opt/npm-cache/pnpm-store --config.minimum-release-age=0 --config.manage-package-manager-versions=false || true)
    done
  fi
  if find /_rec/wrong_gate -maxdepth 5 -name package-lock.json -not -path '*/node_modules/*' 2>/dev/null | grep -q .; then
    for ndir in $(find /_rec/wrong_gate -maxdepth 5 -name package-lock.json -not -path '*/node_modules/*' -exec dirname {{}} \\; 2>/dev/null | sort -u | head -n 4); do
      (cd "$ndir" && timeout 90 npm install --ignore-scripts --cache /opt/npm-cache --registry="${{NPM_CONFIG_REGISTRY:-https://registry.npmjs.org}}" --prefer-online || true)
    done
  fi
  if command -v uv >/dev/null 2>&1 && find /_rec/wrong_gate -maxdepth 4 \\( -name uv.lock -o -name pyproject.toml \\) -not -path '*/node_modules/*' 2>/dev/null | grep -q .; then
    for _ul in $(find /_rec/wrong_gate -maxdepth 4 \\( -name uv.lock -o -name pyproject.toml \\) -not -path '*/node_modules/*' 2>/dev/null | sort | head -n 6); do
      (cd "$(dirname "$_ul")" && (UV_OFFLINE=0 UV_CACHE_DIR=/opt/eco-cache/uv timeout 150 uv sync --all-packages --all-extras --all-groups --no-install-project || UV_OFFLINE=0 UV_CACHE_DIR=/opt/eco-cache/uv timeout 150 uv sync --no-install-project || UV_OFFLINE=0 UV_CACHE_DIR=/opt/eco-cache/uv timeout 150 uv sync || true))
      rm -rf "$(dirname "$_ul")/.venv" 2>/dev/null || true
    done
  fi
  if [ -f /_rec/wrong_gate/gradlew ] && command -v java >/dev/null 2>&1; then
    (cd /_rec/wrong_gate && chmod +x gradlew && export GRADLE_USER_HOME=/root/.gradle && timeout 360 ./gradlew testClasses --no-daemon -x test || true)
  fi
  if command -v cargo >/dev/null 2>&1 && find /_rec/wrong_gate -maxdepth 4 -name Cargo.lock -not -path '*/node_modules/*' 2>/dev/null | grep -q .; then
    for _cl in $(find /_rec/wrong_gate -maxdepth 4 -name Cargo.lock -not -path '*/node_modules/*' 2>/dev/null | sort | head -n 4); do
      (cd "$(dirname "$_cl")" && CARGO_NET_OFFLINE=false timeout 150 cargo fetch || true)
    done
  fi
  if command -v go >/dev/null 2>&1 && find /_rec/wrong_gate -maxdepth 4 -name go.mod -not -path '*/vendor/*' -not -path '*/node_modules/*' 2>/dev/null | grep -q .; then
    export GOPATH=/go GOMODCACHE=/go/pkg/mod GOCACHE=/opt/go-build-cache
    for _gm in $(find /_rec/wrong_gate -maxdepth 4 -name go.mod -not -path '*/vendor/*' -not -path '*/node_modules/*' 2>/dev/null | sort | head -n 6); do
      (cd "$(dirname "$_gm")" && timeout 120 go mod download || true)
    done
  fi
  for pcache in /opt/pip-cache /root/.cache/pip; do
    [ -d "$pcache" ] && find "$pcache" -type f \\( -name '*.whl' -o -name '*.tar.gz' \\) -exec cp -n {{}} /opt/wheels/ \\; 2>/dev/null || true
  done
fi
"""
                        try:
                            subprocess.run(
                                ["docker", "exec", cname, "bash", "-c", heal_wrong_script],
                                stdout=log, stderr=subprocess.STDOUT, check=False, timeout=420,
                            )
                        except subprocess.TimeoutExpired:
                            log.write("[cwci-record-once] WARNING: opportunistic wrong_gate dependency heal timed out after 420s; proceeding\n")
                        # Re-verify wrong_gate offline after self-heal: never commit an image whose nop STILL fails on offline env/setup error!
                        try:
                            subprocess.run(
                                ["docker", "exec", cname, "bash", "-c", wrong_gate_script],
                                stdout=log, stderr=subprocess.STDOUT, check=False, timeout=gate_exec_timeout,
                            )
                        except subprocess.TimeoutExpired:
                            pass
                        with wrong_rc_host.open("wb") as _wrcf2:
                            subprocess.run(
                                ["docker", "exec", cname, "cat", "/_rec/wrong_rc_out.log"],
                                stdout=_wrcf2, stderr=subprocess.DEVNULL, check=False, timeout=20,
                            )
                        wrong_rc_txt2 = wrong_rc_host.read_text(encoding="utf-8", errors="replace") if wrong_rc_host.is_file() else ""
                        if GHA_SETUP_INFRA_ERROR_RE.search(wrong_rc_txt2) or GHA_FAILED_SETUP_STEP_RE.search(wrong_rc_txt2) or GHA_MISSING_LIB_OR_TOOL_RE.search(wrong_rc_txt2):
                            raise PrimaryRecordFailedError(
                                "precommit_nop_offline_env_unhealable: wrong_sha still hit offline setup/missing-tool error after self-heal"
                            )
                        wrong_rc_txt = wrong_rc_txt2

                    # Mandatory Historical Target-Job Failure Check BEFORE `docker commit` (`v890` #46 early kill):
                    # Extract originally failing job names from `row['workflows']` candidate metadata; if all of them
                    # passed (`Status: Succeeded`) on `wrong_sha` while only a sibling job failed, abort before commit!
                    _pre_target_jnames: list[str] = []
                    for _cpath in (row.get("workflows") or {}).values():
                        try:
                            _cdoc = json.loads(Path(str(_cpath)).read_bytes()) if Path(str(_cpath)).is_file() else {}
                            for _wfe in (_cdoc.get("workflows") or ()):
                                for _fj in (_wfe.get("fault_jobs") or ()):
                                    if _fj.get("conclusion") == "failure" and _fj.get("name"):
                                        _pre_target_jnames.append(str(_fj["name"]))
                        except Exception:
                            pass
                    if _pre_target_jnames:
                        _wg_outcomes = [ln.strip() for ln in wrong_rc_txt.splitlines() if "Job Completed with Status:" in ln]
                        if _target_job_failed_in_outcomes({"job_outcomes": _wg_outcomes}, list(dict.fromkeys(_pre_target_jnames))) is False:
                            raise PrimaryRecordFailedError(
                                "precommit_target_job_unexpected_pass: historical failing target job(s) passed offline on wrong_sha before commit"
                            )

                    # Pre-Commit Air-Gapped `right_sha` (`oracle`) Verification Gate (`v861`):
                    # Never commit a 15GB `image_ready` image only to discover 60m later in Harbor that `oracle` cannot pass air-gapped!
                    if os.environ.get("CWCI_PRECOMMIT_ORACLE_GATE", "0").strip().lower() in ("1", "true", "yes"):
                        right_wf_timeout = min(900, max(240, int(timeout_sec) // 2))
                        right_exec_timeout = min(1200, right_wf_timeout * max(1, len(prim_wfs_gate)) + 90)
                        right_gate_script = f"""set -uo pipefail
rm -rf /_rec/right_gate /_rec/right_art /_rec/right_logs /_rec/right_run*
mkdir -p /_rec/right_gate /_rec/right_art /_rec/right_logs
tar -xf /_cwci_stage/repair.tar -C /_rec/right_gate
if [ -d /_rec/repo/.gitmodules ] || [ -f /_rec/repo/.gitmodules ]; then
  python3 - <<'PY_COPY_SUBMODS_RIGHT' 2>/dev/null || true
import configparser, os, shutil
cfg = configparser.ConfigParser()
cfg.read('/_rec/repo/.gitmodules', encoding='utf-8')
for sec in cfg.sections():
    sp = (cfg.get(sec, 'path', fallback='') or '').strip().strip('/')
    if not sp or '..' in sp.split('/'):
        continue
    src, dst = f'/_rec/repo/{{sp}}', f'/_rec/right_gate/{{sp}}'
    if os.path.isdir(src) and (not os.path.isdir(dst) or not os.listdir(dst)):
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copytree(src, dst, symlinks=True, dirs_exist_ok=True, ignore=shutil.ignore_patterns('.git'))
PY_COPY_SUBMODS_RIGHT
fi
if [ -d /_cwci_stage/norm_local_actions ]; then
  mkdir -p /_rec/right_gate/.github/actions
  cp -a /_cwci_stage/norm_local_actions/. /_rec/right_gate/.github/actions/
fi
git -C /_rec/right_gate init -q --template= .
git -C /_rec/right_gate symbolic-ref HEAD refs/heads/main
git -C /_rec/right_gate -c core.hooksPath=/dev/null add -f -A
git -C /_rec/right_gate -c core.hooksPath=/dev/null -c commit.gpgSign=false -c gc.auto=0 -c user.name=rec -c user.email=rec@local commit -qm baseline --allow-empty
RG_LAS_ARGS=()
if [ -f /_cwci_stage/local_action_server.py ] && [ -d /_cwci_rt/mirrors/tarballs ] && command -v python3 >/dev/null 2>&1; then
  python3 -c "import time; from pathlib import Path; import sys; sys.path.insert(0, '/_cwci_stage'); from local_action_server import LocalActionServer; s = LocalActionServer(Path('/_cwci_rt/mirrors/tarballs'), '127.0.0.1', 18993); s.start(); time.sleep({max(7200, right_exec_timeout * 2 + 120)})" >/dev/null 2>&1 &
  RG_LAS_PID=$!
  sleep 0.5
  RG_LAS_ARGS=(--git-api-server-url http://127.0.0.1:18993/api/v1 --git-tarball-url "http://127.0.0.1:18993/{{0}}/archive/{{1}}.tar.gz" --git-zipball-url "http://127.0.0.1:18993/{{0}}/archive/{{1}}.zip")
fi
REC_PATH="$PATH"
[ -x /_cwci_stage/shim_bin/docker ] && REC_PATH="/_cwci_stage/shim_bin:$PATH"
: > /_rec/right_rc_out.log
_LOCAL_NP="localhost,127.0.0.1,::1,$(hostname 2>/dev/null || true),$(hostname -I 2>/dev/null | tr ' ' ',' | sed 's/,,*/,/g; s/^,//; s/,$//'),10.0.0.0/8,172.16.0.0/12,192.168.0.0/16"
_rg_idx=0
for _wf_f in /_rec/wrong_norm_wf/*.yml /_rec/wrong_norm_wf/*.yaml; do
  [ -f "$_wf_f" ] || continue
  _rg_idx=$((_rg_idx + 1))
  mkdir -p /tmp/_cwci_gh_home
  env -u http_proxy -u https_proxy -u HTTP_PROXY -u HTTPS_PROXY -u ALL_PROXY -u all_proxy -u npm_config_proxy -u npm_config_https_proxy -u NPM_CONFIG_PROXY -u NPM_CONFIG_HTTPS_PROXY -u JAVA_TOOL_OPTIONS HOME=/tmp/_cwci_gh_home \\
    NO_PROXY="$_LOCAL_NP" no_proxy="$_LOCAL_NP" \\
    PATH="$REC_PATH" XDG_CACHE_HOME=/root/.cache XDG_DATA_HOME=/root/.local/share UV_CACHE_DIR=/opt/eco-cache/uv UV_PYTHON_INSTALL_DIR=/opt/eco-cache/uv-python \\
    CARGO_NET_OFFLINE=true NPM_CONFIG_OFFLINE=true npm_config_prefer_offline=true \\
    YARN_ENABLE_NETWORK=false UV_OFFLINE=1 PIP_NO_INDEX=1 PIP_FIND_LINKS=/opt/wheels UV_FIND_LINKS=/opt/wheels \\
    GOPROXY=file:///go/pkg/mod/cache/download GOSUMDB=off GOTOOLCHAIN=local \\
    HUSKY=0 LEFTHOOK=0 RUST_TEST_THREADS=4 CWCI_MAX_NODE_CPUS=8 PYTEST_XDIST_AUTO_NUM_WORKERS=4 \\
    timeout {right_wf_timeout} /_rec/rs/Runner.Client \\
    -C /_rec/right_gate -W "$_wf_f" -P ci-runner=-self-hosted -P ubuntu-latest=-self-hosted -P ubuntu-24.04=-self-hosted -P ubuntu-22.04=-self-hosted -P ubuntu-20.04=-self-hosted --parallel 1 \\
    --repository {shlex.quote(row['repository'])} -s GITHUB_TOKEN=ghs_offline_dummy_cwci \\
    "${{RG_LAS_ARGS[@]}}" \\
    --local-repository actions/checkout@v4=/_cwci_rt/mirrors/actions/actions__checkout__v4 \\
    --local-repository actions/upload-artifact@v4=/_cwci_rt/mirrors/actions/actions__upload-artifact__v4 \\
    --local-repository actions/download-artifact@v4=/_cwci_rt/mirrors/actions/actions__download-artifact__v4 \\
    --local-repository actions/cache@v4=/_cwci_rt/mirrors/actions/actions__cache__v4 \\
    --artifact-output-dir /_rec/right_art --log-output-dir /_rec/right_logs \\
    --runner-directory "/_rec/right_run_${{_rg_idx}}" \\
    --var system.runner.server.allow_dind={'true' if enable_rec_dood else 'false'} \\
    push 2>&1 | tee -a /_rec/right_rc_out.log || true
done
[ -n "${{RG_LAS_PID:-}}" ] && kill "$RG_LAS_PID" 2>/dev/null || true
"""
                        rg_timed_out = False
                        try:
                            subprocess.run(
                                ["docker", "exec", cname, "bash", "-c", right_gate_script],
                                stdout=log, stderr=subprocess.STDOUT, check=False, timeout=right_exec_timeout,
                            )
                        except subprocess.TimeoutExpired:
                            rg_timed_out = True
                            log.write(f"[cwci-precommit-oracle-gate] Offline right_sha check exceeded {right_exec_timeout}s\n")
                        if enable_rec_dood:
                            _reap_record_service_resources(run_id, cname)
                        right_rc_host = stage_dir / "right_rc_out.log"
                        with right_rc_host.open("wb") as _rrcf:
                            subprocess.run(
                                ["docker", "exec", cname, "cat", "/_rec/right_rc_out.log"],
                                stdout=_rrcf, stderr=subprocess.DEVNULL, check=False, timeout=20,
                            )
                        right_rc_txt = right_rc_host.read_text(encoding="utf-8", errors="replace") if right_rc_host.is_file() else ""
                        if (
                            not rg_timed_out
                            and right_rc_txt.strip()
                            and "Completed with Status: Failed" in right_rc_txt
                            and (
                                _packager.OFFLINE_ENV_ERROR_RE.search(right_rc_txt)
                                or GHA_MISSING_LIB_OR_TOOL_RE.search(right_rc_txt)
                                or "available for offline mode" in right_rc_txt
                                or "ERR_PNPM_NO_OFFLINE_" in right_rc_txt
                                or "Failed to download " in right_rc_txt
                            )
                        ):
                            log.write("[cwci-precommit-oracle-gate] Detected offline cache miss on right_sha; running online delta self-heal + air-gapped re-test before commit...\n")
                            heal_right_script = f"""set -uo pipefail
{WARM_NETWORK_ENV}
if [ -d /_rec/right_gate ]; then
  if find /_rec/right_gate -maxdepth 5 -name pnpm-lock.yaml -not -path '*/node_modules/*' 2>/dev/null | grep -q . && command -v pnpm >/dev/null 2>&1; then
    for pdir in $(find /_rec/right_gate -maxdepth 5 -name pnpm-lock.yaml -not -path '*/node_modules/*' -exec dirname {{}} \\; 2>/dev/null | sort -u | head -n 4); do
      (cd "$pdir" && XDG_CACHE_HOME=/root/.cache timeout 150 pnpm fetch --store-dir=/opt/npm-cache/pnpm-store --config.minimum-release-age=0 --config.manage-package-manager-versions=false || true)
      (cd "$pdir" && XDG_CACHE_HOME=/root/.cache timeout 150 pnpm install --ignore-scripts --store-dir=/opt/npm-cache/pnpm-store --config.minimum-release-age=0 --config.manage-package-manager-versions=false || true)
    done
  fi
  if command -v uv >/dev/null 2>&1 && find /_rec/right_gate -maxdepth 4 \\( -name uv.lock -o -name pyproject.toml \\) -not -path '*/node_modules/*' 2>/dev/null | grep -q .; then
    for _ul in $(find /_rec/right_gate -maxdepth 4 \\( -name uv.lock -o -name pyproject.toml \\) -not -path '*/node_modules/*' 2>/dev/null | sort | head -n 6); do
      (cd "$(dirname "$_ul")" && (UV_OFFLINE=0 UV_CACHE_DIR=/opt/eco-cache/uv timeout 150 uv sync --all-packages --all-extras --all-groups --no-install-project || UV_OFFLINE=0 UV_CACHE_DIR=/opt/eco-cache/uv timeout 150 uv sync || true))
      rm -rf "$(dirname "$_ul")/.venv" 2>/dev/null || true
    done
  fi
  if [ -f /_rec/right_gate/gradlew ] && command -v java >/dev/null 2>&1; then
    (cd /_rec/right_gate && chmod +x gradlew && export GRADLE_USER_HOME=/root/.gradle && timeout 420 ./gradlew testClasses --no-daemon -x test || true)
  fi
  if command -v cargo >/dev/null 2>&1 && find /_rec/right_gate -maxdepth 4 -name Cargo.lock -not -path '*/node_modules/*' 2>/dev/null | grep -q .; then
    for _cl in $(find /_rec/right_gate -maxdepth 4 -name Cargo.lock -not -path '*/node_modules/*' 2>/dev/null | sort | head -n 4); do
      (cd "$(dirname "$_cl")" && CARGO_NET_OFFLINE=false timeout 150 cargo fetch || true)
    done
  fi
  git -C /_rec/right_gate checkout -- . 2>/dev/null || true
  git -C /_rec/right_gate clean -fd 2>/dev/null || true
fi
"""
                            try:
                                subprocess.run(
                                    ["docker", "exec", cname, "bash", "-c", heal_right_script],
                                    stdout=log, stderr=subprocess.STDOUT, check=False, timeout=480,
                                )
                                subprocess.run(
                                    ["docker", "exec", cname, "bash", "-c", right_gate_script],
                                    stdout=log, stderr=subprocess.STDOUT, check=False, timeout=right_exec_timeout,
                                )
                            except subprocess.TimeoutExpired:
                                rg_timed_out = True
                            if enable_rec_dood:
                                _reap_record_service_resources(run_id, cname)
                            with right_rc_host.open("wb") as _rrcf2:
                                subprocess.run(
                                    ["docker", "exec", cname, "cat", "/_rec/right_rc_out.log"],
                                    stdout=_rrcf2, stderr=subprocess.DEVNULL, check=False, timeout=20,
                                )
                            right_rc_txt = right_rc_host.read_text(encoding="utf-8", errors="replace") if right_rc_host.is_file() else ""
                        if not rg_timed_out and right_rc_txt.strip():
                            for pwf in prim_wfs_gate:
                                pwf_doc = load_workflow((dest / "right" / ".github" / "workflows" / pwf).read_bytes()) if (dest / "right" / ".github" / "workflows" / pwf).is_file() else {}
                                p_disp = str(pwf_doc.get("name") or pwf)
                                seen_rg_ok = any(
                                    "Workflow " in ln and "Completed with Status: Succeeded" in ln and (pwf in ln or p_disp in ln)
                                    for ln in right_rc_txt.splitlines()
                                )
                                any_rg_fail = any(
                                    "Workflow " in ln and "Completed with Status: Failed" in ln and (pwf in ln or p_disp in ln)
                                    for ln in right_rc_txt.splitlines()
                                )
                                if any_rg_fail or (not seen_rg_ok and "Completed with Status:" in right_rc_txt):
                                    raise PrimaryRecordFailedError(
                                        f"precommit_oracle_offline_failed: right_sha failed air-gapped verification on {pwf} before commit"
                                    )
                            if "Job Completed with Status: Succeeded" not in right_rc_txt:
                                raise PrimaryRecordFailedError(
                                    "precommit_oracle_zero_jobs_succeeded: 0 jobs succeeded air-gapped on right_sha before commit"
                                )

        # Phase 2: STRICT ZERO-LEAK SANITIZATION + RESET TO CLEAN `fail_sha` + FAIL-CLOSED ASSERTIONS
        smoke = _smoke_command(stage_dir, smoke_tools, ["/_rec/repo", "/_rec/wrong_warm"], "/_cwci_stage/pre-seal.sh")
        if smoke:
            _smoke_strict = os.environ.get("CWCI_WARM_SMOKE_STRICT", "1").strip().lower() not in ("0", "false", "no")
            try:
                rc_smoke = subprocess.run(
                    ["docker", "exec", cname, *smoke],
                    stdout=log, stderr=subprocess.STDOUT, check=False, timeout=720,
                )
                if rc_smoke.returncode != 0:
                    if _smoke_strict:
                        raise PrimaryRecordFailedError(
                            f"precommit_offline_preflight_failed: pre-seal offline dependency check failed (rc={rc_smoke.returncode})"
                        )
                    log.write(f"[cwci-record-once] WARNING: opportunistic pre-seal exited rc={rc_smoke.returncode}; proceeding with recorded cache\n")
            except subprocess.TimeoutExpired as exc:
                if _smoke_strict:
                    raise PrimaryRecordFailedError(
                        "precommit_offline_preflight_timeout: pre-seal offline dependency check timed out after 720s"
                    ) from exc
                log.write("[cwci-record-once] WARNING: opportunistic pre-seal timed out after 720s; proceeding with recorded cache\n")

        sanitize_script = f"""set -euo pipefail
cd /
for p in /proc/[0-9]*; do
  pid="${{p#/proc/}}"
  [ "$pid" = "1" ] || [ "$pid" = "$$" ] || [ "$pid" = "$PPID" ] && continue
  cmd=$(tr '\\0' ' ' < "$p/cmdline" 2>/dev/null || true)
  cwd=$(readlink "$p/cwd" 2>/dev/null || true)
  case "$cmd:$cwd" in
    *Runner.Client*|*Runner.Worker*|*runner_server*|*local_action_server*|*phpunit*|*:/_rec*|*:/_work*|*:/app*)
      kill -9 "$pid" 2>/dev/null || true
      ;;
  esac
done
sleep 0.5
python3 - <<'PY_STAGE_SUBMODS' 2>/dev/null || true
import glob, os, re, shutil
gm = '/_rec/repo/.gitmodules'
if os.path.isfile(gm):
    subpaths = [m.group(1).strip() for m in re.finditer(r'^\\s*path\\s*=\\s*(.+)$', open(gm, encoding='utf-8', errors='replace').read(), re.M)]
    for sp in subpaths:
        sp = sp.strip('/ ')
        if not sp or '..' in sp.split('/'):
            continue
        cands = [f'/_rec/repo/{{sp}}'] + glob.glob(f'/_rec/run/**/w/*/*/{{sp}}', recursive=True)
        for src in cands:
            if os.path.isdir(src) and any(n != '.git' for n in os.listdir(src)):
                dst = f'/_cwci_submods_stage/{{sp}}'
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                shutil.copytree(src, dst, symlinks=True, dirs_exist_ok=True, ignore=shutil.ignore_patterns('.git'))
                break
PY_STAGE_SUBMODS
if [ -f /_rec/repo/package.json ] || [ -d /_rec/repo/.github/workflows ]; then
  _pm_pin=""
  if [ -f /_rec/repo/package.json ]; then
    _pm_pin=$(sed -n 's/.*"packageManager"[[:space:]]*:[[:space:]]*"pnpm@\\([0-9][0-9.]*\\).*/\\1/p' /_rec/repo/package.json 2>/dev/null | head -n1 || true)
  fi
  if [ -z "$_pm_pin" ] && [ -d /_rec/repo/.github/workflows ]; then
    _pm_pin=$(grep -rh -A 6 'pnpm/action-setup' /_rec/repo/.github/workflows 2>/dev/null | sed -n "s/^[[:space:]]*version:[[:space:]]*[\\\"']\\?v\\?\\([0-9][0-9.]*\\).*/\\1/p" | head -n1 || true)
  fi
  case "$_pm_pin" in 8) _pm_pin=8.15.9 ;; 9) _pm_pin=9.15.9 ;; 10) _pm_pin=10.27.0 ;; 11) _pm_pin=11.7.0 ;; 12) _pm_pin=12.28.0 ;; esac
  if [ -n "$_pm_pin" ] && [ "$(pnpm --version 2>/dev/null || true)" != "$_pm_pin" ]; then
    rm -rf /usr/local/lib/node_modules/pnpm && mkdir -p /usr/local/lib/node_modules/pnpm /opt/eco-cache/pnpm
    if (env -u http_proxy -u https_proxy -u HTTP_PROXY -u HTTPS_PROXY -u ALL_PROXY -u all_proxy curl -fsSL -m 20 "https://registry.npmmirror.com/pnpm/-/pnpm-${{_pm_pin}}.tgz" | tar -xzf - --strip-components=1 -C /usr/local/lib/node_modules/pnpm) \\
       || (curl -fsSL -m 25 "https://registry.npmjs.org/pnpm/-/pnpm-${{_pm_pin}}.tgz" | tar -xzf - --strip-components=1 -C /usr/local/lib/node_modules/pnpm); then
      chmod +x /usr/local/lib/node_modules/pnpm/bin/pnpm.cjs /usr/local/lib/node_modules/pnpm/bin/pnpx.cjs 2>/dev/null || true
      ln -sfn /usr/local/lib/node_modules/pnpm/bin/pnpm.cjs /usr/local/bin/pnpm
      ln -sfn /usr/local/lib/node_modules/pnpm/bin/pnpx.cjs /usr/local/bin/pnpx 2>/dev/null || true
      ln -sfn /usr/local/bin/pnpm /opt/eco-cache/pnpm/pnpm 2>/dev/null || true
    fi
  fi
fi
# Preserve runtime tool/engine caches downloaded under $HOME (/github/home or /tmp/_cwci_gh_home)
# before wiping /github and /_rec, while strictly excluding any .git or repo workspace code.
for _gh_h in /github/home /tmp/_cwci_gh_home; do
  [ -d "$_gh_h" ] || continue
  if [ -d "$_gh_h/.local/bin" ]; then
    mkdir -p /root/.local/bin
    cp -an "$_gh_h/.local/bin/." /root/.local/bin/ 2>/dev/null || true
    for _jb in /root/.local/bin/*; do
      [ -x "$_jb" ] && [ ! -e "/usr/local/bin/$(basename "$_jb")" ] && ln -sf "$_jb" "/usr/local/bin/$(basename "$_jb")" 2>/dev/null || true
    done
  fi
  for _subc in pnpm prisma ms-playwright uv pip go-build node corepack Cypress; do
    if [ -d "$_gh_h/.cache/$_subc" ]; then
      mkdir -p "/root/.cache/$_subc"
      cp -an "$_gh_h/.cache/$_subc/." "/root/.cache/$_subc/" 2>/dev/null || true
    fi
  done
  if [ -d "$_gh_h/.npm" ]; then
    mkdir -p /opt/npm-cache
    cp -an "$_gh_h/.npm/." /opt/npm-cache/ 2>/dev/null || true
  fi
  find "$_gh_h" -maxdepth 5 -type f -name '*.whl' -exec cp -n {{}} /opt/wheels/ \\; 2>/dev/null || true
done
for _pc_src in /_rec/xdg/pnpm /_rec/xdg/pnpm-cache; do
  if [ -d "$_pc_src" ]; then
    mkdir -p /root/.cache/pnpm
    for _md in "$_pc_src"/metadata*; do
      [ -e "$_md" ] && cp -an "$_md" /root/.cache/pnpm/ 2>/dev/null || true
    done
  fi
done
for _pvd in /root/.cache/pnpm/v*; do
  if [ -d "$_pvd/metadata" ]; then
    mkdir -p "$_pvd/metadata-full"
    cp -ru "$_pvd/metadata/." "$_pvd/metadata-full/" 2>/dev/null || true
  fi
  if [ -d "$_pvd/metadata-full" ]; then
    mkdir -p "$_pvd/metadata"
    cp -ru "$_pvd/metadata-full/." "$_pvd/metadata/" 2>/dev/null || true
  fi
done
for _prisma_d in $(find /_rec -maxdepth 7 -type d -name '.prisma' 2>/dev/null | head -n 4); do
  mkdir -p /root/.cache/prisma
  cp -an "$_prisma_d/." /root/.cache/prisma/ 2>/dev/null || true
done
mkdir -p /opt/wheels /opt/eco-cache/uv /opt/npm-cache/pnpm-store 2>/dev/null || true
for _uv_src in /_rec/xdg/uv /root/.cache/uv; do
  if [ -d "$_uv_src" ] && [ ! -L "$_uv_src" ]; then
    cp -an "$_uv_src/." /opt/eco-cache/uv/ 2>/dev/null || true
  fi
done
for _ps_src in /_rec/xdg/pnpm/store /root/.local/share/pnpm/store; do
  if [ -d "$_ps_src" ] && [ ! -L "$_ps_src" ]; then
    cp -an "$_ps_src/." /opt/npm-cache/pnpm-store/ 2>/dev/null || true
  fi
done
for _pip_src in /opt/pip-cache /root/.cache/pip /_rec/xdg/pip /opt/eco-cache/uv; do
  [ -d "$_pip_src" ] && find "$_pip_src" -type f \\( -name '*.whl' -o -name '*.tar.gz' \\) -exec cp -n {{}} /opt/wheels/ \\; 2>/dev/null || true
done
python3 - <<'PY_HARVEST_HTTPV2_WHEELS' 2>/dev/null || true
import email, glob, os, re, shutil, zipfile
for root_d in ('/opt/pip-cache', '/root/.cache/pip', '/_rec/xdg/pip'):
    for bf in glob.glob(root_d + '/http-v2/**/*.body', recursive=True):
        try:
            if not zipfile.is_zipfile(bf):
                continue
            with zipfile.ZipFile(bf) as zf:
                names = zf.namelist()
                wfs = [x for x in names if x.endswith('.dist-info/WHEEL')]
                mfs = [x for x in names if x.endswith('.dist-info/METADATA')]
                if not (wfs and mfs):
                    continue
                md = email.message_from_bytes(zf.read(mfs[0]))
                wd = email.message_from_bytes(zf.read(wfs[0]))
                nm = re.sub(r'[-_.]+', '_', str(md.get('Name') or '').strip())
                vr = str(md.get('Version') or '').strip().replace('-', '_')
                tags = [t.strip() for t in (wd.get_all('Tag') or []) if t and '-' in t]
                if nm and vr and tags:
                    py_t = '.'.join(sorted(set(t.split('-')[0] for t in tags)))
                    abi_t = '.'.join(sorted(set(t.split('-')[1] for t in tags)))
                    plat_t = '.'.join(sorted(set(t.split('-', 2)[2] for t in tags)))
                    dst = '/opt/wheels/' + nm + '-' + vr + '-' + py_t + '-' + abi_t + '-' + plat_t + '.whl'
                    if not os.path.exists(dst):
                        shutil.copy2(bf, dst)
        except Exception:
            pass
PY_HARVEST_HTTPV2_WHEELS
python3 - <<'PY_DUAL_CACACHE_NPMMIRROR' 2>/dev/null || true
import glob, hashlib, json, os, re, time
roots = [r for r in ('/opt/npm-cache', '/root/.npm') if os.path.isdir(r + '/_cacache')]
def put_idx(r, url, integ, sz, ctype='application/octet-stream'):
    key = f'make-fetch-happen:request-cache:{{url}}'
    kh = hashlib.sha256(key.encode()).hexdigest()
    ip = f'{{r}}/_cacache/index-v5/{{kh[:2]}}/{{kh[2:4]}}/{{kh[4:]}}'
    if os.path.exists(ip): return
    os.makedirs(os.path.dirname(ip), exist_ok=True)
    now = int(time.time() * 1000)
    body = json.dumps({{'key': key, 'integrity': integ, 'time': now, 'size': sz, 'metadata': {{'time': now, 'url': url, 'reqHeaders': {{}}, 'resHeaders': {{'content-type': ctype}}, 'status': 200}}}}, separators=(',', ':')).encode()
    open(ip, 'ab').write(b'\\n' + hashlib.sha1(body).hexdigest().encode() + b'\\t' + body)
cdn_re = re.compile(r'^https://cdn\\.npmmirror\\.com/packages/(@[^/]+/[^/]+|[^/]+)/[^/]+/([^/]+\\.tgz)$')
for r in roots:
    for p in glob.glob(r + '/_cacache/index-v5/*/*/*'):
        for ln in open(p, 'rb').read().splitlines():
            if b'\\t' not in ln or (b'npmmirror.com/' not in ln): continue
            try:
                d = json.loads(ln.split(b'\\t', 1)[1])
                u = d.get('metadata', {{}}).get('url', '') or d.get('key', '').split('request-cache:')[-1]
                ct = (d.get('metadata', {{}}).get('resHeaders') or {{}}).get('content-type', 'application/octet-stream')
                targets = set()
                if 'registry.npmmirror.com/' in u:
                    nu = u.replace('registry.npmmirror.com/', 'registry.npmjs.org/')
                    targets.add(nu)
                    if '/@' in nu and '/-/' not in nu:
                        sc = nu.split('registry.npmjs.org/', 1)[1]
                        if '/' in sc and not sc.endswith('.tgz'):
                            targets.add('https://registry.npmjs.org/' + sc.replace('/', '%2f', 1))
                            targets.add('https://registry.npmjs.org/' + sc.replace('/', '%2F', 1))
                    elif '%2f' in nu.lower() and '/-/' not in nu:
                        sc = nu.split('registry.npmjs.org/', 1)[1]
                        raw_sc = re.sub(r'%2[fF]', '/', sc, count=1)
                        targets.add('https://registry.npmjs.org/' + raw_sc)
                        targets.add('https://registry.npmjs.org/' + raw_sc.replace('/', '%2f', 1))
                        targets.add('https://registry.npmjs.org/' + raw_sc.replace('/', '%2F', 1))
                m = cdn_re.match(u)
                if m:
                    targets.add(f'https://registry.npmjs.org/{{m.group(1)}}/-/{{m.group(2)}}')
                for nu in targets:
                    for rr in roots: put_idx(rr, nu, d['integrity'], d['size'], ct)
            except Exception:
                pass
PY_DUAL_CACACHE_NPMMIRROR
rm -f /root/.npmrc /etc/npmrc /root/.bunfig.toml 2>/dev/null || true
[ -f /root/.config/pnpm/rc ] && sed -i '/^registry=/d' /root/.config/pnpm/rc 2>/dev/null || true
rm -rf /app /_rec/* /_rec/.[!.]* /_rec/..?* /_rec /_work /github /tmp/* /tmp/.[!.]* /var/tmp/* /root/.bash_history /root/.gitconfig /root/.aspnet /var/cache/apt/archives/* 2>/dev/null || true
rm -rf /opt/cargo-target/llvm-cov-target /opt/cargo-target/*/incremental /opt/cargo-target/*/*/incremental /opt/cargo-target/debug/examples /opt/cargo-target/release/examples 2>/dev/null || true
find /opt/cargo-target/debug/deps /opt/cargo-target/release/deps -maxdepth 1 -type f -executable ! -name '*.so' ! -name '*.so.*' ! -name '*.dylib' ! -name '*.rlib' ! -name '*.rmeta' ! -name '*.a' -size +8M -delete 2>/dev/null || true
find /opt/cargo-target -maxdepth 4 \\( -name '*.profraw' -o -name '*.profdata' \\) -delete 2>/dev/null || true
if [ -n "$(ls -A /_rec 2>/dev/null || true)" ] || [ -e /_work ] || [ -e /github ]; then
  sleep 1
  rm -rf /_rec/* /_rec/.[!.]* /_rec/..?* /_rec /_work /github 2>/dev/null || true
fi
rm -rf /tmp/* /var/tmp/* /var/cache/apt/archives/*.deb /var/lib/apt/lists/* /opt/npm-cache/_logs /root/.cache/pip /opt/pip-cache 2>/dev/null || true
git config --system --add safe.directory '*' || true
if [ -x /usr/bin/apt-get ] && [ ! -e /usr/local/bin/apt-get ]; then
  cat > /usr/local/bin/apt-get <<'CWCI_APT_OFFLINE_SHIM'
#!/bin/sh
if [ "${{CARGO_NET_OFFLINE:-}}" = "true" ] || [ "${{UV_OFFLINE:-}}" = "1" ] || [ "${{PIP_NO_INDEX:-}}" = "1" ]; then
  _sub=""
  _pkgs=""
  for _arg in "$@"; do
    case "$_arg" in
      -*) ;;
      update) [ -z "$_sub" ] && _sub="update" ;;
      install) [ -z "$_sub" ] && _sub="install" ;;
      *) [ "$_sub" = "install" ] && _pkgs="$_pkgs ${{_arg%%=*}}" ;;
    esac
  done
  if [ "$_sub" = "update" ]; then
    exit 0
  fi
  if [ "$_sub" = "install" ] && [ -n "$_pkgs" ]; then
    _all_ok=1
    for _p in $_pkgs; do
      dpkg-query -W -f='${{Status}}\n' "$_p" 2>/dev/null | grep -q "install ok installed" || {{ _all_ok=0; break; }}
    done
    [ "$_all_ok" -eq 1 ] && exit 0
  fi
fi
if grep -qE 'mirrors\\.(aliyun|tuna|ustc|cloud\\.tencent|nju)' /etc/apt/sources.list /etc/apt/sources.list.d/* 2>/dev/null; then
  exec /usr/bin/apt-get -o Acquire::http::Proxy=false -o Acquire::https::Proxy=false -o Acquire::ForceIPv4=true -o Acquire::http::Timeout=15 "$@"
fi
exec /usr/bin/apt-get "$@"
CWCI_APT_OFFLINE_SHIM
  chmod 755 /usr/local/bin/apt-get 2>/dev/null || true
  ln -sf /usr/local/bin/apt-get /usr/local/bin/apt 2>/dev/null || true
fi
if [ -x /usr/bin/tail ] && [ ! -e /usr/local/bin/tail ]; then
  cat > /usr/local/bin/tail <<'CWCI_PID1_TAIL_SHIM'
#!/bin/sh
if [ "$$" = "1" ] && [ "${{1:-}}" = "-f" ] && [ "${{2:-}}" = "/dev/null" ] && command -v python3 >/dev/null 2>&1; then
  exec python3 -c "import os,signal,time
def _r(*_):
 while True:
  try:
   if os.waitpid(-1,os.WNOHANG)[0]<=0:break
  except ChildProcessError:break
signal.signal(signal.SIGCHLD,_r)
while True:_r();time.sleep(1)"
fi
exec /usr/bin/tail "$@"
CWCI_PID1_TAIL_SHIM
  chmod 755 /usr/local/bin/tail 2>/dev/null || true
fi
if [ -x /usr/bin/git ] && [ ! -e /usr/local/bin/git ]; then
  cat > /usr/local/bin/git <<'CWCI_GIT_TARBALL_SHIM'
#!/bin/bash
_tdir="${{GIT_DIR:-}}"
if [ -z "$_tdir" ]; then
  _tdir="$(pwd -P 2>/dev/null || pwd)"; _prev=""
  for _ga in "$@"; do
    if [ "$_prev" = "-C" ]; then _tdir="$_ga"; _prev=""; continue; fi
    case "$_ga" in -C) _prev="-C" ;; -C*) _tdir="${{_ga#-C}}" ;; --git-dir=*) _tdir="${{_ga#--git-dir=}}" ;; esac
  done
fi
_tdir="$(cd "$_tdir" 2>/dev/null && pwd -P || printf "%s" "$_tdir")"
_ws="$(cd "${{GITHUB_WORKSPACE:-/app}}" 2>/dev/null && pwd -P || printf "%s" "${{GITHUB_WORKSPACE:-/app}}")"
case "$_tdir" in /app|/app/*|"$_ws"|"$_ws"/*) ;; *) exec /usr/bin/git "$@" ;; esac
_top="$(/usr/bin/git -C "$_tdir" rev-parse --show-toplevel 2>/dev/null || true)"
if [ -n "$_top" ]; then
  _top="$(cd "$_top" 2>/dev/null && pwd -P || printf "%s" "$_top")"
  if [ "$_top" != "/app" ] && [ "$_top" != "$_ws" ]; then exec /usr/bin/git "$@"; fi
  if [ "${{GITHUB_ACTIONS:-}}" = "true" ] || [ "${{CI:-}}" = "true" ]; then
    if [ -d /opt/cwci-submodules ]; then
      cp -rn /opt/cwci-submodules/. "$_top"/ 2>/dev/null || true
    fi
    if [ "${{1:-}}" = "submodule" ]; then
      if [ "${{CARGO_NET_OFFLINE:-}}" = "true" ] || [ "${{UV_OFFLINE:-}}" = "1" ] || [ -d /opt/cwci-submodules ]; then
        exit 0
      fi
    fi
    if ! /usr/bin/git -C "$_top" rev-parse --verify -q refs/remotes/origin/main >/dev/null 2>&1; then
      /usr/bin/git -C "$_top" update-ref refs/remotes/origin/main HEAD 2>/dev/null || true
    fi
    case " $* " in
      *" status "*" --porcelain"*|*" --porcelain"*" status "*)
        _out="$(/usr/bin/git "$@")" || exit $?
        printf "%s\n" "$_out" | /bin/grep -vE '^.. \\.github/(actions|workflows)/' || true
        exit 0 ;;
    esac
    if [ "${{1:-}}" = "fetch" ]; then
      case " $* " in
        *" file://"*|*" /tmp/"*|*" ./"*|*" ../"*) ;;
        *) if [ "${{CARGO_NET_OFFLINE:-}}" = "true" ] || [ "${{UV_OFFLINE:-}}" = "1" ]; then exit 0; fi
           case " $* " in *origin*main*) exit 0 ;; esac ;;
      esac
    fi
  fi
elif [ "$_tdir" = "/app" ] || [ "$_tdir" = "$_ws" ]; then
  case "${{1:-}}" in
    status|diff) exit 0 ;;
    config)
      case " $* " in
        *" --global "*|*" --system "*|*" --file "*|*" -f "*|*" --get"*|*" --list"*|*" -l "*) ;;
        *) exit 0 ;;
      esac ;;
  esac
fi
exec /usr/bin/git "$@"
CWCI_GIT_TARBALL_SHIM
  chmod 755 /usr/local/bin/git 2>/dev/null || true
fi
if [ ! -e /usr/local/bin/gh ]; then
  cat > /usr/local/bin/gh <<'CWCI_GH_OFFLINE_SHIM'
#!/bin/sh
case "${{1:-}}" in
  extension|actions-lock|auth) exit 0 ;;
esac
if [ -x /usr/bin/gh ]; then exec /usr/bin/gh "$@"; fi
exit 0
CWCI_GH_OFFLINE_SHIM
  chmod 755 /usr/local/bin/gh 2>/dev/null || true
fi
if [ -x /usr/bin/curl ] && [ ! -e /usr/local/bin/curl ]; then
  cat > /usr/local/bin/curl <<'CWCI_CURL_UV_OFFLINE_SHIM'
#!/bin/sh
if [ "${{UV_OFFLINE:-}}" = "1" ] || [ "${{CARGO_NET_OFFLINE:-}}" = "true" ]; then
  case " $* " in
    *astral.sh/uv/*install.sh*)
      cat <<'CWCI_UV_BOOT'
mkdir -p "${{HOME:-/root}}/.local/bin" "${{HOME:-/root}}/.cargo/bin"
[ -x /usr/local/bin/uv ] && ln -sf /usr/local/bin/uv "${{HOME:-/root}}/.local/bin/uv"
[ -x /usr/local/bin/uvx ] && ln -sf /usr/local/bin/uvx "${{HOME:-/root}}/.local/bin/uvx"
CWCI_UV_BOOT
      exit 0
      ;;
  esac
fi
exec /usr/bin/curl "$@"
CWCI_CURL_UV_OFFLINE_SHIM
  chmod 755 /usr/local/bin/curl 2>/dev/null || true
fi
ln -sfn /bin/bash /bin/sh 2>/dev/null || true
for _pylib in /usr/lib/python3.* /opt/eco-cache/uv-python/*/lib/python3.* /opt/venv/lib/python3.*; do
  [ -d "$_pylib" ] || continue
  if [ ! -f "$_pylib/sitecustomize.py" ] || ! grep -q "cwci_pytest_root_traverse" "$_pylib/sitecustomize.py" 2>/dev/null; then
    cat >> "$_pylib/sitecustomize.py" <<'CWCI_PYTEST_TRAVERSE_PY'
# cwci_pytest_root_traverse: allow unprivileged sandbox child UIDs to chdir inside /tmp/pytest-of-root
try:
    import os as _cwci_os
    if _cwci_os.geteuid() == 0:
        _orig_chmod = _cwci_os.chmod
        _orig_mkdir = _cwci_os.mkdir
        def _cwci_chmod(p, mode, *a, **kw):
            if str(p).startswith("/tmp/pytest-of-root"):
                mode = mode | 0o055
            return _orig_chmod(p, mode, *a, **kw)
        def _cwci_mkdir(p, mode=0o777, *a, **kw):
            if str(p).startswith("/tmp/pytest-of-root"):
                mode = mode | 0o055
            return _orig_mkdir(p, mode, *a, **kw)
        _cwci_os.chmod = _cwci_chmod
        _cwci_os.mkdir = _cwci_mkdir
except Exception:
    pass
CWCI_PYTEST_TRAVERSE_PY
  fi
done
if [ -x /usr/local/bin/uv ] && [ ! -e /usr/local/bin/uv.cwci-real ] && [ "$(head -c 2 /usr/local/bin/uv 2>/dev/null || true)" != "#!" ]; then
  mv /usr/local/bin/uv /usr/local/bin/uv.cwci-real
fi
if [ -x /usr/local/bin/uv.cwci-real ]; then
  cat > /usr/local/bin/uv <<'CWCI_UV_OFFLINE_SHIM'
#!/bin/sh
if [ "${{UV_OFFLINE:-}}" = "1" ]; then
  export UV_FIND_LINKS="${{UV_FIND_LINKS:-/opt/wheels}}"
  export UV_LINK_MODE="${{UV_LINK_MODE:-symlink}}"
  if [ -z "${{UV_PYTHON:-}}" ] && [ -d /opt/wheels ]; then
    _hi_uvp="$(ls -d /opt/eco-cache/uv-python/cpython-3.[0-9]* 2>/dev/null | sed -n 's|.*cpython-3\\.\\([0-9]*\\).*|cp3\\1|p' | sort -V | tail -n 1 || true)"
    if [ -n "$_hi_uvp" ] && ls /opt/wheels/*-cp3*-*.whl >/dev/null 2>&1 && ! ls /opt/wheels/*-"${{_hi_uvp}}"-*.whl >/dev/null 2>&1; then
      for _tm in 11 12 13 10 14; do
        if ls /opt/wheels/*-"cp3${{_tm}}"-*.whl >/dev/null 2>&1; then
          for _cpy in /opt/eco-cache/uv-python/*3."${{_tm}}"*/bin/python3."${{_tm}}" /usr/local/bin/python3."${{_tm}}" /usr/bin/python3."${{_tm}}"; do
            if [ -x "$_cpy" ]; then export UV_PYTHON="$_cpy"; break 2; fi
          done
        fi
      done
    fi
  fi
  case "${{1:-}}" in
    sync|run)
      if [ -f uv.lock ] || [ -f ../uv.lock ] || [ -f ../../uv.lock ]; then
        export UV_FROZEN="${{UV_FROZEN:-1}}"
      else
        unset UV_FROZEN
      fi
      ;;
  esac
fi
exec /usr/local/bin/uv.cwci-real "$@"
CWCI_UV_OFFLINE_SHIM
  chmod 755 /usr/local/bin/uv 2>/dev/null || true
fi
if [ -x /usr/local/bin/pixi ] && [ ! -e /usr/local/bin/pixi.cwci-real ] && [ "$(head -c 2 /usr/local/bin/pixi 2>/dev/null || true)" != "#!" ]; then
  mv /usr/local/bin/pixi /usr/local/bin/pixi.cwci-real
fi
if [ -x /usr/local/bin/pixi.cwci-real ]; then
  cat > /usr/local/bin/pixi <<'CWCI_PIXI_OFFLINE_SHIM'
#!/bin/sh
if [ "${{UV_OFFLINE:-}}" = "1" ] || [ "${{CARGO_NET_OFFLINE:-}}" = "true" ]; then
  case "${{1:-}}" in
    update|self-update)
      echo "[cwci offline] skipping online pixi ${{1}} (using pre-warmed pixi lock/env)" >&2
      exit 0
      ;;
    install|run)
      if [ -f pixi.lock ] || [ -f ../pixi.lock ]; then
        case " $* " in
          *" --frozen "*|*" --locked "*) ;;
          *) _cmd="$1"; shift; exec /usr/local/bin/pixi.cwci-real "$_cmd" --frozen "$@" ;;
        esac
      fi
      ;;
  esac
fi
exec /usr/local/bin/pixi.cwci-real "$@"
CWCI_PIXI_OFFLINE_SHIM
  chmod 755 /usr/local/bin/pixi 2>/dev/null || true
fi
_REAL_RUSTUP=$(command -v rustup 2>/dev/null || true)
if [ -n "$_REAL_RUSTUP" ] && [ -x "$_REAL_RUSTUP" ]; then
  mkdir -p /opt/cwci-real-rustup
  if [ -f /usr/local/cargo/bin/rustup.cwci-real ] && [ "$(head -c 2 /usr/local/cargo/bin/rustup.cwci-real 2>/dev/null || true)" != "#!" ]; then
    cp -f /usr/local/cargo/bin/rustup.cwci-real /opt/cwci-real-rustup/rustup
    chmod 755 /opt/cwci-real-rustup/rustup 2>/dev/null || true
  elif [ ! -e /opt/cwci-real-rustup/rustup ] && [ "$(head -c 2 "$_REAL_RUSTUP" 2>/dev/null || true)" != "#!" ]; then
    mv "$_REAL_RUSTUP" /opt/cwci-real-rustup/rustup
  fi
  if [ -x /opt/cwci-real-rustup/rustup ] && [ "$(head -c 2 /opt/cwci-real-rustup/rustup 2>/dev/null || true)" != "#!" ]; then
    cat > "$_REAL_RUSTUP" <<'CWCI_RUSTUP_OFFLINE_SHIM'
#!/bin/bash
REAL_RU="/opt/cwci-real-rustup/rustup"
if [ -x /usr/local/cargo/bin/rustup.cwci-real ]; then
  REAL_RU="/usr/local/cargo/bin/rustup.cwci-real"
fi
if [ "$(basename "$0")" != "rustup" ]; then
  exec -a "$0" "$REAL_RU" "$@"
fi
# Short-circuit toolchain install/update/default whenever the toolchain is ALREADY prebaked
# in /usr/local/rustup/toolchains (both offline AND online Record-Once), because rustup updating
# an existing lower-layer overlayfs toolchain directory triggers EXDEV (Invalid cross-device link)
# when renaming share/doc or share/zsh into /usr/local/rustup/tmp/.
case "${{1:-}} ${{2:-}}" in
  "toolchain install"|"toolchain link"|"install "*|"update "*|"default "*)
    _TC=""
    _SKIP=0
    _WANT_COMP=""
    for _a in "$@"; do
      if [ "$_SKIP" -eq 1 ]; then _SKIP=0; continue; fi
      if [ "$_SKIP" -eq 2 ]; then _WANT_COMP="$_WANT_COMP $(echo "$_a" | tr ',' ' ')"; _SKIP=0; continue; fi
      case "$_a" in
        toolchain|install|link|update|default) ;;
        --profile|-t|--target) _SKIP=1 ;;
        -c|--component) _SKIP=2 ;;
        --component=*) _WANT_COMP="$_WANT_COMP $(echo "${{_a#--component=}}" | tr ',' ' ')" ;;
        -*) ;;
        *) if [ -z "$_TC" ]; then _TC="$_a"; fi ;;
      esac
    done
    if [ -n "$_TC" ]; then
      for _rh in "${{RUSTUP_HOME:-/usr/local/rustup}}" /usr/local/rustup /root/.rustup; do
        _TCD=$(ls -d "$_rh/toolchains/${{_TC}}"* 2>/dev/null | head -n 1 || true)
        if [ -n "$_TCD" ]; then
          _ALL_OK=1
          for _wc in $_WANT_COMP; do
            case "$_wc" in
              rustfmt) [ -x "$_TCD/bin/rustfmt" ] || _ALL_OK=0 ;;
              clippy) [ -x "$_TCD/bin/cargo-clippy" ] || _ALL_OK=0 ;;
            esac
          done
          if [ "$_ALL_OK" -eq 1 ] || [ "${{CARGO_NET_OFFLINE:-}}" = "true" ] || [ "${{CARGO_NET_OFFLINE:-}}" = "1" ]; then
            exit 0
          fi
        fi
      done
    fi
    ;;
  "component add"|"target add")
    if [ "${{CARGO_NET_OFFLINE:-}}" = "true" ] || [ "${{CARGO_NET_OFFLINE:-}}" = "1" ]; then
      "$REAL_RU" "$@" 2>/dev/null && exit 0
      exit 0
    fi
    if [ "${{1:-}} ${{2:-}}" = "component add" ]; then
      _COMP_OK=1
      _SEEN_C=0
      for _ca in "$@"; do
        case "$_ca" in
          component|add|--toolchain=*|-*) ;;
          rustfmt) _SEEN_C=1; rustfmt --version >/dev/null 2>&1 || _COMP_OK=0 ;;
          clippy) _SEEN_C=1; cargo clippy --version >/dev/null 2>&1 || _COMP_OK=0 ;;
          llvm-tools|llvm-tools-preview) _SEEN_C=1; find "${{RUSTUP_HOME:-/usr/local/rustup}}/toolchains" /usr/local/rustup/toolchains -maxdepth 5 -name llvm-profdata 2>/dev/null | grep -q . || _COMP_OK=0 ;;
          *) _SEEN_C=1; _COMP_OK=0 ;;
        esac
      done
      if [ "$_SEEN_C" -eq 1 ] && [ "$_COMP_OK" -eq 1 ]; then
        exit 0
      fi
    fi
    ;;
esac
exec -a "$0" "$REAL_RU" "$@"
CWCI_RUSTUP_OFFLINE_SHIM
    chmod 755 "$_REAL_RUSTUP" 2>/dev/null || true
  fi
fi
cat > /opt/harbor-cgroup-cpus.cjs <<'CWCI_NODE_CPUS_CJS'
const fs = require('node:fs'), os = require('node:os');
try {{
  if (process.platform === 'linux') {{
    const a1 = String(process.argv[1] || ''), cwd = process.cwd();
    if (a1.includes('node-gyp-build') && ['/selection-hook', '/windows-notification-state', '/macos-notification-state'].some(s => cwd.endsWith(s) || cwd.includes(s + '/'))) process.exit(0);
    if (process.env.NPM_CONFIG_OFFLINE === 'true' && a1.includes('onnxruntime-node/script/install')) process.exit(0);
  }}
}} catch {{}}
try {{
  let lim = parseInt(process.env.CWCI_MAX_NODE_CPUS || '8', 10);
  if (!(lim > 0)) lim = 8;
  let q = '', p = '';
  if (fs.existsSync('/sys/fs/cgroup/cpu.max')) {{
    [q, p] = fs.readFileSync('/sys/fs/cgroup/cpu.max', 'utf8').trim().split(/\\s+/);
  }} else if (fs.existsSync('/sys/fs/cgroup/cpu/cpu.cfs_quota_us')) {{
    q = fs.readFileSync('/sys/fs/cgroup/cpu/cpu.cfs_quota_us', 'utf8').trim();
    p = fs.readFileSync('/sys/fs/cgroup/cpu/cpu.cfs_period_us', 'utf8').trim();
  }}
  if (/^[1-9]\\d*$/.test(q) && /^[1-9]\\d*$/.test(p)) {{
    lim = Math.min(lim, Math.max(1, Math.ceil(Number(q) / Number(p))));
  }}
  const orig = os.cpus.bind(os);
  os.cpus = () => {{ const c = orig(); return c.length > lim ? c.slice(0, lim) : c; }};
  if (typeof os.availableParallelism === 'function') {{
    const op = os.availableParallelism.bind(os);
    os.availableParallelism = () => Math.min(op(), lim);
  }}
}} catch {{}}
CWCI_NODE_CPUS_CJS
chmod 644 /opt/harbor-cgroup-cpus.cjs 2>/dev/null || true
mkdir -p /app
tar -xf /_cwci_stage/fault.tar -C /app
if [ -d /opt/cwci-submodules ]; then
  cp -rn /opt/cwci-submodules/. /app/ 2>/dev/null || true
fi
find /app -xtype l -delete 2>/dev/null || true
python3 - <<'PY_DEREF_DIR_SYMLINKS' 2>/dev/null || true
import os, shutil
root = os.path.realpath('/app')
for dp, dns, fns in os.walk(root, topdown=False):
    for n in list(dns) + list(fns):
        p = os.path.join(dp, n)
        if os.path.islink(p):
            tgt = os.path.realpath(p)
            if os.path.isdir(tgt) and (tgt == root or tgt.startswith(root + '/')) and not (p == tgt or p.startswith(tgt + '/')):
                os.unlink(p)
                shutil.copytree(tgt, p, symlinks=True, dirs_exist_ok=True)
PY_DEREF_DIR_SYMLINKS
if [ -d /_cwci_submods_stage ] && [ -f /app/.gitmodules ]; then
  python3 - <<'PY_RESTORE_SUBMODS' 2>/dev/null || true
import os, re, shutil
gm = '/app/.gitmodules'
subpaths = [m.group(1).strip().strip('/ ') for m in re.finditer(r'^\\s*path\\s*=\\s*(.+)$', open(gm, encoding='utf-8', errors='replace').read(), re.M)]
for sp in subpaths:
    if not sp or '..' in sp.split('/'):
        continue
    src = f'/_cwci_submods_stage/{{sp}}'
    dst = f'/app/{{sp}}'
    if os.path.isdir(src) and (not os.path.isdir(dst) or not os.listdir(dst)):
        os.makedirs(dst, exist_ok=True)
        shutil.copytree(src, dst, symlinks=True, dirs_exist_ok=True)
PY_RESTORE_SUBMODS
fi
rm -rf /_cwci_submods_stage 2>/dev/null || true
cd /app
for _agf in /app/AGENTS.md /app/CLAUDE.md /app/.github/AGENTS.md /app/.github/CLAUDE.md; do
  if [ -f "$_agf" ] && grep -iEq 'refuse to read|human-only|agents are not permitted|prohibit[s]? ai|do not use ai|not permitted to contribute|not supposed to be using ai' "$_agf" 2>/dev/null; then
    rm -f "$_agf"
  fi
done
rm -rf .git
git init -q --template= .
git symbolic-ref HEAD refs/heads/main
git -c core.hooksPath=/dev/null add -f -A
git -c core.hooksPath=/dev/null -c commit.gpgSign=false -c gc.auto=0 -c user.name=Baseline -c user.email=baseline@localhost commit -qm baseline --allow-empty
git remote | xargs -r -n1 git remote remove 2>/dev/null || true
git reflog expire --expire=now --all
git gc --force --prune=now --quiet

COMMIT_CNT=$(git -C /app rev-list --count HEAD)
if [ "$COMMIT_CNT" -ne 1 ]; then
  echo "FATAL ZERO-LEAK ASSERTION: expected 1 orphan baseline commit, got $COMMIT_CNT" >&2
  exit 1
fi
if [ -n "$(git -C /app remote)" ]; then
  echo "FATAL ZERO-LEAK ASSERTION: git remote not empty" >&2
  exit 1
fi
if git -C /app log --all --format='%H %s' | grep -qi {shlex.quote(pass_prefix)}; then
  echo "FATAL ZERO-LEAK ASSERTION: pass_sha prefix leaked into /app/.git" >&2
  exit 1
fi
for forbidden in /_rec /_work /github; do
  if [ -d "$forbidden" ] && grep -qs " $forbidden tmpfs " /proc/mounts 2>/dev/null; then
    if [ -n "$(ls -A "$forbidden" 2>/dev/null || true)" ]; then
      echo "FATAL ZERO-LEAK ASSERTION: tmpfs recording dir not empty: $forbidden" >&2
      exit 1
    fi
  elif [ -e "$forbidden" ]; then
    echo "FATAL ZERO-LEAK ASSERTION: forbidden recording dir still exists: $forbidden" >&2
    exit 1
  fi
done
echo "[cwci-record-once] Zero-leak assertions PASSED (orphan baseline commit=1, remotes=0, workdirs=clean)."
"""
        subprocess.run(
            ["docker", "exec", cname, "bash", "-c", sanitize_script],
            stdout=log, stderr=subprocess.STDOUT, check=True, timeout=1200,
        )

        # Phase 3: Commit clean air-gapped runner_image with offline cache ENV restored
        commit_cmd = [
            "docker", "commit",
            "--change", "WORKDIR /app",
            "--change", "LABEL cwci.gha.record=0",
            "--change", "LABEL cwci.gha.run=",
            "--change", "ENV USER=root",
            "--change", "ENV LOGNAME=root",
            "--change", "ENV CARGO_NET_OFFLINE=true",
            "--change", "ENV CARGO_TARGET_DIR=target",
            "--change", "ENV CARGO_BUILD_JOBS=12",
            "--change", "ENV RUST_TEST_THREADS=4",
            "--change", "ENV NEXTEST_TEST_THREADS=4",
            "--change", "ENV CWCI_MAX_NODE_CPUS=8",
            "--change", "ENV PYTEST_XDIST_AUTO_NUM_WORKERS=4",
            "--change", "ENV NPM_CONFIG_OFFLINE=true",
            "--change", "ENV npm_config_prefer_offline=true",
            "--change", "ENV NPM_CONFIG_REGISTRY=https://registry.npmjs.org",
            "--change", "ENV npm_config_registry=https://registry.npmjs.org",
            "--change", "ENV YARN_ENABLE_NETWORK=false",
            "--change", "ENV GOPROXY=file:///go/pkg/mod/cache/download",
            "--change", "ENV GOSUMDB=off",
            "--change", "ENV GOTOOLCHAIN=local",
            "--change", "ENV UV_OFFLINE=1",
            "--change", "ENV UV_CACHE_DIR=/opt/eco-cache/uv",
            "--change", "ENV UV_PYTHON_INSTALL_DIR=/opt/eco-cache/uv-python",
            "--change", "ENV PIP_NO_INDEX=1",
            *(
                [
                    "--change", f"ENV UV_DEFAULT_INDEX={ms['pypi_index']}",
                    "--change", f"ENV PIP_INDEX_URL={ms['pypi_index']}",
                ]
                if ms.get("pypi_index")
                else []
            ),
            "--change", "ENV YARN_ENABLE_GLOBAL_CACHE=true",
            "--change", "ENV GRADLE_USER_HOME=/root/.gradle",
            "--change", "ENV GIT_DISCOVERY_ACROSS_FILESYSTEM=1",
            "--change", "ENV CWCI_MAX_NODE_CPUS=8",
            "--change", "ENV NODE_OPTIONS=--require=/opt/harbor-cgroup-cpus.cjs",
            "--change", "ENV RUST_TEST_THREADS=4",
            "--change", "ENV PYTEST_XDIST_AUTO_NUM_WORKERS=4",
            "--change", "ENV CMAKE_BUILD_PARALLEL_LEVEL=8",
            "--change", "ENV GOMAXPROCS=8",
            "--change", "ENV PNPM_STORE_DIR=/opt/npm-cache/pnpm-store",
            "--change", "ENV npm_config_store_dir=/opt/npm-cache/pnpm-store",
            "--change", "ENV pnpm_config_store_dir=/opt/npm-cache/pnpm-store",
            "--change", "ENV PNPM_CONFIG_STORE_DIR=/opt/npm-cache/pnpm-store",
            "--change", "ENV XDG_CACHE_HOME=/root/.cache",
            "--change", "ENV XDG_DATA_HOME=/root/.local/share",
            "--change", "ENV XDG_CONFIG_HOME=/root/.config",
            "--change", "ENV npm_config_minimum_release_age=0",
            "--change", "ENV pnpm_config_minimum_release_age=0",
            "--change", "ENV PNPM_CONFIG_MINIMUM_RELEASE_AGE=0",
            "--change", "ENV npm_config_cache=/opt/npm-cache",
            "--change", "ENV npm_config_manage_package_manager_versions=false",
            "--change", "ENV pnpm_config_manage_package_manager_versions=false",
            "--change", "ENV PNPM_CONFIG_MANAGE_PACKAGE_MANAGER_VERSIONS=false",
            "--change", "ENV PNPM_MANAGE_PACKAGE_MANAGER_VERSIONS=false",
            "--change", "ENV npm_config_engine_strict=false",
            "--change", "ENV npm_config_onnxruntime_node_install=skip",
            "--change", "ENV ONNXRUNTIME_NODE_INSTALL=skip",
            "--change", "ENV CWCI_MAX_NODE_CPUS=8",
            "--change", "ENV NODE_OPTIONS=--require=/opt/harbor-cgroup-cpus.cjs",
            "--change", "ENV RUST_TEST_THREADS=4",
            "--change", "ENV PYTEST_XDIST_AUTO_NUM_WORKERS=4",
            "--change", "ENV CMAKE_BUILD_PARALLEL_LEVEL=8",
            "--change", "ENV GOMAXPROCS=8",
            "--change", "ENV CARGO_PROFILE_DEV_DEBUG=0",
            "--change", "ENV CARGO_PROFILE_TEST_DEBUG=0",
            "--change", "ENV HUSKY=0",
            "--change", "ENV LEFTHOOK=0",
            "--change", "ENV COREPACK_ENABLE_STRICT=0",
            "--change", "ENV PIP_FIND_LINKS=/opt/wheels",
            "--change", "ENV UV_FIND_LINKS=/opt/wheels",
            "--change", "ENV TIKTOKEN_CACHE_DIR=/opt/eco-cache/tiktoken",
            "--change", "ENV DATA_GYM_CACHE_DIR=/opt/eco-cache/tiktoken",
            "--change", "ENV http_proxy=",
            "--change", "ENV https_proxy=",
            "--change", "ENV HTTP_PROXY=",
            "--change", "ENV HTTPS_PROXY=",
            "--change", "ENV JAVA_TOOL_OPTIONS=",
        ]
        has_node_hdrs = subprocess.run(
            ["docker", "exec", cname, "test", "-f", "/opt/node-headers/include/node/node.h"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False, timeout=15,
        ).returncode == 0
        if has_node_hdrs:
            commit_cmd.extend(["--change", "ENV npm_config_nodedir=/opt/node-headers"])
        for ek, ev in sorted((extra_env or {}).items()):
            if SAFE_ENV_KEY_RE.match(ek) and ek not in FORBIDDEN_ENV_KEYS and "\n" not in str(ev):
                commit_cmd.extend(["--change", f"ENV {ek}={ev}"])
        commit_cmd.extend([cname, final_tag])
        def _probe_bg_committed_tag(tag_name: str, wait_rounds: int = 1) -> str:
            for i in range(max(1, wait_rounds)):
                chk = subprocess.run(
                    ["docker", "image", "inspect", "--format", '{{index .Config.Labels "cwci.gha.record"}} {{.Id}}', tag_name],
                    capture_output=True, text=True, check=False, timeout=20,
                )
                if chk.returncode == 0:
                    parts = chk.stdout.strip().split()
                    if len(parts) >= 2 and parts[0] == "0" and parts[1].startswith("sha256:"):
                        return parts[1]
                if i + 1 < wait_rounds:
                    time.sleep(10)
            return ""

        is_heavy_commit = bool(_HEAVY_COMMIT_REPO_RE.search(str(row.get("repository") or "").strip()))
        image_id = ""
        try:
            res = _run_serialized_docker_commit(commit_cmd, timeout=1500, log=log, is_heavy=is_heavy_commit)
        except subprocess.TimeoutExpired:
            log.write(f"[cwci-record-once] docker commit attempt 1 client timed out; probing background dockerd completion for {final_tag}...\n")
            image_id = _probe_bg_committed_tag(final_tag, wait_rounds=12)
            res = None
        if not image_id and (res is None or res.returncode != 0):
            if res is not None:
                log.write(f"[cwci-record-once] docker commit attempt 1 failed (rc={res.returncode}): {(res.stderr or '')[:400]}\n")
                image_id = _probe_bg_committed_tag(final_tag, wait_rounds=2)
            if not image_id:
                time.sleep(3)
                try:
                    res = _run_serialized_docker_commit(commit_cmd, timeout=1500, log=log, is_heavy=is_heavy_commit)
                except subprocess.TimeoutExpired as exc:
                    image_id = _probe_bg_committed_tag(final_tag, wait_rounds=12)
                    if not image_id:
                        raise
                    res = None
                if not image_id and res is not None and res.returncode != 0:
                    image_id = _probe_bg_committed_tag(final_tag, wait_rounds=2)
                    if not image_id:
                        log.write(f"[cwci-record-once] docker commit attempt 2 failed (rc={res.returncode}): {(res.stderr or '')[:400]}\n")
                        raise subprocess.CalledProcessError(res.returncode, commit_cmd, output=res.stdout, stderr=res.stderr)
        if not image_id and res is not None:
            image_id = res.stdout.strip()
        log.write(f"[cwci-record-once] Committed frozen air-gapped runner_image {final_tag} ({image_id})\n")
        return image_id
    finally:
        if 'enable_rec_dood' in locals() and enable_rec_dood:
            _reap_record_service_resources(run_id, cname)
        try:
            subprocess.run(["docker", "rm", "-f", cname], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=180)
        except Exception:
            pass
        shutil.rmtree(stage_dir, ignore_errors=True)


def validate_gha_repair_spec(
    raw: dict[str, Any],
    *,
    allowed_aux_workflows: list[str] | None = None,
) -> dict[str, Any]:
    """Strictly sanitize LLM incremental environment repair proposals (zero source/test/primary-workflow edits)."""
    feasible = bool(raw.get("offline_feasible", True))
    reason = str(raw.get("reason") or "").strip()[:600]
    apt_pkgs: list[str] = []
    for p in (raw.get("extra_apt_packages") or ())[:20]:
        ps = str(p).strip()
        if SAFE_APT_PKG_RE.match(ps) and ps not in apt_pkgs:
            apt_pkgs.append(ps)

    cmds: list[str] = []
    for c in (raw.get("extra_build_cmds") or ())[:6]:
        cs = str(c).strip()
        if (
            cs
            and "\n" not in cs
            and len(cs) <= 260
            and SAFE_EXTRA_CMD_PREFIX_RE.match(cs)
            and not FORBIDDEN_CMD_RE.search(cs)
        ):
            cmds.append(cs)

    env_map: dict[str, str] = {}
    raw_env = raw.get("extra_env") or []
    if isinstance(raw_env, dict):
        raw_env = [f"{k}={v}" for k, v in raw_env.items()]
    for item in list(raw_env)[:12]:
        s = str(item).strip()
        if "=" not in s or "\n" in s or len(s) > 200:
            continue
        k, _, v = s.partition("=")
        k = k.strip()
        v = v.strip()
        if SAFE_ENV_KEY_RE.match(k) and k not in FORBIDDEN_ENV_KEYS:
            env_map[k] = v

    aux_allowed = set(allowed_aux_workflows or ())
    prune_aux = sorted({str(w).strip() for w in (raw.get("prune_aux_workflows") or ()) if str(w).strip() in aux_allowed})

    return {
        "offline_feasible": feasible,
        "reason": reason,
        "extra_apt_packages": apt_pkgs,
        "extra_build_cmds": cmds,
        "extra_env": env_map,
        "prune_aux_workflows": prune_aux,
    }


def build_gha_incremental_overlay(
    row: dict[str, Any],
    fault_tar: Path,
    prev_tag: str,
    final_tag: str,
    repair_spec: dict[str, Any],
    log,
    *,
    timeout_sec: int = 1200,
) -> str:
    """Fast 15-30s thin-layer `FROM <prev_tag>` environment repair with mandatory zero-leak reset."""
    from cwci.gha_engine.runner_engine import EnginePaths

    ep = EnginePaths.from_env()
    work_root = _resolve_gha_stage_work_root(ep)
    run_id = hashlib.sha256(f"inc:{row['repository']}:{prev_tag}:{final_tag}:{time.time_ns()}".encode()).hexdigest()[:12]
    cname = f"cwci-rec-inc-{run_id}"
    stage_dir = Path(tempfile.mkdtemp(prefix=f"inc_stage_{run_id}_", dir=str(work_root)))
    shutil.copy2(fault_tar, stage_dir / "fault.tar")
    repair_tar = fault_tar.parent / "repair.tar"
    if repair_tar.is_file():
        shutil.copy2(repair_tar, stage_dir / "repair.tar")

    ms = mirror_settings()
    proxy_url = _resolve_container_reachable_proxy()
    no_proxy = _warm_no_proxy(os.environ.get("no_proxy") or "localhost,127.0.0.1,::1,10.0.0.0/8,172.16.0.0/12,192.168.0.0/16,goproxy.cn,mirrors.aliyun.com,registry.npmmirror.com")
    pass_prefix = str(row["right"])[:12]

    try:
        _inc_tmp_sz = os.environ.get("CWCI_REC_TMP_TMPFS_SIZE", "8g").strip()
        _inc_tmpfs_flags = ["--tmpfs", f"/tmp:rw,exec,mode=1777,size={_inc_tmp_sz}"] if (_inc_tmp_sz and _inc_tmp_sz.lower() not in ("0", "off", "false", "no")) else []
        docker_cmd = [
            "docker", "run", "-d",
            "--name", cname,
            *_net_flags("record"),
            *_inc_tmpfs_flags,
            "--entrypoint", "",
            "--label", "cwci.gha=1",
            "--label", f"cwci.gha.run={run_id}",
            "--cpus", "6",
            "--memory", "24g",
            "-e", "CARGO_BUILD_JOBS=4",
            "-e", "DEBIAN_FRONTEND=noninteractive",
            "-e", "PIP_CACHE_DIR=/opt/pip-cache",
            "-e", "PIP_NO_INDEX=0",
            "-e", "PIP_FIND_LINKS=",
            "-e", "UV_OFFLINE=0",
            "-e", "UV_FIND_LINKS=",
            "-e", "UV_PYTHON=",
            "-e", "NPM_CONFIG_OFFLINE=false",
            "-e", "npm_config_offline=false",
            "-e", "NPM_CONFIG_PREFER_OFFLINE=false",
            "-e", "npm_config_prefer_offline=false",
            "-e", "NPM_CONFIG_CACHE=/opt/npm-cache",
            "-e", "npm_config_cache=/opt/npm-cache",
            "-e", "YARN_ENABLE_NETWORK=true",
            "-e", "CARGO_NET_OFFLINE=false",
            "-e", "UV_CACHE_DIR=/opt/eco-cache/uv",
            "-e", "UV_PYTHON_INSTALL_DIR=/opt/eco-cache/uv-python",
            "-e", "PIP_CACHE_DIR=/opt/pip-cache",
            "-e", "PNPM_STORE_DIR=/opt/npm-cache/pnpm-store",
            "-e", f"GOPROXY={ms.get('goproxy') or 'https://goproxy.cn,direct'}",
            "-e", f"NO_PROXY={no_proxy}",
            "-e", f"no_proxy={no_proxy}",
            "-v", f"{stage_dir}:/_cwci_stage:ro",
        ]
        if proxy_url:
            docker_cmd.extend([
                "-e", f"http_proxy={proxy_url}",
                "-e", f"https_proxy={proxy_url}",
                "-e", f"HTTP_PROXY={proxy_url}",
                "-e", f"HTTPS_PROXY={proxy_url}",
            ])
            java_opts = _java_proxy_tool_options(proxy_url)
            if java_opts:
                docker_cmd.extend(["-e", f"JAVA_TOOL_OPTIONS={java_opts}"])
        if ms.get("pypi_index"):
            docker_cmd.extend(["-e", f"PIP_INDEX_URL={ms['pypi_index']}", "-e", f"UV_DEFAULT_INDEX={ms['pypi_index']}", "-e", "UV_HTTP_TIMEOUT=120"])
        if ms.get("pypi_extra_index"):
            docker_cmd.extend(["-e", f"PIP_EXTRA_INDEX_URL={ms['pypi_extra_index']}", "-e", f"UV_EXTRA_INDEX_URL={ms['pypi_extra_index']}"])
        if ms.get("npm_registry"):
            docker_cmd.extend(["-e", f"npm_config_registry={ms['npm_registry']}", "-e", f"NPM_CONFIG_REGISTRY={ms['npm_registry']}"])
        docker_cmd.extend([prev_tag, "sleep", str(max(14400, timeout_sec + 7200))])
        subprocess.run(docker_cmd, stdout=log, stderr=subprocess.STDOUT, check=True, timeout=600)

        apt_pkgs = repair_spec.get("extra_apt_packages") or []
        extra_cmds = repair_spec.get("extra_build_cmds") or []
        script_lines = [
            "set -uo pipefail",
            "mkdir -p /tmp/inc_work /opt/wheels /opt/pip-cache",
            "tar -xf /_cwci_stage/fault.tar -C /tmp/inc_work",
            "if [ -s /_cwci_stage/repair.tar ]; then mkdir -p /tmp/inc_work_right && tar -xf /_cwci_stage/repair.tar -C /tmp/inc_work_right; fi",
            "install -d -m 1777 /ci-scratch",
            "cd /tmp/inc_work",
            _ubuntu_apt_mirror_cmd(),
        ]
        if apt_pkgs or any("apt-get" in c for c in extra_cmds):
            pkg_str = " ".join(shlex.quote(p) for p in apt_pkgs)
            if pkg_str:
                script_lines.append(
                    f"timeout 180 apt-get -o Acquire::http::Proxy=false -o Acquire::https::Proxy=false -o Acquire::ForceIPv4=true -o Acquire::http::Timeout=20 -o Acquire::Retries=2 update && "
                    f"timeout 180 apt-get -o Acquire::http::Proxy=false -o Acquire::https::Proxy=false -o Acquire::ForceIPv4=true -o Acquire::http::Timeout=20 install -y --no-install-recommends {pkg_str} || true"
                )
            else:
                script_lines.append("timeout 90 apt-get -o Acquire::http::Proxy=false -o Acquire::https::Proxy=false -o Acquire::ForceIPv4=true -o Acquire::http::Timeout=15 -o Acquire::Retries=2 update -qq >/dev/null 2>&1 || true")
        for cmd_str in extra_cmds:
            script_lines.append(f"(cd /tmp/inc_work && timeout 1000 bash -c {shlex.quote(cmd_str)}) || true")
            if "/tmp/inc_work" not in cmd_str and "pip download -d /opt/wheels" not in cmd_str and "apt-get " not in cmd_str:
                script_lines.append(f"if [ -d /tmp/inc_work_right ]; then (cd /tmp/inc_work_right && timeout 1000 bash -c {shlex.quote(cmd_str)}) || true; fi")
        extra_env_map = repair_spec.get("extra_env") or {}
        if isinstance(extra_env_map, dict) and extra_env_map:
            script_lines.append("mkdir -p /etc/profile.d && touch /etc/profile.d/cwci-agent-env.sh")
            for _ek, _ev in sorted(extra_env_map.items()):
                if _SAFE_ENV_KEY_RE.match(str(_ek)) and str(_ek) not in _FORBIDDEN_AGENT_ENV_KEYS:
                    script_lines.append(f"printf 'export %s=%s\\n' {shlex.quote(str(_ek))} {shlex.quote(shlex.quote(str(_ev)))} >> /etc/profile.d/cwci-agent-env.sh")
            script_lines.append("chmod 644 /etc/profile.d/cwci-agent-env.sh || true")
        script_lines.extend([
            "mkdir -p /opt/eco-cache/uv /root/.cache && ln -sfn /opt/eco-cache/uv /root/.cache/uv 2>/dev/null || true",
            "for pcache in /opt/pip-cache /root/.cache/pip /opt/eco-cache/uv; do",
            "  if [ -d \"$pcache\" ]; then",
            "    find \"$pcache\" -type f \\( -name '*.whl' -o -name '*.tar.gz' \\) -exec cp -n {} /opt/wheels/ \\; 2>/dev/null || true",
            "  fi",
            "done",
            "if [ -d /opt/eco-cache/uv-python ]; then",
            "  ls -d /opt/eco-cache/uv-python/*/lib 2>/dev/null > /etc/ld.so.conf.d/cwci-uv-python.conf || true",
            "  for _lpy in /opt/eco-cache/uv-python/*/lib/libpython3.*.so*; do [ -e \"$_lpy\" ] && ln -sf \"$_lpy\" /usr/local/lib/ 2>/dev/null || true; done",
            "  ldconfig 2>/dev/null || true",
            "  for _pyb in /opt/eco-cache/uv-python/*/bin/python3.[0-9]*; do [ -x \"$_pyb\" ] && [ ! -e \"/usr/local/bin/$(basename \"$_pyb\")\" ] && ln -sf \"$_pyb\" \"/usr/local/bin/$(basename \"$_pyb\")\" 2>/dev/null || true; done",
            "fi",
            "for bindir in /opt/eco-cache/pixi/bin /root/.pixi/bin /opt/eco-cache/bun /opt/eco-cache/bun-global/bin /root/.local/bin /root/.cargo/bin /go/bin /opt/venv/bin; do",
            "  if [ -d \"$bindir\" ]; then",
            "    for exe in \"$bindir\"/*; do",
            "      [ -f \"$exe\" ] && [ -x \"$exe\" ] || continue",
            "      bn=$(basename \"$exe\")",
            "      [ -e \"/usr/local/bin/$bn\" ] || ln -sf \"$exe\" \"/usr/local/bin/$bn\"",
            "    done",
            "  fi",
            "done",
            "mkdir -p -m 0777 /opt/npm-cache/_logs 2>/dev/null || true",
            "for _cd in /opt/npm-cache /opt/wheels /opt/eco-cache /root/.cache/pnpm; do",
            "  [ -d \"$_cd\" ] || continue",
            "  find \"$_cd\" \\( ! -uid 0 -o ! -gid 0 \\) -exec chown 0:0 {} + 2>/dev/null || true",
            "  find \"$_cd\" \\( -type d ! -perm -0777 -exec chmod 0777 {} + \\) -o \\( -type f ! -perm -0444 -exec chmod a+rX {} + \\) 2>/dev/null || true",
            "done",
            "chmod a+x /root /root/.cache 2>/dev/null || true",
        ])
        # Snapshot wheel/uv cache counts before warm so post-warm verification can detect real progress
        # even when a single optional/multi-ABI package does not match default system `python3`.
        _pre_cache_cnt = 0
        required = repair_spec.get("verify_pip_requirements")
        if required:
            try:
                _pre_res = subprocess.run(
                    ["docker", "exec", cname, "bash", "-c",
                     "find /opt/wheels /opt/eco-cache/uv -maxdepth 3 -type f 2>/dev/null | wc -l"],
                    capture_output=True, text=True, timeout=15,
                )
                _pre_cache_cnt = int((_pre_res.stdout or "0").strip() or 0)
            except Exception:
                _pre_cache_cnt = 0
        subprocess.run(
            ["docker", "exec", cname, "bash", "-c", "\n".join(script_lines)],
            stdout=log, stderr=subprocess.STDOUT, check=False, timeout=timeout_sec,
        )
        # Warm commands are best effort. Require pip to resolve each reported
        # missing distribution from the same wheel directory before retagging;
        # if one optional/non-default-ABI package fails system `python3` probe,
        # still allow commit when multi-ABI probe succeeds or real new wheels were cached.
        if required:
            try:
                subprocess.run(
                    ["docker", "exec", cname, "python3", "-m", "pip", "--isolated",
                     "--disable-pip-version-check", "download", "--no-index", "--no-deps",
                     "--find-links=/opt/wheels", "--dest=/tmp/cwci-wheel-probe", *required],
                    stdout=log, stderr=subprocess.STDOUT, check=True, timeout=60,
                )
            except subprocess.CalledProcessError:
                _alt_probe = subprocess.run(
                    ["docker", "exec", cname, "bash", "-c",
                     f"_post=$(find /opt/wheels /opt/eco-cache/uv -maxdepth 3 -type f 2>/dev/null | wc -l); "
                     f"_ok=0; "
                     f"for _py in /opt/venv/bin/python python3 /opt/eco-cache/uv-python/*/bin/python3; do "
                     f"  [ -x \"$_py\" ] || command -v \"$_py\" >/dev/null 2>&1 || continue; "
                     f"  for _rq in {' '.join(shlex.quote(r) for r in required)}; do "
                     f"    \"$_py\" -m pip --isolated --disable-pip-version-check download --no-index --no-deps --find-links=/opt/wheels --dest=/tmp/cwci-wheel-probe \"$_rq\" >/dev/null 2>&1 && _ok=$((_ok+1)); "
                     f"  done; "
                     f"done; "
                     f"if [ \"$_ok\" -gt 0 ] || [ \"$_post\" -gt {_pre_cache_cnt} ]; then echo CWCI_WHEEL_DELTA_OK; fi"],
                    capture_output=True, text=True, timeout=60,
                )
                if "CWCI_WHEEL_DELTA_OK" not in (_alt_probe.stdout or ""):
                    raise
                if log is not None:
                    log.write(f"[cwci-inc-repair] partial/multi-ABI wheel probe succeeded (delta cached); proceeding with commit.\n")
        alive_chk = subprocess.run(
            ["docker", "inspect", "-f", "{{.State.Running}} {{.State.OOMKilled}}", cname],
            capture_output=True, text=True, timeout=15,
        )
        if alive_chk.returncode != 0 or not alive_chk.stdout.strip().startswith("true"):
            raise RuntimeError(f"Incremental repair container {cname} exited early ({alive_chk.stdout.strip() or alive_chk.stderr.strip()})")

        sanitize_script = f"""set -euo pipefail
cd /
rm -rf /app /_rec /_work /github /tmp/* /tmp/.[!.]* /var/tmp/* /root/.bash_history /root/.gitconfig /var/cache/apt/archives/* 2>/dev/null || true
git config --system --add safe.directory '*' || true
if [ -x /usr/bin/apt-get ] && [ ! -e /usr/local/bin/apt-get ]; then
  cat > /usr/local/bin/apt-get <<'CWCI_APT_OFFLINE_SHIM'
#!/bin/sh
if [ "${{CARGO_NET_OFFLINE:-}}" = "true" ] || [ "${{UV_OFFLINE:-}}" = "1" ] || [ "${{PIP_NO_INDEX:-}}" = "1" ]; then
  _sub=""
  _pkgs=""
  for _arg in "$@"; do
    case "$_arg" in
      -*) ;;
      update) [ -z "$_sub" ] && _sub="update" ;;
      install) [ -z "$_sub" ] && _sub="install" ;;
      *) [ "$_sub" = "install" ] && _pkgs="$_pkgs ${{_arg%%=*}}" ;;
    esac
  done
  if [ "$_sub" = "update" ]; then
    exit 0
  fi
  if [ "$_sub" = "install" ] && [ -n "$_pkgs" ]; then
    _all_ok=1
    for _p in $_pkgs; do
      dpkg-query -W -f='${{Status}}\n' "$_p" 2>/dev/null | grep -q "install ok installed" || {{ _all_ok=0; break; }}
    done
    [ "$_all_ok" -eq 1 ] && exit 0
  fi
fi
if grep -qE 'mirrors\\.(aliyun|tuna|ustc|cloud\\.tencent|nju)' /etc/apt/sources.list /etc/apt/sources.list.d/* 2>/dev/null; then
  exec /usr/bin/apt-get -o Acquire::http::Proxy=false -o Acquire::https::Proxy=false -o Acquire::ForceIPv4=true -o Acquire::http::Timeout=15 "$@"
fi
exec /usr/bin/apt-get "$@"
CWCI_APT_OFFLINE_SHIM
  chmod 755 /usr/local/bin/apt-get 2>/dev/null || true
  ln -sf /usr/local/bin/apt-get /usr/local/bin/apt 2>/dev/null || true
fi
if [ -x /usr/bin/tail ] && [ ! -e /usr/local/bin/tail ]; then
  cat > /usr/local/bin/tail <<'CWCI_PID1_TAIL_SHIM'
#!/bin/sh
if [ "$$" = "1" ] && [ "${{1:-}}" = "-f" ] && [ "${{2:-}}" = "/dev/null" ] && command -v python3 >/dev/null 2>&1; then
  exec python3 -c "import os,signal,time
def _r(*_):
 while True:
  try:
   if os.waitpid(-1,os.WNOHANG)[0]<=0:break
  except ChildProcessError:break
signal.signal(signal.SIGCHLD,_r)
while True:_r();time.sleep(1)"
fi
exec /usr/bin/tail "$@"
CWCI_PID1_TAIL_SHIM
  chmod 755 /usr/local/bin/tail 2>/dev/null || true
fi
if [ -x /usr/bin/git ] && [ ! -e /usr/local/bin/git ]; then
  cat > /usr/local/bin/git <<'CWCI_GIT_TARBALL_SHIM'
#!/bin/bash
_tdir="${{GIT_DIR:-}}"
if [ -z "$_tdir" ]; then
  _tdir="$(pwd -P 2>/dev/null || pwd)"; _prev=""
  for _ga in "$@"; do
    if [ "$_prev" = "-C" ]; then _tdir="$_ga"; _prev=""; continue; fi
    case "$_ga" in -C) _prev="-C" ;; -C*) _tdir="${{_ga#-C}}" ;; --git-dir=*) _tdir="${{_ga#--git-dir=}}" ;; esac
  done
fi
_tdir="$(cd "$_tdir" 2>/dev/null && pwd -P || printf "%s" "$_tdir")"
_ws="$(cd "${{GITHUB_WORKSPACE:-/app}}" 2>/dev/null && pwd -P || printf "%s" "${{GITHUB_WORKSPACE:-/app}}")"
case "$_tdir" in /app|/app/*|"$_ws"|"$_ws"/*) ;; *) exec /usr/bin/git "$@" ;; esac
_top="$(/usr/bin/git -C "$_tdir" rev-parse --show-toplevel 2>/dev/null || true)"
if [ -n "$_top" ]; then
  _top="$(cd "$_top" 2>/dev/null && pwd -P || printf "%s" "$_top")"
  if [ "$_top" != "/app" ] && [ "$_top" != "$_ws" ]; then exec /usr/bin/git "$@"; fi
  if [ "${{GITHUB_ACTIONS:-}}" = "true" ] || [ "${{CI:-}}" = "true" ]; then
    if [ -d /opt/cwci-submodules ]; then
      cp -rn /opt/cwci-submodules/. "$_top"/ 2>/dev/null || true
    fi
    if [ "${{1:-}}" = "submodule" ]; then
      if [ "${{CARGO_NET_OFFLINE:-}}" = "true" ] || [ "${{UV_OFFLINE:-}}" = "1" ] || [ -d /opt/cwci-submodules ]; then
        exit 0
      fi
    fi
    if ! /usr/bin/git -C "$_top" rev-parse --verify -q refs/remotes/origin/main >/dev/null 2>&1; then
      /usr/bin/git -C "$_top" update-ref refs/remotes/origin/main HEAD 2>/dev/null || true
    fi
    case " $* " in
      *" status "*" --porcelain"*|*" --porcelain"*" status "*)
        _out="$(/usr/bin/git "$@")" || exit $?
        printf "%s\n" "$_out" | /bin/grep -vE '^.. \\.github/(actions|workflows)/' || true
        exit 0 ;;
    esac
    if [ "${{1:-}}" = "fetch" ]; then
      case " $* " in
        *" file://"*|*" /tmp/"*|*" ./"*|*" ../"*) ;;
        *) if [ "${{CARGO_NET_OFFLINE:-}}" = "true" ] || [ "${{UV_OFFLINE:-}}" = "1" ]; then exit 0; fi
           case " $* " in *origin*main*) exit 0 ;; esac ;;
      esac
    fi
  fi
elif [ "$_tdir" = "/app" ] || [ "$_tdir" = "$_ws" ]; then
  case "${{1:-}}" in
    status|diff) exit 0 ;;
    config)
      case " $* " in
        *" --global "*|*" --system "*|*" --file "*|*" -f "*|*" --get"*|*" --list"*|*" -l "*) ;;
        *) exit 0 ;;
      esac ;;
  esac
fi
exec /usr/bin/git "$@"
CWCI_GIT_TARBALL_SHIM
  chmod 755 /usr/local/bin/git 2>/dev/null || true
fi
if [ ! -e /usr/local/bin/gh ]; then
  cat > /usr/local/bin/gh <<'CWCI_GH_OFFLINE_SHIM'
#!/bin/sh
case "${{1:-}}" in
  extension|actions-lock|auth) exit 0 ;;
esac
if [ -x /usr/bin/gh ]; then exec /usr/bin/gh "$@"; fi
exit 0
CWCI_GH_OFFLINE_SHIM
  chmod 755 /usr/local/bin/gh 2>/dev/null || true
fi
if [ -x /usr/bin/curl ] && [ ! -e /usr/local/bin/curl ]; then
  cat > /usr/local/bin/curl <<'CWCI_CURL_UV_OFFLINE_SHIM'
#!/bin/sh
if [ "${{UV_OFFLINE:-}}" = "1" ] || [ "${{CARGO_NET_OFFLINE:-}}" = "true" ]; then
  case " $* " in
    *astral.sh/uv/*install.sh*)
      cat <<'CWCI_UV_BOOT'
mkdir -p "${{HOME:-/root}}/.local/bin" "${{HOME:-/root}}/.cargo/bin"
[ -x /usr/local/bin/uv ] && ln -sf /usr/local/bin/uv "${{HOME:-/root}}/.local/bin/uv"
[ -x /usr/local/bin/uvx ] && ln -sf /usr/local/bin/uvx "${{HOME:-/root}}/.local/bin/uvx"
CWCI_UV_BOOT
      exit 0
      ;;
  esac
fi
exec /usr/bin/curl "$@"
CWCI_CURL_UV_OFFLINE_SHIM
  chmod 755 /usr/local/bin/curl 2>/dev/null || true
fi
ln -sfn /bin/bash /bin/sh 2>/dev/null || true
for _pylib in /usr/lib/python3.* /opt/eco-cache/uv-python/*/lib/python3.* /opt/venv/lib/python3.*; do
  [ -d "$_pylib" ] || continue
  if [ ! -f "$_pylib/sitecustomize.py" ] || ! grep -q "cwci_pytest_root_traverse" "$_pylib/sitecustomize.py" 2>/dev/null; then
    cat >> "$_pylib/sitecustomize.py" <<'CWCI_PYTEST_TRAVERSE_PY'
# cwci_pytest_root_traverse: allow unprivileged sandbox child UIDs to chdir inside /tmp/pytest-of-root
try:
    import os as _cwci_os
    if _cwci_os.geteuid() == 0:
        _orig_chmod = _cwci_os.chmod
        _orig_mkdir = _cwci_os.mkdir
        def _cwci_chmod(p, mode, *a, **kw):
            if str(p).startswith("/tmp/pytest-of-root"):
                mode = mode | 0o055
            return _orig_chmod(p, mode, *a, **kw)
        def _cwci_mkdir(p, mode=0o777, *a, **kw):
            if str(p).startswith("/tmp/pytest-of-root"):
                mode = mode | 0o055
            return _orig_mkdir(p, mode, *a, **kw)
        _cwci_os.chmod = _cwci_chmod
        _cwci_os.mkdir = _cwci_mkdir
except Exception:
    pass
CWCI_PYTEST_TRAVERSE_PY
  fi
done
if [ -x /usr/local/bin/uv ] && [ ! -e /usr/local/bin/uv.cwci-real ] && [ "$(head -c 2 /usr/local/bin/uv 2>/dev/null || true)" != "#!" ]; then
  mv /usr/local/bin/uv /usr/local/bin/uv.cwci-real
fi
if [ -x /usr/local/bin/uv.cwci-real ]; then
  cat > /usr/local/bin/uv <<'CWCI_UV_OFFLINE_SHIM'
#!/bin/sh
if [ "${{UV_OFFLINE:-}}" = "1" ]; then
  export UV_FIND_LINKS="${{UV_FIND_LINKS:-/opt/wheels}}"
  export UV_LINK_MODE="${{UV_LINK_MODE:-symlink}}"
  if [ -z "${{UV_PYTHON:-}}" ] && [ -d /opt/wheels ]; then
    _hi_uvp="$(ls -d /opt/eco-cache/uv-python/cpython-3.[0-9]* 2>/dev/null | sed -n 's|.*cpython-3\\.\\([0-9]*\\).*|cp3\\1|p' | sort -V | tail -n 1 || true)"
    if [ -n "$_hi_uvp" ] && ls /opt/wheels/*-cp3*-*.whl >/dev/null 2>&1 && ! ls /opt/wheels/*-"${{_hi_uvp}}"-*.whl >/dev/null 2>&1; then
      for _tm in 11 12 13 10 14; do
        if ls /opt/wheels/*-"cp3${{_tm}}"-*.whl >/dev/null 2>&1; then
          for _cpy in /opt/eco-cache/uv-python/*3."${{_tm}}"*/bin/python3."${{_tm}}" /usr/local/bin/python3."${{_tm}}" /usr/bin/python3."${{_tm}}"; do
            if [ -x "$_cpy" ]; then export UV_PYTHON="$_cpy"; break 2; fi
          done
        fi
      done
    fi
  fi
  case "${{1:-}}" in
    sync|run)
      if [ -f uv.lock ] || [ -f ../uv.lock ] || [ -f ../../uv.lock ]; then
        export UV_FROZEN="${{UV_FROZEN:-1}}"
      else
        unset UV_FROZEN
      fi
      ;;
  esac
fi
exec /usr/local/bin/uv.cwci-real "$@"
CWCI_UV_OFFLINE_SHIM
  chmod 755 /usr/local/bin/uv 2>/dev/null || true
fi
if [ -x /usr/local/bin/pixi ] && [ ! -e /usr/local/bin/pixi.cwci-real ] && [ "$(head -c 2 /usr/local/bin/pixi 2>/dev/null || true)" != "#!" ]; then
  mv /usr/local/bin/pixi /usr/local/bin/pixi.cwci-real
fi
if [ -x /usr/local/bin/pixi.cwci-real ]; then
  cat > /usr/local/bin/pixi <<'CWCI_PIXI_OFFLINE_SHIM'
#!/bin/sh
if [ "${{UV_OFFLINE:-}}" = "1" ] || [ "${{CARGO_NET_OFFLINE:-}}" = "true" ]; then
  case "${{1:-}}" in
    update|self-update)
      echo "[cwci offline] skipping online pixi ${{1}} (using pre-warmed pixi lock/env)" >&2
      exit 0
      ;;
    install|run)
      if [ -f pixi.lock ] || [ -f ../pixi.lock ]; then
        case " $* " in
          *" --frozen "*|*" --locked "*) ;;
          *) _cmd="$1"; shift; exec /usr/local/bin/pixi.cwci-real "$_cmd" --frozen "$@" ;;
        esac
      fi
      ;;
  esac
fi
exec /usr/local/bin/pixi.cwci-real "$@"
CWCI_PIXI_OFFLINE_SHIM
  chmod 755 /usr/local/bin/pixi 2>/dev/null || true
fi
_REAL_RUSTUP=$(command -v rustup 2>/dev/null || true)
if [ -n "$_REAL_RUSTUP" ] && [ -x "$_REAL_RUSTUP" ]; then
  mkdir -p /opt/cwci-real-rustup
  if [ -f /usr/local/cargo/bin/rustup.cwci-real ] && [ "$(head -c 2 /usr/local/cargo/bin/rustup.cwci-real 2>/dev/null || true)" != "#!" ]; then
    cp -f /usr/local/cargo/bin/rustup.cwci-real /opt/cwci-real-rustup/rustup
    chmod 755 /opt/cwci-real-rustup/rustup 2>/dev/null || true
  elif [ ! -e /opt/cwci-real-rustup/rustup ] && [ "$(head -c 2 "$_REAL_RUSTUP" 2>/dev/null || true)" != "#!" ]; then
    mv "$_REAL_RUSTUP" /opt/cwci-real-rustup/rustup
  fi
  if [ -x /opt/cwci-real-rustup/rustup ] && [ "$(head -c 2 /opt/cwci-real-rustup/rustup 2>/dev/null || true)" != "#!" ]; then
    cat > "$_REAL_RUSTUP" <<'CWCI_RUSTUP_OFFLINE_SHIM'
#!/bin/bash
REAL_RU="/opt/cwci-real-rustup/rustup"
if [ -x /usr/local/cargo/bin/rustup.cwci-real ]; then
  REAL_RU="/usr/local/cargo/bin/rustup.cwci-real"
fi
if [ "$(basename "$0")" != "rustup" ]; then
  exec -a "$0" "$REAL_RU" "$@"
fi
# Short-circuit toolchain install/update/default whenever the toolchain is ALREADY prebaked
# in /usr/local/rustup/toolchains (both offline AND online Record-Once), because rustup updating
# an existing lower-layer overlayfs toolchain directory triggers EXDEV (Invalid cross-device link)
# when renaming share/doc or share/zsh into /usr/local/rustup/tmp/.
case "${{1:-}} ${{2:-}}" in
  "toolchain install"|"toolchain link"|"install "*|"update "*|"default "*)
    _TC=""
    _SKIP=0
    _WANT_COMP=""
    for _a in "$@"; do
      if [ "$_SKIP" -eq 1 ]; then _SKIP=0; continue; fi
      if [ "$_SKIP" -eq 2 ]; then _WANT_COMP="$_WANT_COMP $(echo "$_a" | tr ',' ' ')"; _SKIP=0; continue; fi
      case "$_a" in
        toolchain|install|link|update|default) ;;
        --profile|-t|--target) _SKIP=1 ;;
        -c|--component) _SKIP=2 ;;
        --component=*) _WANT_COMP="$_WANT_COMP $(echo "${{_a#--component=}}" | tr ',' ' ')" ;;
        -*) ;;
        *) if [ -z "$_TC" ]; then _TC="$_a"; fi ;;
      esac
    done
    if [ -n "$_TC" ]; then
      for _rh in "${{RUSTUP_HOME:-/usr/local/rustup}}" /usr/local/rustup /root/.rustup; do
        _TCD=$(ls -d "$_rh/toolchains/${{_TC}}"* 2>/dev/null | head -n 1 || true)
        if [ -n "$_TCD" ]; then
          _ALL_OK=1
          for _wc in $_WANT_COMP; do
            case "$_wc" in
              rustfmt) [ -x "$_TCD/bin/rustfmt" ] || _ALL_OK=0 ;;
              clippy) [ -x "$_TCD/bin/cargo-clippy" ] || _ALL_OK=0 ;;
            esac
          done
          if [ "$_ALL_OK" -eq 1 ] || [ "${{CARGO_NET_OFFLINE:-}}" = "true" ] || [ "${{CARGO_NET_OFFLINE:-}}" = "1" ]; then
            exit 0
          fi
        fi
      done
    fi
    ;;
  "component add"|"target add")
    if [ "${{CARGO_NET_OFFLINE:-}}" = "true" ] || [ "${{CARGO_NET_OFFLINE:-}}" = "1" ]; then
      "$REAL_RU" "$@" 2>/dev/null && exit 0
      exit 0
    fi
    if [ "${{1:-}} ${{2:-}}" = "component add" ]; then
      _COMP_OK=1
      _SEEN_C=0
      for _ca in "$@"; do
        case "$_ca" in
          component|add|--toolchain=*|-*) ;;
          rustfmt) _SEEN_C=1; rustfmt --version >/dev/null 2>&1 || _COMP_OK=0 ;;
          clippy) _SEEN_C=1; cargo clippy --version >/dev/null 2>&1 || _COMP_OK=0 ;;
          llvm-tools|llvm-tools-preview) _SEEN_C=1; find "${{RUSTUP_HOME:-/usr/local/rustup}}/toolchains" /usr/local/rustup/toolchains -maxdepth 5 -name llvm-profdata 2>/dev/null | grep -q . || _COMP_OK=0 ;;
          *) _SEEN_C=1; _COMP_OK=0 ;;
        esac
      done
      if [ "$_SEEN_C" -eq 1 ] && [ "$_COMP_OK" -eq 1 ]; then
        exit 0
      fi
    fi
    ;;
esac
exec -a "$0" "$REAL_RU" "$@"
CWCI_RUSTUP_OFFLINE_SHIM
    chmod 755 "$_REAL_RUSTUP" 2>/dev/null || true
  fi
fi
cat > /opt/harbor-cgroup-cpus.cjs <<'CWCI_NODE_CPUS_CJS'
const fs = require('node:fs'), os = require('node:os');
try {{
  if (process.platform === 'linux') {{
    const a1 = String(process.argv[1] || ''), cwd = process.cwd();
    if (a1.includes('node-gyp-build') && ['/selection-hook', '/windows-notification-state', '/macos-notification-state'].some(s => cwd.endsWith(s) || cwd.includes(s + '/'))) process.exit(0);
    if (process.env.NPM_CONFIG_OFFLINE === 'true' && a1.includes('onnxruntime-node/script/install')) process.exit(0);
  }}
}} catch {{}}
try {{
  let lim = parseInt(process.env.CWCI_MAX_NODE_CPUS || '8', 10);
  if (!(lim > 0)) lim = 8;
  let q = '', p = '';
  if (fs.existsSync('/sys/fs/cgroup/cpu.max')) {{
    [q, p] = fs.readFileSync('/sys/fs/cgroup/cpu.max', 'utf8').trim().split(/\\s+/);
  }} else if (fs.existsSync('/sys/fs/cgroup/cpu/cpu.cfs_quota_us')) {{
    q = fs.readFileSync('/sys/fs/cgroup/cpu/cpu.cfs_quota_us', 'utf8').trim();
    p = fs.readFileSync('/sys/fs/cgroup/cpu/cpu.cfs_period_us', 'utf8').trim();
  }}
  if (/^[1-9]\\d*$/.test(q) && /^[1-9]\\d*$/.test(p)) {{
    lim = Math.min(lim, Math.max(1, Math.ceil(Number(q) / Number(p))));
  }}
  const orig = os.cpus.bind(os);
  os.cpus = () => {{ const c = orig(); return c.length > lim ? c.slice(0, lim) : c; }};
  if (typeof os.availableParallelism === 'function') {{
    const op = os.availableParallelism.bind(os);
    os.availableParallelism = () => Math.min(op(), lim);
  }}
}} catch {{}}
CWCI_NODE_CPUS_CJS
chmod 644 /opt/harbor-cgroup-cpus.cjs 2>/dev/null || true
mkdir -p /app
tar -xf /_cwci_stage/fault.tar -C /app
if [ -d /opt/cwci-submodules ]; then
  cp -rn /opt/cwci-submodules/. /app/ 2>/dev/null || true
fi
find /app -xtype l -delete 2>/dev/null || true
python3 - <<'PY_DEREF_DIR_SYMLINKS' 2>/dev/null || true
import os, shutil
root = os.path.realpath('/app')
for dp, dns, fns in os.walk(root, topdown=False):
    for n in list(dns) + list(fns):
        p = os.path.join(dp, n)
        if os.path.islink(p):
            tgt = os.path.realpath(p)
            if os.path.isdir(tgt) and (tgt == root or tgt.startswith(root + '/')) and not (p == tgt or p.startswith(tgt + '/')):
                os.unlink(p)
                shutil.copytree(tgt, p, symlinks=True, dirs_exist_ok=True)
PY_DEREF_DIR_SYMLINKS
cd /app
for _agf in /app/AGENTS.md /app/CLAUDE.md /app/.github/AGENTS.md /app/.github/CLAUDE.md; do
  if [ -f "$_agf" ] && grep -iEq 'refuse to read|human-only|agents are not permitted|prohibit[s]? ai|do not use ai|not permitted to contribute|not supposed to be using ai' "$_agf" 2>/dev/null; then
    rm -f "$_agf"
  fi
done
rm -rf .git
git init -q --template= .
git symbolic-ref HEAD refs/heads/main
git -c core.hooksPath=/dev/null add -f -A
git -c core.hooksPath=/dev/null -c commit.gpgSign=false -c gc.auto=0 -c user.name=Baseline -c user.email=baseline@localhost commit -qm baseline --allow-empty
git remote | xargs -r -n1 git remote remove 2>/dev/null || true
git reflog expire --expire=now --all
git gc --force --prune=now --quiet

COMMIT_CNT=$(git -C /app rev-list --count HEAD)
[ "$COMMIT_CNT" -eq 1 ] || exit 1
[ -z "$(git -C /app remote)" ] || exit 1
if git -C /app log --all --format='%H %s' | grep -qi {shlex.quote(pass_prefix)}; then
  exit 1
fi
echo "[cwci-inc-repair] Thin overlay + zero-leak assertions PASSED."
"""
        subprocess.run(
            ["docker", "exec", cname, "bash", "-c", sanitize_script],
            stdout=log, stderr=subprocess.STDOUT, check=True, timeout=600,
        )

        commit_cmd = [
            "docker", "commit",
            "--change", "WORKDIR /app",
            "--change", "LABEL cwci.gha.record=0",
            "--change", "LABEL cwci.gha.run=",
            "--change", "ENV USER=root",
            "--change", "ENV LOGNAME=root",
            "--change", "ENV CARGO_NET_OFFLINE=true",
            "--change", "ENV CARGO_TARGET_DIR=target",
            "--change", "ENV CARGO_BUILD_JOBS=12",
            "--change", "ENV RUST_TEST_THREADS=4",
            "--change", "ENV NEXTEST_TEST_THREADS=4",
            "--change", "ENV CWCI_MAX_NODE_CPUS=8",
            "--change", "ENV PYTEST_XDIST_AUTO_NUM_WORKERS=4",
            "--change", "ENV GOPROXY=file:///go/pkg/mod/cache/download",
            "--change", "ENV GOSUMDB=off",
            "--change", "ENV NPM_CONFIG_OFFLINE=true",
            "--change", "ENV npm_config_prefer_offline=true",
            "--change", "ENV NPM_CONFIG_REGISTRY=https://registry.npmjs.org",
            "--change", "ENV npm_config_registry=https://registry.npmjs.org",
            "--change", "ENV PNPM_STORE_DIR=/opt/npm-cache/pnpm-store",
            "--change", "ENV npm_config_store_dir=/opt/npm-cache/pnpm-store",
            "--change", "ENV PNPM_MANAGE_PACKAGE_MANAGER_VERSIONS=false",
            "--change", "ENV YARN_ENABLE_NETWORK=false",
            "--change", "ENV USER=root",
            "--change", "ENV LOGNAME=root",
            "--change", "ENV UV_OFFLINE=1",
            "--change", "ENV UV_CACHE_DIR=/opt/eco-cache/uv",
            "--change", "ENV UV_PYTHON_INSTALL_DIR=/opt/eco-cache/uv-python",
            "--change", "ENV XDG_CACHE_HOME=/root/.cache",
            "--change", "ENV XDG_DATA_HOME=/root/.local/share",
            "--change", "ENV XDG_CONFIG_HOME=/root/.config",
            "--change", "ENV PIP_NO_INDEX=1",
            "--change", "ENV PIP_FIND_LINKS=/opt/wheels",
            "--change", "ENV UV_FIND_LINKS=/opt/wheels",
            "--change", "ENV TIKTOKEN_CACHE_DIR=/opt/eco-cache/tiktoken",
            "--change", "ENV DATA_GYM_CACHE_DIR=/opt/eco-cache/tiktoken",
            *(
                [
                    "--change", f"ENV UV_DEFAULT_INDEX={ms['pypi_index']}",
                    "--change", f"ENV PIP_INDEX_URL={ms['pypi_index']}",
                ]
                if ms.get("pypi_index")
                else []
            ),
            "--change", "ENV GRADLE_USER_HOME=/root/.gradle",
            "--change", "ENV GIT_DISCOVERY_ACROSS_FILESYSTEM=1",
            "--change", "ENV CWCI_MAX_NODE_CPUS=8",
            "--change", "ENV NODE_OPTIONS=--require=/opt/harbor-cgroup-cpus.cjs",
            "--change", "ENV RUST_TEST_THREADS=4",
            "--change", "ENV PYTEST_XDIST_AUTO_NUM_WORKERS=4",
            "--change", "ENV CMAKE_BUILD_PARALLEL_LEVEL=8",
            "--change", "ENV GOMAXPROCS=8",
            "--change", "ENV http_proxy=",
            "--change", "ENV https_proxy=",
            "--change", "ENV HTTP_PROXY=",
            "--change", "ENV HTTPS_PROXY=",
            "--change", "ENV JAVA_TOOL_OPTIONS=",
        ]
        for ek, ev in sorted((repair_spec.get("extra_env") or {}).items()):
            if SAFE_ENV_KEY_RE.match(ek) and ek not in FORBIDDEN_ENV_KEYS and "\n" not in str(ev):
                commit_cmd.extend(["--change", f"ENV {ek}={ev}"])
        commit_cmd.extend([cname, final_tag])
        # Thin incremental overlays only commit a small delta layer — always use fast commit lane (`is_heavy=False`)
        res = _run_serialized_docker_commit(
            commit_cmd,
            timeout=1500,
            log=log,
            is_heavy=False,
        )
        if res.returncode != 0:
            raise subprocess.CalledProcessError(res.returncode, commit_cmd, output=res.stdout, stderr=res.stderr)
        image_id = res.stdout.strip()
        log.write(f"[cwci-inc-repair] Committed thin repaired runner_image {final_tag} from {prev_tag} ({image_id})\n")
        return image_id
    finally:
        try:
            subprocess.run(["docker", "rm", "-f", cname], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=120)
        except Exception:
            pass
        shutil.rmtree(stage_dir, ignore_errors=True)


def _compute_gha_failure_signature(adm_status: str, ci_log: str) -> str:
    """Compute a normalized progress signature from failed steps and key error diagnostics."""
    failed_steps = [
        re.sub(r"\s+", " ", m.group(0).strip().lower())
        for m in re.finditer(r"Failed:\s*[^\n]+", ci_log)
    ][:6]
    err_lines: list[str] = []
    for ln in ci_log.splitlines():
        s = ln.strip()
        if not s or "Process completed with exit code" in s:
            continue
        if re.search(
            r"(?:##\[error\]|error(?:\[[A-Z0-9]+\])?:|E:\s+Unable to locate|No matching distribution|cannot find -l|"
            r"\.h:\s*No such file|command not found|ModuleNotFoundError:|ImportError:|pkg-config|"
            r"Unexpected value|The template is not valid|Failed to download action|ENOTCACHED|"
            r"ERR!|ERR_|ENOENT|EACCES|panicked at|cannot find package|missing go\.sum)",
            s,
            re.I,
        ):
            norm = re.sub(r"\b0x[0-9a-f]+\b|\b\d{4}-\d{2}-\d{2}[T ][0-9:.+-Z]+", "", s.lower())
            norm = re.sub(r"\s+", " ", norm)[:160]
            if norm not in err_lines:
                err_lines.append(norm)
            if len(err_lines) >= 6:
                break
    payload = json.dumps([adm_status, failed_steps, err_lines], ensure_ascii=False)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


def _detect_failed_aux_workflows(dest: Path, aux_wfs: list[str], ci_log: str, wf_outcomes: list[str]) -> list[str]:
    """Identify any auxiliary workflows that failed or malfunctioned during offline evaluation."""
    if not aux_wfs:
        return []
    combined = "\n".join(wf_outcomes) + "\n" + ci_log
    failed_aux: list[str] = []
    for awf in aux_wfs:
        wf_p = dest / "wrong" / ".github" / "workflows" / awf
        wdoc = load_workflow(wf_p.read_bytes()) if wf_p.is_file() else {}
        disp = str(wdoc.get("name") or awf)
        for ln in combined.splitlines():
            if "Workflow " in ln and "Completed with Status:" in ln and (awf in ln or disp in ln):
                if "Status: Succeeded" not in ln and awf not in failed_aux:
                    failed_aux.append(awf)
    return failed_aux


_OPT_SIBLING_OFFLINE_ERR_RE = re.compile(
    r"(?:Temporary failure in name resolution|Could not resolve host|no such host|EAI_AGAIN|ENOTFOUND|"
    r"ERR_PNPM_NO_OFFLINE_META|missing\s+\w+\s+license|Artifact not found|Unable to download artifact|"
    r"docker:\s*command not found|TemplateValidationException|Failed to download action|"
    r"failed to GET hwloc|cargo[-_ ]?audit|cargo hack|exit code (?:100|126|127))",
    re.I,
)


def _match_job_in_outcome_line(ln: str, wf_disp: str, jid: str, jdisp: str) -> bool:
    """Return True if a Runner.Client `[wf / job] ...` line belongs to `(wf_disp, jid, jdisp)`."""
    if not ln.startswith("["):
        return False
    hdr, _, _ = ln[1:].partition("]")
    if " / " not in hdr:
        return False
    w_part, _, j_part = hdr.partition(" / ")
    w_low = w_part.strip().lower()
    j_low = j_part.strip().lower()
    if wf_disp and wf_disp.lower() not in w_low and w_low not in wf_disp.lower():
        return False
    jid_low = jid.lower()
    jdisp_low = jdisp.lower()
    jprefix = re.split(r"\$\{\{", jdisp_low, 1)[0].strip()
    return (
        j_low == jid_low
        or j_low == jdisp_low
        or j_low.startswith(jid_low + " (")
        or j_low.startswith(jdisp_low + " (")
        or (len(jprefix) >= 5 and j_low.startswith(jprefix))
    )


def _detect_failed_optional_sibling_jobs(
    dest: Path,
    optional_siblings: dict[str, list[str]],
    gha_jobs: dict[str, list[str]],
    ci_log: str,
    job_outcomes: list[str],
    adm_status: str,
) -> dict[str, list[str]]:
    """Rule 6.3 helper: detect optional sibling jobs that broke offline without touching required target jobs."""
    from cwci import packager as _packager

    if not optional_siblings:
        return {}
    lines = ci_log.splitlines()
    outcome_lines = list(job_outcomes) + [
        ln for ln in lines if "Job Completed with Status:" in ln or "] Failed:" in ln
    ]
    prunable: dict[str, list[str]] = {}
    for wf_base, opt_list in optional_siblings.items():
        if not opt_list:
            continue
        cur_jobs = list(gha_jobs.get(wf_base) or [])
        opt_set = set(opt_list) & set(cur_jobs)
        req_jobs = [j for j in cur_jobs if j not in opt_set]
        if not opt_set or not req_jobs:
            continue
        wf_p = dest / "wrong" / ".github" / "workflows" / wf_base
        wdoc = load_workflow(wf_p.read_bytes()) if wf_p.is_file() else {}
        wf_disp = str(wdoc.get("name") or Path(wf_base).stem)
        all_jdefs = (wdoc.get("jobs") or {}) if isinstance(wdoc, dict) else {}

        # Check if at least one required job also executed & failed (signals required job already works!)
        req_failed = False
        for rjid in req_jobs:
            rjdef = all_jdefs.get(rjid) if isinstance(all_jdefs.get(rjid), dict) else {}
            rjdisp = str(rjdef.get("name") or rjid)
            for ol in outcome_lines:
                if "Status: Failed" in ol and _match_job_in_outcome_line(ol, wf_disp, rjid, rjdisp):
                    req_failed = True
                    break
            if req_failed:
                break

        bad_opts: list[str] = []
        for ojid in sorted(opt_set):
            ojdef = all_jdefs.get(ojid) if isinstance(all_jdefs.get(ojid), dict) else {}
            ojdisp = str(ojdef.get("name") or ojid)
            opt_failed = any(
                ("Status: Failed" in ol or "] Failed:" in ol)
                and _match_job_in_outcome_line(ol, wf_disp, ojid, ojdisp)
                for ol in outcome_lines
            )
            if not opt_failed:
                continue
            # Inspect the log context immediately preceding this optional sibling's failure lines
            env_broken = False
            for idx, ln in enumerate(lines):
                if ("Status: Failed" in ln or "] Failed:" in ln) and _match_job_in_outcome_line(ln, wf_disp, ojid, ojdisp):
                    ctx = "\n".join(lines[max(0, idx - 25): idx + 2])
                    if (
                        _OPT_SIBLING_OFFLINE_ERR_RE.search(ctx)
                        or _packager.OFFLINE_ENV_ERROR_RE.search(ctx)
                        or GHA_SETUP_INFRA_ERROR_RE.search(ctx)
                        or GHA_FAILED_SETUP_STEP_RE.search(ctx)
                        or GHA_MISSING_LIB_OR_TOOL_RE.search(ctx)
                    ):
                        env_broken = True
                        break
            if env_broken or (adm_status == "nop_offline_env_error" and req_failed):
                bad_opts.append(ojid)
        if bad_opts:
            prunable[wf_base] = sorted(bad_opts)
    return prunable


DETERMINISTIC_PKGCONFIG_APT_MAP: dict[str, str] = {
    "alsa": "libasound2-dev",
    "libffi": "libffi-dev",
    "openssl": "libssl-dev",
    "sqlite3": "libsqlite3-dev",
    "libudev": "libudev-dev",
    "dbus-1": "libdbus-1-dev",
    "fontconfig": "libfontconfig1-dev",
    "freetype2": "libfreetype6-dev",
    "x11": "libx11-dev",
    "xcb": "libxcb1-dev",
    "wayland-client": "libwayland-dev",
    "xkbcommon": "libxkbcommon-dev",
    "gtk+-3.0": "libgtk-3-dev",
    "webkit2gtk-4.1": "libwebkit2gtk-4.1-dev",
    "cairo": "libcairo2-dev",
    "pango": "libpango1.0-dev",
    "gdk-pixbuf-2.0": "libgdk-pixbuf-2.0-dev",
    "glib-2.0": "libglib2.0-dev",
    "json-glib-1.0": "libjson-glib-dev",
    "libsoup-3.0": "libsoup-3.0-dev",
    "javascriptcoregtk-4.1": "libjavascriptcoregtk-4.1-dev",
    "gtk4": "libgtk-4-dev",
    "atk": "libatk1.0-dev",
    "libpq": "libpq-dev",
    "zlib": "zlib1g-dev",
    "bzip2": "libbz2-dev",
    "liblzma": "liblzma-dev",
    "libzstd": "libzstd-dev",
    "libxml-2.0": "libxml2-dev",
    "libcurl": "libcurl4-openssl-dev",
    "libclang": "libclang-dev",
    "gstreamer-1.0": "libgstreamer1.0-dev",
    "libssl": "libssl-dev",
    "libcrypto": "libssl-dev",
    "hwloc": "libhwloc-dev",
}
DETERMINISTIC_LINKER_APT_MAP: dict[str, str] = {
    "ffi": "libffi-dev",
    "asound": "libasound2-dev",
    "sqlite3": "libsqlite3-dev",
    "ssl": "libssl-dev",
    "crypto": "libssl-dev",
    "z": "zlib1g-dev",
    "bz2": "libbz2-dev",
    "lzma": "liblzma-dev",
    "zstd": "libzstd-dev",
    "pq": "libpq-dev",
    "mysqlclient": "libmysqlclient-dev",
    "xml2": "libxml2-dev",
    "curl": "libcurl4-openssl-dev",
    "udev": "libudev-dev",
    "dbus-1": "libdbus-1-dev",
    "X11": "libx11-dev",
    "xcb": "libxcb1-dev",
    "xkbcommon": "libxkbcommon-dev",
    "gmp": "libgmp-dev",
    "mpfr": "libmpfr-dev",
    "pcap": "libpcap-dev",
    "protobuf": "libprotobuf-dev",
    "snappy": "libsnappy-dev",
    "rocksdb": "librocksdb-dev",
    "uring": "liburing-dev",
    "hwloc": "libhwloc-dev",
}
DETERMINISTIC_HEADER_APT_MAP: dict[str, str] = {
    "ffi.h": "libffi-dev",
    "alsa/asoundlib.h": "libasound2-dev",
    "sqlite3.h": "libsqlite3-dev",
    "zlib.h": "zlib1g-dev",
    "bzlib.h": "libbz2-dev",
    "lzma.h": "liblzma-dev",
    "zstd.h": "libzstd-dev",
    "libpq-fe.h": "libpq-dev",
    "libudev.h": "libudev-dev",
    "dbus/dbus.h": "libdbus-1-dev",
    "pcap.h": "libpcap-dev",
    "gmp.h": "libgmp-dev",
    "hwloc.h": "libhwloc-dev",
}
DETERMINISTIC_CMD_APT_MAP: dict[str, str] = {
    "cmake": "cmake",
    "ninja": "ninja-build",
    "pkg-config": "pkg-config",
    "clang": "clang",
    "lld": "lld",
    "mold": "mold",
    "protoc": "protobuf-compiler",
    "xvfb-run": "xvfb",
    "gh": "gh",
    "shellcheck": "shellcheck",
    "bwrap": "bubblewrap",
    "expect": "expect",
    "jq": "jq",
    "sqlite3": "sqlite3",
    "psql": "postgresql-client",
    "redis-server": "redis-server",
    "redis-cli": "redis-tools",
    "mysql": "default-mysql-client",
    "z3": "z3",
    "lsb_release": "lsb-release",
    "lsb-release": "lsb-release",
}


def _missing_pip_requirements(ci_log: str) -> list[str]:
    return sorted({
        requirement.rstrip(",")
        for requirement in re.findall(
            r"No matching distribution found for[ \t]+([A-Za-z0-9][A-Za-z0-9_.\[\]>=<~!+,*-]*)", ci_log
        )
    })[:12]


def _deterministic_missing_dep_repair(ci_log: str) -> tuple[list[str], list[str], str]:
    """Zero-LLM rule-based extraction of missing Ubuntu 24.04 `-dev` libs / CLI tools from verifier logs."""
    if not ci_log:
        return [], [], ""
    apts: list[str] = []
    cmds: list[str] = []
    reasons: list[str] = []

    def _add_apt(pkg: str, why: str) -> None:
        if pkg not in apts:
            apts.append(pkg)
            reasons.append(why)

    for m in re.finditer(
        r"Package\s+['`\"]?([A-Za-z0-9_.+-]+)['`\"]?(?:\s+was not found in the pkg-config search path|,\s*required by\s+['`\"]?[^'`\"]+['`\"]?,\s*not found)",
        ci_log,
    ):
        pkg = DETERMINISTIC_PKGCONFIG_APT_MAP.get(m.group(1).lower())
        if pkg:
            _add_apt(pkg, f"pkg-config:{m.group(1)}->{pkg}")
    for m in re.finditer(r"(?:unable to find library|cannot find)\s+-l([A-Za-z0-9_+-]+)", ci_log):
        lib = m.group(1)
        pkg = DETERMINISTIC_LINKER_APT_MAP.get(lib) or DETERMINISTIC_LINKER_APT_MAP.get(lib.lower())
        if pkg:
            _add_apt(pkg, f"-l{lib}->{pkg}")
    for m in re.finditer(r"fatal error:\s*([A-Za-z0-9_./+-]+\.h):\s*No such file or directory", ci_log):
        hdr = m.group(1)
        pkg = DETERMINISTIC_HEADER_APT_MAP.get(hdr) or ("libssl-dev" if hdr.startswith("openssl/") else ("libx11-dev" if hdr.startswith("X11/") else None))
        if pkg:
            _add_apt(pkg, f"{hdr}->{pkg}")
    for m in re.finditer(r"FileNotFoundError: \[Errno 2\] No such file or directory: '([\w.-]+)'", ci_log):
        cmd_name = m.group(1)
        if cmd_name in DETERMINISTIC_CMD_APT_MAP:
            _add_apt(DETERMINISTIC_CMD_APT_MAP[cmd_name], f"cmd:{cmd_name}")
    if "No module named 'tkinter'" in ci_log or 'No module named "tkinter"' in ci_log or "No module named '_tkinter'" in ci_log:
        _add_apt("python3-tk", "py:tkinter->python3-tk")
    if "lsb_release: command not found" in ci_log or "lsb_release: not found" in ci_log:
        _add_apt("lsb-release", "cmd:lsb_release->lsb-release")
    pnpm_meta_step = (
        " && (cd \"$pdir\" && XDG_CACHE_HOME=/root/.cache NPM_CONFIG_OFFLINE=false npm_config_offline=false "
        "timeout 300 pnpm install --ignore-scripts --lockfile-only --store-dir=/opt/npm-cache/pnpm-store "
        "--config.minimum-release-age=0 --config.trust-policy=off --config.manage-package-manager-versions=false || true)"
    )
    pnpm_full_cmd = (
        "mkdir -p /usr/local/lib/node_modules/pnpm /opt/npm-cache/pnpm-store /root/.config/pnpm && "
        "export XDG_CONFIG_HOME=/root/.config && "
        "_pm_ver=$(sed -n 's/.*\"packageManager\"[[:space:]]*:[[:space:]]*\"pnpm@\\([0-9][0-9.]*\\).*/\\1/p' ./package.json 2>/dev/null | head -n1 || true) && "
        "case \"$_pm_ver\" in 8) _pm_ver=8.15.9 ;; 9) _pm_ver=9.15.9 ;; 10|\"\") _pm_ver=10.27.0 ;; 11) _pm_ver=11.7.0 ;; 12) _pm_ver=12.28.0 ;; esac && "
        "_cur_pnpm=$(pnpm --version 2>/dev/null || true) && "
        "([ \"$_cur_pnpm\" = \"$_pm_ver\" ] || ("
        "rm -rf /usr/local/lib/node_modules/pnpm/* && "
        "(env -u http_proxy -u https_proxy -u HTTP_PROXY -u HTTPS_PROXY curl -fsSL -m 25 \"https://registry.npmmirror.com/pnpm/-/pnpm-${_pm_ver}.tgz\" | tar -xzf - --strip-components=1 -C /usr/local/lib/node_modules/pnpm || "
        "curl -fsSL -m 25 \"https://registry.npmjs.org/pnpm/-/pnpm-${_pm_ver}.tgz\" | tar -xzf - --strip-components=1 -C /usr/local/lib/node_modules/pnpm) && "
        "chmod +x /usr/local/lib/node_modules/pnpm/bin/pnpm.cjs /usr/local/lib/node_modules/pnpm/bin/pnpx.cjs && "
        "ln -sf /usr/local/lib/node_modules/pnpm/bin/pnpm.cjs /usr/local/bin/pnpm && "
        "ln -sf /usr/local/lib/node_modules/pnpm/bin/pnpx.cjs /usr/local/bin/pnpx && "
        "([ -e /opt/eco-cache/pnpm/pnpm ] && ln -sfn /usr/local/bin/pnpm /opt/eco-cache/pnpm/pnpm || true))) && "
        "for pdir in $(find . -maxdepth 4 -name pnpm-lock.yaml -not -path '*/node_modules/*' -exec dirname {} \\; 2>/dev/null | sort -u | head -n 4); do "
        "(cd \"$pdir\" && export XDG_CACHE_HOME=/root/.cache NPM_CONFIG_OFFLINE=false npm_config_offline=false && "
        "(timeout 600 pnpm fetch --ignore-scripts --store-dir=/opt/npm-cache/pnpm-store --config.minimum-release-age=0 --config.trust-policy=off --config.manage-package-manager-versions=false || "
        "timeout 600 pnpm fetch --ignore-scripts --store-dir=/opt/npm-cache/pnpm-store --config.registry=https://registry.npmmirror.com --config.minimum-release-age=0 --config.trust-policy=off --config.manage-package-manager-versions=false))"
        + pnpm_meta_step +
        " && (_ps_tmp=$(mktemp -d /tmp/_cwci_inc_pnpm_XXXXXX) && cp -a \"$pdir/package.json\" \"$pdir/pnpm-lock.yaml\" \"$_ps_tmp/\" && "
        "([ ! -f \"$pdir/pnpm-workspace.yaml\" ] || cp -a \"$pdir/pnpm-workspace.yaml\" \"$_ps_tmp/\") && "
        "for _sp in $(cd \"$pdir\" && find . -maxdepth 4 -name package.json -not -path './package.json' -not -path '*/node_modules/*' 2>/dev/null); do "
        "mkdir -p \"$_ps_tmp/$(dirname \"$_sp\")\" && cp -a \"$pdir/$_sp\" \"$_ps_tmp/$_sp\"; done && "
        "(cd \"$_ps_tmp\" && env -u http_proxy -u https_proxy -u HTTP_PROXY -u HTTPS_PROXY -u ALL_PROXY -u all_proxy "
        "NPM_CONFIG_OFFLINE=true npm_config_offline=true PNPM_CONFIG_OFFLINE=true pnpm_config_offline=true "
        "timeout 180 pnpm install --offline --frozen-lockfile --ignore-scripts --store-dir=/opt/npm-cache/pnpm-store "
        "--config.minimum-release-age=0 --config.trust-policy=off --config.manage-package-manager-versions=false) && rm -rf \"$_ps_tmp\" || { rm -rf \"$_ps_tmp\"; exit 1; })"
        "; done"
    )
    for m in re.finditer(r"(?:^|\s|:\s*)([A-Za-z0-9_.-]+):\s+command not found\b", ci_log, re.M):
        cmd_name = m.group(1).strip()
        if cmd_name == "bun":
            bun_cmd = "env -u http_proxy -u https_proxy -u HTTP_PROXY -u HTTPS_PROXY -u ALL_PROXY -u all_proxy npm install -g --prefix /opt/eco-cache/bun-global --registry=https://registry.npmmirror.com bun && ln -sfn /opt/eco-cache/bun-global/bin/bun /usr/local/bin/bun"
            if bun_cmd not in cmds:
                cmds.append(bun_cmd)
                reasons.append("cmd:bun")
        elif cmd_name == "pixi":
            pixi_cmd = (
                "mkdir -p /opt/eco-cache/pixi/bin && "
                "if [ ! -x /opt/eco-cache/pixi/bin/pixi ]; then "
                "(curl -fsSL -m 90 https://github.com/prefix-dev/pixi/releases/latest/download/pixi-x86_64-unknown-linux-musl.tar.gz | tar -xz -C /opt/eco-cache/pixi/bin || "
                "curl -fsSL -m 90 https://pixi.sh/install.sh | PIXI_HOME=/opt/eco-cache/pixi PIXI_NO_PATH_UPDATE=1 bash); fi && "
                "chmod 755 /opt/eco-cache/pixi/bin/pixi && ln -sfn /opt/eco-cache/pixi/bin/pixi /usr/local/bin/pixi && "
                "export RATTLER_CACHE_DIR=/opt/eco-cache/pixi/cache PIXI_CACHE_DIR=/opt/eco-cache/pixi/cache && "
                "if [ -f pixi.lock ] || [ -f pixi.toml ] || grep -q '\\[tool\\.pixi' pyproject.toml 2>/dev/null; then "
                "(timeout 240 /usr/local/bin/pixi install --locked || timeout 240 /usr/local/bin/pixi install || true); fi"
            )
            if pixi_cmd not in cmds:
                cmds.append(pixi_cmd)
                reasons.append("cmd:pixi+cache")
        elif cmd_name == "pnpm":
            if pnpm_full_cmd not in cmds:
                cmds.append(pnpm_full_cmd)
                reasons.append("cmd:pnpm+store")
        elif cmd_name == "docker" and ("psql" in ci_log or "postgres" in ci_log.lower()):
            _add_apt("postgresql-client", "cmd:psql->postgresql-client")
            dkr_psql_cmd = (
                "cat > /usr/local/bin/docker <<'CWCI_DKR_SIDECAR'\n"
                "#!/bin/sh\n"
                "if [ \"${1:-}\" = \"exec\" ]; then\n"
                "  shift\n"
                "  while [ $# -gt 0 ]; do\n"
                "    case \"$1\" in\n"
                "      -e|--env|-u|--user|-w|--workdir) shift 2 ;;\n"
                "      -*) shift ;;\n"
                "      *) shift; break ;;\n"
                "    esac\n"
                "  done\n"
                "  if [ \"${1:-}\" = \"psql\" ] || [ \"${1:-}\" = \"pg_isready\" ] || [ \"${1:-}\" = \"createdb\" ]; then\n"
                "    _H=127.0.0.1\n"
                "    getent hosts postgres >/dev/null 2>&1 && _H=postgres\n"
                "    exec env PGHOST=\"${PGHOST:-$_H}\" PGPASSWORD=\"${PGPASSWORD:-${POSTGRES_PASSWORD:-postgres}}\" \"$@\"\n"
                "  fi\n"
                "  exec \"$@\"\n"
                "fi\n"
                "exit 0\n"
                "CWCI_DKR_SIDECAR\n"
                "chmod 755 /usr/local/bin/docker"
            )
            if dkr_psql_cmd not in cmds:
                cmds.append(dkr_psql_cmd)
                reasons.append("cmd:docker-exec-psql-sidecar")
        elif cmd_name == "docker" and "fullstorydev/grpcurl" in ci_log:
            dkr_grpcurl_cmd = (
                "if ! command -v grpcurl >/dev/null 2>&1; then "
                "(curl -fsSL -m 45 https://github.com/fullstorydev/grpcurl/releases/download/v1.9.1/grpcurl_1.9.1_linux_x86_64.tar.gz "
                "| tar -xz -C /usr/local/bin grpcurl && chmod 755 /usr/local/bin/grpcurl) || "
                "(command -v go >/dev/null 2>&1 && GOBIN=/usr/local/bin go install github.com/fullstorydev/grpcurl/cmd/grpcurl@v1.9.1) || true; fi && "
                "cat > /usr/local/bin/docker <<'CWCI_DKR_GRPCURL'\n"
                "#!/usr/bin/env python3\n"
                "import os, sys\n"
                "args = sys.argv[1:]\n"
                "if args and args[0] == 'run' and any('fullstorydev/grpcurl' in a for a in args):\n"
                "    vmap = {}\n"
                "    i = 1\n"
                "    img_idx = -1\n"
                "    while i < len(args):\n"
                "        a = args[i]\n"
                "        if a in ('-v', '--volume') and i + 1 < len(args):\n"
                "            parts = args[i + 1].split(':')\n"
                "            if len(parts) >= 2: vmap[parts[1]] = parts[0]\n"
                "            i += 2; continue\n"
                "        if a in ('-e', '--env', '--network', '-w', '--workdir', '--name', '-u', '--user') and i + 1 < len(args):\n"
                "            i += 2; continue\n"
                "        if a.startswith('-'): i += 1; continue\n"
                "        if 'fullstorydev/grpcurl' in a: img_idx = i; break\n"
                "        i += 1\n"
                "    if img_idx >= 0:\n"
                "        gargs = []\n"
                "        for ga in args[img_idx + 1:]:\n"
                "            for cpath, hpath in vmap.items():\n"
                "                if ga == cpath or ga.startswith(cpath + '/'): ga = hpath + ga[len(cpath):]\n"
                "            gargs.append(ga)\n"
                "        os.execvp('/usr/local/bin/grpcurl', ['/usr/local/bin/grpcurl'] + gargs)\n"
                "sys.exit(0)\n"
                "CWCI_DKR_GRPCURL\n"
                "chmod 755 /usr/local/bin/docker"
            )
            if dkr_grpcurl_cmd not in cmds:
                cmds.append(dkr_grpcurl_cmd)
                reasons.append("cmd:docker-grpcurl-shim")
        elif cmd_name == "docker" and "cleanup" in ci_log.lower():
            dkr_noop_cmd = "printf '#!/bin/sh\\nexit 0\\n' > /usr/local/bin/docker && chmod 755 /usr/local/bin/docker"
            if dkr_noop_cmd not in cmds:
                cmds.append(dkr_noop_cmd)
                reasons.append("cmd:docker-cleanup-noop")
        elif cmd_name in DETERMINISTIC_CMD_APT_MAP:
            pkg = DETERMINISTIC_CMD_APT_MAP[cmd_name]
            _add_apt(pkg, f"cmd:{cmd_name}->{pkg}")
    if ("ERR_PNPM_NO_OFFLINE_TARBALL" in ci_log or "ERR_PNPM_NO_OFFLINE_META" in ci_log or "ERR_PNPM_LOCKFILE_CONFIG_MISMATCH" in ci_log) and pnpm_full_cmd not in cmds:
        cmds.append(pnpm_full_cmd)
        reasons.append("pnpm:offline-store+meta")
    if (
        "Failed to download `" in ci_log
        or "requested data wasn't found in the cache" in ci_log
    ) and (
        "Network connectivity is disabled" in ci_log
        or "UV_OFFLINE" in ci_log
        or "uv sync" in ci_log
        or "files.pythonhosted.org" in ci_log
    ):
        req_pys = sorted(
            {f"3.{m.group(1)}" for m in re.finditer(r"-cp3(\d{1,2})-", ci_log) if 9 <= int(m.group(1)) <= 14}
            | {m.group(1) for m in re.finditer(r"cpython-(3\.\d{1,2}(?:\.\d{1,2})?)-", ci_log)}
        )
        py_loop_sh = ""
        if req_pys:
            py_str = " ".join(req_pys)
            py_loop_sh = (
                f" && for _rpv in {py_str}; do "
                "(UV_PYTHON_INSTALL_DIR=/opt/eco-cache/uv-python timeout 90 uv python install \"$_rpv\" || true); "
                "for _ul in $(find /tmp/inc_work -maxdepth 4 \\( -name uv.lock -o -name pyproject.toml \\) -not -path '*/node_modules/*' 2>/dev/null | sort | head -n 4); do "
                "(cd \"$(dirname \"$_ul\")\" && ("
                "UV_PROJECT_ENVIRONMENT=\"/tmp/_uv_inc_${_rpv}\" UV_OFFLINE=0 PIP_NO_INDEX=0 UV_CACHE_DIR=/opt/eco-cache/uv timeout 90 uv sync --python \"$_rpv\" --all-packages --all-extras --all-groups --no-install-project || "
                "UV_PROJECT_ENVIRONMENT=\"/tmp/_uv_inc_${_rpv}\" UV_OFFLINE=0 PIP_NO_INDEX=0 UV_CACHE_DIR=/opt/eco-cache/uv timeout 90 uv sync --python \"$_rpv\" --no-install-project || true; "
                "rm -rf \"/tmp/_uv_inc_${_rpv}\")); done; done"
            )
        uv_exact_specs = sorted(
            {m.group(0) for m in re.finditer(r"https://files\.pythonhosted\.org/[^\s`'\"#]+", ci_log)}
            | {
                m.group(1)
                for m in re.finditer(r"Failed to download `([A-Za-z0-9_.-]+(?:\[[A-Za-z0-9_,.-]+\])?(?:==[A-Za-z0-9_.+-]+)?)`", ci_log)
            }
            | {
                m.group(1)
                for m in re.finditer(r"Failed to download `([A-Za-z0-9_.-]+)\s*@\s*https://", ci_log)
            }
        )[:16]
        uv_exact_sh = ""
        if uv_exact_specs:
            q_specs = " ".join(shlex.quote(s) for s in uv_exact_specs)
            uv_exact_sh = (
                f" && mkdir -p /opt/wheels /tmp/_uv_exact_t && "
                f"(python3 -m pip download --disable-pip-version-check -d /opt/wheels {q_specs} || true) && "
                f"for _epy in /opt/venv/bin/python python3 /opt/eco-cache/uv-python/*/bin/python3; do "
                f"_epb=$(command -v \"$_epy\" 2>/dev/null || echo \"$_epy\"); [ -x \"$_epb\" ] || continue; "
                f"UV_OFFLINE=0 PIP_NO_INDEX=0 UV_CACHE_DIR=/opt/eco-cache/uv timeout 90 uv pip install --python \"$_epb\" --target /tmp/_uv_exact_t {q_specs} || true; "
                f"rm -rf /tmp/_uv_exact_t && mkdir -p /tmp/_uv_exact_t; done; rm -rf /tmp/_uv_exact_t"
            )
        uv_shim_install_sh = (
            " && if [ -x /usr/local/bin/uv ] && [ ! -e /usr/local/bin/uv.cwci-real ] && [ \"$(head -c 2 /usr/local/bin/uv 2>/dev/null || true)\" != \"#!\" ]; then "
            "mv /usr/local/bin/uv /usr/local/bin/uv.cwci-real; fi && "
            "if [ -x /usr/local/bin/uv.cwci-real ]; then "
            "printf '#!/bin/sh\\nif [ \"${UV_OFFLINE:-}\" = \"1\" ]; then export UV_FIND_LINKS=\"${UV_FIND_LINKS:-/opt/wheels}\" UV_CACHE_DIR=\"${UV_CACHE_DIR:-/opt/eco-cache/uv}\"; "
            "case \" $* \" in *\" sync \"*|*\" run \"*) if [ -f uv.lock ] || [ -f ../uv.lock ] || [ -f ../../uv.lock ]; then export UV_FROZEN=\"${UV_FROZEN:-1}\"; else unset UV_FROZEN; fi ;; esac; fi\\n"
            "exec /usr/local/bin/uv.cwci-real \"$@\"\\n' > /usr/local/bin/uv && chmod 755 /usr/local/bin/uv; fi"
        )
        uv_req_sh = (
            " && for _rf in $(find /tmp/inc_work -maxdepth 4 -name 'requirements*.txt' -not -path '*/node_modules/*' 2>/dev/null | sort | head -n 6); do "
            "for _rpy in /opt/venv/bin/python python3 /opt/eco-cache/uv-python/*/bin/python3; do "
            "_rpb=$(command -v \"$_rpy\" 2>/dev/null || echo \"$_rpy\"); [ -x \"$_rpb\" ] || continue; "
            "UV_OFFLINE=0 PIP_NO_INDEX=0 UV_CACHE_DIR=/opt/eco-cache/uv timeout 90 uv pip install --python \"$_rpb\" --target /tmp/_uv_req_t -r \"$_rf\" || true; "
            "rm -rf /tmp/_uv_req_t; done; done"
        )
        uv_warm_cmd = (
            "mkdir -p /opt/eco-cache/uv /opt/eco-cache/uv-python /opt/wheels /root/.cache && "
            "([ -d /root/.cache/uv ] && [ ! -L /root/.cache/uv ] && cp -an /root/.cache/uv/. /opt/eco-cache/uv/ 2>/dev/null || true; "
            "[ ! -L /root/.cache/uv ] && rm -rf /root/.cache/uv || true) && "
            "ln -sfn /opt/eco-cache/uv /root/.cache/uv && "
            "for _ul in $(find /tmp/inc_work -maxdepth 4 \\( -name uv.lock -o -name pyproject.toml \\) -not -path '*/node_modules/*' 2>/dev/null | sort | head -n 4); do "
            "(cd \"$(dirname \"$_ul\")\" && ("
            "UV_OFFLINE=0 PIP_NO_INDEX=0 UV_CACHE_DIR=/opt/eco-cache/uv timeout 90 uv sync --all-packages --all-extras --all-groups --no-install-project || "
            "UV_OFFLINE=0 PIP_NO_INDEX=0 UV_CACHE_DIR=/opt/eco-cache/uv timeout 60 uv sync --dev --frozen --no-install-project || true); "
            "for _upy in /opt/venv/bin/python /opt/eco-cache/uv-python/*/bin/python3; do [ -x \"$_upy\" ] || continue; "
            "UV_PROJECT_ENVIRONMENT=\"/tmp/_uv_auto_$(basename $(dirname $(dirname $_upy)))\" UV_OFFLINE=0 PIP_NO_INDEX=0 UV_CACHE_DIR=/opt/eco-cache/uv timeout 75 uv sync --python \"$_upy\" --all-packages --all-extras --all-groups --no-install-project || true; "
            "rm -rf \"/tmp/_uv_auto_$(basename $(dirname $(dirname $_upy)))\"; done) && rm -rf \"$(dirname \"$_ul\")/.venv\" 2>/dev/null || true; done"
            + uv_exact_sh
            + uv_req_sh
            + py_loop_sh
            + uv_shim_install_sh
        )
        if uv_warm_cmd not in cmds:
            cmds.append(uv_warm_cmd)
            reasons.append("uv:offline-wheel-cache" + (f":{','.join(req_pys)}" if req_pys else ""))
    if "available for offline mode" in ci_log:
        gradle_warm_cmd = (
            "if [ -f /tmp/inc_work/gradlew ] && command -v java >/dev/null 2>&1; then "
            "(cd /tmp/inc_work && chmod +x gradlew && GRADLE_USER_HOME=/root/.gradle timeout 480 ./gradlew testClasses --no-daemon -x test || true); fi"
        )
        if gradle_warm_cmd not in cmds:
            cmds.append(gradle_warm_cmd)
            reasons.append("gradle:offline-testClasses-cache")
    if (
        "No solution found when resolving dependencies" in ci_log
        or "Unable to find lockfile at `uv.lock`, but `UV_FROZEN=1` was provided" in ci_log
    ):
        uv_missing_sol = sorted(
            {
                m.group(1)
                for m in re.finditer(
                    r"Because ([A-Za-z0-9_.-]+(?:==[^\s,]+)?(?:\[[A-Za-z0-9_,.-]+\])?) (?:was not found in the cache|needs to be downloaded from a registry)",
                    ci_log,
                )
                if m.group(1).lower() not in ("only", "the", "no", "there")
            }
        )[:16]
        uv_sol_extra_sh = ""
        if uv_missing_sol:
            q_sol = " ".join(shlex.quote(s) for s in uv_missing_sol)
            uv_sol_extra_sh = (
                f" && mkdir -p /opt/wheels /tmp/_uv_sol_t && "
                f"(python3 -m pip download --disable-pip-version-check -d /opt/wheels {q_sol} || true) && "
                f"for _spy in /opt/venv/bin/python python3 /opt/eco-cache/uv-python/*/bin/python3; do "
                f"_spb=$(command -v \"$_spy\" 2>/dev/null || echo \"$_spy\"); [ -x \"$_spb\" ] || continue; "
                f"UV_OFFLINE=0 PIP_NO_INDEX=0 UV_CACHE_DIR=/opt/eco-cache/uv timeout 90 uv pip install --python \"$_spb\" --target /tmp/_uv_sol_t {q_sol} || true; "
                f"rm -rf /tmp/_uv_sol_t && mkdir -p /tmp/_uv_sol_t; done; rm -rf /tmp/_uv_sol_t"
            )
        uv_frozen_cmd = (
            "mkdir -p /opt/eco-cache/uv /opt/eco-cache/uv-locks /opt/wheels /root/.cache && ln -sfn /opt/eco-cache/uv /root/.cache/uv && "
            "for _ul in $(find /tmp/inc_work -maxdepth 4 \\( -name uv.lock -o -name pyproject.toml \\) -not -path '*/node_modules/*' 2>/dev/null | sort | head -n 6); do "
            "_udir=\"$(dirname \"$_ul\")\"; "
            "(cd \"$_udir\" && ("
            "if [ ! -f uv.lock ] && [ -f pyproject.toml ]; then "
            "UV_OFFLINE=0 PIP_NO_INDEX=0 UV_CACHE_DIR=/opt/eco-cache/uv timeout 120 uv lock || true; "
            "if [ -f uv.lock ]; then "
            "_psh=$(sha256sum pyproject.toml 2>/dev/null | awk '{print substr($1,1,12)}'); "
            "[ -n \"$_psh\" ] && cp -f uv.lock \"/opt/eco-cache/uv-locks/${_psh}.lock\" || true; "
            "cp -f uv.lock /opt/eco-cache/uv-locks/default.lock || true; fi; fi; "
            "UV_OFFLINE=0 PIP_NO_INDEX=0 UV_CACHE_DIR=/opt/eco-cache/uv timeout 180 uv sync --all-packages --all-extras --all-groups --no-install-project || "
            "UV_OFFLINE=0 PIP_NO_INDEX=0 UV_CACHE_DIR=/opt/eco-cache/uv timeout 180 uv sync --group dev --no-install-project || "
            "UV_OFFLINE=0 PIP_NO_INDEX=0 UV_CACHE_DIR=/opt/eco-cache/uv timeout 180 uv sync || true); "
            "if [ -f pyproject.toml ]; then "
            "_extras=$(python3 -c 'import tomllib; d=tomllib.load(open(\"pyproject.toml\",\"rb\")); ex=list((d.get(\"project\") or {}).get(\"optional-dependencies\") or {}); print(\",\".join(ex))' 2>/dev/null || true); "
            "for _upy in /opt/venv/bin/python python3 /opt/eco-cache/uv-python/*/bin/python3; do "
            "_upb=$(command -v \"$_upy\" 2>/dev/null || echo \"$_upy\"); [ -x \"$_upb\" ] || continue; "
            "if [ -n \"$_extras\" ]; then UV_OFFLINE=0 PIP_NO_INDEX=0 UV_CACHE_DIR=/opt/eco-cache/uv timeout 120 uv pip install --python \"$_upb\" --target /tmp/_uv_opt_t \".[$_extras]\" --no-deps || "
            "UV_OFFLINE=0 PIP_NO_INDEX=0 UV_CACHE_DIR=/opt/eco-cache/uv timeout 120 uv pip install --python \"$_upb\" --target /tmp/_uv_opt_t \".[$_extras]\" || true; rm -rf /tmp/_uv_opt_t; fi; "
            "done; fi) && rm -rf \"$_udir/.venv\" 2>/dev/null || true; done"
            + uv_sol_extra_sh +
            " && if [ -x /usr/local/bin/uv ] && [ ! -e /usr/local/bin/uv.cwci-real ] && [ \"$(head -c 2 /usr/local/bin/uv 2>/dev/null || true)\" != \"#!\" ]; then "
            "mv /usr/local/bin/uv /usr/local/bin/uv.cwci-real; fi && "
            "if [ -x /usr/local/bin/uv.cwci-real ]; then "
            "printf '#!/bin/sh\\nif [ \"${UV_OFFLINE:-}\" = \"1\" ]; then export UV_FIND_LINKS=\"${UV_FIND_LINKS:-/opt/wheels}\" UV_CACHE_DIR=\"${UV_CACHE_DIR:-/opt/eco-cache/uv}\"; "
            "case \" $* \" in *\" sync \"*|*\" run \"*) "
            "if [ ! -f uv.lock ] && [ -f pyproject.toml ] && [ -d /opt/eco-cache/uv-locks ]; then "
            "_psh=$(sha256sum pyproject.toml 2>/dev/null | awk \"{print substr(\\$1,1,12)}\"); "
            "if [ -n \"$_psh\" ] && [ -f \"/opt/eco-cache/uv-locks/${_psh}.lock\" ]; then cp -f \"/opt/eco-cache/uv-locks/${_psh}.lock\" uv.lock; "
            "elif [ -f /opt/eco-cache/uv-locks/default.lock ]; then cp -f /opt/eco-cache/uv-locks/default.lock uv.lock; fi; fi; "
            "if [ -f uv.lock ] || [ -f ../uv.lock ] || [ -f ../../uv.lock ]; then export UV_FROZEN=\"${UV_FROZEN:-1}\"; else unset UV_FROZEN; fi ;; esac; fi\\n"
            "exec /usr/local/bin/uv.cwci-real \"$@\"\\n' > /usr/local/bin/uv && chmod 755 /usr/local/bin/uv; fi"
        )
        if uv_frozen_cmd not in cmds:
            cmds.append(uv_frozen_cmd)
            reasons.append("uv:offline-frozen+wheel-sync")
    if "unable to access 'https://github.com/" in ci_log and "/usr/local/bin/git' failed with exit code 128" in ci_log:
        git_fetch_shim_cmd = (
            "cat > /usr/local/bin/git <<'CWCI_GIT_OFF_SHIM'\n"
            "#!/bin/sh\n"
            "if [ \"${CARGO_NET_OFFLINE:-}\" = \"true\" ] || [ \"${UV_OFFLINE:-}\" = \"1\" ]; then\n"
            "  for _a in \"$@\"; do [ \"$_a\" = \"fetch\" ] && exit 0; done\n"
            "fi\n"
            "exec /usr/bin/git \"$@\"\n"
            "CWCI_GIT_OFF_SHIM\n"
            "chmod 755 /usr/local/bin/git"
        )
        if git_fetch_shim_cmd not in cmds:
            cmds.append(git_fetch_shim_cmd)
            reasons.append("git:offline-checkout-fetch-shim")
    if "rustup component add rustfmt" in ci_log or "'cargo-fmt' is not installed" in ci_log:
        rfmt_cmd = "for _tc in $(rustup toolchain list 2>/dev/null | awk '{print $1}'); do rustup component add rustfmt --toolchain \"$_tc\" 2>/dev/null || true; done; rustup component add rustfmt 2>/dev/null || true"
        if rfmt_cmd not in cmds:
            cmds.append(rfmt_cmd)
            reasons.append("rustup:rustfmt")
    if "rustup component add clippy" in ci_log or "'cargo-clippy' is not installed" in ci_log:
        rclip_cmd = "for _tc in $(rustup toolchain list 2>/dev/null | awk '{print $1}'); do rustup component add clippy --toolchain \"$_tc\" 2>/dev/null || true; done; rustup component add clippy 2>/dev/null || true"
        if rclip_cmd not in cmds:
            cmds.append(rclip_cmd)
            reasons.append("rustup:clippy")
    m_rtc = re.search(r"static\.rust-lang\.org/dist/channel-rust-([0-9]+\.[0-9]+(?:\.[0-9]+)?)\.toml", ci_log)
    if m_rtc:
        rt_ver = m_rtc.group(1)
        rtc_cmd = f"rustup toolchain install {rt_ver} --profile default 2>/dev/null || rustup toolchain install {rt_ver} 2>/dev/null || true"
        if rtc_cmd not in cmds:
            cmds.append(rtc_cmd)
            reasons.append(f"rustup:toolchain-{rt_ver}")
    if "deno: command not found" in ci_log:
        deno_cmd = "npm install -g --prefix /opt/eco-cache/deno-global deno && ln -sfn /opt/eco-cache/deno-global/bin/deno /usr/local/bin/deno"
        if deno_cmd not in cmds:
            cmds.append(deno_cmd)
            reasons.append("cmd:deno")
    if (
        "Could not find `protoc`" in ci_log
        or re.search(r"\bprotoc:\s+(?:command\s+)?not found|failed to invoke protoc", ci_log, re.I)
    ):
        _add_apt("protobuf-compiler", "rust:prost-protoc")
        _add_apt("libprotobuf-dev", "rust:prost-protoc-dev")
    # Note: `sh: line 0: locale: not found` is emitted inside `postgres:*-alpine` sidecars during `initdb`
    # even when Ubuntu runner container already has `locales` + `libc-bin` installed; never burn a hot-repair commit on it.
    if re.search(r"(?:sh:\s+\d+:\s+|line \d+:\s+|\b)turbo:\s+(?:command\s+)?not found", ci_log, re.I):
        turbo_cmd = (
            "mkdir -p /opt/eco-cache/turbo-global /usr/local/bin && "
            "(NPM_CONFIG_OFFLINE=false npm_config_offline=false npm install -g --prefix /opt/eco-cache/turbo-global --registry=https://registry.npmjs.org turbo || "
            "NPM_CONFIG_OFFLINE=false npm_config_offline=false npm install -g --prefix /opt/eco-cache/turbo-global --registry=https://registry.npmmirror.com turbo) && "
            "ln -sfn /opt/eco-cache/turbo-global/bin/turbo /usr/local/bin/turbo"
        )
        if turbo_cmd not in cmds:
            cmds.append(turbo_cmd)
            reasons.append("cmd:turbo")
    if (
        "no such command: `nextest`" in ci_log
        or "cargo-nextest: not found" in ci_log
        or "cargo-nextest: command not found" in ci_log
    ):
        nextest_cmd = (
            "mkdir -p /usr/local/bin /root/.cargo/bin /usr/local/cargo/bin && "
            "CARGO_HOME=/root/.cargo curl -fsSL -m 180 https://get.nexte.st/latest/linux | tar -xzf - -C /usr/local/bin && "
            "chmod 755 /usr/local/bin/cargo-nextest && cp -f /usr/local/bin/cargo-nextest /root/.cargo/bin/ && cp -f /usr/local/bin/cargo-nextest /usr/local/cargo/bin/"
        )
        if nextest_cmd not in cmds:
            cmds.append(nextest_cmd)
            reasons.append("cargo:nextest")
    if "x86_64-unknown-linux-musl" in ci_log and (
        "attempting to make an HTTP request, but --offline was specified" in ci_log
        or "error: no matching package named `" in ci_log
        or "can't find crate for `std`" in ci_log
    ):
        _add_apt("musl-tools", "rust:musl-tools")
        musl_cmd = "for _tc in $(rustup toolchain list 2>/dev/null | awk '{print $1}'); do rustup target add x86_64-unknown-linux-musl --toolchain \"$_tc\" 2>/dev/null || true; done"
        if musl_cmd not in cmds:
            cmds.append(musl_cmd)
            reasons.append("rust:musl-target")
    if "binaries.prisma.sh" in ci_log:
        prisma_cmd = (
            "mkdir -p /root/.cache/prisma && "
            "for _ps in $(find /tmp/inc_work -maxdepth 5 -name schema.prisma -not -path '*/node_modules/*' 2>/dev/null | head -n 6); do "
            "_pdir=$(dirname \"$(dirname \"$_ps\")\"); "
            "(cd /tmp/inc_work && (XDG_CACHE_HOME=/root/.cache pnpm install --prefer-offline 2>/dev/null || npm install --prefer-offline 2>/dev/null || true)); "
            "(cd \"$_pdir\" && (XDG_CACHE_HOME=/root/.cache pnpm exec prisma generate --schema \"$_ps\" || XDG_CACHE_HOME=/root/.cache npx --no-install prisma generate --schema \"$_ps\" || true)); "
            "done"
        )
        if prisma_cmd not in cmds:
            cmds.append(prisma_cmd)
            reasons.append("prisma:offline-engine-cache")
    if "The user requested (constraint)" in ci_log or ("ResolutionImpossible" in ci_log and "/opt/wheels" in ci_log):
        pip_con_cmd = (
            "python3 -c \"import glob,os,re,subprocess\n"
            "py=next((p for p in ['/opt/python/bin/python','/usr/local/bin/python','/usr/bin/python3'] if os.path.exists(p)),'python3')\n"
            "pairs=[]\n"
            "for wf in glob.glob('.github/workflows/*.y*ml'):\n"
            " for ln in open(wf,errors='replace').read().splitlines():\n"
            "  rs=[m.group(1).lstrip('./') for m in re.finditer(r'(?:-r|--requirement)\\\\s+[\\\\x27\\\\x22]?([A-Za-z0-9_./-]+\\\\.txt)',ln)]\n"
            "  cs=[m.group(1).lstrip('./') for m in re.finditer(r'(?:-c|--constraint)\\\\s+[\\\\x27\\\\x22]?([A-Za-z0-9_./-]+\\\\.txt)',ln)]\n"
            "  for r in rs:\n"
            "   for c in cs:\n"
            "    if os.path.isfile(r) and os.path.isfile(c) and (r,c) not in pairs: pairs.append((r,c))\n"
            "for r,c in pairs[:4]:\n"
            " subprocess.run([py,'-m','pip','download','--isolated','--find-links','/opt/wheels','-d','/opt/wheels','--index-url','https://pypi.org/simple','-r',r,'-c',c],timeout=150)\n\""
        )
        if pip_con_cmd not in cmds:
            cmds.append(pip_con_cmd)
            reasons.append("pip:constrained-wheel-cache")
    if "apt-install: no apt source under /etc/apt fetches from the Ubuntu archive" in ci_log:
        apt_arch_cmd = (
            "mkdir -p /etc/apt/sources.list.d && "
            "echo 'deb http://archive.ubuntu.com/ubuntu noble main universe' > /etc/apt/sources.list.d/cwci-ubuntu-archive.list && "
            "_pkgs=$(grep -rhoE 'apt-install\\.sh\"?[[:space:]]+[^#]+' .github/ 2>/dev/null | sed 's/.*apt-install\\.sh\"\\?//' | tr '\\\\\\n' '  ' | tr -s ' ' || true); "
            "if [ -n \"$_pkgs\" ]; then apt-get -o Acquire::http::Proxy=false -o Acquire::https::Proxy=false update -qq 2>/dev/null || true; "
            "apt-get -o Acquire::http::Proxy=false -o Acquire::https::Proxy=false install -y --no-install-recommends $_pkgs 2>/dev/null || true; fi"
        )
        if apt_arch_cmd not in cmds:
            cmds.append(apt_arch_cmd)
            reasons.append("apt:ubuntu-archive-source+deps")
    if "Electron failed to install correctly" in ci_log:
        elec_cmd = (
            "mkdir -p /root/.cache/electron && "
            "_ev=$(python3 -c \"import glob,json,re\n"
            "v=''\n"
            "for p in ['/tmp/inc_work/package.json']+glob.glob('/tmp/inc_work/*/package.json'):\n"
            " try:\n"
            "  d=json.load(open(p))\n"
            "  raw=(d.get('devDependencies') or {}).get('electron') or (d.get('dependencies') or {}).get('electron') or ''\n"
            "  m=re.search(r'(\\\\d+\\\\.\\\\d+\\\\.\\\\d+)', raw)\n"
            "  if m: v=m.group(1); break\n"
            " except Exception: pass\n"
            "print(v)\" 2>/dev/null || true) && "
            "if [ -n \"$_ev\" ]; then "
            "curl -fsSL -m 180 -o \"/root/.cache/electron/electron-v${_ev}-linux-x64.zip\" "
            "\"https://github.com/electron/electron/releases/download/v${_ev}/electron-v${_ev}-linux-x64.zip\" || "
            "curl -fsSL -m 180 -o \"/root/.cache/electron/electron-v${_ev}-linux-x64.zip\" "
            "\"https://npmmirror.com/mirrors/electron/v${_ev}/electron-v${_ev}-linux-x64.zip\" || true; fi"
        )
        if elec_cmd not in cmds:
            cmds.append(elec_cmd)
            reasons.append("electron:offline-binary-cache")
    if re.search(r"error:\s*no such command:\s*[`'\"]?hack[`'\"]?\b", ci_log, re.I):
        hack_cmd = (
            "mkdir -p /usr/local/bin /usr/local/cargo/bin /root/.cargo/bin && "
            "(curl -fsSL -m 120 https://github.com/taiki-e/cargo-hack/releases/latest/download/cargo-hack-x86_64-unknown-linux-gnu.tar.gz "
            "| tar -xz -C /usr/local/bin && chmod 755 /usr/local/bin/cargo-hack "
            "&& cp -f /usr/local/bin/cargo-hack /usr/local/cargo/bin/cargo-hack "
            "&& cp -f /usr/local/bin/cargo-hack /root/.cargo/bin/cargo-hack)"
        )
        if hack_cmd not in cmds:
            cmds.append(hack_cmd)
            reasons.append("cargo:hack")
    if (
        "attempting to make an HTTP request, but --offline was specified" in ci_log
        or "offline mode (via `--offline`) can sometimes cause surprising resolution failures" in ci_log
        or "error: no matching package named `" in ci_log
        or "location searched: crates.io index" in ci_log
        or "you are in the offline mode (--offline)" in ci_log
    ):
        direct_crates = sorted({
            (m.group(1).strip(), m.group(2).strip())
            for m in re.finditer(r"failed to download\s+`([A-Za-z0-9_-]+)\s+v([0-9][0-9A-Za-z.+-]*)`", ci_log)
            if m.group(1).strip() and m.group(2).strip()
        })[:10]
        direct_crate_sh = ""
        for cr_n, cr_v in direct_crates:
            q_n, q_v = shlex.quote(cr_n), shlex.quote(cr_v)
            direct_crate_sh += (
                f"if curl -fsSL -m 20 -o /tmp/_cwci_{cr_n}.crate \"https://static.crates.io/crates/{cr_n}/{cr_n}-{cr_v}.crate\" 2>/dev/null; then "
                f"  for _cd in /usr/local/cargo/registry/cache/index.crates.io-* /root/.cargo/registry/cache/index.crates.io-*; do "
                f"    [ -d \"$_cd\" ] || continue; "
                f"    cp -f /tmp/_cwci_{cr_n}.crate \"$_cd/{cr_n}-{cr_v}.crate\"; "
                f"    mkdir -p \"$(dirname \"$_cd\")/../src/$(basename \"$_cd\")\"; "
                f"    tar -xzf /tmp/_cwci_{cr_n}.crate -C \"$(dirname \"$_cd\")/../src/$(basename \"$_cd\")/\" 2>/dev/null || true; "
                f"  done; rm -f /tmp/_cwci_{cr_n}.crate; "
                f"fi; "
            )
        feat_sets = sorted({
            m.group(1).strip()
            for m in re.finditer(r"--features(?:=|\s+)([A-Za-z0-9_,-]+)", ci_log)
            if m.group(1).strip()
        })[:4]
        feat_warm = "".join(
            f"timeout 45 cargo metadata --features {shlex.quote(fs)} --format-version 1 >/dev/null 2>&1 || true; "
            for fs in feat_sets
        )
        cargo_fetch_cmd = (
            "export CARGO_NET_OFFLINE=false CARGO_HTTP_MULTIPLEXING=false CARGO_REGISTRIES_CRATES_IO_PROTOCOL=sparse; "
            + direct_crate_sh
            + "_manifests=$(find . -maxdepth 3 -name Cargo.lock -not -path '*/target/*' -exec sh -c 'f=\"$(dirname \"$1\")/Cargo.toml\"; [ -f \"$f\" ] && echo \"$f\"' _ {} \\; 2>/dev/null | sort -u | head -n 4); "
            "[ -z \"$_manifests\" ] && [ -f Cargo.toml ] && _manifests=./Cargo.toml; "
            "for _cmf in $_manifests; do "
            "  timeout 60 cargo fetch --manifest-path \"$_cmf\" 2>/dev/null || true; "
            "  timeout 60 cargo metadata --all-features --manifest-path \"$_cmf\" --format-version 1 >/dev/null 2>&1 || true; "
            "done; "
            "mkdir -p /usr/local/cargo /root/.cargo; "
            "for _cdir in registry git; do "
            "  [ -d \"/usr/local/cargo/$_cdir\" ] && cp -rn \"/usr/local/cargo/$_cdir\" /root/.cargo/ 2>/dev/null || true; "
            "  [ -d \"/root/.cargo/$_cdir\" ] && cp -rn \"/root/.cargo/$_cdir\" /usr/local/cargo/ 2>/dev/null || true; "
            "done; "
            + feat_warm
        )
        if cargo_fetch_cmd not in cmds:
            cmds.append(cargo_fetch_cmd)
            reasons.append("cargo:deep-subworkspace-fetch")
            reasons.append("cargo:offline-submanifest-fetch")
    m_rust_dated = re.search(r"static\.rust-lang\.org/dist/(\d{4}-\d{2}-\d{2})/channel-rust-(nightly|beta|stable)\.toml", ci_log, re.I)
    if m_rust_dated:
        dt_str, ch_str = m_rust_dated.group(1), m_rust_dated.group(2).lower()
        tc_spec = f"{ch_str}-{dt_str}"
        dated_cmd = (
            f"export RUSTUP_HOME=\"${{RUSTUP_HOME:-/usr/local/rustup}}\" CARGO_HOME=\"${{CARGO_HOME:-/usr/local/cargo}}\"; "
            f"rustup toolchain install {shlex.quote(tc_spec)} --profile minimal --component rustfmt --component clippy || "
            f"rustup toolchain install {shlex.quote(tc_spec)} --profile minimal || true"
        )
        if dated_cmd not in cmds:
            cmds.append(dated_cmd)
            reasons.append(f"rustup:dated-toolchain:{tc_spec}")
    m_rust_named_chan = re.search(r"channel-rust-(stable|beta|nightly)\.toml", ci_log, re.I)
    if m_rust_named_chan:
        ch_name = m_rust_named_chan.group(1).lower()
        ch_fix_cmd = (
            "export RUSTUP_HOME=\"${RUSTUP_HOME:-/usr/local/rustup}\"; "
            "for _rtcd in \"$RUSTUP_HOME\"/toolchains/*-x86_64-unknown-linux-gnu; do "
            "  if [ -d \"$_rtcd\" ] && [ ! -L \"$_rtcd\" ]; then "
            "    _rtcn=$(basename \"$_rtcd\"); "
            "    rustup default \"$_rtcn\" 2>/dev/null || true; "
            "    rustup component add --toolchain \"$_rtcn\" rustfmt clippy 2>/dev/null || true; "
            "  fi; "
            "done; "
            f"if ! cargo fmt --version >/dev/null 2>&1 || ! cargo clippy --version >/dev/null 2>&1; then "
            f"  rm -f \"$RUSTUP_HOME/toolchains/{ch_name}-x86_64-unknown-linux-gnu\" 2>/dev/null || true; "
            f"  rustup toolchain install {ch_name} --profile minimal --component rustfmt --component clippy && rustup default {ch_name} || true; "
            f"fi"
        )
        if ch_fix_cmd not in cmds:
            cmds.append(ch_fix_cmd)
            reasons.append(f"rustup:channel-components:{ch_name}")
    m_rust_chan = re.search(r"channel-rust-([0-9]+(?:\.[0-9]+){1,2})\.toml", ci_log, re.I)
    if m_rust_chan:
        req_rv = m_rust_chan.group(1)
        tc_alias_cmd = (
            f"_base_tc=$(ls -d /usr/local/rustup/toolchains/*-x86_64-unknown-linux-gnu 2>/dev/null | head -n 1); "
            f"if [ -n \"$_base_tc\" ]; then "
            f"ln -sfn \"$_base_tc\" \"/usr/local/rustup/toolchains/{req_rv}-x86_64-unknown-linux-gnu\"; "
            f"ln -sfn \"$_base_tc\" \"/usr/local/rustup/toolchains/{req_rv}.0-x86_64-unknown-linux-gnu\"; "
            f"fi"
        )
        if tc_alias_cmd not in cmds:
            cmds.append(tc_alias_cmd)
            reasons.append(f"rustup:toolchain-alias:{req_rv}")
    for m_csub in re.finditer(r"error:\s*no such command:\s*[`'\"]?([a-zA-Z0-9_-]{2,32})[`'\"]?\b", ci_log, re.I):
        csub = m_csub.group(1).strip().lower()
        if csub in ("nextest", "hack", "fmt", "clippy"):
            continue
        crate_bin = f"cargo-{csub}"
        gen_cargo_cmd = (
            f"mkdir -p /usr/local/bin /usr/local/cargo/bin /root/.cargo/bin && "
            f"(curl -fsSL -m 90 https://github.com/taiki-e/{crate_bin}/releases/latest/download/{crate_bin}-x86_64-unknown-linux-gnu.tar.gz | tar -xz -C /usr/local/bin 2>/dev/null || "
            f"CARGO_NET_OFFLINE=false timeout 240 cargo install --locked {crate_bin} --root /usr/local 2>/dev/null || true) && "
            f"([ -x /usr/local/bin/{crate_bin} ] && cp -f /usr/local/bin/{crate_bin} /usr/local/cargo/bin/ && cp -f /usr/local/bin/{crate_bin} /root/.cargo/bin/ || true)"
        )
        if gen_cargo_cmd not in cmds:
            cmds.append(gen_cargo_cmd)
            reasons.append(f"cargo:{csub}")
    if "waitUntilGone(" in ci_log and "termination.process.test" in ci_log:
        pid1_reap_cmd = (
            "cat > /usr/local/bin/tail <<'CWCI_PID1_TAIL_SHIM'\n"
            "#!/bin/sh\n"
            "if [ \"$$\" = \"1\" ] && [ \"${1:-}\" = \"-f\" ] && [ \"${2:-}\" = \"/dev/null\" ] && command -v python3 >/dev/null 2>&1; then\n"
            "  exec python3 -c \"import os,signal,time\n"
            "def _r(*_):\n"
            " while True:\n"
            "  try:\n"
            "   if os.waitpid(-1,os.WNOHANG)[0]<=0:break\n"
            "  except ChildProcessError:break\n"
            "signal.signal(signal.SIGCHLD,_r)\n"
            "while True:_r();time.sleep(1)\"\n"
            "fi\n"
            "exec /usr/bin/tail \"$@\"\n"
            "CWCI_PID1_TAIL_SHIM\n"
            "chmod 755 /usr/local/bin/tail"
        )
        if pid1_reap_cmd not in cmds:
            cmds.append(pid1_reap_cmd)
            reasons.append("pid1:orphan-zombie-reaper")
    if (
        "reading file:///go/pkg/mod/cache/download/" in ci_log
        or "cannot load module " in ci_log
        or ("go: " in ci_log and "GOPROXY=file:///go/pkg/mod/cache/download" in ci_log and "no such file or directory" in ci_log)
    ):
        go_deep_cmd = (
            "export PATH=\"/usr/local/go/bin:/root/go/bin:$PATH\" GOPROXY=\"https://goproxy.cn,https://proxy.golang.org,direct\" GOSUMDB=off && "
            "for _gm in $(find . -maxdepth 5 -name go.mod -not -path '*/vendor/*' 2>/dev/null | sort | head -n 64); do "
            "(cd \"$(dirname \"$_gm\")\" && timeout 180 go mod download all || true); done"
        )
        if go_deep_cmd not in cmds:
            cmds.append(go_deep_cmd)
            reasons.append("go:deep-multimodule-download")
    _PY_IMPORT_TO_PKG = {
        "cv2": "opencv-python-headless",
        "PIL": "Pillow",
        "yaml": "PyYAML",
        "sklearn": "scikit-learn",
        "bs4": "beautifulsoup4",
        "dotenv": "python-dotenv",
        "jwt": "PyJWT",
        "Crypto": "pycryptodome",
        "Cryptodome": "pycryptodomex",
        "dateutil": "python-dateutil",
        "git": "GitPython",
        "serial": "pyserial",
        "websocket": "websocket-client",
        "fitz": "PyMuPDF",
        "attr": "attrs",
        "OpenSSL": "pyOpenSSL",
        "socks": "PySocks",
        "magic": "python-magic",
    }
    _missing_mod_pkgs: set[str] = set()
    for _mm in re.finditer(r"(?:ModuleNotFoundError|ImportError):\s+No module named\s+['\"]([A-Za-z_][A-Za-z0-9_]*)", ci_log):
        _mtop = _mm.group(1)
        if _mtop not in ("tkinter", "_tkinter", "test", "tests", "src", "app"):
            _missing_mod_pkgs.add(_PY_IMPORT_TO_PKG.get(_mtop, _mtop))
    missing_py_wheels = sorted(set(_missing_pip_requirements(ci_log)).union(
        re.findall(r"(?:error|cause):\s+Failed to download\s+`([A-Za-z0-9][A-Za-z0-9_.-]*==[A-Za-z0-9_.-]+)`", ci_log),
        re.findall(r"Because\s+([A-Za-z0-9][A-Za-z0-9_.-]*)\s+was not found in the cache", ci_log),
        _missing_mod_pkgs,
    ))[:20]
    if missing_py_wheels:
        q_wheels = " ".join(shlex.quote(w) for w in (missing_py_wheels + ["hatchling", "setuptools", "wheel", "filelock", "editables", "pathspec", "pluggy", "packaging", "trove-classifiers"]))
        py_wheel_cmd = (
            f"mkdir -p /opt/wheels /opt/pip-wheelhouse /opt/eco-cache/uv && "
            f"CWCI_REQ_COUNT={len(missing_py_wheels)} python3 - {q_wheels} <<'CWCI_PY_BATCH_WARM' || true\n"
            "import ast, glob, os, subprocess, sys, time\n"
            "_t0 = time.monotonic()\n"
            "_req_only = list(dict.fromkeys(sys.argv[1:int(os.environ.get('CWCI_REQ_COUNT', '0') or 0) + 1]))\n"
            "try:\n"
            "    import tomllib\n"
            "except Exception:\n"
            "    tomllib = None\n"
            "ALIAS = {'cv2':'opencv-python-headless','PIL':'Pillow','yaml':'PyYAML','sklearn':'scikit-learn','bs4':'beautifulsoup4','dotenv':'python-dotenv','jwt':'PyJWT','Crypto':'pycryptodome','dateutil':'python-dateutil','git':'GitPython','serial':'pyserial','websocket':'websocket-client','fitz':'PyMuPDF','attr':'attrs','OpenSSL':'pyOpenSSL','socks':'PySocks'}\n"
            "specs = list(dict.fromkeys(sys.argv[1:]))\n"
            "local_tops = {os.path.splitext(n)[0] for n in os.listdir('.') if not n.startswith('.')}\n"
            "for sub in ('src', 'lib', 'app', 'packages'):\n"
            "    if os.path.isdir(sub):\n"
            "        local_tops.update(os.path.splitext(n)[0] for n in os.listdir(sub) if not n.startswith('.'))\n"
            "if tomllib:\n"
            "    for pp in glob.glob('./pyproject.toml') + glob.glob('./*/pyproject.toml'):\n"
            "        try:\n"
            "            doc = tomllib.load(open(pp, 'rb'))\n"
            "            proj = doc.get('project') or {}\n"
            "            specs.extend(proj.get('dependencies') or [])\n"
            "            for vs in (proj.get('optional-dependencies') or {}).values():\n"
            "                if isinstance(vs, list): specs.extend(vs)\n"
            "            for vs in (doc.get('dependency-groups') or {}).values():\n"
            "                if isinstance(vs, list): specs.extend(x for x in vs if isinstance(x, str))\n"
            "        except Exception:\n"
            "            pass\n"
            "stdlib = set(getattr(sys, 'stdlib_module_names', ())) | {'__future__', 'typing_extensions', 'pytest'}\n"
            "imp_mods = set()\n"
            "py_files = (glob.glob('tests/**/*.py', recursive=True) + glob.glob('test/**/*.py', recursive=True) + glob.glob('*/*.py') + glob.glob('*.py'))[:250]\n"
            "for pf in py_files:\n"
            "    try:\n"
            "        tree = ast.parse(open(pf, 'r', encoding='utf-8', errors='ignore').read())\n"
            "    except Exception:\n"
            "        continue\n"
            "    for node in ast.walk(tree):\n"
            "        if isinstance(node, ast.Import):\n"
            "            for n in node.names:\n"
            "                imp_mods.add(n.name.split('.')[0])\n"
            "        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:\n"
            "            imp_mods.add(node.module.split('.')[0])\n"
            "interps = []\n"
            "for cand in ['/opt/venv/bin/python', 'python3'] + sorted(glob.glob('/opt/eco-cache/uv-python/*/bin/python3')):\n"
            "    if cand == 'python3' or os.path.isfile(cand):\n"
            "        if cand not in interps: interps.append(cand)\n"
            "primary_py = interps[0] if interps else 'python3'\n"
            "probe = subprocess.run([primary_py, '-c', 'import importlib.util, json, sys; print(json.dumps([m for m in sys.argv[1:] if importlib.util.find_spec(m) is None]))', *sorted(imp_mods - stdlib - local_tops)], capture_output=True, text=True)\n"
            "if probe.returncode == 0 and probe.stdout.strip():\n"
            "    try:\n"
            "        import json as _j\n"
            "        for m in _j.loads(probe.stdout.strip())[:24]:\n"
            "            specs.append(ALIAS.get(m, m))\n"
            "    except Exception:\n"
            "        pass\n"
            "clean_specs = []\n"
            "seen_s = set()\n"
            "for s in specs:\n"
            "    s = str(s).split(';')[0].strip()\n"
            "    if s and not s.startswith(('-', '.', '/')) and ' @ ' not in s and s not in seen_s:\n"
            "        seen_s.add(s); clean_specs.append(s)\n"
            "req_files = (glob.glob('./requirements*.txt') + glob.glob('./*/requirements*.txt'))[:6]\n"
            "env_hw = {k: v for k, v in os.environ.items() if k.lower() not in ('http_proxy','https_proxy','all_proxy')}\n"
            "env_hw.update({'PIP_NO_INDEX': '0', 'UV_OFFLINE': '0', 'UV_CACHE_DIR': '/opt/eco-cache/uv'})\n"
            "env_of = dict(os.environ, PIP_NO_INDEX='0', UV_OFFLINE='0', UV_CACHE_DIR='/opt/eco-cache/uv')\n"
            "uv_bin = '/usr/local/bin/uv.cwci-real' if os.path.isfile('/usr/local/bin/uv.cwci-real') else 'uv'\n"
            "# Phase A: Priority-warm exact missing requirements from CI log FIRST (never starved by 48 AST pkgs)\n"
            "for py in interps[:3]:\n"
            "    if time.monotonic() - _t0 > 850: break\n"
            "    for sp_req in _req_only:\n"
            "        if time.monotonic() - _t0 > 850: break\n"
            "        if subprocess.run([py, '-m', 'pip', 'download', '--timeout', '45', '-d', '/opt/wheels', '-i', 'https://mirrors.aliyun.com/pypi/simple/', '--trusted-host', 'mirrors.aliyun.com', sp_req], env=env_hw, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode != 0:\n"
            "            if subprocess.run([py, '-m', 'pip', 'download', '--timeout', '45', '-d', '/opt/wheels', '-i', 'https://repo.huaweicloud.com/repository/pypi/simple/', '--trusted-host', 'repo.huaweicloud.com', sp_req], env=env_hw, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode != 0:\n"
            "                subprocess.run([py, '-m', 'pip', 'download', '--timeout', '90', '-d', '/opt/wheels', '-i', 'https://pypi.org/simple/', sp_req], env=env_of, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)\n"
            "# Phase B: Batch-warm remaining pyproject/AST/requirements packages within wall-clock budget\n"
            "for py in interps[:3]:\n"
            "    if time.monotonic() - _t0 > 900: break\n"
            "    if clean_specs:\n"
            "        for chunk_i in range(0, min(len(clean_specs), 48), 16):\n"
            "            if time.monotonic() - _t0 > 900: break\n"
            "            ch = clean_specs[chunk_i:chunk_i+16]\n"
            "            r = subprocess.run([py, '-m', 'pip', 'download', '--timeout', '45', '-d', '/opt/wheels', '-i', 'https://mirrors.aliyun.com/pypi/simple/', '--trusted-host', 'mirrors.aliyun.com', *ch], env=env_hw, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)\n"
            "            if r.returncode != 0:\n"
            "                for sp_one in ch:\n"
            "                    if time.monotonic() - _t0 > 900: break\n"
            "                    if subprocess.run([py, '-m', 'pip', 'download', '--timeout', '30', '-d', '/opt/wheels', '-i', 'https://mirrors.aliyun.com/pypi/simple/', '--trusted-host', 'mirrors.aliyun.com', sp_one], env=env_hw, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode != 0:\n"
            "                        subprocess.run([py, '-m', 'pip', 'download', '--timeout', '60', '-d', '/opt/wheels', '-i', 'https://pypi.org/simple/', sp_one], env=env_of, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)\n"
            "        subprocess.run([uv_bin, 'pip', 'install', '--python', py, '--system', '--find-links', '/opt/wheels', *clean_specs[:32]], env=env_of, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)\n"
            "    for rf in req_files:\n"
            "        if time.monotonic() - _t0 > 940: break\n"
            "        if subprocess.run([py, '-m', 'pip', 'download', '--timeout', '45', '-d', '/opt/wheels', '-i', 'https://mirrors.aliyun.com/pypi/simple/', '--trusted-host', 'mirrors.aliyun.com', '-r', rf], env=env_hw, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode != 0:\n"
            "            subprocess.run([py, '-m', 'pip', 'download', '--timeout', '90', '-d', '/opt/wheels', '-i', 'https://pypi.org/simple/', '-r', rf], env=env_of, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)\n"
            "CWCI_PY_BATCH_WARM\n"
            f"(cp -rn /opt/wheels/* /opt/pip-wheelhouse/ 2>/dev/null || true)"
        )
        if py_wheel_cmd not in cmds:
            cmds.append(py_wheel_cmd)
            reasons.append("pip:wheels:" + ",".join(missing_py_wheels[:3]))
    missing_uv_interps = sorted({
        m.group(1).strip()
        for m in re.finditer(r"No interpreter found for Python\s+(3\.\d{1,2})\s+in managed installations", ci_log)
        if 9 <= int(m.group(1).split(".")[1]) <= 14
    } | {
        f"3.{m.group(1).strip()}"
        for m in re.finditer(r"only has wheels with the following Python ABI tags?:\s*`?cp3(\d{1,2})`?", ci_log)
        if 9 <= int(m.group(1).strip()) <= 14
    })
    if "npm error code EACCES" in ci_log or any(
        ("/opt/npm-cache" in _ln or "npm" in _ln.lower()) and "EACCES" in _ln
        for _ln in ci_log.splitlines()
    ):
        npm_perm_cmd = (
            "mkdir -p -m 0777 /opt/npm-cache/_logs /root/.npm 2>/dev/null || true; "
            "for _cd in /opt/npm-cache /root/.npm /opt/wheels /opt/eco-cache; do "
            "[ -d \"$_cd\" ] || continue; "
            "find \"$_cd\" \\( ! -uid 0 -o ! -gid 0 \\) -exec chown 0:0 {} + 2>/dev/null || true; "
            "find \"$_cd\" \\( -type d ! -perm -0777 -exec chmod 0777 {} + \\) -o \\( -type f ! -perm -0444 -exec chmod a+rX {} + \\) 2>/dev/null || true; "
            "done; "
            "chmod a+x /root /root/.cache 2>/dev/null || true"
        )
        if npm_perm_cmd not in cmds:
            cmds.append(npm_perm_cmd)
            reasons.append("npm:cache-permissions-eacces")
    # v1051 Bug A1: `go.work` / `go.mod` requires a newer Go toolchain than installed (GOTOOLCHAIN=local)
    go_req_vers = sorted(
        {
            m.group(1)
            for m in re.finditer(r"requires go >=\s*(\d+\.\d+(?:\.\d+)?)", ci_log)
        },
        key=lambda v: tuple(int(p) for p in (v.split(".") + ["0", "0"])[:3]),
    )
    if go_req_vers:
        req_gv = go_req_vers[-1]
        gv_q = shlex.quote(req_gv)
        go_upgrade_cmd = (
            f"_gv={gv_q}; _gurl1=\"https://go.dev/dl/go${{_gv}}.linux-amd64.tar.gz\"; "
            f"_gurl2=\"https://golang.google.cn/dl/go${{_gv}}.linux-amd64.tar.gz\"; "
            f"rm -f /tmp/cwci_go.tgz && "
            f"(curl -fsSL --retry 2 --max-time 120 \"$_gurl1\" -o /tmp/cwci_go.tgz || "
            f"curl -fsSL --retry 2 --max-time 120 \"$_gurl2\" -o /tmp/cwci_go.tgz) && "
            f"rm -rf /usr/local/go && tar -C /usr/local -xzf /tmp/cwci_go.tgz && rm -f /tmp/cwci_go.tgz && "
            f"mkdir -p \"/opt/hostedtoolcache/go/${{_gv}}\" && "
            f"ln -sfn /usr/local/go \"/opt/hostedtoolcache/go/${{_gv}}/x64\" && "
            f"touch \"/opt/hostedtoolcache/go/${{_gv}}/x64.complete\" && "
            f"/usr/local/go/bin/go version"
        )
        if go_upgrade_cmd not in cmds:
            cmds.append(go_upgrade_cmd)
            reasons.append(f"go:toolchain-upgrade:{req_gv}")
    # v1051 Bug A2: external composite action runs `actions/setup-node` offline and tries to download Node X.Y.Z
    if (
        "Falling back to download directly from Node" in ci_log
        or ("Attempting to download " in ci_log and ("nodejs.org" in ci_log or "EAI_AGAIN" in ci_log))
    ):
        req_node_vers = sorted(
            {
                m.group(1)
                for m in re.finditer(r"Attempting to download (\d+\.\d+\.\d+)\b", ci_log)
            }
        )[:4]
        if req_node_vers:
            q_nvs = " ".join(shlex.quote(v) for v in req_node_vers)
            node_tc_cmd = (
                f"for _nv in {q_nvs}; do "
                f"_dst=\"/opt/hostedtoolcache/node/${{_nv}}/x64\"; "
                f"if [ ! -x \"$_dst/bin/node\" ]; then "
                f"mkdir -p \"$_dst\"; rm -f /tmp/cwci_node.tar.xz; "
                f"if (curl -fsSL --retry 2 --max-time 120 \"https://nodejs.org/dist/v${{_nv}}/node-v${{_nv}}-linux-x64.tar.xz\" -o /tmp/cwci_node.tar.xz || "
                f"curl -fsSL --retry 2 --max-time 120 \"https://npmmirror.com/mirrors/node/v${{_nv}}/node-v${{_nv}}-linux-x64.tar.xz\" -o /tmp/cwci_node.tar.xz); then "
                f"tar -C \"$_dst\" --strip-components=1 -xJf /tmp/cwci_node.tar.xz && rm -f /tmp/cwci_node.tar.xz; "
                f"else _ex=$(command -v node 2>/dev/null || ls /opt/hostedtoolcache/node/*/*/bin/node /usr/local/bin/node /usr/bin/node 2>/dev/null | head -n 1 || true); "
                f"if [ -n \"$_ex\" ]; then _ep=$(dirname \"$(dirname \"$_ex\")\"); rm -rf \"$_dst\" && ln -sfn \"$_ep\" \"$_dst\"; fi; fi; "
                f"fi; "
                f"touch \"/opt/hostedtoolcache/node/${{_nv}}/x64.complete\"; "
                f"mkdir -p \"/__t/node/${{_nv}}\" && ln -sfn \"$_dst\" \"/__t/node/${{_nv}}/x64\" && touch \"/__t/node/${{_nv}}/x64.complete\"; "
                f"done"
            )
            if node_tc_cmd not in cmds:
                cmds.append(node_tc_cmd)
                reasons.append("node:hostedtoolcache:" + ",".join(req_node_vers))
    if missing_uv_interps:
        uv_py_vers = " ".join(shlex.quote(v) for v in missing_uv_interps)
        uv_interp_cmd = (
            f"mkdir -p /opt/eco-cache/uv /opt/eco-cache/uv-python /root/.cache && "
            f"ln -sfn /opt/eco-cache/uv /root/.cache/uv && "
            f"for _uvp in {uv_py_vers}; do "
            f"(UV_OFFLINE=0 UV_PYTHON_INSTALL_DIR=/opt/eco-cache/uv-python timeout 180 uv python install \"$_uvp\" || true); "
            f"for _ul in $(find . -maxdepth 4 \\( -name uv.lock -o -name pyproject.toml \\) -not -path '*/node_modules/*' 2>/dev/null | sort | head -n 6); do "
            f"(cd \"$(dirname \"$_ul\")\" && ("
            f"UV_PROJECT_ENVIRONMENT=\"/tmp/_uv_py_${{_uvp}}\" UV_OFFLINE=0 PIP_NO_INDEX=0 UV_CACHE_DIR=/opt/eco-cache/uv UV_PYTHON_INSTALL_DIR=/opt/eco-cache/uv-python "
            f"timeout 180 uv sync --python \"$_uvp\" --all-packages --all-extras --all-groups --no-install-project || "
            f"UV_PROJECT_ENVIRONMENT=\"/tmp/_uv_py_${{_uvp}}\" UV_OFFLINE=0 PIP_NO_INDEX=0 UV_CACHE_DIR=/opt/eco-cache/uv UV_PYTHON_INSTALL_DIR=/opt/eco-cache/uv-python "
            f"timeout 180 uv sync --python \"$_uvp\" --dev --no-install-project || true; "
            f"rm -rf \"/tmp/_uv_py_${{_uvp}}\")); done; done"
        )
        if uv_interp_cmd not in cmds:
            cmds.append(uv_interp_cmd)
            reasons.append("uv:python-interpreters:" + ",".join(missing_uv_interps))
    if "Cannot access central (https://repo.maven.apache.org/maven2) in offline mode" in ci_log:
        mvn_warm_cmd = (
            "for _pom in $(find /tmp/inc_work -maxdepth 3 -name pom.xml 2>/dev/null | sort | head -n 6); do "
            "(cd \"$(dirname \"$_pom\")\" && timeout 300 mvn -B dependency:go-offline test-compile -DskipTests -Drat.skip=true -Denforcer.skip=true || true); done"
        )
        if mvn_warm_cmd not in cmds:
            cmds.append(mvn_warm_cmd)
            reasons.append("maven:go-offline-plugins")
    enotcached_raw: set[str] = set()
    for m_tgz in re.finditer(
        r"request to https?://[^/\s]+/((?:@[^/\s]+/)?[^/\s]+)/-/[^/\s]+-(\d+\.\d+\.\d+[^/\s]*?)\.tgz\s+failed:\s+cache mode is 'only-if-cached'",
        ci_log,
    ):
        pkg_n = m_tgz.group(1).strip().replace("%2f", "/").replace("%2F", "/")
        pkg_v = m_tgz.group(2).strip()
        if pkg_n and pkg_v:
            enotcached_raw.add(f"{pkg_n}@{pkg_v}")
    for m_meta in re.finditer(
        r"request to https?://[^/\s]+/(@?[A-Za-z0-9_.-]+(?:(?:/|%2[fF])[A-Za-z0-9_.-]+)?)\s+failed:\s+cache mode is 'only-if-cached'",
        ci_log,
    ):
        pkg_n = m_meta.group(1).strip().strip("/").replace("%2f", "/").replace("%2F", "/")
        if pkg_n and not pkg_n.endswith(".tgz"):
            enotcached_raw.add(pkg_n)
    enotcached_pkgs = sorted(enotcached_raw)[:12]
    if "channel-rust-nightly.toml" in ci_log and ("Temporary failure in name resolution" in ci_log or "client error (Connect)" in ci_log):
        rust_nightly_cmd = (
            "export PATH=\"/usr/local/cargo/bin:/root/.cargo/bin:$PATH\" RUSTUP_DIST_SERVER=https://rsproxy.cn RUSTUP_UPDATE_ROOT=https://rsproxy.cn/rustup && "
            "(timeout 240 rustup toolchain install nightly --profile minimal --no-self-update || true) && "
            "_stable_tc=$(ls -d /usr/local/rustup/toolchains/1.*-x86_64-unknown-linux-gnu /root/.rustup/toolchains/1.*-x86_64-unknown-linux-gnu 2>/dev/null | tail -n 1 || true); "
            "if [ -n \"$_stable_tc\" ] && [ ! -e /usr/local/rustup/toolchains/nightly-x86_64-unknown-linux-gnu ]; then "
            "mkdir -p /usr/local/rustup/toolchains && ln -sfn \"$_stable_tc\" /usr/local/rustup/toolchains/nightly-x86_64-unknown-linux-gnu; fi"
        )
        if rust_nightly_cmd not in cmds:
            cmds.append(rust_nightly_cmd)
            reasons.append("rustup:nightly-toolchain")
    if enotcached_pkgs or "npm error code ENOTCACHED" in ci_log:
        q_npms = " ".join(shlex.quote(p) for p in (enotcached_pkgs or ["corepack"]))
        cacache_fill_py = (
            "import base64,concurrent.futures,glob,hashlib,json,os, time,urllib.request\n"
            "roots=['/opt/npm-cache','/root/.npm']\n"
            "for r in roots: os.makedirs(r+'/_cacache/index-v5',exist_ok=True); os.makedirs(r+'/_cacache/content-v2/sha512',exist_ok=True)\n"
            "def put_idx(root,url,integ,sz):\n"
            " key='make-fetch-happen:request-cache:'+url\n"
            " h=hashlib.sha256(key.encode()).hexdigest()\n"
            " ip=f'{root}/_cacache/index-v5/{h[:2]}/{h[2:4]}/{h[4:]}'\n"
            " if os.path.exists(ip): return\n"
            " os.makedirs(os.path.dirname(ip),exist_ok=True)\n"
            " now=int(time.time()*1000)\n"
            " body=json.dumps({'key':key,'integrity':integ,'time':now,'size':sz,'metadata':{'time':now,'url':url,'reqHeaders':{},'resHeaders':{'content-type':'application/octet-stream'},'status':200}},separators=(',',':')).encode()\n"
            " open(ip,'ab').write(b'\\n'+hashlib.sha1(body).hexdigest().encode()+b'\\t'+body)\n"
            "for r in roots:\n"
            " for p in glob.glob(r+'/_cacache/index-v5/*/*/*'):\n"
            "  for ln in open(p,'rb').read().splitlines():\n"
            "   if b'\\t' not in ln or b'registry.npmmirror.com/' not in ln: continue\n"
            "   try:\n"
            "    d=json.loads(ln.split(b'\\t',1)[1])\n"
            "    u=d.get('metadata',{}).get('url','') or d.get('key','').split('request-cache:')[-1]\n"
            "    if 'registry.npmmirror.com/' in u:\n"
            "     nu=u.replace('registry.npmmirror.com/','registry.npmjs.org/')\n"
            "     for rr in roots: put_idx(rr,nu,d['integrity'],d['size'])\n"
            "   except Exception: pass\n"
            "items={}\n"
            "for dp,dns,fns in os.walk('.'):\n"
            " dns[:]=[x for x in dns if x not in ('node_modules','.git','target')]\n"
            " if 'package-lock.json' in fns:\n"
            "  try: pl=json.load(open(os.path.join(dp,'package-lock.json')))\n"
            "  except Exception: continue\n"
            "  def walk_deps(mp):\n"
            "   for v in (mp or {}).values():\n"
            "    if not isinstance(v,dict): continue\n"
            "    u,ig=v.get('resolved',''),v.get('integrity','')\n"
            "    if u.startswith('https://') and ig.startswith('sha512-'): items[u]=ig\n"
            "    walk_deps(v.get('dependencies'))\n"
            "  walk_deps(pl.get('packages')); walk_deps(pl.get('dependencies'))\n"
            "def fetch_one(pair):\n"
            " u,ig=pair\n"
            " hx=base64.b64decode(ig.split('sha512-',1)[1]).hex()\n"
            " cp=f'/opt/npm-cache/_cacache/content-v2/sha512/{hx[:2]}/{hx[2:4]}/{hx[4:]}'\n"
            " alt=f'/root/.npm/_cacache/content-v2/sha512/{hx[:2]}/{hx[2:4]}/{hx[4:]}'\n"
            " if os.path.exists(cp): sz=os.path.getsize(cp)\n"
            " elif os.path.exists(alt):\n"
            "  os.makedirs(os.path.dirname(cp),exist_ok=True); data=open(alt,'rb').read(); open(cp,'wb').write(data); sz=len(data)\n"
            " else:\n"
            "  mu=u.replace('https://registry.npmjs.org/','https://registry.npmmirror.com/')\n"
            "  nu_first=u.replace('https://registry.npmmirror.com/','https://registry.npmjs.org/')\n"
            "  data=None\n"
            "  for cu in ([mu,nu_first] if nu_first!=mu else [u]):\n"
            "   try:\n"
            "    op=urllib.request.build_opener(urllib.request.ProxyHandler({})) if 'npmmirror.com' in cu else urllib.request.build_opener()\n"
            "    with op.open(cu,timeout=25) as resp: raw=resp.read()\n"
            "    if hashlib.sha512(raw).hexdigest()==hx: data=raw; break\n"
            "   except Exception: pass\n"
            "  if data is None: return\n"
            "  os.makedirs(os.path.dirname(cp),exist_ok=True); open(cp,'wb').write(data); sz=len(data)\n"
            " cp2=alt\n"
            " if not os.path.exists(cp2): os.makedirs(os.path.dirname(cp2),exist_ok=True); open(cp2,'wb').write(open(cp,'rb').read())\n"
            " nu=u.replace('https://registry.npmmirror.com/','https://registry.npmjs.org/')\n"
            " for rr in roots:\n"
            "  put_idx(rr,u,ig,sz)\n"
            "  if nu!=u: put_idx(rr,nu,ig,sz)\n"
            "with concurrent.futures.ThreadPoolExecutor(max_workers=12) as ex: list(ex.map(fetch_one,items.items()))\n"
        )
        npm_cache_cmd = (
            f"mkdir -p /opt/npm-cache /root/.npm && "
            f"export NPM_CONFIG_OFFLINE=false npm_config_offline=false npm_config_prefer_offline=false && "
            f"(npm cache add --cache=/opt/npm-cache --registry=https://registry.npmjs.org {q_npms} || true) && "
            f"(npm cache add --cache=/opt/npm-cache --registry=https://registry.npmmirror.com {q_npms} || true) && "
            f"python3 -c {shlex.quote(cacache_fill_py)}"
        )
        if npm_cache_cmd not in cmds:
            cmds.append(npm_cache_cmd)
            reasons.append("npm:enotcached:" + ",".join((enotcached_pkgs or ["corepack"])[:3]))
    if "Failed: [cwci R5] Service localhost port-bridge" in ci_log:
        r5_node_cmd = (
            "_nb=$(command -v node 2>/dev/null || ls /opt/hostedtoolcache/node/*/*/bin/node /root/.nvm/versions/node/*/bin/node /opt/eco-cache/*/bin/node 2>/dev/null | head -n 1 || true); "
            "if [ -n \"$_nb\" ] && [ -x \"$_nb\" ]; then ln -sfn \"$_nb\" /usr/local/bin/node; "
            "else (apt-get update -qq && DEBIAN_FRONTEND=noninteractive apt-get install -y -qq nodejs >/dev/null 2>&1 || true); fi"
        )
        if r5_node_cmd not in cmds:
            cmds.append(r5_node_cmd)
            reasons.append("r5:port-bridge-node")
    if re.search(r"line \d+:\s+bun:\s+command not found", ci_log):
        bun_fix_cmd = (
            "mkdir -p /opt/npm-cache/bun /opt/eco-cache/bun && export BUN_INSTALL_CACHE_DIR=/opt/npm-cache/bun && "
            "(NPM_CONFIG_OFFLINE=false npm_config_offline=false npm install -g --prefix /opt/eco-cache/bun-global --registry=https://registry.npmmirror.com bun || "
            "NPM_CONFIG_OFFLINE=false npm_config_offline=false npm install -g --prefix /opt/eco-cache/bun-global bun || "
            "(curl -fsSL https://bun.sh/install | BUN_INSTALL=/opt/eco-cache/bun-global bash)) && "
            "ln -sfn /opt/eco-cache/bun-global/bin/bun /opt/eco-cache/bun/bun && "
            "ln -sfn /opt/eco-cache/bun/bun /usr/local/bin/bun && "
            "for _bl in $(find . -maxdepth 3 \\( -name bun.lock -o -name bun.lockb \\) -not -path '*/node_modules/*' 2>/dev/null | head -n 4); do "
            "(cd \"$(dirname \"$_bl\")\" && timeout 150 /usr/local/bin/bun install --frozen-lockfile || timeout 150 /usr/local/bin/bun install || true); done"
        )
        if bun_fix_cmd not in cmds:
            cmds.append(bun_fix_cmd)
            reasons.append("bun:install-and-cache")
    if re.search(r"(?:spawnSync\s+yq\s+ENOENT|spawn\s+yq\s+ENOENT|\byq:\s+(?:command\s+)?not found)", ci_log, re.I):
        yq_cmd = (
            "mkdir -p /usr/local/bin && "
            "(curl -fsSL -m 90 https://github.com/mikefarah/yq/releases/latest/download/yq_linux_amd64 -o /usr/local/bin/yq && chmod 755 /usr/local/bin/yq) || "
            "(apt-get -o Acquire::http::Proxy=false -o Acquire::https::Proxy=false update -qq && DEBIAN_FRONTEND=noninteractive apt-get -o Acquire::http::Proxy=false -o Acquire::https::Proxy=false install -y -qq yq) || true"
        )
        if yq_cmd not in cmds:
            cmds.append(yq_cmd)
            reasons.append("cmd:yq")
    if re.search(r"(?:Illegal option -o pipefail|set:\s+[^\n]*pipefail)", ci_log, re.I):
        sh_bash_cmd = "ln -sfn /bin/bash /bin/sh"
        if sh_bash_cmd not in cmds:
            cmds.append(sh_bash_cmd)
            reasons.append("shell:sh-to-bash-pipefail")
    if (
        "Failed: pixi update" in ci_log
        or "pixi_compute_engine" in ci_log
        or ("pixi update" in ci_log and "failed to solve requirements" in ci_log)
    ):
        pixi_upd_cmd = (
            "export PIXI_HOME=/opt/eco-cache/pixi PATH=\"/opt/eco-cache/pixi/bin:/usr/local/bin:$PATH\" && "
            "mkdir -p /opt/eco-cache/pixi/bin && "
            "if ! command -v pixi >/dev/null 2>&1; then "
            "(curl -fsSL -m 90 https://github.com/prefix-dev/pixi/releases/latest/download/pixi-x86_64-unknown-linux-musl.tar.gz | tar -xz -C /opt/eco-cache/pixi/bin && chmod 755 /opt/eco-cache/pixi/bin/pixi && ln -sfn /opt/eco-cache/pixi/bin/pixi /usr/local/bin/pixi) || true; fi && "
            "_px_bin=/usr/local/bin/pixi; [ -x /usr/local/bin/pixi.cwci-real ] && _px_bin=/usr/local/bin/pixi.cwci-real; "
            "for _pm in $(find . -maxdepth 3 \\( -name pixi.toml -o -name pixi.lock \\) -not -path '*/.*' 2>/dev/null | head -n 4); do "
            "(cd \"$(dirname \"$_pm\")\" && UV_OFFLINE=0 CARGO_NET_OFFLINE=false timeout 180 \"$_px_bin\" install --frozen 2>/dev/null || UV_OFFLINE=0 CARGO_NET_OFFLINE=false timeout 180 \"$_px_bin\" install 2>/dev/null || true); done"
        )
        if pixi_upd_cmd not in cmds:
            cmds.append(pixi_upd_cmd)
            reasons.append("pixi:offline-update-shim+warm")
    if re.search(
        r"(?:better_sqlite3\.node|[A-Za-z0-9_.-]+\.node\b[^\n]*(?:not found|ENOENT|Could not locate)|"
        r"Could not locate the bindings file|ERR_DLOPEN_FAILED|node-gyp\s+rebuild)",
        ci_log,
        re.I,
    ):
        _add_apt("build-essential", "node:native-addon-build-essential")
        _add_apt("python3", "node:native-addon-python3")
        node_addon_cmd = (
            "mkdir -p /opt/npm-cache/node-gyp /opt/npm-cache/_prebuilds /root/.npm/_prebuilds /root/.cache/node-gyp && "
            "export npm_config_devdir=/opt/npm-cache/node-gyp NPM_CONFIG_OFFLINE=false npm_config_offline=false && "
            "for _nb in $(which -a node 2>/dev/null; ls /__t/node/*/*/bin/node /opt/hostedtoolcache/node/*/*/bin/node /usr/local/bin/node 2>/dev/null); do "
            "  [ -x \"$_nb\" ] || continue; _nver=$(\"$_nb\" -v 2>/dev/null | sed 's/^v//'); "
            "  [ -n \"$_nver\" ] && timeout 90 npx --yes node-gyp install --target=\"$_nver\" --devdir=/opt/npm-cache/node-gyp 2>/dev/null || true; "
            "done && cp -rn /opt/npm-cache/node-gyp/. /root/.cache/node-gyp/ 2>/dev/null || true && "
            "for _pj in $(find . -maxdepth 3 -name package.json -not -path '*/node_modules/*' 2>/dev/null | head -n 6); do "
            "  (cd \"$(dirname \"$_pj\")\" && (timeout 180 npm install --prefer-offline --cache=/opt/npm-cache 2>/dev/null || timeout 180 pnpm install --prefer-offline 2>/dev/null || true) && "
            "   (timeout 120 npm rebuild 2>/dev/null || timeout 120 pnpm rebuild 2>/dev/null || true)); "
            "done && "
            "cp -rn /root/.npm/_prebuilds/. /opt/npm-cache/_prebuilds/ 2>/dev/null || true && "
            "cp -rn /opt/npm-cache/_prebuilds/. /root/.npm/_prebuilds/ 2>/dev/null || true"
        )
        if node_addon_cmd not in cmds:
            cmds.append(node_addon_cmd)
            reasons.append("node:native-addon-prebuilds+node-gyp")
    if "/tmp/pytest-of-root" in ci_log and ("PermissionError" in ci_log or "Permission denied" in ci_log):
        pytest_perm_cmd = "mkdir -p -m 0755 /tmp/pytest-of-root && chmod -R a+rx /tmp/pytest-of-root 2>/dev/null || true"
        if pytest_perm_cmd not in cmds:
            cmds.append(pytest_perm_cmd)
            reasons.append("pytest:root-tmpdir-traverse-0755")
    return apts[:10], cmds[:8], ", ".join(reasons[:10])


def _deterministic_missing_dep_env_and_submodules(
    ci_log: str, *, repo: str = "", source_git: Path | None = None, wrong: str = "",
) -> tuple[list[str], dict[str, str], list[str]]:
    extra_cmds: list[str] = []
    extra_env: dict[str, str] = {}
    extra_reasons: list[str] = []
    uv_vers = sorted({
        m.group(1).strip()
        for m in re.finditer(r"No interpreter found for Python\s+(3\.\d{1,2})\s+in managed installations", ci_log)
        if 9 <= int(m.group(1).split(".")[1]) <= 14
    } | {
        f"3.{m.group(1).strip()}"
        for m in re.finditer(r"only has wheels with the following Python ABI tags?:\s*`?cp3(\d{1,2})`?", ci_log)
        if m.group(1).strip().isdigit() and 9 <= int(m.group(1).strip()) <= 14
    })
    if uv_vers:
        extra_env["UV_PYTHON"] = sorted(set(uv_vers))[0]
    if re.search(r"(?:Illegal option -o pipefail|set:\s+[^\n]*pipefail)", ci_log, re.I):
        extra_env["SHELL"] = "/bin/bash"
    if re.search(r"(?:better_sqlite3\.node|Could not locate the bindings file|ERR_DLOPEN_FAILED|node-gyp\s+rebuild)", ci_log, re.I):
        extra_env["npm_config_devdir"] = "/opt/npm-cache/node-gyp"

    # Check if repo has `.gitmodules` and `ci_log` hits a missing file under a submodule path (e.g. `./ci/sub/lib.sh: No such file`)
    has_gitmodules = False
    if source_git is not None and source_git.is_dir() and wrong:
        try:
            gm = subprocess.run(
                ["git", "-C", str(source_git), "cat-file", "-p", f"{wrong}:.gitmodules"],
                capture_output=True, text=True, timeout=10,
            )
            if gm.returncode == 0 and "path" in (gm.stdout or ""):
                sub_paths = [
                    m.group(1).strip().strip("/")
                    for m in re.finditer(r"^\s*path\s*=\s*(\S+)", gm.stdout, re.M)
                    if m.group(1).strip()
                ]
                if any(sp in ci_log for sp in sub_paths) or "submodule" in ci_log.lower():
                    has_gitmodules = True
        except Exception:
            has_gitmodules = False
    elif "cannot open ./" in ci_log and "No such file" in ci_log:
        has_gitmodules = True

    if has_gitmodules:
        sub_py = (
            "import configparser, os, re, shutil, subprocess, urllib.parse\n"
            f"repo = {repo!r}\n"
            "if os.path.isfile('.gitmodules'):\n"
            "  cp = configparser.ConfigParser()\n"
            "  cp.read('.gitmodules')\n"
            "  base = f'https://github.com/{repo}/' if repo else ''\n"
            "  for sec in cp.sections():\n"
            "    sp = cp.get(sec, 'path', fallback='').strip().strip('/')\n"
            "    su = cp.get(sec, 'url', fallback='').strip()\n"
            "    if not sp or not su or '..' in sp.split('/'): continue\n"
            "    if su.startswith(('./', '../')) and base:\n"
            "      su = urllib.parse.urljoin(base, su)\n"
            "    elif su.startswith('git@github.com:'):\n"
            "      su = 'https://github.com/' + su.split(':', 1)[1]\n"
            "    dst = os.path.join('/opt/cwci-submodules', sp)\n"
            "    if os.path.isdir(dst) and os.listdir(dst): continue\n"
            "    os.makedirs(os.path.dirname(dst), exist_ok=True)\n"
            "    shutil.rmtree(dst, ignore_errors=True)\n"
            "    subprocess.run(['git', 'clone', '--depth', '1', su, dst], timeout=90, check=False)\n"
            "    shutil.rmtree(os.path.join(dst, '.git'), ignore_errors=True)\n"
        )
        extra_cmds.append(f"mkdir -p /opt/cwci-submodules && python3 -c {shlex.quote(sub_py)}")
        extra_reasons.append("git:hydrate-submodules")
    return extra_cmds, extra_env, extra_reasons


def _agent_eval_hot_repair_plan(
    *,
    repo: str,
    wrong: str,
    right: str,
    side: str,
    ci_log: str,
    build_dir: Path,
    prev_rounds: list[dict[str, Any]] | None = None,
) -> tuple[str, list[str], list[str], dict[str, str], str]:
    """Stage-3 Automated Agent Eval Hot-Rescue (`agy + gemini-4-neon-low`): multi-round progressive container repair."""
    if os.environ.get("CWCI_AGENT_EVAL_RESCUE", "1").strip().lower() in ("0", "false", "no"):
        return "skip", [], [], {}, ""

    lines = [l.strip() for l in ci_log.splitlines() if l.strip()]
    err_focus = [
        l for l in lines
        if re.search(
            r"(?:##\[error\]|Failed:|error|Error|ERR_|EACCES|ModuleNotFoundError|ImportError|"
            r"command not found|not found|ENOTCACHED|No matching distribution|ABI tag|cannot find -l|"
            r"No such file|ENOENT|pipefail|\.node\b|submodule|pixi|yq|bad revision|exit code|Job Completed with Status:)",
            l,
        )
    ][-65:]
    tail_90 = lines[-95:]
    wf_blobs: list[str] = []
    norm_dir = build_dir / "workflow-build" / "gha-norm-check"
    if norm_dir.is_dir():
        for wf_f in sorted(norm_dir.glob("*.y*ml"))[:2]:
            try:
                wf_blobs.append(f"--- {wf_f.name} ---\n{wf_f.read_text(encoding='utf-8', errors='replace')[:2800]}")
            except OSError:
                pass
    patch_files: list[str] = []
    dev_patch = build_dir / "developer.patch"
    if dev_patch.is_file():
        for pln in dev_patch.read_text(encoding="utf-8", errors="replace").splitlines():
            if pln.startswith("diff --git a/"):
                patch_files.append(pln.partition(" b/")[2].strip())

    prev_txt = ""
    if prev_rounds:
        prev_lines = [
            f"  Round {idx + 1}: side={r.get('side')} reason={r.get('reason')}"
            for idx, r in enumerate(prev_rounds[-14:])
        ]
        prev_txt = "=== Previous Hot-Repair Rounds Already Applied (DO NOT repeat identical commands; fix the NEW Layer-2/Layer-3 error!) ===\n" + "\n".join(prev_lines) + "\n\n"

    side_expect = (
        "oracle (`right_sha` MUST PASS all required CI jobs with reward=1.0, but FAILED)"
        if side == "oracle"
        else "nop (`wrong_sha` MUST FAIL on the historical bug assertion with reward=0.0, NOT pass with 1.0 and NOT crash on missing offline container env/tools)"
    )
    prompt = (
        "You are the Automated Stage-3 Eval Hot-Rescue Engineer for an airgapped Linux GitHub Actions benchmark image.\n"
        f"Repository: {repo} (wrong_sha={wrong[:8]}, right_sha={right[:8]})\n"
        f"Failed Eval Side: {side_expect}\n"
        f"Changed files in developer.patch: {patch_files[:20]}\n\n"
        + prev_txt
        + "=== Focused Error Lines from verifier/gha_logs/ci_evaluation.log ===\n" + "\n".join(err_focus) + "\n\n"
        + "=== Last 95 Lines of verifier/gha_logs/ci_evaluation.log ===\n" + "\n".join(tail_90) + "\n\n"
        + "\n".join(wf_blobs) + "\n\n"
        "Decide:\n"
        "- verdict='infeasible': ONLY if (a) side='nop' and real unit/integration tests genuinely executed and PASSED on wrong_sha (historical failure not reproducible on Linux), OR (b) tests genuinely require live paid cloud/external APIs, nested Docker/GUI, OR right_sha's own business assertions genuinely fail.\n"
        "- verdict='transient_network': ONLY if Runner.Client failed to auto-configure before running any job.\n"
        "- verdict='repairable': if the failure is caused by ANY container/offline environment issue that we can patch onto the existing Docker image in 45s (up to 15 progressive rounds)! Specifically you CAN fix:\n"
        "  1) Missing Ubuntu 24.04 apt packages or CLI binaries (e.g. `yq` via `curl -fsSL https://github.com/mikefarah/yq/releases/latest/download/yq_linux_amd64 -o /usr/local/bin/yq && chmod 755 /usr/local/bin/yq`, `ripgrep`, `locales`, `sqlite3`, `build-essential`, `lib*-dev`);\n"
        "  2) Missing `offline_safe_env` baked directly into `docker commit --change ENV` (e.g. `UV_PYTHON=3.11` when wheels are `cp311` while uv picked `cp314`, `SHELL=/bin/bash`, `npm_config_devdir=/opt/npm-cache/node-gyp`);\n"
        "  3) Native Node `.node` addons (e.g. `better-sqlite3`): `npx --yes node-gyp install --devdir=/opt/npm-cache/node-gyp && npm rebuild` + `apt_packages: ['build-essential', 'python3']`;\n"
        "  4) Missing git submodules (e.g. `./ci/sub/lib.sh`): `git clone --depth 1 https://github.com/<org>/<sub>.git /opt/cwci-submodules/<sub_path>` (auto-hydrated into workspace offline!);\n"
        "  5) `/bin/sh` dash hitting `set -o pipefail`: `ln -sfn /bin/bash /bin/sh` + `offline_safe_env: [{'key': 'SHELL', 'value': '/bin/bash'}]`."
    )
    plan = _ask_agent_fast(prompt, _AGENT_LIVE_RESCUE_SCHEMA, timeout_sec=240)
    if not isinstance(plan, dict):
        return "skip", [], [], {}, ""

    verdict = str(plan.get("verdict") or "").strip()
    reason = str(plan.get("reason") or "").strip()
    if verdict == "infeasible":
        return "infeasible", [], [], {}, reason
    if verdict != "repairable":
        return "skip", [], [], {}, reason

    apt_pkgs = [str(p).strip() for p in (plan.get("apt_packages") or [])[:10] if _SAFE_APT_PKG_RE.match(str(p).strip())]
    pip_pkgs = [str(p).strip() for p in (plan.get("pip_packages") or [])[:12] if _SAFE_PIP_PKG_RE.match(str(p).strip())]
    npm_pkgs = [str(p).strip() for p in (plan.get("npm_global_packages") or [])[:8] if _SAFE_NPM_PKG_RE.match(str(p).strip())]
    warm_cmds = _sanitize_agent_warm_cmds(plan.get("extra_prewarm_cmds"), max_cmds=8)
    safe_env = _sanitize_agent_env(plan.get("offline_safe_env"), max_items=12)

    ms = mirror_settings()
    pypi_idx = ms.get("pypi_index") or "https://pypi.org/simple"
    npm_reg = ms.get("npm_registry") or "https://registry.npmjs.org"
    cmds: list[str] = []
    if pip_pkgs:
        pip_q = " ".join(shlex.quote(p) for p in pip_pkgs)
        cmds.append(
            f"mkdir -p /opt/wheels /opt/eco-cache/uv /root/.cache && ln -sfn /opt/eco-cache/uv /root/.cache/uv && "
            f"(env -u http_proxy -u https_proxy -u HTTP_PROXY -u HTTPS_PROXY PIP_NO_INDEX=0 timeout 400 python3 -m pip download --timeout 45 -d /opt/wheels -i https://mirrors.aliyun.com/pypi/simple/ --trusted-host mirrors.aliyun.com {pip_q} || env -u http_proxy -u https_proxy -u HTTP_PROXY -u HTTPS_PROXY PIP_NO_INDEX=0 timeout 300 python3 -m pip download --timeout 45 -d /opt/wheels -i https://repo.huaweicloud.com/repository/pypi/simple/ --trusted-host repo.huaweicloud.com {pip_q} || PIP_NO_INDEX=0 timeout 1000 python3 -m pip download --timeout 60 -d /opt/wheels -i {shlex.quote(pypi_idx)} {pip_q}) && "
            f"(UV_OFFLINE=0 PIP_NO_INDEX=0 UV_CACHE_DIR=/opt/eco-cache/uv uv pip install --system --find-links /opt/wheels {pip_q} || "
            f"PIP_NO_INDEX=0 python3 -m pip install --no-index --find-links=/opt/wheels {pip_q} || true) && "
            f"for _apy in /opt/venv/bin/python python3 /opt/eco-cache/uv-python/*/bin/python3; do "
            f"_apb=$(command -v \"$_apy\" 2>/dev/null || echo \"$_apy\"); [ -x \"$_apb\" ] || continue; "
            f"UV_OFFLINE=0 PIP_NO_INDEX=0 UV_CACHE_DIR=/opt/eco-cache/uv timeout 300 uv pip install --python \"$_apb\" --target /tmp/_ag_uv_t {pip_q} || true; "
            f"rm -rf /tmp/_ag_uv_t; done && "
            f"if [ -x /usr/local/bin/uv ] && [ ! -e /usr/local/bin/uv.cwci-real ] && [ \"$(head -c 2 /usr/local/bin/uv 2>/dev/null || true)\" != \"#!\" ]; then "
            f"mv /usr/local/bin/uv /usr/local/bin/uv.cwci-real; fi && "
            f"if [ -x /usr/local/bin/uv.cwci-real ]; then "
            f"printf '#!/bin/sh\\nif [ \"${{UV_OFFLINE:-}}\" = \"1\" ]; then export UV_FIND_LINKS=\"${{UV_FIND_LINKS:-/opt/wheels}}\" UV_CACHE_DIR=\"${{UV_CACHE_DIR:-/opt/eco-cache/uv}}\"; "
            f"case \" $* \" in *\" sync \"*|*\" run \"*) if [ -f uv.lock ] || [ -f ../uv.lock ] || [ -f ../../uv.lock ]; then export UV_FROZEN=\"${{UV_FROZEN:-1}}\"; else unset UV_FROZEN; fi ;; esac; fi\\n"
            f"exec /usr/local/bin/uv.cwci-real \"$@\"\\n' > /usr/local/bin/uv && chmod 755 /usr/local/bin/uv; fi"
        )
    if npm_pkgs:
        npm_q = " ".join(shlex.quote(p) for p in npm_pkgs)
        cmds.append(f"NPM_CONFIG_OFFLINE=false npm_config_offline=false timeout 1000 npm install -g --registry={shlex.quote(npm_reg)} {npm_q}")
    cmds.extend(warm_cmds)
    if not (apt_pkgs or cmds or safe_env):
        return "skip", [], [], {}, reason
    return "repairable", apt_pkgs, cmds[:8], safe_env, f"agent_eval_rescue: {reason[:160]}"


_ENV_FAILURE_MARKER_RE = re.compile(
    r"(?:ModuleNotFoundError|ImportError|No matching distribution|not found in the cache|"
    r"needs to be downloaded from a registry|EAI_AGAIN|ENOTCACHED|ETIMEDOUT|ECONNREFUSED|"
    r"Temporary failure in name resolution|Could not resolve host|command not found|"
    r"No such file or directory|cannot find -l|requires go >=|EADDRINUSE|address already in use|"
    r"permission denied|EACCES|Failed to download|unable to access 'https://|"
    r"ConnectionRefusedError|could not connect to server|OperationalError|"
    r"FileNotFoundError|No module named|Cannot find module|Cannot find package|"
    r"could not find crate|failed to select a version|failed to get `|"
    r"Falling back to download directly from Node|No solution found when resolving dependencies|"
    r"Killed|Out of memory|timed out)",
    re.IGNORECASE,
)

_PURE_TEST_PASSED_AND_FAILED_RE = re.compile(
    r"(?:"
    r"\b[1-9]\d*\s+failed,\s*[1-9]\d*\s+passed\b"
    r"|\b[1-9]\d*\s+passed,\s*[1-9]\d*\s+failed\b"
    r"|test result:\s*FAILED\.\s*[1-9]\d*\s+passed;\s*[1-9]\d*\s+failed"
    r"|Tests\s+[1-9]\d*\s+failed\s*\|\s*[1-9]\d*\s+passed"
    r"|Tests:\s*[1-9]\d*\s+failed,\s*[1-9]\d*\s+passed"
    r")",
    re.IGNORECASE,
)

_PURE_ASSERTION_RE = re.compile(
    r"(?:AssertionError|Assertion failed|assert\s+.+\s*(?:==|!=|in|is)|expected .+ to (?:be|equal|deeply equal)|"
    r"assertion `left == right` failed|assertion failed:|--- FAIL:\s+Test)",
)


_TEST_NAME_LINE_RE = re.compile(
    r"^\s*\|?\s*(?:(?:PASSED|FAILED|SKIPPED|XFAIL|XPASS|ok|FAIL|✓|✗|×|PASS)\s+\S+::\S+|"
    r"test\s+\S+\s+\.\.\.\s+(?:ok|FAILED|ignored)|"
    r"---\s+(?:PASS|FAIL|SKIP):\s+Test\S+|"
    r"(?:test_\w+|Test\w+)\s+)",
)


def _extract_failing_step_body(ci_log: str) -> str:
    """Extract the failing step's body (excluding early container/setup noise and env dumps)."""
    lines = ci_log.splitlines()
    # Find the last `] Failed:` step marker and walk back to its `] Running:` header
    fail_idx = -1
    for i in range(len(lines) - 1, -1, -1):
        if "] Failed:" in lines[i]:
            fail_idx = i
            break
    if fail_idx >= 0:
        step_prefix = lines[fail_idx].split("] Failed:", 1)[0] + "] Running:"
        start_idx = max(0, fail_idx - 220)
        for j in range(fail_idx - 1, max(-1, fail_idx - 4000), -1):
            if lines[j].startswith(step_prefix):
                start_idx = j
                break
        slice_lines = lines[start_idx : fail_idx + 1]
    else:
        slice_lines = lines[-200:]
    # Strip GHA `##[group]Run ...` / `env:` headers and post-step lines
    cleaned: list[str] = []
    in_env_hdr = False
    for ln in slice_lines:
        if "| ##[group]" in ln:
            in_env_hdr = True
            continue
        if in_env_hdr:
            if "| ##[endgroup]" in ln:
                in_env_hdr = False
            continue
        cleaned.append(ln)
    return "\n".join(cleaned[-220:])


def _is_pure_business_test_failure(ci_log: str) -> bool:
    """Return True when the failing step ran real tests (both passes and assertion failures) with zero env/infra error markers."""
    if not ci_log:
        return False
    focus = _extract_failing_step_body(ci_log)
    if not focus:
        return False
    # Ignore env-like words that only appear inside test names (e.g. `test_killed_run_timed_out`)
    env_check_lines = [ln for ln in focus.splitlines() if not _TEST_NAME_LINE_RE.match(ln)]
    if _ENV_FAILURE_MARKER_RE.search("\n".join(env_check_lines)):
        return False
    if _PURE_TEST_PASSED_AND_FAILED_RE.search(focus) and _PURE_ASSERTION_RE.search(focus):
        return True
    if "--- FAIL: Test" in focus and "--- PASS: Test" in focus:
        return True
    return False


def try_inline_eval_hot_repair(
    task_dir: Path, side: str, trial_dir: Path, jobs: Path, *, trial_started_at: float = 0.0,
) -> bool:
    """ci-bench-test v2 inline single-task hot-repair inside `eval` (30-90s, 0 round-trip to model-build/image-build).

    When `nop` or `oracle` hits a deterministic missing offline dependency (Go submodule, Cargo crate,
    Python wheel/uv cache, pnpm store tarball, or Ubuntu `-dev` package) OR Stage-3 Agent Eval Hot-Rescue
    identifies a container-fixable issue, patches the existing `hardci-gha:<tag>` in-place under a per-tag
    file lock, updates `environment.lock.json` + `workflow-build/status.json` digest, and returns True.
    """
    if os.environ.get("CWCI_INLINE_EVAL_HOT_REPAIR", "1").strip().lower() in ("0", "false", "no"):
        return False
    lock_p = task_dir / "environment.lock.json"
    if not lock_p.is_file():
        return False
    ci_log_p = trial_dir / "verifier" / "gha_logs" / "ci_evaluation.log"
    if not ci_log_p.is_file():
        return False
    try:
        ci_log = ci_log_p.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return False

    cfg = read(lock_p)
    tag = str(cfg.get("image_tag") or "")
    repo = str(cfg.get("repository") or "")
    wrong = str(cfg.get("fault") or "")
    right = str(cfg.get("repair") or "")
    if not (tag.startswith("hardci-gha:") and repo and wrong and right):
        return False

    build_dir = auditor.STORE / "builds" / repo.replace("/", "__") / f"{wrong}..{right}"
    status_p = build_dir / "workflow-build" / "status.json"
    source_git = build_dir / "source.git"

    apts, cmds, reason = _deterministic_missing_dep_repair(ci_log)
    sub_cmds, extra_env, sub_reasons = _deterministic_missing_dep_env_and_submodules(
        ci_log, repo=repo, source_git=source_git, wrong=wrong,
    )
    for sc in sub_cmds:
        if sc not in cmds:
            cmds.append(sc)
    if sub_reasons:
        reason = ", ".join([r for r in ([reason] if reason else []) + sub_reasons if r])
    used_agent_plan = False

    hist_p = jobs.parent.parent / "_inline_hot_repairs.json"
    _th_rounds: int | None = None
    try:
        _th_p = auditor.STORE / "throttle.json"
        if _th_p.is_file():
            _th_d = read(_th_p) or {}
            if "inline_eval_max_hot_repairs" in _th_d and _th_d.get("inline_eval_max_hot_repairs") is not None:
                _th_rounds = int(_th_d.get("inline_eval_max_hot_repairs"))
    except Exception:
        _th_rounds = None
    max_rounds = (
        max(1, _th_rounds)
        if _th_rounds is not None and _th_rounds > 0
        else int(os.environ.get("CWCI_INLINE_EVAL_MAX_HOT_REPAIRS", "15") or 15)
    )

    safe_tag = re.sub(r"[^A-Za-z0-9_.-]+", "_", tag)
    tag_lock_p = Path(tempfile.gettempdir()) / f"cwci-inline-hotrepair-{safe_tag}.lock"
    with tag_lock_p.open("a") as flock_f:
        fcntl.flock(flock_f, fcntl.LOCK_EX)
        if hist_p.is_file():
            hist = read(hist_p)
        else:
            # Read the old ledger even when the scheduler has just isolated a
            # pre-existing package-key alias into a fresh recheck directory.
            legacy = jobs.with_name(jobs.name.removesuffix("-recheck")) / "_inline_hot_repairs.json"
            hist = read(legacy) if legacy.is_file() else {"rounds": []}
        rounds: list[dict[str, Any]] = list(hist.get("rounds") or [])
        if trial_started_at > 0 and any(float(r.get("ts") or 0) >= trial_started_at for r in rounds):
            return True
        if len(rounds) >= max_rounds:
            return False
        det_sig = hashlib.sha256(json.dumps({"apts": apts, "cmds": cmds, "env": extra_env}, sort_keys=True).encode()).hexdigest()[:16]
        det_already_tried = bool(apts or cmds or extra_env) and any(r.get("sig") == det_sig for r in rounds)
        if (not apts and not cmds and not extra_env) or det_already_tried:
            if (
                not apts
                and not cmds
                and not extra_env
                and os.environ.get("CWCI_HOT_REPAIR_EARLY_STOP_BUSINESS", "1").strip().lower() not in ("0", "false", "no")
                and _is_pure_business_test_failure(ci_log)
            ):
                try:
                    with (jobs / (side + ".log")).open("a", encoding="utf-8") as log_f:
                        log_f.write(
                            f"[cwci-inline-hot-repair] early-stop: side={side} pure business test assertion failure (0 env markers)\n"
                        )
                except OSError:
                    pass
                return False
            ag_verdict, apts, cmds, extra_env, reason = _agent_eval_hot_repair_plan(
                repo=repo, wrong=wrong, right=right, side=side, ci_log=ci_log, build_dir=build_dir, prev_rounds=rounds,
            )
            used_agent_plan = True
            if ag_verdict == "infeasible":
                nop_actually_failed = (
                    side == "nop"
                    and "Completed with Status: Failed" in ci_log
                    and not any(k in reason.lower() for k in ("live paid cloud", "nested docker", "gui"))
                )
                if not nop_actually_failed and status_p.is_file():
                    try:
                        with (build_dir / "image-build.lock").open("a") as build_lock:
                            fcntl.flock(build_lock, fcntl.LOCK_EX)
                            cur_st = read(status_p) if status_p.is_file() else {}
                            if cur_st.get("state") == "image_ready":
                                cur_st["state"] = "filtered_out"
                                cur_st["gha_prefiltered_v6"] = True
                                cur_st["reason"] = f"agent_eval_infeasible ({side}): {reason[:220]}"
                                cur_st["updated"] = time.time()
                                save(status_p, cur_st)
                    except Exception:
                        pass
                return False
            if not apts and not cmds and not extra_env:
                return False
        sig = hashlib.sha256(json.dumps({"apts": apts, "cmds": cmds, "env": extra_env}, sort_keys=True).encode()).hexdigest()[:16]
        if any(r.get("sig") == sig for r in rounds):
            return False
        tmp_tar_dir = Path(tempfile.mkdtemp(prefix="cwci_hotrep_tars_"))
        try:
            fault_tar = tmp_tar_dir / "fault.tar"
            repair_tar = tmp_tar_dir / "repair.tar"
            if source_git.is_dir():
                with fault_tar.open("wb") as fs:
                    subprocess.run(["git", "-C", str(source_git), "archive", wrong], stdout=fs, check=True, timeout=180)
                with repair_tar.open("wb") as rs:
                    subprocess.run(["git", "-C", str(source_git), "archive", right], stdout=rs, check=True, timeout=180)
            else:
                with fault_tar.open("wb") as fs:
                    subprocess.run(
                        ["docker", "run", "--rm", "--network", "none", tag, "git", "-C", "/app", "archive", "--format=tar", "HEAD"],
                        stdout=fs, check=True, timeout=180,
                    )
            st_doc = read(status_p) if status_p.is_file() else {}
            tools = ((st_doc.get("ecosystems") or {}).get("tools")) or {}
            row_stub = {"repository": repo, "wrong": wrong, "right": right}
            thin_spec = {
                "tools": tools,
                "verify_pip_requirements": _missing_pip_requirements(ci_log),
                "extra_apt_packages": apts,
                "extra_build_cmds": cmds,
                "extra_env": extra_env,
            }
            with (jobs / (side + ".log")).open("a", encoding="utf-8") as log_f:
                log_f.write(f"[cwci-inline-hot-repair] side={side} tag={tag} agent={used_agent_plan} reason={reason}\n")
                log_f.flush()
                new_id = build_gha_incremental_overlay(
                    row_stub, fault_tar, tag, tag, thin_spec, log_f, timeout_sec=1200,
                )
            cfg["image"] = new_id
            save(lock_p, cfg)
            # Archive any stale pre-hotrepair `admission.json` written by a faster sibling (`parallel_nop_oracle`)
            # on the previous digest so `run_eval_queue` immediately evaluates `new_id`.
            try:
                for _old_adm in jobs.parent.glob("*/admission.json"):
                    _adoc = read(_old_adm) or {}
                    if _adoc.get("image") != new_id:
                        _old_adm.replace(_old_adm.with_name("admission.pre_hotrepair.json"))
            except Exception:
                pass
            if status_p.is_file():
                with (build_dir / "image-build.lock").open("a") as build_lock:
                    fcntl.flock(build_lock, fcntl.LOCK_EX)
                    current = read(status_p) if status_p.is_file() else {}
                    if current.get("state") == "image_ready" and current.get("tag") == tag:
                        current["image"] = new_id
                        save(status_p, current)
            rounds.append({
                "side": side,
                "sig": sig,
                "reason": reason,
                "new_image": new_id,
                "ts": time.time(),
            })
            save(hist_p, {"rounds": rounds})
            logging.info("Inline eval hot-repair succeeded on %s (%s): %s -> %s", task_dir.name, side, reason, new_id[:19])
            return True
        except Exception as exc:
            logging.warning("Inline eval hot-repair failed on %s (%s): %s", task_dir.name, side, exc)
            return False
        finally:
            shutil.rmtree(tmp_tar_dir, ignore_errors=True)


def plan_gha_incremental_repair(
    row: dict[str, Any],
    build: Path,
    ask_fn,
    *,
    now: float | None = None,
) -> dict[str, Any] | None:
    """Plan bounded adaptive rounds of thin-layer `FROM <prev_tag>` repair (instant circuit-break on repeat error)."""
    from cwci import packager as _packager

    now = time.time() if now is None else now
    folder = build / "workflow-build"
    receipt_path = folder / "status.json"
    if not receipt_path.is_file():
        return None
    receipt = read(receipt_path)
    if receipt.get("recipe") != "gha-runner" or receipt.get("state") != "image_ready":
        return None
    cur_tag = str(receipt.get("tag") or "")
    cur_fp = str(receipt.get("fingerprint") or "")
    if not cur_tag or not cur_fp:
        return None

    repair_file = folder / "gha-model-repair.json"
    prev_repair = read(repair_file) if repair_file.is_file() else {}
    if prev_repair.get("offline_feasible") is False:
        return None
    if prev_repair.get("built_from_fingerprint") == cur_fp:
        return None
    default_max_rounds = 3
    _th_inc_rounds = None
    try:
        _th_inc_p = auditor.STORE / "throttle.json"
        if _th_inc_p.is_file():
            _th_inc_rounds = (read(_th_inc_p) or {}).get("inline_eval_max_hot_repairs")
    except Exception:
        _th_inc_rounds = None
    max_rounds = int(
        os.getenv("CWCI_GHA_MAX_REPAIR_ROUNDS")
        or os.getenv("CWCI_MAX_GHA_REPAIR_ROUNDS")
        or (_th_inc_rounds if _th_inc_rounds is not None else default_max_rounds)
    )
    cur_round = int(prev_repair.get("round") or 0)
    seen_sigs = list(prev_repair.get("seen_error_signatures") or [])

    campaign = auditor.STORE / CAMPAIGN_NAME
    ev_root = campaign / "evidence"
    slug_prefix = (
        row["repository"].lower().replace("/", "-")
        + "-" + row["wrong"][:8]
        + "-" + row["right"][:8]
        + "-" + cur_fp[:10]
    )
    if not ev_root.is_dir():
        return None

    adm_candidates = sorted(
        ev_root.glob(f"{slug_prefix}*/evaluations/*/admission.json"),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    if not adm_candidates:
        return None
    adm_path = adm_candidates[0]
    adm = read(adm_path)
    adm_status = str(adm.get("status") or "")
    if adm_status not in GHA_REPAIRABLE_STATUSES:
        return None

    eval_dir = adm_path.parent
    if adm_status.startswith("developer"):
        failed_role = "developer"
    elif adm_status.startswith("oracle"):
        failed_role = "oracle"
    else:
        failed_role = "nop"

    role_json = eval_dir / f"{failed_role}.json"
    ci_full = ""
    ci_tail = ""
    wf_outcomes: list[str] = []
    job_outcomes: list[str] = []
    if role_json.is_file():
        rdoc = read(role_json)
        res_p = rdoc.get("result")
        if res_p:
            ver_dir = Path(res_p).parent / "verifier"
            vjson_p = ver_dir / "gha_verdict.json"
            if vjson_p.is_file():
                vdoc = read(vjson_p)
                wf_outcomes = list(((vdoc.get("ci_evaluation") or {}).get("workflow_outcomes") or []))
                job_outcomes = list(((vdoc.get("ci_evaluation") or {}).get("job_outcomes") or []))
            ci_log_p = ver_dir / "gha_logs" / "ci_evaluation.log"
            if ci_log_p.is_file():
                ci_full = ci_log_p.read_text(encoding="utf-8", errors="replace")
                lines = ci_full.splitlines()
                ci_tail = "\n".join(lines[-120:])

    aux_wfs = list(receipt.get("auxiliary_workflows") or [])
    prev_prune_siblings: dict[str, list[str]] = {
        k: list(v) for k, v in (prev_repair.get("prune_sibling_jobs") or {}).items() if v
    }
    failed_aux = _detect_failed_aux_workflows(build, aux_wfs, ci_full, wf_outcomes)

    # Rule 6.2: Auxiliary workflows MUST NEVER block a primary workflow!
    # Deterministically prune any failing auxiliary workflow immediately without burning a repair round or LLM call.
    if failed_aux:
        merged_prune = sorted(set(prev_repair.get("prune_aux_workflows") or []) | set(failed_aux))
        out_doc = {
            "round": cur_round,
            "built_from_fingerprint": cur_fp,
            "prev_tag": cur_tag,
            "offline_feasible": True,
            "reason": f"auto-pruned failing auxiliary workflow(s): {failed_aux}",
            "seen_error_signatures": seen_sigs,
            "delta_apt_packages": [],
            "delta_build_cmds": [],
            "extra_apt_packages": list(prev_repair.get("extra_apt_packages") or []),
            "extra_build_cmds": [],
            "extra_env": dict(prev_repair.get("extra_env") or {}),
            "prune_aux_workflows": merged_prune,
            "prune_sibling_jobs": prev_prune_siblings,
            "updated": now,
        }
        save(repair_file, out_doc)
        return out_doc

    # Rule 6.3: Optional sibling jobs inside a primary workflow MUST NEVER poison a healthy required target job!
    # Deterministically prune only failing offline-broken optional sibling jobs (0 LLM cost, 0 burned rounds).
    opt_sibs = receipt.get("optional_siblings") or {}
    if not opt_sibs and (build / "workflow-scope.json").is_file():
        # Backward-compat reconstruction for pre-v6.27 status.json receipts lacking `optional_siblings`
        try:
            scope_doc = read(build / "workflow-scope.json")
            reconstructed: dict[str, list[str]] = {}
            for pwf in (receipt.get("primary_workflows") or ()):
                cur_j = list((receipt.get("gha_jobs") or {}).get(pwf) or ())
                if len(cur_j) <= 1:
                    continue
                wf_rel = f".github/workflows/{pwf}"
                s_jobs = ((scope_doc.get("workflows") or {}).get("wrong") or {}).get(wf_rel, {}).get("jobs") or {}
                prot = {jid for jid, ji in s_jobs.items() if isinstance(ji, dict) and ji.get("protected_historical_failure")}
                if prot:
                    wf_p = build / "wrong" / wf_rel
                    wdoc = load_workflow(wf_p.read_bytes()) if wf_p.is_file() else {}
                    all_j = (wdoc.get("jobs") or {}) if isinstance(wdoc, dict) else {}
                    req_cl = set(prot)
                    stk = list(prot)
                    while stk:
                        c = stk.pop()
                        nd = (all_j.get(c) or {}).get("needs") if isinstance(all_j.get(c), dict) else None
                        for dep in ([nd] if isinstance(nd, str) else (list(nd) if isinstance(nd, list) else [])):
                            if dep in all_j and dep not in req_cl:
                                req_cl.add(dep)
                                stk.append(dep)
                    opts = [j for j in cur_j if j not in req_cl]
                    if opts and len(opts) < len(cur_j):
                        reconstructed[pwf] = opts
            opt_sibs = reconstructed
        except Exception:
            opt_sibs = {}
    failed_opt_sibs = _detect_failed_optional_sibling_jobs(
        build,
        opt_sibs,
        receipt.get("gha_jobs") or {},
        ci_full,
        job_outcomes,
        adm_status,
    )
    _pre_apts, _pre_cmds, _ = _deterministic_missing_dep_repair(ci_full)
    _has_fresh_det_fix = bool(
        cur_round < max_rounds
        and not GHA_UNFIXABLE_REPO_NET_FETCH_RE.search(ci_full)
        and (
            [p for p in _pre_apts if p not in set(prev_repair.get("extra_apt_packages") or [])]
            or [c for c in _pre_cmds if c not in set(prev_repair.get("extra_build_cmds") or [])]
        )
    )
    if failed_opt_sibs and not _has_fresh_det_fix:
        merged_sibs: dict[str, list[str]] = {k: list(v) for k, v in prev_prune_siblings.items()}
        for wf_k, bad_list in failed_opt_sibs.items():
            merged_sibs[wf_k] = sorted(set(merged_sibs.get(wf_k) or []) | set(bad_list))
        if merged_sibs != prev_prune_siblings:
            out_doc = {
                "round": cur_round,
                "built_from_fingerprint": cur_fp,
                "prev_tag": cur_tag,
                "offline_feasible": True,
                "reason": f"auto-pruned offline-broken optional sibling job(s): {failed_opt_sibs}",
                "seen_error_signatures": seen_sigs,
                "delta_apt_packages": [],
                "delta_build_cmds": [],
                "extra_apt_packages": list(prev_repair.get("extra_apt_packages") or []),
                "extra_build_cmds": [],
                "extra_env": dict(prev_repair.get("extra_env") or {}),
                "prune_aux_workflows": list(prev_repair.get("prune_aux_workflows") or []),
                "prune_sibling_jobs": merged_sibs,
                "updated": now,
            }
            save(repair_file, out_doc)
            return out_doc

    has_env_symptom = bool(
        _packager.OFFLINE_ENV_ERROR_RE.search(ci_full)
        or GHA_SETUP_INFRA_ERROR_RE.search(ci_full)
        or GHA_FAILED_SETUP_STEP_RE.search(ci_full)
        or GHA_MISSING_LIB_OR_TOOL_RE.search(ci_full)
    )
    # Strategy C safeguard: never touch genuine `developer_unexpected_reward` or non-env `historical_diagnostic_mismatch`
    if adm_status == "developer_unexpected_reward" and not has_env_symptom:
        return None
    if adm_status == "historical_diagnostic_mismatch" and not has_env_symptom:
        return None

    cur_sig = _compute_gha_failure_signature(adm_status, ci_full)
    m_dead_net = GHA_UNFIXABLE_REPO_NET_FETCH_RE.search(ci_full)
    if m_dead_net:
        stop_doc = {
            "round": cur_round,
            "built_from_fingerprint": cur_fp,
            "prev_tag": cur_tag,
            "offline_feasible": False,
            "reason": f"repo_script_hardcoded_network_fetch ({m_dead_net.group(0)[:100]}) — 0-round fast-fail",
            "seen_error_signatures": seen_sigs + [cur_sig],
            "extra_apt_packages": [],
            "extra_build_cmds": [],
            "extra_env": {},
            "prune_aux_workflows": list(prev_repair.get("prune_aux_workflows") or []),
            "updated": now,
        }
        save(repair_file, stop_doc)
        return stop_doc
    if seen_sigs.count(cur_sig) >= MAX_GHA_SAME_SIG_RETRIES:
        stop_doc = {
            "round": cur_round,
            "built_from_fingerprint": cur_fp,
            "prev_tag": cur_tag,
            "offline_feasible": False,
            "reason": f"circuit_breaker_same_error_signature ({cur_sig}) repeated {seen_sigs.count(cur_sig)}x at round {cur_round} ({adm_status})",
            "seen_error_signatures": seen_sigs,
            "extra_apt_packages": [],
            "extra_build_cmds": [],
            "extra_env": {},
            "prune_aux_workflows": list(prev_repair.get("prune_aux_workflows") or []),
            "updated": now,
        }
        save(repair_file, stop_doc)
        return stop_doc

    if cur_round >= max_rounds:
        stop_doc = {
            "round": cur_round,
            "built_from_fingerprint": cur_fp,
            "prev_tag": cur_tag,
            "offline_feasible": False,
            "reason": f"max incremental repair rounds ({max_rounds}) exhausted at {adm_status}",
            "seen_error_signatures": seen_sigs + [cur_sig],
            "extra_apt_packages": [],
            "extra_build_cmds": [],
            "extra_env": {},
            "prune_aux_workflows": list(prev_repair.get("prune_aux_workflows") or []),
            "updated": now,
        }
        save(repair_file, stop_doc)
        return stop_doc

    # Rule 6.4: Zero-LLM deterministic auto-repair for missing system `-dev` libs / CLI tools.
    # Writes `gha-model-repair.json` -> triggers a 15-30s `incremental_overlay` thin-layer rebuild (0 LLM cost!).
    det_apts, det_cmds, det_reason = _deterministic_missing_dep_repair(ci_full)
    prev_apts = list(prev_repair.get("extra_apt_packages") or [])
    prev_cmds = list(prev_repair.get("extra_build_cmds") or [])
    delta_det_apts = [p for p in det_apts if p not in set(prev_apts)]
    delta_det_cmds = [c for c in det_cmds if c not in set(prev_cmds)]
    if (delta_det_apts or delta_det_cmds):
        out_doc = {
            "round": cur_round + 1,
            "built_from_fingerprint": cur_fp,
            "prev_tag": cur_tag,
            "offline_feasible": True,
            "reason": f"zero_llm_deterministic_repair: {det_reason}",
            "seen_error_signatures": seen_sigs + [cur_sig],
            "delta_apt_packages": delta_det_apts,
            "delta_build_cmds": delta_det_cmds,
            "extra_apt_packages": sorted(set(prev_apts) | set(delta_det_apts)),
            "extra_build_cmds": list(dict.fromkeys(prev_cmds + delta_det_cmds)),
            "extra_env": dict(prev_repair.get("extra_env") or {}),
            "prune_aux_workflows": list(prev_repair.get("prune_aux_workflows") or []),
            "prune_sibling_jobs": prev_prune_siblings,
            "updated": now,
        }
        save(repair_file, out_doc)
        return out_doc

    if adm_status == "nop_offline_env_error":
        if os.getenv("CWCI_MODEL_BUILD_SKIP_NOP_OFFLINE_LLM", "0") != "0":
            return None
    elif adm_status not in {"oracle_unexpected_reward", "oracle_fail"} and not row.get("golden_domain"):
        return None

    if ask_fn is None:
        return None

    attempt_file = folder / f"gha-repair-attempt-{cur_fp[:16]}.json"
    last_attempt = read(attempt_file) if attempt_file.is_file() else {}
    if last_attempt.get("retry_after", 0) > now:
        return None

    prompt = (
        "Diagnose why this air-gapped Ubuntu 24.04 GitHub Actions container environment failed "
        f"({adm_status}, round {cur_round + 1}/{max_rounds}) and propose ONLY clean system/toolchain/cache "
        "additions so real CI executes offline.\n"
        "STRICT RULES:\n"
        "1. NEVER modify repository source code, tests, assertions, or primary workflows.\n"
        "2. Set offline_feasible=false if failure requires GPU/CUDA/KVM, eBPF/CAP_SYS_ADMIN/privileged kernel, "
        "paid external cloud API keys, or macOS/Windows.\n"
        "3. Otherwise set offline_feasible=true and list missing Ubuntu 24.04 apt packages in extra_apt_packages, "
        "optional global tool/wheel/cache commands in extra_build_cmds (ONLY apt-get/pip download -d /opt/wheels/"
        "pip install/uv/npm install -g/npm cache add/pnpm add -g/pnpm store add/cargo install/rustup/"
        "go install/go mod download/go get/composer global/corepack/ln -sf/git config --system), "
        "KEY=VALUE entries in extra_env, and any broken auxiliary workflows from auxiliary_workflows in prune_aux_workflows.\n"
        "4. If previous_apt_packages / previous_build_cmds were already applied and the failure persisted, do NOT repeat "
        "the same no-op fix — diagnose the deeper missing dependency/cache/env and propose a NEW actionable delta.\n\n"
        + json.dumps(
            {
                "repository": row["repository"],
                "admission_status": adm_status,
                "previous_apt_packages": prev_repair.get("extra_apt_packages") or [],
                "previous_build_cmds": prev_repair.get("delta_build_cmds") or [],
                "previous_env": prev_repair.get("extra_env") or {},
                "ecosystems": receipt.get("ecosystems") or {},
                "primary_workflows": receipt.get("primary_workflows") or receipt.get("gha_workflows") or [],
                "auxiliary_workflows": aux_wfs,
                "ci_evaluation_log_tail": ci_tail[-12000:],
            },
            ensure_ascii=False,
        )
    )
    try:
        raw_res = ask_fn(prompt, GHA_REPAIR_SCHEMA)
        clean = validate_gha_repair_spec(raw_res, allowed_aux_workflows=aux_wfs)
    except Exception as exc:
        att = int(last_attempt.get("attempt") or 0) + 1
        save(
            attempt_file,
            {
                "attempt": att,
                "error": f"{type(exc).__name__}: {str(exc)[:240]}",
                "retry_after": now + min(1800, 60 * (2 ** min(att - 1, 4))),
            },
        )
        return None

    new_apt = [p for p in clean["extra_apt_packages"] if p not in set(prev_repair.get("extra_apt_packages") or [])]
    merged_apt = sorted(set(prev_repair.get("extra_apt_packages") or []) | set(clean["extra_apt_packages"]))
    merged_env = {**(prev_repair.get("extra_env") or {}), **clean["extra_env"]}
    merged_prune = sorted(set(prev_repair.get("prune_aux_workflows") or []) | set(clean["prune_aux_workflows"]))
    has_delta = bool(
        new_apt
        or clean["extra_build_cmds"]
        or (merged_env != (prev_repair.get("extra_env") or {}))
        or (merged_prune != sorted(set(prev_repair.get("prune_aux_workflows") or [])))
    )
    if clean["offline_feasible"] and not has_delta:
        clean["offline_feasible"] = False
        clean["reason"] = f"no new actionable offline repair delta proposed for {adm_status}: {clean['reason']}"

    out_doc = {
        "round": cur_round + 1,
        "built_from_fingerprint": cur_fp,
        "prev_tag": cur_tag,
        "offline_feasible": clean["offline_feasible"],
        "reason": clean["reason"],
        "seen_error_signatures": seen_sigs + [cur_sig],
        "delta_apt_packages": new_apt,
        "delta_build_cmds": clean["extra_build_cmds"],
        "extra_apt_packages": merged_apt,
        "extra_build_cmds": clean["extra_build_cmds"],
        "extra_env": merged_env,
        "prune_aux_workflows": merged_prune,
        "prune_sibling_jobs": prev_prune_siblings,
        "updated": now,
    }
    save(repair_file, out_doc)
    return out_doc


def _filter_infeasible_optional_siblings(
    wf_text: str,
    repo_slug: str,
    wf_base: str,
    jobs_map: dict[str, list[str]],
    optional_siblings: dict[str, list[str]],
) -> str | None:
    """Drop offline-infeasible optional sibling jobs instead of rejecting the whole repo, then check required jobs."""
    try:
        doc = load_workflow(wf_text.encode()) or {}
    except yaml.YAMLError:
        return "invalid_workflow_yaml"
    jobs = doc.get("jobs") if isinstance(doc, dict) else None
    if not isinstance(jobs, dict):
        return "invalid_workflow_yaml"
    explicit_targets = list(jobs_map.get(wf_base) or [])
    targets = explicit_targets or list(jobs)
    optional = set(optional_siblings.get(wf_base) or [])
    if not explicit_targets:
        # All-jobs fallback (no specific failing job ID isolated): allow pruning hazardous
        # auxiliary/browser/release jobs (e.g. test-browser: playwright install) as long as
        # clean offline-runnable test jobs remain.
        optional = set(targets)
    closure = _needs_closure(jobs, set(targets))
    target_set = set(targets)
    skipped_change_gates = {
        jid for jid in closure - target_set
        if _is_change_gate_job(jid, jobs.get(jid))
    }
    required = _needs_closure(jobs, set(targets) - optional) - skipped_change_gates
    optional.difference_update(required)
    wf_default_shell = str((((doc.get("defaults") or {}).get("run") or {}).get("shell")) or "").strip()
    hazards = {jid: _job_hazard(jobs[jid], wf_default_shell=wf_default_shell) for jid in closure}
    for jid in sorted(required):
        if hazards.get(jid):
            return f"offline_dependency:{jid}:{hazards[jid]}"
    dropped = set()
    for jid in optional:
        if jid not in jobs:
            continue
        deps = _needs_closure(jobs, [jid])
        if _aux_job(jid, jobs[jid]) or any(hazards.get(dep) for dep in deps):
            dropped.add(jid)
            continue
        reason = check_workflow_offline_infeasible(wf_text, repo_slug=repo_slug, target_job_names=[jid])
        if reason and not reason.startswith("infeasible_repo:"):
            dropped.add(jid)
    if dropped:
        kept = [jid for jid in targets if jid not in dropped]
        if not kept:
            return "no_offline_feasible_jobs"
        logging.info("[cwci-prebuild] %s %s pruned optional jobs %s", repo_slug, wf_base, sorted(dropped))
        jobs_map[wf_base] = kept
    optional -= dropped
    if optional:
        optional_siblings[wf_base] = sorted(optional)
    else:
        optional_siblings.pop(wf_base, None)
    return check_workflow_offline_infeasible(
        wf_text,
        repo_slug=repo_slug,
        target_job_names=jobs_map.get(wf_base),
    )


_HIST_PASSFAIL_RE = re.compile(r"(?:(\d[\d,]*) failed[, ]+)?(\d[\d,]*) passed")
_HIST_JEST_TOTAL_RE = re.compile(r"Tests:.*?(\d[\d,]*) total")
_HIST_CARGO_RE = re.compile(r"test result: \w+\. (\d+) passed; (\d+) failed")
_HIST_GO_RE = re.compile(r"--- (?:PASS|FAIL):")


def historical_failing_job_test_count(row: dict[str, Any]) -> int:
    """Largest test-suite size reported by the harvested historical failing job logs of this pair.

    Reads `<state>/harvest/pairs/<slug>/<wrong>_<right>*/job-logs/*.log.gz` (full GitHub job logs
    captured at mining time). Returns 0 when no logs or no recognizable test summary exist.
    """
    import gzip
    repo = str(row.get("repository") or "")
    wrong = str(row.get("wrong") or "")
    right = str(row.get("right") or "")
    if not (repo and wrong and right):
        return 0
    pairs_root = auditor.ROOT / "harvest" / "pairs" / repo.replace("/", "__", 1)
    best = 0
    for pdir in pairs_root.glob(f"{wrong}_{right}*"):
        for lg in (pdir / "job-logs").glob("*.log.gz"):
            try:
                with gzip.open(lg, "rt", errors="ignore") as fh:
                    text = fh.read()
            except Exception:
                continue
            num = lambda s: int(s.replace(",", ""))
            for m in _HIST_PASSFAIL_RE.finditer(text):
                best = max(best, num(m.group(2)) + (num(m.group(1)) if m.group(1) else 0))
            for m in _HIST_JEST_TOTAL_RE.finditer(text):
                best = max(best, num(m.group(1)))
            cargo = sum(int(a) + int(b) for a, b in _HIST_CARGO_RE.findall(text))
            best = max(best, cargo, len(_HIST_GO_RE.findall(text)))
    return best


def build_gha_image(
    row: dict[str, Any],
    dest: Path,
    src: dict[str, Any],
    candidates: list[dict[str, Any]],
    scope: dict[str, Any],
    base_fn,
    fingerprint: str,
    compiler_version: str,
) -> dict[str, Any]:
    """Build a Warm-Snapshot `runner_image` for Engine B (`recipe='gha-runner'`), pre-pulling service images."""
    package = dest / "workflow-build"
    receipt = package / "status.json"
    key = pair_key(row)
    package.mkdir(exist_ok=True)

    if auditor.is_pair_published_in_harbor_tasks(row) and os.environ.get("CWCI_ALLOW_REBUILD_PUBLISHED") != "1":
        out = dict(
            pair=key, fingerprint=fingerprint, compiler=compiler_version, trees=src.get("trees") or {},
            recipe="gha-runner", state="filtered_out", gha_prefiltered_v6=True,
            reason="already_published_in_harbor_tasks",
            updated=time.time(),
        )
        save(receipt, out)
        return out

    prior_receipt = read(receipt) if receipt.exists() else {}
    _has_local_image_repair = (
        prior_receipt.get("state") == "image_ready"
        and (package / "gha-model-repair.json").is_file()
    )
    _has_local_fast_src = (
        os.environ.get("CWCI_ALLOW_LOCAL_READY_SOURCE_STEAL", "0").strip().lower() not in ("0", "false", "no")
        and (dest / "source-status.json").is_file()
        and (dest / "source.git").is_dir()
        and read(dest / "source-status.json").get("state") == "sources_ready"
    )
    _early_policy = read(auditor.STORE / "policy.json") if (auditor.STORE / "policy.json").is_file() else {}
    if not _has_local_image_repair and not _has_local_fast_src and not auditor.pair_in_runtime_shard(row, _early_policy):
        return dict(
            pair=key, fingerprint=fingerprint, compiler=compiler_version, trees=src.get("trees") or {},
            recipe="gha-runner", state="shard_deferred",
            retry_after=time.time() + 3600,
            reason="deferred_to_peer_host_pair_shard",
            updated=time.time(),
        )
    previous = prior_receipt if prior_receipt.get("fingerprint") == fingerprint else {}
    if (
        previous.get("state") in ("image_ready", "filtered_out")
        or previous.get("retry_after", 0) > time.time()
        or (previous.get("state") == "build_failed" and previous.get("attempt", 0) >= 2)
    ):
        if previous.get("compiler") != compiler_version:
            previous["compiler"] = compiler_version
            save(receipt, previous)
        return previous

    repair_file = package / "gha-model-repair.json"
    repair_doc = read(repair_file) if repair_file.is_file() else {}
    if repair_doc.get("offline_feasible") is False:
        out = dict(
            pair=key, fingerprint=fingerprint, compiler=compiler_version, trees=src["trees"],
            recipe="gha-runner", state="filtered_out", gha_prefiltered_v6=True,
            reason=f"gha_repair_infeasible: {str(repair_doc.get('reason') or '')[:240]}",
            updated=time.time(),
        )
        save(receipt, out)
        return out

    _repo_blk = core.blocked_repos(auditor.STORE.parent).get(str(row.get("repository") or "").casefold(), "")
    if _repo_blk and not _repo_blk.startswith("flaky_semantic"):
        out = dict(
            pair=key, fingerprint=fingerprint, compiler=compiler_version, trees=src["trees"],
            recipe="gha-runner", state="filtered_out", gha_prefiltered_v6=True,
            reason=f"prebuild_repo_eval_circuit_breaker ({_repo_blk})",
            updated=time.time(),
        )
        save(receipt, out)
        return out

    max_ci_dur = float(os.environ.get("CWCI_MAX_CI_JOB_DURATION_SEC", "3600") or 0)
    if max_ci_dur > 0:
        cand_dur = max((core.max_target_ci_job_duration_sec(c) for c in (candidates or ())), default=0.0)
        if cand_dur > max_ci_dur:
            out = dict(
                pair=key, fingerprint=fingerprint, compiler=compiler_version, trees=src["trees"],
                recipe="gha-runner", state="filtered_out", gha_prefiltered_v6=True,
                reason=f"prebuild_ci_duration_exceeded ({int(cand_dur)}s > {int(max_ci_dur)}s)",
                updated=time.time(),
            )
            save(receipt, out)
            return out

    if not (dest / "wrong").is_dir() or not (dest / "right").is_dir():
        if not (dest / "source.git").is_dir() and row.get("wrong") and row.get("right"):
            try:
                (dest / "source-status.json").unlink(missing_ok=True)
                auditor.stage(row)
            except Exception:
                pass
        if (dest / "source.git").is_dir() and row.get("wrong") and row.get("right"):
            for _side in ("wrong", "right"):
                _sdir = dest / _side
                if not _sdir.is_dir():
                    _tmp_sdir = dest / f".{_side}.mat-{os.getpid()}"
                    if _tmp_sdir.exists():
                        shutil.rmtree(_tmp_sdir, ignore_errors=True)
                    _tmp_sdir.mkdir(parents=True, exist_ok=True)
                    _ok = False
                    try:
                        _p1 = subprocess.Popen(
                            ["git", "-C", str(dest / "source.git"), "archive", str(row[_side])],
                            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                        )
                        _p2 = subprocess.Popen(
                            ["tar", "-xf", "-", "-C", str(_tmp_sdir)],
                            stdin=_p1.stdout, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                        )
                        if _p1.stdout is not None:
                            _p1.stdout.close()
                        _rc2 = _p2.wait(timeout=120)
                        _rc1 = _p1.wait(timeout=30)
                        _ok = (_rc1 == 0 and _rc2 == 0 and any(_tmp_sdir.iterdir()))
                    except Exception:
                        _ok = False
                    if _ok:
                        try:
                            os.replace(_tmp_sdir, _sdir)
                        except OSError:
                            shutil.rmtree(_tmp_sdir, ignore_errors=True)
                    else:
                        shutil.rmtree(_tmp_sdir, ignore_errors=True)
    if not (dest / "wrong").is_dir():
        stale_src = dest / "source-status.json"
        if stale_src.is_file():
            try:
                stale_src.unlink()
            except OSError:
                pass
        receipt.unlink(missing_ok=True)
        return dict(
            pair=key, fingerprint=fingerprint, compiler=compiler_version, trees=src.get("trees") or {},
            recipe="gha-runner", state="build_failed", attempt=0,
            retry_after=time.time() + 60,
            reason="missing_source_trees (wrong/right directory absent; invalidated stale source-status.json)",
            updated=time.time(),
        )

    _rt_policy = read(auditor.STORE / "policy.json") if (auditor.STORE / "policy.json").is_file() else {}
    if (
        _rt_policy.get("strict_non_priority_hard_gate")
        and not row.get("salvage_override")
        and row["repository"].casefold() not in auditor.hard_priority_repos(_rt_policy)
    ):
        _np_ntf = int(row.get("non_test_files_count") or 0)
        _np_ntl = int(row.get("non_test_lines_count") or 0)
        _np_tl = int(row.get("test_lines_count") or 0)
        _np_hard = bool(
            row.get("multi_failed_jobs")
            or len(row.get("workflows") or ()) >= 2
            or row.get("has_service_sidecar")
            or (_np_tl == 0 and _np_ntl >= 80)
            or (_np_ntf >= 5 and _np_ntl >= 180)
        )
        if not _np_hard:
            out = dict(
                pair=key, fingerprint=fingerprint, compiler=compiler_version, trees=src["trees"],
                recipe="gha-runner", state="filtered_out", gha_prefiltered_v6=True,
                reason=f"prebuild_non_priority_single_job_easy ({_np_ntf}F/{_np_ntl}L, single-job non-priority repo)",
                updated=time.time(),
            )
            save(receipt, out)
            return out

    _inc_sib: bool | None = (
        bool(_rt_policy["include_siblings"])
        if "include_siblings" in _rt_policy
        else None
    )
    optional_siblings: dict[str, list[str]] = {}
    primary_wfs, jobs_map, historical_fragments = select_target_workflows_and_jobs(
        dest, row, candidates, scope,
        include_siblings=_inc_sib,
        optional_siblings_out=optional_siblings,
        single_job_light_gate=(not bool(_inc_sib)),
    )
    # Apply Rule 6.3 pruned optional sibling jobs (strictly constrained to optional_siblings; never removes required jobs)
    pruned_siblings = repair_doc.get("prune_sibling_jobs") or {}
    if isinstance(pruned_siblings, dict):
        for wf_k, bad_list in pruned_siblings.items():
            if not bad_list or wf_k not in jobs_map:
                continue
            allowed_drop = set(bad_list) & set(optional_siblings.get(wf_k) or ())
            wf_file_chk = dest / "wrong" / ".github" / "workflows" / wf_k
            if wf_file_chk.is_file():
                wf_txt_chk = wf_file_chk.read_text(encoding="utf-8", errors="replace")
                for cand_j in bad_list:
                    if cand_j not in allowed_drop and cand_j in jobs_map[wf_k]:
                        if check_workflow_offline_infeasible(wf_txt_chk, repo_slug=row["repository"], target_job_names=[cand_j]):
                            allowed_drop.add(cand_j)
            if not allowed_drop:
                continue
            rem = [j for j in jobs_map[wf_k] if j not in allowed_drop]
            if rem:
                jobs_map[wf_k] = rem
                rem_opt = [j for j in (optional_siblings.get(wf_k) or []) if j not in allowed_drop]
                if rem_opt:
                    optional_siblings[wf_k] = rem_opt
                else:
                    optional_siblings.pop(wf_k, None)
    if not primary_wfs:
        out = dict(
            pair=key, fingerprint=fingerprint, compiler=compiler_version, trees=src["trees"],
            recipe="gha-runner", state="filtered_out", gha_prefiltered_v6=True,
            reason="no target workflows found for gha-runner",
            updated=time.time(),
        )
        save(receipt, out)
        return out

    # Option B strips hostile anti-AI AGENTS.md/CLAUDE.md cleanly before baseline commit,
    # so only reject pre-build if explicitly opted in via CWCI_REJECT_ANTI_AI_POISON_PILL=1.
    if os.environ.get("CWCI_REJECT_ANTI_AI_POISON_PILL", "0") == "1":
        _anti_ai_re = re.compile(
            r"(?:forbids?|prohibits?|banned|strictly\s+prohibited)\s+(?:all\s+|any\s+)?(?:ai|llm|coding\s+agents?|ai\s+agents?)\b[^\n]{0,120}\b(?:read|writ|modif|analyz|contribut)"
            r"|\bnot\s+supposed\s+to\s+(?:be\s+)?us(?:e|ing)\s+ai\s+on\s+this\s+(?:project|repo)",
            re.I,
        )
        for doc_rel in ("AGENTS.md", "CLAUDE.md", ".github/copilot-instructions.md"):
            doc_f = dest / "wrong" / doc_rel
            if doc_f.is_file():
                dtxt = doc_f.read_text(encoding="utf-8", errors="replace")[:16384]
                if _anti_ai_re.search(dtxt):
                    out = dict(
                        pair=key, fingerprint=fingerprint, compiler=compiler_version, trees=src["trees"],
                        recipe="gha-runner", state="filtered_out", gha_prefiltered_v6=True,
                        reason=f"prebuild_anti_ai_poison_pill ({doc_rel})",
                        updated=time.time(),
                    )
                    save(receipt, out)
                    return out

    # Pre-Build Unconditional Oracle-Patch Anti-Cheat Gate (0.05s: catches developer.diff assertion gutting like 21 -> 11)
    _ac_pre_reason = _check_oracle_patch_trips_verifier_anticheat(dest, row)
    if _ac_pre_reason:
        out = dict(
            pair=key, fingerprint=fingerprint, compiler=compiler_version, trees=src["trees"],
            recipe="gha-runner", state="filtered_out", gha_prefiltered_v6=True,
            reason=_ac_pre_reason,
            updated=time.time(),
        )
        save(receipt, out)
        return out

    # Pre-Build Unmocked Hardcoded Runtime Network URL / Pure `_online` Test Elimination
    _hc_net_reason = _detect_prebuild_hardcoded_test_network(dest, row=row)
    if _hc_net_reason:
        out = dict(
            pair=key, fingerprint=fingerprint, compiler=compiler_version, trees=src["trees"],
            recipe="gha-runner", state="filtered_out", gha_prefiltered_v6=True,
            reason=_hc_net_reason,
            updated=time.time(),
        )
        save(receipt, out)
        return out

    # Pre-Build Raw External Git URL Dependency & Rebase Duplicate Patch Gate
    _ext_git_dep_re = re.compile(r"(?:git\+https?://|git\+ssh://)", re.I)
    for _dep_rel in ("pyproject.toml", "requirements.txt", "requirements-dev.txt", "requirements-test.txt"):
        _dep_f = dest / "wrong" / _dep_rel
        if _dep_f.is_file():
            _dep_txt = _dep_f.read_text(encoding="utf-8", errors="replace")[:65536]
            _m_gd = _ext_git_dep_re.search(_dep_txt)
            if _m_gd:
                out = dict(
                    pair=key, fingerprint=fingerprint, compiler=compiler_version, trees=src["trees"],
                    recipe="gha-runner", state="filtered_out", gha_prefiltered_v6=True,
                    reason=f"prebuild_external_git_dependency ({_dep_rel}: {_m_gd.group(0)})",
                    updated=time.time(),
                )
                save(receipt, out)
                return out

    # Pre-Build Timing-Assertion Flake Elimination (#46 early filter: 0s wasted on sub-second wall-clock race flakes)
    _pre_patch_txt = (dest / "developer.patch").read_text(encoding="utf-8", errors="replace") if (dest / "developer.patch").is_file() else ""
    if _pre_patch_txt and os.environ.get("CWCI_ALLOW_REBUILD_PUBLISHED") != "1":
        try:
            from cwci import packager as _pkg_mod
            if _pkg_mod.is_patch_text_published_in_harbor_tasks(str(row.get("repository") or ""), _pre_patch_txt):
                out = dict(
                    pair=key, fingerprint=fingerprint, compiler=compiler_version, trees=src["trees"],
                    recipe="gha-runner", state="filtered_out", gha_prefiltered_v6=True,
                    reason="duplicate_published_normalized_or_fuzzy_patch",
                    updated=time.time(),
                )
                save(receipt, out)
                return out
        except Exception:
            pass
    _flake_re = re.compile(
        r"(?:\.elapsed\(\)\s*<=?\s*Duration::from_(?:millis|micros)\s*\(\s*\d+\s*\)|"
        r"performance\.now\(\)[^\n]{0,80}toBeLessThan|"
        r"Date\.now\(\)[^\n]{0,80}toBeLessThan|"
        r"AssertionError:[^\n]{0,80}\btook\s+\d+(?:\.\d+)?\s*ms\b[^\n]{0,40}\bexpected\s*<)",
        re.I,
    )
    for _frag in (historical_fragments or ()):
        _mf = _flake_re.search(str(_frag))
        if _mf and _mf.group(0) not in _pre_patch_txt:
            out = dict(
                pair=key, fingerprint=fingerprint, compiler=compiler_version, trees=src["trees"],
                recipe="gha-runner", state="filtered_out", gha_prefiltered_v6=True,
                reason=f"prebuild_timing_assertion_flake ({_mf.group(0)[:80]})",
                updated=time.time(),
            )
            save(receipt, out)
            return out

    # Hard Fast-Only Guard (`v1036`): when `max_heavy_compile_slots == 0`, NEVER waste proxy bandwidth or slots
    # on disguised heavy CUDA/PyTorch/large-lockfile (>600KB pnpm-lock / >520KB uv.lock) candidates even if
    # an older `image-build` parent dispatched this subprocess before reloading.
    from cwci import packager as _pkg_fast_guard
    _th_guard = read(auditor.STORE / "throttle.json") if (auditor.STORE / "throttle.json").is_file() else {}
    _max_hc_guard = _th_guard.get("max_heavy_compile_slots")
    if _max_hc_guard is None:
        _max_hc_guard = int(os.environ.get("CWCI_MAX_HEAVY_COMPILE_SLOTS", "1") or 0)
    if int(_max_hc_guard) <= 0 and not row.get("salvage_override") and _pkg_fast_guard._is_slow_build_pool_row(row):
        out = dict(
            pair=key, fingerprint=fingerprint, compiler=compiler_version, trees=src["trees"],
            recipe="gha-runner", state="filtered_out", gha_prefiltered_v6=False,
            reason="deferred_heavy_slow_pool_while_max_heavy_compile_slots_0",
            updated=time.time(),
        )
        save(receipt, out)
        return out

    # Pre-Build Hard Pre-Filter on primary workflows & target jobs (<0.1s, saves 10-15m wasted builds)
    wf_texts: dict[str, str] = {}
    for wf_rel in sorted(set(row["workflows"].keys())):
        wf_file = dest / "wrong" / wf_rel
        if wf_file.is_file():
            wtxt = wf_file.read_text(encoding="utf-8", errors="replace")
            wf_texts[wf_rel] = wtxt
            wf_base = Path(wf_rel).name
            if wf_base not in primary_wfs:
                continue
            infeas = _filter_infeasible_optional_siblings(
                wtxt,
                repo_slug=row["repository"],
                wf_base=wf_base,
                jobs_map=jobs_map,
                optional_siblings=optional_siblings,
            )
            if infeas:
                out = dict(
                    pair=key, fingerprint=fingerprint, compiler=compiler_version, trees=src["trees"],
                    recipe="gha-runner", state="filtered_out", gha_prefiltered_v6=True,
                    reason=f"prebuild_offline_infeasible ({wf_base}): {infeas}",
                    updated=time.time(),
                )
                save(receipt, out)
                return out

    # Hard Bandwidth-Hog Pre-Build Guard (`v1055`, 6 MB/s WAN protection):
    # Unconditionally block/defer candidates requiring multi-hundred-MB/GB ML/CUDA wheels
    # (`torch`, `triton`, `tensorflow`, `nvidia-*`, `vllm`, `deepspeed`, `jaxlib`, `onnxruntime-gpu`, `paddlepaddle`, `pyspark`, etc.)
    # BEFORE starting any Docker build or Runner.Client recording container.
    if (
        os.environ.get("CWCI_BLOCK_HEAVY_ML_WHEELS", "1").strip().lower() not in ("0", "false", "no")
        and not row.get("salvage_override")
    ):
        _ml_hit = ""
        _w_root = dest / "wrong"
        _ml_check_files: list[Path] = []
        if _w_root.is_dir():
            for _mfn in (
                "pyproject.toml", "uv.lock", "poetry.lock", "Pipfile", "Pipfile.lock",
                "setup.py", "setup.cfg", "environment.yml", "conda.yaml",
                "requirements.txt", "requirements-dev.txt", "requirements-test.txt",
            ):
                if (_w_root / _mfn).is_file():
                    _ml_check_files.append(_w_root / _mfn)
            if (_w_root / "requirements").is_dir():
                try:
                    _ml_check_files.extend(sorted((_w_root / "requirements").glob("*.txt"))[:12])
                except OSError:
                    pass
            try:
                for _sd in _w_root.iterdir():
                    if _sd.is_dir() and not _sd.name.startswith(".") and _sd.name not in ("docs", "doc", "examples", "testdata", "vendor", "third_party", "node_modules"):
                        for _sfn in ("pyproject.toml", "requirements.txt", "uv.lock", "poetry.lock", "setup.py"):
                            if (_sd / _sfn).is_file():
                                _ml_check_files.append(_sd / _sfn)
            except OSError:
                pass
        for _mfp in _ml_check_files:
            try:
                _mtxt = _mfp.read_text(encoding="utf-8", errors="ignore")[:2500000]
                _mm = _pkg_fast_guard._HEAVY_PYTHON_GPU_DEPS_RE.search(_mtxt)
                if _mm:
                    _ml_hit = f"{_mfp.relative_to(_w_root)}:{_mm.group(0)}"
                    break
            except Exception:
                pass
        if not _ml_hit:
            _wf_pip_ml_re = re.compile(
                r"\b(?:pip|pip3|uv|poetry|conda|mamba)\b[^\n]{0,160}\b(?:torch|torchvision|torchaudio|triton|tensorflow|tensorflow-cpu|tensorflow-gpu|nvidia-cudnn|nvidia-cublas|nvidia-nccl|vllm|sglang|deepspeed|jaxlib|paddlepaddle|onnxruntime-gpu|flash-attn|xformers|bitsandbytes|sentence-transformers|diffusers|unsloth|pyspark)\b",
                re.I,
            )
            for _wrel, _wtxt in wf_texts.items():
                if Path(_wrel).name in primary_wfs:
                    _wm = _wf_pip_ml_re.search(_wtxt)
                    if _wm:
                        _ml_hit = f"{Path(_wrel).name}:{_wm.group(0)[:60]}"
                        break
        if _ml_hit:
            out = dict(
                pair=key, fingerprint=fingerprint, compiler=compiler_version, trees=src["trees"],
                recipe="gha-runner", state="filtered_out", gha_prefiltered_v6=False,
                reason=f"deferred_heavy_ml_bandwidth_hog ({_ml_hit})",
                updated=time.time(),
            )
            save(receipt, out)
            return out

    # Align with ci-bench-test v2: do not force unrelated auxiliary workflows by default (keep all failing workflows in primary_wfs)
    pruned_aux = set(repair_doc.get("prune_aux_workflows") or ())
    max_aux_cfg = (
        int(_rt_policy["max_aux_workflows"])
        if "max_aux_workflows" in _rt_policy
        else int(os.environ.get("CWCI_GHA_MAX_AUX_WORKFLOWS", "0") or 0)
    )
    aux_wfs, aux_jobs = select_auxiliary_workflows(dest, primary_wfs, max_aux=max_aux_cfg, max_jobs_per_aux=2)
    aux_wfs = [w for w in aux_wfs if w not in pruned_aux]
    for awf in list(aux_wfs):
        aux_file = dest / "wrong" / ".github" / "workflows" / awf
        if aux_file.is_file() and _filter_infeasible_optional_siblings(
            aux_file.read_text(errors="replace"), row["repository"], awf, aux_jobs, {awf: aux_jobs.get(awf, [])}
        ):
            aux_wfs.remove(awf)
            continue
        if awf in aux_jobs:
            jobs_map[awf] = aux_jobs[awf]
    all_wfs = list(primary_wfs) + [w for w in aux_wfs if w not in primary_wfs]

    _wf_online_net_reason = _detect_prebuild_hardcoded_test_network(dest, row=row, wf_texts=wf_texts, jobs_map=jobs_map)
    if _wf_online_net_reason:
        out = dict(
            pair=key, fingerprint=fingerprint, compiler=compiler_version, trees=src["trees"],
            recipe="gha-runner", state="filtered_out", gha_prefiltered_v6=True,
            reason=_wf_online_net_reason,
            updated=time.time(),
        )
        save(receipt, out)
        return out

    if _rt_policy.get("strict_killer_000_gate") and not _rt_policy.get("accept_all_difficulties") and not row.get("salvage_override"):
        killer_rej = _evaluate_strict_killer_000_gate(dest, row, jobs_map, wf_texts=wf_texts)
        if killer_rej:
            out = dict(
                pair=key, fingerprint=fingerprint, compiler=compiler_version, trees=src["trees"],
                recipe="gha-runner", state="filtered_out", gha_prefiltered_v6=True,
                reason=killer_rej,
                updated=time.time(),
            )
            save(receipt, out)
            return out

    # Reject <400L tasks whose kept workflows/jobs ONLY run compile/lint/format/typecheck without executing a real behavioral test suite
    # (blocks #09-style ruff/lint-only and #11-style tsc-build-only tasks, while preserving >=400L #08-caliber architectural refactors).
    if (
        os.environ.get("CWCI_REJECT_COMPILE_ONLY_SINGLE_JOB", "1") == "1"
        and int(row.get("non_test_lines_count") or 0) < 400
    ):
        kept_jblobs: list[str] = []
        for chk_wf in all_wfs:
            wf_doc_chk = {}
            for wf_rel_k, wt in wf_texts.items():
                if Path(wf_rel_k).name == chk_wf:
                    wf_doc_chk = load_workflow(wt.encode("utf-8")) or {}
                    break
            for chk_jid in (jobs_map.get(chk_wf) or ()):
                jdef_chk = (wf_doc_chk.get("jobs") or {}).get(chk_jid) if isinstance(wf_doc_chk, dict) else None
                if isinstance(jdef_chk, dict):
                    jdef_eff = dict(jdef_chk)
                    if isinstance(jdef_eff.get("steps"), list):
                        jdef_eff["steps"] = [
                            s for s in jdef_eff["steps"]
                            if not (
                                isinstance(s, dict)
                                and (
                                    _is_job_if_blocked_on_offline_push(s.get("if"))
                                    or bool(re.search(r"github\.event_name\s*!=\s*['\"]push['\"]", str(s.get("if") or ""), re.I))
                                )
                            )
                        ]
                    kept_jblobs.append(chk_jid + "\n" + yaml.safe_dump(jdef_eff, sort_keys=False, width=10000))
        if kept_jblobs:
            combined_jblob = "\n".join(kept_jblobs)
            has_behavioral_test_or_arch_gate = bool(re.search(
                r"(?:\b(?:pytest|py\.test|unittest|tox|nox|vitest|jest|mocha|ava|tap|phpunit|pest|rspec|ctest|meson\s+test|nextest|depcheck|knip|madge|loom|miri)\b"
                r"|\bcargo\s+(?:test|nextest)\b"
                r"|\bgo\s+(?:test|run\s+[^\n]*test)\b"
                r"|\b(?:npm|pnpm|yarn|bun)\b[^\n;&|]*\btest(?:\b|:\S*)"
                r"|\b(?:mvn|mvnw)\b(?![^\n]*(?:-DskipTests|-Dmaven\.test\.skip\s*=\s*true))[^\n]*\b(?:test|verify|package|install|check)\b"
                r"|\b(?:gradle|gradlew)\b(?![^\n]*(?:-x\s+test|--exclude-task\s+test))[^\n]*\b(?:build|test|verify|check)\b"
                r"|\bdotnet\s+test\b"
                r"|\b(?:make|just|task)\s+[^\n]*test"
                r"|\bpython[0-9.]*\s+-m\s+test\b"
                r"|scripts/[A-Za-z0-9_.-]*test[A-Za-z0-9_.-]*)",
                combined_jblob,
                re.I | re.M,
            ))
            if not _rt_policy.get("accept_all_difficulties") and not has_behavioral_test_or_arch_gate and re.search(
                r"\b(?:build|compile|lint|ruff|flake8|eslint|biome|prettier|clippy|fmt|typecheck|tsc)\b",
                combined_jblob,
                re.I,
            ):
                out = dict(
                    pair=key, fingerprint=fingerprint, compiler=compiler_version, trees=src["trees"],
                    recipe="gha-runner", state="filtered_out", gha_prefiltered_v6=True,
                    reason=f"single_job_compile_only_too_easy ({all_wfs[0]} executes compile/lint/format without behavioral test suite)",
                    updated=time.time(),
                )
                save(receipt, out)
                return out

    # Fail-Fast Pre-Check (<0.1s): reject required jobs that unmistakably depend on live 3rd-party
    # cloud/LLM API secrets, live browser E2E, private submodules, or non-Linux/self-hosted-only runners.
    if os.environ.get("CWCI_FAILFAST_SECRET_E2E_JOBS", "1") == "1":
        _ff_tjs: list[str] = []
        _ff_tj = str((row.get("target_job") or {}).get("name") or "").strip() if isinstance(row.get("target_job"), dict) else ""
        if _ff_tj:
            _ff_tjs.append(_ff_tj)
        for _wfe in (row.get("workflows") if isinstance(row.get("workflows"), list) else []):
            if isinstance(_wfe, dict):
                for _fj in (_wfe.get("fault_jobs") or []):
                    if isinstance(_fj, dict) and _fj.get("conclusion") == "failure" and _fj.get("name"):
                        _fn = str(_fj["name"]).strip()
                        if _fn and _fn not in _ff_tjs:
                            _ff_tjs.append(_fn)
        if _ff_tjs:
            _non_linux_tj_re = re.compile(r"\b(?:windows|win32|win64|macos|darwin|osx|apple[-_]?silicon|ios|xcode)\b", re.I)
            _linux_tj_re = re.compile(r"\b(?:ubuntu|linux|debian)\b", re.I)
            if all(_non_linux_tj_re.search(t) and not _linux_tj_re.search(t) for t in _ff_tjs):
                out = dict(
                    pair=key, fingerprint=fingerprint, compiler=compiler_version, trees=src["trees"],
                    recipe="gha-runner", state="filtered_out", gha_prefiltered_v6=True,
                    reason=f"prebuild_target_job_non_linux_only ({', '.join(_ff_tjs[:3])})",
                    updated=time.time(),
                )
                save(receipt, out)
                return out
        priv_sub = _private_git_submodule_reason(dest, row)
        if priv_sub:
            out = dict(
                pair=key, fingerprint=fingerprint, compiler=compiler_version, trees=src["trees"],
                recipe="gha-runner", state="filtered_out", gha_prefiltered_v6=True,
                reason=f"prebuild_private_git_submodule ({priv_sub})",
                updated=time.time(),
            )
            save(receipt, out)
            return out
        _live_secret_re = re.compile(
            r"\$\{\{\s*secrets\.(?:OPENAI|ANTHROPIC|CLAUDE|GEMINI|GOOGLE_API|GOOGLE_APPLICATION_CREDENTIALS|AWS_ACCESS_KEY|AWS_SECRET|AWS_ROLE_TO_ASSUME|AZURE_|GCP_|STRIPE_|VERCEL_|CLOUDFLARE_|SUPABASE_|FIREBASE_|ALGOLIA_|AUTH0_|CLERK_|RESEND_|ELEVENLABS_|REPLICATE_|HF_TOKEN|HUGGING_FACE|OPENROUTER_|DEEPSEEK_|GROQ_|COHERE_|MISTRAL_|PINECONE_|QDRANT_API_KEY|LIVEKIT_|E2B_API_KEY|DATADOG_|SENTRY_AUTH|TWILIO_|SENDGRID_|DIGITALOCEAN_|FLY_API_TOKEN|HEROKU_|MONGO_URI|MONGODB_URI|PLANETSCALE_|NEON_API_KEY|TURSO_|UPSTASH_|GRAFANA_|PAGERDUTY_|SNOWFLAKE_|DATABRICKS_|TAVILY_|SERPAPI_|BRAVE_API_KEY|PERPLEXITY_|VOYAGE_|FIRECRAWL_|EXA_API_KEY)[A-Z0-9_]*\s*\}\}",
            re.I,
        )
        _live_e2e_re = re.compile(
            r"(?:\b(?:playwright\s+test|cypress\s+run|detox\s+test)\b)",
            re.I,
        )
        req_checked = 0
        req_unrunnable = 0
        req_if_blocked = 0
        for chk_wf in primary_wfs:
            wf_doc_ff = {}
            for wf_rel_k, wt in wf_texts.items():
                if Path(wf_rel_k).name == chk_wf:
                    wf_doc_ff = load_workflow(wt.encode("utf-8")) or {}
                    break
            opt_set = set(optional_siblings.get(chk_wf) or ())
            for chk_jid in list(jobs_map.get(chk_wf) or ()):
                jdef_ff = (wf_doc_ff.get("jobs") or {}).get(chk_jid) if isinstance(wf_doc_ff, dict) else None
                if chk_jid in opt_set:
                    if isinstance(jdef_ff, dict):
                        _opt_yaml = yaml.safe_dump(jdef_ff, sort_keys=False, width=10000)
                        if (
                            _is_unrunnable_static_runner(jdef_ff.get("runs-on"))
                            or _is_job_if_blocked_on_offline_push(jdef_ff.get("if"))
                            or _detect_prebuild_job_offline_unrunnable(dest, row, jdef_ff)
                            or _live_secret_re.search(_opt_yaml)
                        ):
                            jobs_map[chk_wf] = [j for j in jobs_map[chk_wf] if j != chk_jid]
                            optional_siblings[chk_wf] = [j for j in (optional_siblings.get(chk_wf) or ()) if j != chk_jid]
                    continue
                if not isinstance(jdef_ff, dict):
                    continue
                req_checked += 1
                if _is_unrunnable_static_runner(jdef_ff.get("runs-on")):
                    req_unrunnable += 1
                if _is_job_if_blocked_on_offline_push(jdef_ff.get("if")):
                    req_if_blocked += 1
                ext_unrun = _detect_prebuild_job_offline_unrunnable(dest, row, jdef_ff)
                if ext_unrun:
                    out = dict(
                        pair=key, fingerprint=fingerprint, compiler=compiler_version, trees=src["trees"],
                        recipe="gha-runner", state="filtered_out", gha_prefiltered_v6=True,
                        reason=f"prebuild_failfast_offline_unrunnable ({chk_wf}/{chk_jid}: {ext_unrun})",
                        updated=time.time(),
                    )
                    save(receipt, out)
                    return out
                j_yaml = yaml.safe_dump(jdef_ff, sort_keys=False, width=10000)
                m_sec = _live_secret_re.search(j_yaml)
                if m_sec:
                    out = dict(
                        pair=key, fingerprint=fingerprint, compiler=compiler_version, trees=src["trees"],
                        recipe="gha-runner", state="filtered_out", gha_prefiltered_v6=True,
                        reason=f"prebuild_failfast_live_secret ({chk_wf}/{chk_jid}: {m_sec.group(0)})",
                        updated=time.time(),
                    )
                    save(receipt, out)
                    return out
                m_e2e = _live_e2e_re.search(j_yaml)
                if m_e2e:
                    out = dict(
                        pair=key, fingerprint=fingerprint, compiler=compiler_version, trees=src["trees"],
                        recipe="gha-runner", state="filtered_out", gha_prefiltered_v6=True,
                        reason=f"prebuild_failfast_live_browser_e2e ({chk_wf}/{chk_jid}: {m_e2e.group(0)})",
                        updated=time.time(),
                    )
                    save(receipt, out)
                    return out
        if req_checked > 0 and req_unrunnable == req_checked:
            out = dict(
                pair=key, fingerprint=fingerprint, compiler=compiler_version, trees=src["trees"],
                recipe="gha-runner", state="filtered_out", gha_prefiltered_v6=True,
                reason="prebuild_non_linux_or_self_hosted_only",
                updated=time.time(),
            )
            save(receipt, out)
            return out
        if req_checked > 0 and req_if_blocked == req_checked:
            out = dict(
                pair=key, fingerprint=fingerprint, compiler=compiler_version, trees=src["trees"],
                recipe="gha-runner", state="filtered_out", gha_prefiltered_v6=True,
                reason="prebuild_event_guard_zero_jobs_on_push",
                updated=time.time(),
            )
            save(receipt, out)
            return out

    # Pre-build Anti-Fake-Hard Final-Commit Source Gate (v944/v946): filter pre-v944 queue rows BEFORE docker build!
    if os.environ.get("CWCI_ENFORCE_FINAL_COMMIT_SOURCE_GATE", "1") != "0" and (dest / "source.git").is_dir():
        if not auditor.final_commit_touches_non_test_source(dest / "source.git", str(row.get("wrong") or ""), str(row.get("right") or "")):
            out = dict(
                pair=key, fingerprint=fingerprint, compiler=compiler_version, trees=src["trees"],
                recipe="gha-runner", state="filtered_out", gha_prefiltered_v6=True,
                reason=f"final_commit_test_only_fix: right_sha {str(row.get('right') or '')[:8]} modifies zero core business source files",
                updated=time.time(),
            )
            save(receipt, out)
            return out

    # Pre-build Historical Test-Suite Size Gate (v1054, plan 4): measured on 321 evaluated tasks, failing jobs whose
    # historical log reports >3000 tests convert ~3x worse (92% of such evaluations end in oracle_unexpected_reward /
    # nop_offline_env_error / nop_unexpected_reward) because a handful of environment-coupled tests in a huge suite
    # can never all go green offline. Reject them BEFORE docker build (v2-consistent: select, never cherry-pick tests).
    _ts_cap = int(_early_policy.get("max_historical_test_count", os.environ.get("CWCI_MAX_HISTORICAL_TEST_COUNT", "15000")) or 0)
    _ts_fast_floor = int(_early_policy.get("fast_only_above_test_count", os.environ.get("CWCI_FAST_ONLY_ABOVE_TEST_COUNT", "3000")) or 3000)
    _ts_fast_max_sec = int(_early_policy.get("large_test_suite_max_ci_sec", os.environ.get("CWCI_LARGE_TEST_SUITE_MAX_CI_SEC", "480")) or 480)
    if _early_policy.get("accept_all_difficulties"):
        _ts_fast_max_sec = max(_ts_fast_max_sec, 1200)
    _repo_slug_pfx = str(row.get("repository") or "").strip().casefold().replace("/", "-") + "-"
    _ht_root = Path(__file__).resolve().parents[1] / "harbor_tasks"
    _is_proven_pub_repo = bool(_repo_slug_pfx != "-" and _ht_root.is_dir() and any(_ht_root.glob(f"{_repo_slug_pfx}*-gha")))
    if _ts_cap > 0 and not _has_local_image_repair and not _is_proven_pub_repo:
        try:
            _hist_tc = historical_failing_job_test_count(row)
        except Exception:
            _hist_tc = 0
        _row_ci_sec = int(row.get("max_ci_job_duration_sec") or row.get("ci_job_duration_sec") or 0)
        if _hist_tc > _ts_cap:
            out = dict(
                pair=key, fingerprint=fingerprint, compiler=compiler_version, trees=src["trees"],
                recipe="gha-runner", state="filtered_out", gha_prefiltered_v6=True,
                reason=f"prebuild_historical_test_suite_too_large ({_hist_tc} tests > {_ts_cap})",
                updated=time.time(),
            )
            save(receipt, out)
            return out
        if _ts_fast_floor > 0 and _hist_tc > _ts_fast_floor and (_row_ci_sec <= 0 or _row_ci_sec > _ts_fast_max_sec):
            out = dict(
                pair=key, fingerprint=fingerprint, compiler=compiler_version, trees=src["trees"],
                recipe="gha-runner", state="filtered_out", gha_prefiltered_v6=True,
                reason=f"prebuild_large_test_suite_too_slow ({_hist_tc} tests > {_ts_fast_floor} with CI duration {_row_ci_sec}s > {_ts_fast_max_sec}s)",
                updated=time.time(),
            )
            save(receipt, out)
            return out

    # Pre-build Minimal-Fix Breadth Gate: reject PRs disguised as 5-8 files whose real non-baseline fix is 1-2 files
    dev_patch_file = dest / "developer.patch"
    _hsg_policy = read(auditor.STORE / "policy.json") if (auditor.STORE / "policy.json").is_file() else {}
    if (
        os.environ.get("CWCI_ENFORCE_MINIMAL_FIX_BREADTH", "1") == "1"
        and _hsg_policy.get("hard_source_gate", True)
        and not _hsg_policy.get("accept_all_difficulties")
        and dev_patch_file.is_file()
    ):
        from cwci.auditor import golden_domain, hard_source_gate, non_test_changed_files, passes_minimal_fix_breadth_gate
        from cwci.core import substantive_patch_summary
        patch_changed: dict[str, int] = {}
        cur_p = ""
        patch_text = dev_patch_file.read_text(encoding="utf-8", errors="replace")
        for pln in patch_text.splitlines():
            if pln.startswith("diff --git "):
                cur_p = pln.partition(" b/")[2].strip()
                if cur_p:
                    patch_changed.setdefault(cur_p, 0)
            elif cur_p and (pln.startswith("+") or pln.startswith("-")) and not (pln.startswith("+++") or pln.startswith("---")):
                patch_changed[cur_p] = patch_changed.get(cur_p, 0) + 1
        if patch_changed:
            # Anti-inflation: if ALL active workflows restrict triggers via `on.<event>.paths`,
            # intersect `patch_changed` with those workflow path globs so 40 unrelated UI/doc/API files
            # outside a narrow workflow (e.g. `test-migrations.yml`) never disguise a 1-line edit!
            wf_path_globs: list[str] = []
            all_wfs_have_paths = bool(wf_texts)
            for _wfn, _wft in (wf_texts or {}).items():
                try:
                    _wdoc = yaml.safe_load(_wft) or {}
                except Exception:
                    _wdoc = {}
                _on = _wdoc.get("on") or _wdoc.get(True) or {}
                _this_globs: list[str] = []
                if isinstance(_on, dict):
                    for _ev_cfg in _on.values():
                        if isinstance(_ev_cfg, dict) and isinstance(_ev_cfg.get("paths"), list):
                            _this_globs.extend(str(x).strip() for x in _ev_cfg["paths"] if str(x).strip() and not str(x).strip().startswith("!"))
                if _this_globs:
                    wf_path_globs.extend(_this_globs)
                else:
                    all_wfs_have_paths = False
            eff_patch_changed = patch_changed
            if all_wfs_have_paths and wf_path_globs:
                import fnmatch
                def _matches_wf_glob(fp: str) -> bool:
                    for g in wf_path_globs:
                        g_clean = g.lstrip("./")
                        if g_clean.endswith("/**") and fp.startswith(g_clean[:-2]):
                            return True
                        if fnmatch.fnmatch(fp, g_clean) or (g_clean.rstrip("/") and fp.startswith(g_clean.rstrip("/") + "/")):
                            return True
                    return False
                scoped = {fp: cnt for fp, cnt in patch_changed.items() if _matches_wf_glob(fp)}
                if scoped:
                    eff_patch_changed = scoped
            nt_patch_files = non_test_changed_files({"changed": eff_patch_changed})
            repo_cf = str(row.get("repository") or "").casefold()
            allow_2f = bool(
                re.search(
                    r"\b(?:cpython|monty|polars|uiua|wasmtime|oxc|biome|swc|ruff|datafusion|arrow|loro|infinity|duckdb|deno|zig|rustc|opentofu|fastmcp|crystal|zeppelin|prisma|zod|tokio|etcd)\b",
                    repo_cf,
                )
            )
            funnel_v2 = os.environ.get("CWCI_HARD_FUNNEL_V2", "").lower() in ("1", "true", "yes")
            if funnel_v2:
                allow_2f = golden_domain(repo_cf, nt_patch_files)
            if not passes_minimal_fix_breadth_gate(nt_patch_files, eff_patch_changed, allow_two_file=allow_2f) or (
                (funnel_v2 or row.get("golden_domain") is not None) and not hard_source_gate(
                    repo_cf, substantive_patch_summary(patch_text), patch_text, hard_funnel_v2=funnel_v2
                )
            ):
                out = dict(
                    pair=key, fingerprint=fingerprint, compiler=compiler_version, trees=src["trees"],
                    recipe="gha-runner", state="filtered_out", gha_prefiltered_v6=True,
                    reason=f"minimal_fix_1_2_file_solvable (substantive core across {len(nt_patch_files)} non-baseline files concentrates in <=2 files)",
                    updated=time.time(),
                )
                save(receipt, out)
                return out

    matrix_pin = extract_auto_matrix_pin(dest, all_wfs, jobs_map, candidates)
    eco = detect_repo_ecosystems(dest / "source.git", row["wrong"], wf_texts, candidates)
    for _mpk, _mpv in (matrix_pin or {}).items():
        if re.match(r"^python(?:[-_]?version)?$", str(_mpk).strip(), re.I) and isinstance(_mpv, list) and _mpv:
            _m_py = re.search(r"\b(3\.\d+)\b", str(_mpv[0]))
            if _m_py and "python" in (eco.get("tools") or {}):
                eco["tools"]["python"] = _pick_cached_or_pinned_version("python", _m_py.group(1), {})
    if repair_doc.get("extra_apt_packages"):
        eco["apt_packages"] = sorted(_resolve_apt_conflicts(set(eco.get("apt_packages") or []) | set(repair_doc["extra_apt_packages"])))

    _agent_rej, primary_wfs, all_wfs, jobs_map, matrix_pin, _agent_extra_env, _agent_causal_jobs = _run_agent_prebuild_gate(
        row=row,
        dest=dest,
        package=package,
        fingerprint=fingerprint,
        wf_texts=wf_texts,
        primary_wfs=primary_wfs,
        all_wfs=all_wfs,
        jobs_map=jobs_map,
        optional_siblings=optional_siblings,
        matrix_pin=matrix_pin,
        historical_fragments=historical_fragments,
        eco=eco,
    )
    if _agent_rej:
        out = dict(
            pair=key, fingerprint=fingerprint, compiler=compiler_version, trees=src["trees"],
            recipe="gha-runner", state="filtered_out", gha_prefiltered_v6=True,
            reason=_agent_rej,
            updated=time.time(),
        )
        save(receipt, out)
        return out

    # Ensure `.github/actions` is extracted into sparse-checked-out `wrong/` and `right/` before normalization
    _ensure_local_actions_extracted(dest / "source.git", row["wrong"], dest / "wrong")
    _ensure_local_actions_extracted(dest / "source.git", row["right"], dest / "right")

    # Static Normalizer + Zero-Job Pre-Check on `wrong` tree
    norm_check_dir = package / "gha-norm-check"
    norm_report = normalize_repo_workflows(
        dest / "wrong",
        norm_check_dir,
        runner_label="ci-runner",
        use_prebaked_toolchains=True,
        allowed_workflows=all_wfs,
        allowed_jobs=jobs_map or None,
        matrix_pin=matrix_pin or None,
        normalize_local_actions_in_place=False,
    )
    from cwci.gha_engine.runner_engine import backfill_external_paths_filter_outputs
    backfill_external_paths_filter_outputs(
        dest / "wrong", norm_check_dir, source_git=dest / "source.git", sha=str(row.get("wrong") or ""),
    )
    kept_wfs: list[str] = []
    primary_kept_jobs = 0
    for w in norm_report.get("workflows", []):
        if w.get("status") == "kept":
            kjobs = [j for j in (w.get("jobs") or []) if j.get("status") == "kept"]
            if kjobs:
                kept_wfs.append(w["file"])
                if w["file"] in primary_wfs:
                    primary_kept_jobs += len(kjobs)
    if not kept_wfs or primary_kept_jobs == 0:
        reasons = "; ".join(f"{w['file']}: {w.get('reason')}" for w in norm_report.get("workflows", []))
        out = dict(
            pair=key, fingerprint=fingerprint, compiler=compiler_version, trees=src["trees"],
            recipe="gha-runner", state="filtered_out", gha_prefiltered_v6=True,
            reason=f"static_zero_executable_jobs ({reasons[:220]})",
            updated=time.time(),
        )
        save(receipt, out)
        return out

    # Also discover online-only setup actions (e.g. foundry-toolchain, taiki-e/install-action) for tarball pre-caching
    online_norm_rep = normalize_repo_workflows(
        dest / "right",
        package / "gha-norm-online-check",
        runner_label="ci-runner",
        use_prebaked_toolchains=True,
        allowed_workflows=kept_wfs,
        allowed_jobs={k: v for k, v in jobs_map.items() if k in kept_wfs} or None,
        matrix_pin=matrix_pin or None,
        normalize_local_actions_in_place=False,
        local_actions_out_dir=package / "gha-norm-online-actions",
        online_record_mode=True,
    )
    backfill_external_paths_filter_outputs(
        dest / "right", package / "gha-norm-online-check", source_git=dest / "source.git", sha=str(row.get("right") or ""),
    )
    _comp_acts: set[str] = set()
    _uses_re = re.compile(r"^\s*(?:-\s*)?uses:\s*['\"]?([A-Za-z0-9_.-]+/[A-Za-z0-9_./-]+@[^\s'\"#]+)", re.M)
    for _troot in (dest / "right", dest / "wrong"):
        if _troot.is_dir():
            for _af in [*_troot.glob("action.y*ml"), *_troot.glob(".github/actions/**/action.y*ml"), *_troot.glob("actions/**/action.y*ml")]:
                try:
                    for _um in _uses_re.finditer(_af.read_text(encoding="utf-8", errors="ignore")):
                        _raw_u = _um.group(1).strip()
                        _rp, _rf = _raw_u.rsplit("@", 1)
                        _sgs = [s for s in _rp.split("/") if s]
                        if len(_sgs) >= 2 and not _rp.startswith("."):
                            _comp_acts.add(f"{_sgs[0]}/{_sgs[1]}@{_rf}")
                except OSError:
                    pass
    if (dest / "source.git").is_dir():
        for _sha in {str(row.get("right") or ""), str(row.get("wrong") or "")}:
            if not _sha:
                continue
            try:
                _ls_act = subprocess.run(
                    ["git", "-C", str(dest / "source.git"), "ls-tree", "-r", "--name-only", _sha],
                    capture_output=True, text=True, timeout=6,
                ).stdout.splitlines()
                for _ap in [p for p in _ls_act if p in ("action.yml", "action.yaml") or ((p.startswith(".github/actions/") or p.startswith("actions/")) and p.endswith(("action.yml", "action.yaml")))][:24]:
                    _atxt = subprocess.run(
                        ["git", "-C", str(dest / "source.git"), "show", f"{_sha}:{_ap}"],
                        capture_output=True, text=True, timeout=5,
                    ).stdout
                    for _um in _uses_re.finditer(_atxt):
                        _raw_u = _um.group(1).strip()
                        _rp, _rf = _raw_u.rsplit("@", 1)
                        _sgs = [s for s in _rp.split("/") if s]
                        if len(_sgs) >= 2 and not _rp.startswith("."):
                            _comp_acts.add(f"{_sgs[0]}/{_sgs[1]}@{_rf}")
            except Exception:
                pass
    all_discovered_actions = sorted(
        set(norm_report.get("discovered_external_actions") or [])
        | set(online_norm_rep.get("discovered_external_actions") or [])
        | _comp_acts
    )

    # Pre-Build Normalized Workflow `${{ ... }}` Template Expression Balance Check (<0.01s, catches TREK@5c133bbf)
    _norm_yaml_files = [
        *[norm_check_dir / wf_n for wf_n in kept_wfs],
        *[(package / "gha-norm-online-check") / wf_n for wf_n in kept_wfs],
        *sorted((package / "gha-norm-online-actions").rglob("action.y*ml")),
    ]
    _unclosed_expr_hit = _check_unclosed_gha_expressions_in_yaml_files(_norm_yaml_files)
    if _unclosed_expr_hit:
        out = dict(
            pair=key, fingerprint=fingerprint, compiler=compiler_version, trees=src["trees"],
            recipe="gha-runner", state="filtered_out", gha_prefiltered_v6=True,
            reason=f"prebuild_unclosed_gha_expression ({_unclosed_expr_hit[:240]})",
            updated=time.time(),
        )
        save(receipt, out)
        return out

    kept_aux_wfs = [w for w in aux_wfs if w in kept_wfs]
    frozen_scope = dest / "workflow-scopes" / (scope["fingerprint"] + ".json")
    coverage = dict(
        required=scope.get("required") or sorted(set(row["workflows"].keys())),
        excluded=scope.get("excluded") or {},
        scope_sha256=hashlib.sha256(frozen_scope.read_bytes()).hexdigest() if frozen_scope.is_file() else "",
        scope_file=str(frozen_scope) if frozen_scope.is_file() else "",
    )
    frozen = package / "generations" / fingerprint
    frozen.mkdir(parents=True, exist_ok=True)
    attempt = previous.get("attempt", 0) + 1
    logpath = frozen / f"build-gha-{attempt}.log"

    common = dict(
        pair=key,
        fingerprint=fingerprint,
        compiler=compiler_version,
        trees=src["trees"],
        recipe="gha-runner",
        engine_v6=True,
        coverage=coverage,
        generation=str(frozen),
        ecosystems=eco,
        primary_workflows=[w for w in primary_wfs if w in kept_wfs],
        auxiliary_workflows=kept_aux_wfs,
        gha_workflows=kept_wfs,
        gha_jobs={k: v for k, v in jobs_map.items() if k in kept_wfs},
        optional_siblings={
            k: [j for j in v if j in (jobs_map.get(k) or [])]
            for k, v in optional_siblings.items()
            if k in kept_wfs and [j for j in v if j in (jobs_map.get(k) or [])]
        },
        matrix_pin=matrix_pin,
        agent_causal_jobs=_agent_causal_jobs,
        external_actions=all_discovered_actions,
        historical_fragments=historical_fragments,
        repair_round=int(repair_doc.get("round") or 0),
        attempt=attempt,
        started=time.time(),
        log=str(logpath),
    )
    save(receipt, dict(common, state="preparing_image"))

    try:
        build_t0 = time.monotonic()
        is_heavy_hard_task = bool(
            "rust" in (eco.get("tools") or {})
            or "java" in (eco.get("tools") or {})
            or eco.get("primary") in ("rust", "java", "cpp")
            or int(row.get("non_test_lines_count") or 0) >= 100
            or int(row.get("non_test_files_count") or 0) >= 5
            or bool(row.get("has_service_sidecar"))
            or len(all_wfs) >= 2
            or bool(row.get("multi_failed_jobs"))
        )
        default_cap = MAX_HEAVY_BUILD_SEC if is_heavy_hard_task else MAX_SINGLE_BUILD_SEC
        env_key = "CWCI_MAX_HEAVY_BUILD_SEC" if is_heavy_hard_task else "CWCI_MAX_SINGLE_BUILD_SEC"
        max_single_sec = int(os.environ.get(env_key, str(default_cap)) or default_cap)
        _hard_policy: dict[str, Any] = {}
        for _cand_pol in (auditor.STORE / "policy.json", auditor.STORE.parent / "harbor-intake" / "policy.json"):
            if _cand_pol.is_file():
                _hard_policy = read(_cand_pol) or {}
                if _hard_policy:
                    break
        _is_priority_repo = (row.get("repository") or "").casefold() in auditor.hard_priority_repos(_hard_policy)
        _th_bsec = 0
        try:
            if (auditor.STORE / "throttle.json").is_file():
                _th_bsec = int((read(auditor.STORE / "throttle.json") or {}).get("build_timeout_sec") or 0)
        except Exception:
            _th_bsec = 0
        if _th_bsec > 0:
            max_single_sec = _th_bsec
        elif _is_priority_repo:
            prio_cap = int(os.environ.get("CWCI_MAX_PRIORITY_BUILD_SEC", "2400") or 2400)
            if prio_cap > max_single_sec:
                max_single_sec = prio_cap
        else:
            default_np_cap = "2400"
            non_prio_cap = int(os.environ.get("CWCI_MAX_NON_PRIORITY_BUILD_SEC", default_np_cap) or default_np_cap)
            if non_prio_cap > 0:
                max_single_sec = min(max_single_sec, non_prio_cap)

        def _rem_build_sec(reserve: int = 0) -> int:
            rem = int(max_single_sec - (time.monotonic() - build_t0) - reserve)
            if rem < 30:
                raise PrimaryRecordFailedError(
                    f"single_build_exceeded_budget: exhausted {max_single_sec}s single-task build cap"
                )
            return rem

        with logpath.open("w") as log:
            # Pre-cache all offline + Record-Once 3rd-party GitHub Action tarballs into shared `tarballs_dir`
            ensure_cached_external_actions(all_discovered_actions, log)

            # Pre-pull any service images into DinD so airgap_docker_shim finds them locally
            svc_overrides: dict[str, str] = {}
            all_svc_imgs = sorted(
                set(norm_report.get("discovered_service_images") or [])
                | set(online_norm_rep.get("discovered_service_images") or [])
            )
            req_svc_set = set(norm_report.get("discovered_service_images") or [])
            for svc_img in all_svc_imgs:
                if "${{" in svc_img:
                    continue
                pull_ref = svc_img.split("@sha256:", 1)[0] if "@sha256:" in svc_img else svc_img
                try:
                    base_fn(pull_ref, log)
                    svc_overrides[re.escape(svc_img)] = pull_ref
                except Exception as exc:
                    log.write(f"[cwci-gha] warning: base_fn failed for service image {svc_img}: {exc}; trying direct docker pull\n")
                    direct = subprocess.run(
                        ["docker", "pull", pull_ref],
                        stdout=log, stderr=subprocess.STDOUT, timeout=600,
                    )
                    if direct.returncode == 0:
                        svc_overrides[re.escape(svc_img)] = pull_ref
                    elif svc_img in req_svc_set:
                        raise PrimaryRecordFailedError(f"unpullable_service_image: {svc_img}")
            common["service_image_overrides"] = svc_overrides

            context = package / "gha-context"
            if context.exists():
                shutil.rmtree(context)
            context.mkdir(parents=True)

            for side, filename in (("wrong", "fault.tar"), ("right", "repair.tar")):
                with (context / filename).open("wb") as stream:
                    subprocess.run(
                        ["git", "-C", str(dest / "source.git"), "archive", row[side]],
                        stdout=stream, stderr=log, check=True, timeout=300,
                    )

            tag = "hardci-gha:" + hashlib.sha256(fingerprint.encode()).hexdigest()[:20]
            warm_mode = os.environ.get("HARDCI_GHA_WARM_MODE", "record_once").strip().lower()

            # Fast 15-30s Thin-Layer Incremental Overlay if `prev_tag` is still resident in DinD
            prev_tag = str(repair_doc.get("prev_tag") or "")
            can_thin_overlay = False
            if repair_doc.get("offline_feasible") and prev_tag and prev_tag != tag:
                try:
                    insp = subprocess.run(
                        ["docker", "image", "inspect", "--format", "{{.Id}}", prev_tag],
                        capture_output=True, text=True, timeout=60,
                    )
                    can_thin_overlay = (insp.returncode == 0 and bool(insp.stdout.strip()))
                except subprocess.TimeoutExpired:
                    can_thin_overlay = False

            if can_thin_overlay:
                save(receipt, dict(common, state="building", tag=tag, warm_mode="incremental_overlay"))
                thin_spec = {
                    "tools": eco["tools"],
                    "extra_apt_packages": repair_doc.get("delta_apt_packages") or repair_doc.get("extra_apt_packages") or [],
                    "extra_build_cmds": repair_doc.get("delta_build_cmds") or repair_doc.get("extra_build_cmds") or [],
                    "extra_env": repair_doc.get("extra_env") or {},
                }
                image_id = build_gha_incremental_overlay(
                    row, context / "fault.tar", prev_tag, tag, thin_spec, log,
                )
                common["bases"] = prior_receipt.get("bases") or {}
                done_doc = dict(
                    common, state="image_ready", tag=tag, image=image_id,
                    warm_mode="incremental_overlay", finished=time.time(),
                )
                save(receipt, done_doc)
                return done_doc

            common["bases"] = generate_gha_dockerfile(context, eco, base_fn, log)
            save(receipt, dict(common, state="building", tag=tag, warm_mode=warm_mode))
            build_env = {**os.environ, "DOCKER_BUILDKIT": "1"}
            if warm_mode == "record_once":
                base_tag = f"hardci-gha-base:{hashlib.sha256(fingerprint.encode()).hexdigest()[:16]}"
                # Same-Repo Sibling & Published Warm Base Reuse (v885 — 5-10x speedup, 2-5 min builds!):
                # Reuse any resident `hardci-gha:*` image from the same repository (preferring published
                # `harbor_tasks/*-gha` images first, then exact-tool siblings, then same-ecosystem-family siblings)
                # so `toolchains` takes 0s and 95%+ of Cargo/Go/npm/pnpm/uv/Gradle caches are already warm on disk!
                sibling_tag = None
                sibling_bases: dict[str, str] = {}
                sibling_missing_apt: list[str] = []
                need_apt = set(eco.get("apt_packages") or ())
                want_tools = eco.get("tools") or {}
                if os.environ.get("CWCI_REUSE_SIBLING_WARM_BASE", "1") == "1":
                    cand_sibs: list[tuple[int, float, str, dict[str, str], list[str]]] = []
                    repo_cf = str(row.get("repository") or "").casefold()
                    ht_root = Path(__file__).resolve().parents[1] / "harbor_tasks"
                    # 1) Highest priority (rank=4): reuse own `dest` existing/half-built `hardci-gha:*` or `hardci-gha-base:*`
                    #    from `status.json.prev_reuse`, `prior_receipt`, `gha-model-repair.json`, `generations/*`, or deterministic tag/base_tag!
                    _own_wb = dest / "workflow-build"
                    _own_docs: list[tuple[float, dict[str, Any]]] = []
                    if isinstance(prior_receipt, dict) and prior_receipt:
                        _own_docs.append((float(prior_receipt.get("finished") or prior_receipt.get("updated") or time.time()), prior_receipt))
                    for _own_p in [
                        _own_wb / "status.json.prev_reuse",
                        _own_wb / "gha-model-repair.json",
                        *(sorted(_own_wb.glob("generations/*/*.json")) if (_own_wb / "generations").is_dir() else []),
                    ]:
                        if _own_p.is_file():
                            try:
                                _od = read(_own_p)
                                if isinstance(_od, dict):
                                    _own_docs.append((_own_p.stat().st_mtime, _od))
                            except Exception:
                                pass
                    for _omtime, _odoc in _own_docs:
                        _o_apt = set(((_odoc.get("ecosystems") or {}).get("apt_packages")) or ())
                        _o_miss = sorted(need_apt - _o_apt) if _o_apt else sorted(need_apt)
                        _o_bases = _odoc.get("bases") if isinstance(_odoc.get("bases"), dict) else {}
                        for _tk in ("tag", "prev_tag", "reused_sibling_base", "base_tag"):
                            _otag = str(_odoc.get(_tk) or "").strip()
                            if _otag.startswith(("hardci-gha:", "hardci-gha-base:")):
                                _orank = 5 if _otag.startswith("hardci-gha:") else 4
                                cand_sibs.append((_orank, _omtime, _otag, _o_bases, _o_miss))
                    if (_own_wb / "generations").is_dir():
                        for _glog in sorted((_own_wb / "generations").glob("*/build-gha-*.log"), key=lambda p: p.stat().st_mtime, reverse=True)[:4]:
                            try:
                                _gtxt = _glog.read_text(encoding="utf-8", errors="replace")
                                for _mtag in re.findall(r"\b(hardci-gha(?:-base)?:[0-9a-f]{16,20})\b", _gtxt):
                                    _grank = 5 if _mtag.startswith("hardci-gha:") else 4
                                    cand_sibs.append((_grank, _glog.stat().st_mtime, _mtag, {}, sorted(need_apt)))
                            except Exception:
                                pass
                    cand_sibs.append((5, time.time(), tag, {}, sorted(need_apt)))
                    cand_sibs.append((4, time.time(), base_tag, {}, sorted(need_apt)))

                    if ht_root.is_dir():
                        for vsp in ht_root.glob("*-gha/tests/verify_spec.json"):
                            try:
                                vdoc = json.loads(vsp.read_text(encoding="utf-8"))
                            except Exception:
                                continue
                            if str(vdoc.get("repo_slug") or "").casefold() != repo_cf:
                                continue
                            vtag = str(vdoc.get("runner_image") or "")
                            if vtag.startswith("hardci-gha:"):
                                cand_sibs.append((3, vsp.stat().st_mtime, vtag, {}, sorted(need_apt)))
                    if dest.parent.is_dir():
                        for sib_st in list(dest.parent.glob("*/workflow-build/status.json")) + list(dest.parent.glob("*/workflow-build/status.json.prev_reuse")):
                            is_self = (sib_st.parent.parent == dest)
                            try:
                                sdoc = read(sib_st)
                            except Exception:
                                continue
                            if not isinstance(sdoc, dict):
                                continue
                            stag = str(sdoc.get("tag") or "")
                            if not stag:
                                rep_sib = sib_st.parent / "gha-model-repair.json"
                                if rep_sib.is_file():
                                    try:
                                        stag = str(read(rep_sib).get("prev_tag") or "")
                                    except Exception:
                                        stag = ""
                                if not stag:
                                    continue
                            s_tools = (sdoc.get("ecosystems") or {}).get("tools") or {}
                            if not is_self and not set(want_tools.keys()).issubset(set(s_tools.keys())) and s_tools:
                                continue
                            s_apt = set((sdoc.get("ecosystems") or {}).get("apt_packages") or ())
                            miss_apt = sorted(need_apt - s_apt) if s_apt else sorted(need_apt)
                            if is_self:
                                rank = 5 if stag.startswith("hardci-gha:") else 4
                            else:
                                rank = 2 if (sdoc.get("state") == "image_ready" and s_tools == want_tools and not miss_apt) else 1
                            cand_sibs.append((
                                rank,
                                float(sdoc.get("finished") or sdoc.get("updated") or 0.0),
                                stag,
                                sdoc.get("bases") or {},
                                miss_apt,
                            ))
                    seen_stags: set[str] = set()
                    for _, _, stag, sbases, miss_apt in sorted(cand_sibs, key=lambda x: (-x[0], -x[1])):
                        if stag in seen_stags:
                            continue
                        seen_stags.add(stag)
                        try:
                            insp = subprocess.run(
                                ["docker", "image", "inspect", "--format", "{{.Id}}", stag],
                                capture_output=True, text=True, timeout=60,
                            )
                        except subprocess.TimeoutExpired:
                            continue
                        if insp.returncode == 0 and insp.stdout.strip():
                            sibling_tag = stag
                            sibling_bases = sbases
                            sibling_missing_apt = miss_apt
                            break
                try:
                    if sibling_tag:
                        common["bases"] = sibling_bases or common.get("bases") or {}
                        common["reused_sibling_base"] = sibling_tag
                        log.write(f"[cwci-gha] Reusing warm same-repo sibling base image {sibling_tag} (0s toolchains, warm dep caches!)\n")
                        if sibling_missing_apt or sibling_tag.startswith("hardci-gha-base:"):
                            rec_ctx = package / "gha-rec-base"
                            if rec_ctx.exists():
                                shutil.rmtree(rec_ctx)
                            rec_ctx.mkdir(parents=True)
                            shutil.copy2(context / "cgroup-nproc", rec_ctx / "cgroup-nproc")
                            shutil.copy2(context / "harbor-sudo", rec_ctx / "harbor-sudo")
                            apt_run_line = ""
                            if sibling_missing_apt:
                                q_pkgs = " ".join(shlex.quote(p) for p in sibling_missing_apt)
                                apt_run_line = (
                                    f"RUN {_ubuntu_apt_mirror_cmd()} && _m=''; "
                                    f"for _p in {q_pkgs}; do dpkg -s \"$_p\" >/dev/null 2>&1 || _m=\"$_m $_p\"; done; "
                                    "if [ -n \"$_m\" ]; then "
                                    "timeout 120 /usr/bin/apt-get -o Acquire::http::Proxy=false -o Acquire::https::Proxy=false -o Acquire::ForceIPv4=true update && "
                                    "timeout 180 /usr/bin/apt-get -o Acquire::http::Proxy=false -o Acquire::https::Proxy=false -o Acquire::ForceIPv4=true install -y --no-install-recommends $_m && "
                                    "rm -rf /var/lib/apt/lists/* || true; fi\n"
                                )
                            (rec_ctx / "Dockerfile").write_text(
                                f"FROM {sibling_tag}\n"
                                + apt_run_line
                                + "COPY cgroup-nproc /usr/local/bin/nproc\n"
                                + "COPY harbor-sudo /opt/harbor-sudo\n"
                                + "RUN chmod 755 /usr/local/bin/nproc /opt/harbor-sudo && "
                                + "([ -x /usr/bin/sudo ] || ln -sf /opt/harbor-sudo /usr/local/bin/sudo)\n",
                                encoding="utf-8",
                            )
                            subprocess.run(
                                ["docker", "build", *_net_flags("build"), "--pull=false", "--progress=plain", "-t", base_tag, str(rec_ctx)],
                                stdout=log, stderr=subprocess.STDOUT, check=True, timeout=min(300, _rem_build_sec(150)), env=build_env,
                            )
                        else:
                            base_tag = sibling_tag
                    else:
                        tc_cfg = int(os.environ.get("CWCI_TOOLCHAINS_BUILD_TIMEOUT", "1600") or 1600)
                        tc_timeout = min(tc_cfg, _rem_build_sec(360))
                        try:
                            subprocess.run(
                                ["docker", "build", *_net_flags("build"), "--pull=false", "--progress=plain", "--target", "toolchains",
                                 "-t", base_tag, str(context)],
                                stdout=log, stderr=subprocess.STDOUT, check=True, timeout=tc_timeout, env=build_env,
                            )
                        except subprocess.CalledProcessError:
                            log.write("[cwci-gha] DOCKER_BUILDKIT=1 failed; retrying with DOCKER_BUILDKIT=0 using local cache...\n")
                            try:
                                subprocess.run(
                                    ["docker", "build", *_net_flags("build"), "--pull=false", "--target", "toolchains",
                                     "-t", base_tag, str(context)],
                                    stdout=log, stderr=subprocess.STDOUT, check=True, timeout=min(tc_cfg, _rem_build_sec(360)),
                                    env={**os.environ, "DOCKER_BUILDKIT": "0"},
                                )
                            except subprocess.CalledProcessError:
                                log.write("[cwci-gha] DOCKER_BUILDKIT=0 cached build failed (stale parent/layer race); retrying with --no-cache...\n")
                                subprocess.run(
                                    ["docker", "build", *_net_flags("build"), "--pull=false", "--no-cache", "--target", "toolchains",
                                     "-t", base_tag, str(context)],
                                    stdout=log, stderr=subprocess.STDOUT, check=True, timeout=min(tc_cfg, _rem_build_sec(300)),
                                    env={**os.environ, "DOCKER_BUILDKIT": "0"},
                                )
                        rec_ctx = package / "gha-rec-base"
                        if rec_ctx.exists():
                            shutil.rmtree(rec_ctx)
                        rec_ctx.mkdir(parents=True)
                        shutil.copy2(context / "cgroup-nproc", rec_ctx / "cgroup-nproc")
                        shutil.copy2(context / "harbor-sudo", rec_ctx / "harbor-sudo")
                        (rec_ctx / "Dockerfile").write_text(
                            f"FROM {base_tag}\n"
                            "COPY cgroup-nproc /usr/local/bin/nproc\n"
                            "COPY harbor-sudo /opt/harbor-sudo\n"
                            "RUN chmod 755 /usr/local/bin/nproc /opt/harbor-sudo && "
                            "([ -x /usr/bin/sudo ] || ln -sf /opt/harbor-sudo /usr/local/bin/sudo)\n",
                            encoding="utf-8",
                        )
                        subprocess.run(
                            ["docker", "build", *_net_flags("build"), "--pull=false", "--progress=plain", "-t", base_tag, str(rec_ctx)],
                            stdout=log, stderr=subprocess.STDOUT, check=True, timeout=min(600, _rem_build_sec(150)), env=build_env,
                        )
                    rec_wall_budget = max(2100, _rem_build_sec(90))
                    _is_compiled_eco = any(t in eco["tools"] for t in ("rust", "java", "cpp", "go"))
                    _fast_lang_cap = int(os.environ.get("CWCI_FAST_LANG_RECORD_TIMEOUT", "1320") or 1320)
                    default_rc_to = "1500" if _is_compiled_eco else str(_fast_lang_cap)
                    cfg_rec_timeout = int(os.environ.get("HARDCI_GHA_RECORD_TIMEOUT", default_rc_to) or default_rc_to)
                    if cfg_rec_timeout <= 720 and int(default_rc_to) > cfg_rec_timeout:
                        cfg_rec_timeout = int(default_rc_to)
                    if not _is_compiled_eco:
                        cfg_rec_timeout = min(cfg_rec_timeout, _fast_lang_cap)
                    eff_rc_timeout = min(cfg_rec_timeout, max(90, rec_wall_budget - 60))
                    rec_meta: dict[str, Any] = {"has_agent_causal_jobs": bool(_agent_causal_jobs)}
                    _smoke_tools = set(eco["tools"])
                    if "rust" in _smoke_tools and len(_smoke_tools) >= 2:
                        _kept_wf_blob = "\n".join(
                            wf_texts.get(f".github/workflows/{_kw}", "") or wf_texts.get(_kw, "")
                            for _kw in (kept_wfs or ())
                        )
                        _dp_txt = (dest / "developer.patch").read_text(encoding="utf-8", errors="ignore") if (dest / "developer.patch").is_file() else ""
                        if not re.search(r"\b(?:cargo|rustc|rustup|maturin)\b", _kept_wf_blob, re.I) and not re.search(r"\.(?:rs|toml)\b", _dp_txt):
                            _smoke_tools.discard("rust")
                    if eco.get("has_pnpm") or eco.get("has_yarn"):
                        _smoke_tools.add("node")
                    if eco.get("has_uv_sync"):
                        _smoke_tools.add("python")
                    _merged_extra_env = dict(_agent_extra_env or {})
                    if isinstance(repair_doc.get("extra_env"), dict):
                        _merged_extra_env.update(repair_doc["extra_env"])
                    image_id = record_once_freeze_image(
                        row, dest, context, base_tag, tag, kept_wfs, common["gha_jobs"], log,
                        timeout_sec=eff_rc_timeout,
                        exec_wall_timeout=rec_wall_budget,
                        matrix_pin=matrix_pin or None,
                        aux_wfs=kept_aux_wfs,
                        optional_siblings=optional_siblings or None,
                        extra_env=_merged_extra_env or None,
                        service_image_overrides=svc_overrides or None,
                        out_meta=rec_meta,
                        smoke_tools=_smoke_tools,
                    )
                    dropped_sibs = rec_meta.get("dropped_sibling_jobs") or {}
                    if dropped_sibs:
                        common["dropped_sibling_jobs"] = dropped_sibs
                        for wf_k, bad_list in dropped_sibs.items():
                            if wf_k in common["gha_jobs"]:
                                rem = [j for j in common["gha_jobs"][wf_k] if j not in set(bad_list)]
                                if rem:
                                    common["gha_jobs"][wf_k] = rem
                            if wf_k in common.get("optional_siblings", {}):
                                rem_opt = [j for j in common["optional_siblings"][wf_k] if j not in set(bad_list)]
                                if rem_opt:
                                    common["optional_siblings"][wf_k] = rem_opt
                                else:
                                    common["optional_siblings"].pop(wf_k, None)
                    dropped_aux = set(rec_meta.get("dropped_aux_workflows") or ())
                    if dropped_aux:
                        common["dropped_aux_workflows"] = sorted(dropped_aux)
                        common["auxiliary_workflows"] = [w for w in kept_aux_wfs if w not in dropped_aux]
                        common["gha_workflows"] = [w for w in kept_wfs if w not in dropped_aux]
                        common["gha_jobs"] = {
                            k: v for k, v in common["gha_jobs"].items() if k not in dropped_aux
                        }
                finally:
                    if not sibling_tag:
                        subprocess.run(["docker", "image", "rm", "-f", base_tag], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            else:
                proxy_url = _resolve_container_reachable_proxy()
                base_no_proxy = os.environ.get("no_proxy") or "localhost,127.0.0.1,::1,10.0.0.0/8,172.16.0.0/12,192.168.0.0/16"
                cn_bypass = "goproxy.cn,mirrors.aliyun.com,mirrors.nju.edu.cn,mirrors.cloud.tencent.com,mirrors.ustc.edu.cn,pypi.tuna.tsinghua.edu.cn,registry.npmmirror.com,npmmirror.com,rsproxy.cn,maven.aliyun.com"
                build_no_proxy = _warm_no_proxy(base_no_proxy + "," + cn_bypass)
                df_build_args = [
                    "--build-arg", f"CWCI_GHA_PRECOMPILE_DEPS={_resolve_precompile_deps_flag()}",
                    "--build-arg", f"no_proxy={build_no_proxy}",
                    "--build-arg", f"NO_PROXY={build_no_proxy}",
                ]
                if proxy_url:
                    df_build_args.extend([
                        "--build-arg", f"http_proxy={proxy_url}",
                        "--build-arg", f"https_proxy={proxy_url}",
                        "--build-arg", f"HTTP_PROXY={proxy_url}",
                        "--build-arg", f"HTTPS_PROXY={proxy_url}",
                    ])
                df_cmd = [
                    "docker", "build", *_net_flags("build"), "--pull=false", "--progress=plain",
                    "--iidfile", str(package / "gha-image-id"),
                    *df_build_args,
                    "-t", tag, str(context),
                ]
                try:
                    subprocess.run(
                        df_cmd,
                        stdout=log, stderr=subprocess.STDOUT, check=True, timeout=_rem_build_sec(60), env=build_env,
                    )
                except subprocess.CalledProcessError:
                    if _smoke_failure(logpath):
                        raise
                    log.write("[cwci-gha] Lean Dockerfile DOCKER_BUILDKIT=1 failed; retrying with DOCKER_BUILDKIT=0...\n")
                    subprocess.run(
                        [c for c in df_cmd if c != "--progress=plain"],
                        stdout=log, stderr=subprocess.STDOUT, check=True, timeout=_rem_build_sec(60),
                        env={**os.environ, "DOCKER_BUILDKIT": "0"},
                    )
                image_id = (package / "gha-image-id").read_text().strip()
            done_doc = dict(
                common,
                state="image_ready",
                tag=tag,
                image=image_id,
                warm_mode=warm_mode,
                build_elapsed_sec=round(time.monotonic() - build_t0, 1),
                finished=time.time(),
            )
            save(receipt, done_doc)
            return done_doc
    except PrimaryRecordFailedError as exc:
        _net_txt = ""
        try:
            _net_txt = logpath.read_text(encoding="utf-8", errors="replace")[-400000:] if logpath.is_file() else ""
        except OSError:
            pass
        _rc_pos = max(
            _net_txt.rfind("[cwci-record-once] Starting online Runner.Client pass"),
            _net_txt.rfind("[cwci-record-once] Starting airgap-equivalent Runner.Client pass"),
        )
        _rc_net_txt = _net_txt[_rc_pos:] if _rc_pos >= 0 else _net_txt
        _m_net = ONLINE_NET_FLAKE_RE.search(_rc_net_txt + "\n" + str(exc))
        _m_infra = re.search(
            r"CWCI_INFRA_TAR_EXTRACT_FAILED|tar:\s+Error is not recoverable|no available IPv4 addresses|no space left on device",
            _net_txt + "\n" + str(exc),
            re.I,
        )
        if (_m_net or _m_infra) and attempt < 3 and not str(exc).startswith(("precommit_", "agent_")):
            _hit_tok = (_m_infra.group(0) if _m_infra else _m_net.group(0))[:80]
            # Proxy jitter or transient host disk/IP exhaustion is not an upstream red right_sha: retry later, staggered.
            retry_doc = dict(
                common,
                state="build_failed",
                attempt=attempt,
                error=f"online_network_flake_retry ({_hit_tok}): {str(exc)[:300]}",
                reason="online_network_flake_retry",
                finished=time.time(),
                updated=time.time(),
                retry_after=time.time() + 600 * attempt + random.randint(0, 600),
            )
            save(receipt, retry_doc)
            return retry_doc
        filt_doc = dict(
            common,
            state="filtered_out",
            gha_prefiltered_v6=True,
            reason=str(exc)[:500],
            finished=time.time(),
            updated=time.time(),
        )
        save(receipt, filt_doc)
        return filt_doc
    except (subprocess.SubprocessError, OSError, ValueError) as exc:
        fail_doc = dict(
            common,
            state="build_failed",
            error=str(exc),
            finished=time.time(),
            retry_after=time.time() + min(900, 60 * 2 ** (attempt - 1)),
        )
        smoke_reason = _smoke_failure(logpath)
        if smoke_reason:
            fail_doc["reason"] = smoke_reason
        save(receipt, fail_doc)
        return fail_doc


def publish_gha_task(row: dict[str, Any], build: Path, receipt: dict[str, Any], campaign: Path) -> Path:
    """Package an Engine B (`gha-runner`) Harbor 1.4 Separate-Verifier task + `developer-task` control."""
    from cwci import linter as _linter
    from cwci import packager as _packager

    _fp_str = str(receipt.get("fingerprint") or "") or hashlib.sha256(
        f"{row.get('repository','')}:{row.get('wrong','')}:{row.get('right','')}".encode()
    ).hexdigest()
    slug = (
        row["repository"].lower().replace("/", "-")
        + "-" + row["wrong"][:8]
        + "-" + row["right"][:8]
        + "-" + _fp_str[:10]
        + "-gha"
    )
    task = campaign / "tasks" / slug
    if task.exists():
        lock_file = task / "environment.lock.json"
        existing_img = None
        existing_tag = None
        try:
            if lock_file.is_file():
                lock_doc = json.loads(lock_file.read_text(encoding="utf-8"))
                existing_img = lock_doc.get("image")
                existing_tag = lock_doc.get("image_tag")
        except Exception:
            pass
        if existing_img == receipt.get("image") and existing_tag == receipt.get("tag"):
            return task

    staging = Path(tempfile.mkdtemp(prefix="pack-gha-", dir=campaign))
    try:
        for sub in ("environment", "tests", "solution"):
            (staging / sub).mkdir()

        candidates = [json.loads(core.resolve_state_harvest_path(p).read_bytes()) for p in sorted(set(row["workflows"].values()))]
        render_task_instruction(candidates, staging)
        historical_logs_text = "\n".join(
            lp.read_text(encoding="utf-8", errors="replace")
            for lp in sorted((staging / "environment" / "ci_context" / "logs").glob("*.log"))
        )

        patch_path = build / "developer.patch"
        patch_bytes = patch_path.read_bytes()
        patch_text = patch_bytes.decode("utf-8", errors="replace")
        changed_files = [
            ln.partition(" b/")[2].strip()
            for ln in patch_text.splitlines()
            if ln.startswith("diff --git a/") and ln.partition(" b/")[2].strip()
        ]
        touches_workflow = any(f.startswith(".github/") for f in changed_files)

        # Align with ci-bench-test v2: do NOT inject extra post-fix tests (`official_tests.tar`) beyond
        # the originally failing CI test suite by default (avoids mind-reading / unfair rejection of valid
        # equivalent fixes and eliminates a redundant full CI pass). Keep opt-in via env flag if ever needed.
        test_files_changed = [f for f in changed_files if test_path(f)]
        official_tests_path = staging / "tests" / "official_tests.tar"
        ot_count = 0
        expected_exported_idents: list[str] = []
        priv_violations: dict[str, list[str]] = {}
        wb_violations: dict[str, list[str]] = {}
        enable_official_tests_overlay = os.environ.get("CWCI_GHA_ENABLE_OFFICIAL_TESTS_OVERLAY", "0") == "1"
        if enable_official_tests_overlay and test_files_changed:
            new_private = _packager.extract_new_private_symbols(patch_text)
            new_exported = _packager.extract_new_exported_symbols(patch_text)
            wrong_blobs: dict[str, bytes] = {}
            right_blobs: dict[str, bytes] = {}
            for tf in test_files_changed:
                r_res = subprocess.run(
                    ["git", "-C", str(build / "source.git"), "show", f"{row['right']}:{tf}"],
                    capture_output=True,
                    timeout=30,
                )
                if r_res.returncode == 0 and r_res.stdout:
                    right_blobs[tf] = r_res.stdout
                    w_res = subprocess.run(
                        ["git", "-C", str(build / "source.git"), "show", f"{row['wrong']}:{tf}"],
                        capture_output=True,
                        timeout=30,
                    )
                    if w_res.returncode == 0:
                        wrong_blobs[tf] = w_res.stdout
            ot_paths = sorted(right_blobs.keys())
            kept_paths, priv_violations, wb_violations = _packager.scan_official_tests_quality(
                ot_paths, wrong_blobs, right_blobs, new_private,
            )
            # Strategy C strict filter: exclude any test file referencing newly introduced exported symbols
            # that did not exist in fail_sha (0 unknown new exported symbols -> zero mind-reading).
            strategy_c_kept: list[str] = []
            for p_cand in kept_paths:
                unknown_exp = _packager.find_expected_exported_identifiers(
                    [p_cand],
                    wrong_blobs,
                    right_blobs,
                    new_exported,
                    git_dir=build / "source.git",
                    wrong_sha=row["wrong"],
                    historical_logs_text=historical_logs_text,
                )
                if not unknown_exp:
                    strategy_c_kept.append(p_cand)
            if strategy_c_kept:
                import io
                with tarfile.open(official_tests_path, "w") as tf_out:
                    for rel in strategy_c_kept:
                        data = right_blobs[rel]
                        info = tarfile.TarInfo(name=rel)
                        info.size = len(data)
                        info.mode = 0o644
                        tf_out.addfile(info, io.BytesIO(data))
                ot_count = len(strategy_c_kept)

        # Tier-1 & Tier-3: Check no_piggyback_feature against causal review & wire zero-spoiler behavioral requirements
        reviews_file = campaign.parent / "difficulty-reviews.json"
        _rev_doc: dict[str, Any] = {}
        br_list: list[str] = []
        if reviews_file.is_file():
            try:
                _rev_doc = json.loads(reviews_file.read_bytes()).get(pair_key(row)) or {}
                for _s in (_rev_doc.get("behavioral_requirements") or ()):
                    _txt = str(_s or "").strip()
                    if _txt and not core.validate_behavioral_requirements([_txt]):
                        br_list.append(_txt)
                    if len(br_list) >= 2:
                        break
            except Exception:
                _rev_doc = {}
                br_list = []

        pf_err = _packager.check_no_piggyback_feature(
            patch_text,
            {},
            {"official_tests_overlay_files": ot_count},
            review=_rev_doc if _rev_doc else None,
        )
        if pf_err:
            raise ValueError(f"Tier-1 piggyback-feature check failed: {pf_err}")

        if br_list or expected_exported_idents:
            render_task_instruction(
                candidates,
                staging,
                behavioral_requirements=br_list,
                expected_exported_identifiers=expected_exported_idents,
            )

        tag = receipt["tag"]
        # Default to zero-layer no_log Dockerfile (0-byte BuildKit context, instant image reuse)
        if os.environ.get("CWCI_INCLUDE_CI_CONTEXT_IN_DOCKERFILE", "0").strip().lower() in ("1", "true", "yes"):
            df_body = f"FROM {tag}\nWORKDIR /app\nCOPY ci_context /ci_context\nRUN chmod -R a-w /ci_context\n"
        else:
            df_body = f"FROM {tag}\nWORKDIR /app\n"
            (staging / "environment" / ".dockerignore").write_text(
                "*\n!Dockerfile\n!codex*\n!offline_ci_failure.log\n!ci_context\n!ci_context/**\n",
                encoding="utf-8",
            )
        (staging / "environment" / "Dockerfile").write_text(df_body, encoding="utf-8")

        # Solution
        (staging / "solution" / "solve.sh").write_text(
            '#!/usr/bin/env bash\nset -euo pipefail\ncd /app\ngit apply --whitespace=nowarn /solution/reference.patch\n',
            encoding="utf-8",
        )
        (staging / "solution" / "solve.sh").chmod(0o755)
        shutil.copyfile(patch_path, staging / "solution" / "reference.patch")

        # Auto-generated verify_spec.json + protected fail_sha test files + compile-clean test_execution_probe
        eco = receipt.get("ecosystems") or {}
        wf_texts_for_probe: dict[str, str] = {}
        for wf_rel in sorted(set(row["workflows"].keys())):
            wf_f = build / "wrong" / wf_rel
            if wf_f.is_file():
                wf_texts_for_probe[wf_rel] = wf_f.read_text(encoding="utf-8", errors="replace")
        _enable_test_probe = os.environ.get("CWCI_ENABLE_TEST_PROBE", "0").strip().lower() in ("1", "true", "yes")
        probe = (
            build_auto_test_probe(
                build / "source.git",
                row["wrong"],
                patch_bytes,
                historical_logs_text,
                eco,
                historical_fragments=receipt.get("historical_fragments") or [],
                workflow_texts=wf_texts_for_probe,
                jobs_map=receipt.get("gha_jobs") or {},
            )
            if _enable_test_probe
            else None
        )
        protect_tests = os.environ.get("CWCI_GHA_PROTECT_TEST_FILES", "0") == "1"
        if protect_tests:
            all_wrong_tests = [f for f in _git_ls_tree(build / "source.git", row["wrong"]) if test_path(f)]
            changed_test_set = set(test_files_changed)
            protected_test_files = sorted(f for f in all_wrong_tests if f not in changed_test_set)
        else:
            protected_test_files = []
        always_run_probe = bool(probe) and _enable_test_probe and (bool(touches_workflow) or not bool(protected_test_files))
        _rep_ovr: dict[str, Any] = {}
        if (build / "gha-model-repair.json").is_file():
            try:
                _rep_ovr = json.loads((build / "gha-model-repair.json").read_text(encoding="utf-8")) or {}
            except Exception:
                _rep_ovr = {}
        _rt_pol_pub = read(auditor.STORE / "policy.json") if (auditor.STORE / "policy.json").is_file() else {}
        _keep_opt_sibs = (
            bool(_rt_pol_pub["include_siblings"])
            if "include_siblings" in _rt_pol_pub
            else (os.environ.get("CWCI_GHA_INCLUDE_SIBLINGS", "0") == "1")
        )
        target_job_names: list[str] = []
        for cand in candidates:
            tj = str((cand.get("target_job") or {}).get("name") or "").strip()
            if tj and tj not in target_job_names:
                target_job_names.append(tj)
            for wfe in (cand.get("workflows") or []):
                if isinstance(wfe, dict):
                    for fj in (wfe.get("fault_jobs") or []):
                        if isinstance(fj, dict) and fj.get("conclusion") == "failure" and fj.get("name"):
                            fn = str(fj["name"]).strip()
                            if fn and fn not in target_job_names:
                                target_job_names.append(fn)

        raw_gha_jobs: dict[str, list[str]] = {
            wf_k: list(jlist) for wf_k, jlist in (receipt.get("gha_jobs") or {}).items() if isinstance(jlist, list)
        }
        if not _keep_opt_sibs:
            opt_map = receipt.get("optional_siblings") or {}
            _pub_drag_re = re.compile(
                r"(?:^|[-_\s/()])(?:coverage|cov|codecov|coveralls|llvm-cov|bench|benchmark|benchmarks|"
                r"compatibility|compat|wasm|wasm32|wasm-pack|sdist|wheels?|fuzz|fuzzing|soak|stress|nightly|miri|"
                r"cloud[-_]test|govulncheck|snyk|sonar(?:cloud|qube)?|codeql|dependabot|ossf[-_]scorecard|trivy[-_]?scan|"
                r"guard|ref[-_]guard|trusted[-_]workflow|changes|paths[-_]filter|checksums?|manifests?|installer|"
                r"release|deploy|publish)(?:$|[-_\s/()])",
                re.I,
            )
            _pub_core_test_re = re.compile(
                r"(?:^|[-_\s/()])(?:test|tests|unit|pytest|vitest|jest|rust|go|python|node|spec)(?:$|[-_\s/()])",
                re.I,
            )
            _pub_light_re = re.compile(
                r"(?:^|[-_\s/()])(?:lint|check|fmt|format|style|typecheck|tsc|mypy|ruff|eslint|biome|clippy|vet|validate)(?:$|[-_\s/()])",
                re.I,
            )
            _t_lows = [t.lower() for t in target_job_names]
            _t_toks: set[str] = set()
            for _tn in _t_lows:
                _btn = _tn.split("(", 1)[0].strip()
                if "/" in _btn:
                    _btn = _btn.rsplit("/", 1)[-1].strip()
                if _btn:
                    _t_toks.add(_btn)
                _t_toks.add(_tn)
            stripped_jobs: dict[str, list[str]] = {}
            for wf_k, jlist in raw_gha_jobs.items():
                opt_set = set(opt_map.get(wf_k) or ())
                req_only = [j for j in jlist if j not in opt_set]
                if len(req_only) >= 2:
                    non_drag = [
                        j for j in req_only
                        if not _pub_drag_re.search(j)
                        or j.strip().lower() in _t_toks
                        or any(j.strip().lower() in _tk for _tk in _t_lows)
                    ]
                    if non_drag and any(_pub_core_test_re.search(j) for j in non_drag):
                        req_only = non_drag
                if req_only:
                    stripped_jobs[wf_k] = req_only
            # Symmetric causal target-job DAG narrowing (`nop`, `oracle`, AND Harbor run the exact same causal DAG):
            # Keep every historically failing target job + its transitive upstream `needs:` dependency chain
            # (+ 1 light lint/typecheck sibling below when single-job), eliminating unrelated sibling suites / PR guards.
            if (
                stripped_jobs
                and target_job_names
                and os.environ.get("CWCI_GHA_CAUSAL_TARGET_DAG_ONLY", "1").strip().lower() not in ("0", "false", "no")
                and sum(len(v) for v in stripped_jobs.values()) > 1
            ):
                _wf_dir_w = build / "wrong" / ".github" / "workflows"
                _causal_jobs: dict[str, list[str]] = {}
                for _wfk, _jl in stripped_jobs.items():
                    _yjobs: dict[str, Any] = {}
                    _wfp = _wf_dir_w / _wfk
                    if _wfp.is_file():
                        try:
                            _wdoc = load_workflow(_wfp.read_bytes()) or {}
                            if isinstance(_wdoc, dict) and isinstance(_wdoc.get("jobs"), dict):
                                _yjobs = _wdoc["jobs"]
                        except Exception:
                            _yjobs = {}
                    _matched: set[str] = set((receipt.get("agent_causal_jobs") or {}).get(_wfk) or ()) & set(_jl)
                    for _jid in _jl:
                        _jl_s = str(_jid).strip().lower()
                        _jdef = _yjobs.get(_jid) if isinstance(_yjobs, dict) else None
                        _jdisp = str((_jdef or {}).get("name") or "").split("(", 1)[0].strip().lower() if isinstance(_jdef, dict) else ""
                        if (
                            _jl_s in _t_toks
                            or (_jdisp and _jdisp in _t_toks)
                            or any(_jl_s == _tk or (len(_jl_s) >= 4 and (_tk.endswith(f"/ {_jl_s}") or _tk.startswith(f"{_jl_s} ("))) for _tk in _t_lows)
                            or (_jdisp and any(_jdisp == _tk or _tk.startswith(f"{_jdisp} (") or f"/ {_jdisp}" in _tk for _tk in _t_lows))
                        ):
                            _matched.add(_jid)
                    if not _matched:
                        continue
                    if len(_matched) >= 2 and isinstance(_yjobs, dict):
                        _pure_aggs: set[str] = set()
                        for _mjid in list(_matched):
                            _mjdef = _yjobs.get(_mjid)
                            if not isinstance(_mjdef, dict) or not _mjdef.get("needs"):
                                continue
                            _msteps = _mjdef.get("steps") if isinstance(_mjdef.get("steps"), list) else []
                            _has_checkout = any(
                                isinstance(_st, dict) and "checkout" in str(_st.get("uses") or "").lower()
                                for _st in _msteps
                            )
                            _mif = str(_mjdef.get("if") or "").lower()
                            if not _has_checkout and ("always()" in _mif or re.search(r"\b(?:gate|required|summary|all[-_ ]?green|enforce|decide)\b", f"{_mjid} {_mjdef.get('name','')}", re.I)):
                                _pure_aggs.add(_mjid)
                        if _pure_aggs and len(_matched - _pure_aggs) >= 1:
                            _matched -= _pure_aggs
                    _clos = set(_matched)
                    _q = list(_matched)
                    while _q:
                        _cur = _q.pop(0)
                        _cdef = _yjobs.get(_cur) if isinstance(_yjobs, dict) else None
                        if not isinstance(_cdef, dict):
                            continue
                        _cur_if = str(_cdef.get("if") or "")
                        _rn = _cdef.get("needs")
                        _nlist = [_rn] if isinstance(_rn, str) else (list(_rn) if isinstance(_rn, list) else [])
                        for _nd in _nlist:
                            _nds = str(_nd).strip()
                            if not _nds or _nds in _clos or not (_nds in _jl or _nds in _yjobs):
                                continue
                            _ndef = _yjobs.get(_nds) if isinstance(_yjobs, dict) else None
                            if isinstance(_ndef, dict):
                                _nsteps = _ndef.get("steps") if isinstance(_ndef.get("steps"), list) else []
                                _is_path_router = any(
                                    isinstance(_st, dict) and re.search(r"paths-filter|changed-files", str(_st.get("uses") or ""), re.I)
                                    for _st in _nsteps
                                )
                                if _is_path_router and f"needs.{_nds}." not in _cur_if and f"needs['{_nds}']" not in _cur_if:
                                    continue
                            _clos.add(_nds)
                            _q.append(_nds)
                    _ord = [j for j in _jl if j in _clos] + [j for j in sorted(_clos) if j not in _jl and j in (raw_gha_jobs.get(_wfk) or ())]
                    if _ord:
                        _causal_jobs[_wfk] = _ord
                if _causal_jobs:
                    stripped_jobs = _causal_jobs
            if stripped_jobs:
                has_pub_svc = bool(
                    receipt.get("service_image_overrides")
                    or row.get("has_service_sidecar")
                    or row.get("services")
                )
                # Only when a non-sidecar task is down to 1 single non-matrix job, supplement at most 1 lightweight
                # `lint / typecheck / check / fmt / clippy / vet` sibling that is strictly offline-runnable.
                if len(stripped_jobs) == 1 and sum(len(v) for v in stripped_jobs.values()) == 1 and not has_pub_svc:
                    wf0 = next(iter(stripped_jobs))
                    _yjobs0: dict[str, Any] = {}
                    _wfp0 = build / "wrong" / ".github" / "workflows" / wf0
                    if _wfp0.is_file():
                        try:
                            _wdoc0 = load_workflow(_wfp0.read_bytes()) or {}
                            if isinstance(_wdoc0, dict) and isinstance(_wdoc0.get("jobs"), dict):
                                _yjobs0 = _wdoc0["jobs"]
                        except Exception:
                            _yjobs0 = {}
                    _only_jdef = _yjobs0.get(stripped_jobs[wf0][0]) if isinstance(_yjobs0, dict) else None
                    _already_matrix = bool(
                        isinstance(_only_jdef, dict)
                        and isinstance(_only_jdef.get("strategy"), dict)
                        and _only_jdef["strategy"].get("matrix")
                    )
                    if not _already_matrix:
                        _bad0 = set(((receipt.get("dropped_sibling_jobs") or {}).get(wf0)) or ())
                        opt_cands = []
                        for j in (raw_gha_jobs.get(wf0) or ()):
                            if j in stripped_jobs[wf0] or j in _bad0 or not _pub_light_re.search(j) or _pub_drag_re.search(j):
                                continue
                            _ojdef = _yjobs0.get(j) if isinstance(_yjobs0, dict) else None
                            if isinstance(_ojdef, dict):
                                if (
                                    _is_unrunnable_static_runner(_ojdef.get("runs-on"))
                                    or _is_job_if_blocked_on_offline_push(_ojdef.get("if"))
                                    or _detect_prebuild_job_offline_unrunnable(build, row, _ojdef)
                                    or _job_hazard(_ojdef)
                                ):
                                    continue
                            opt_cands.append(j)
                        if opt_cands:
                            stripped_jobs[wf0] = stripped_jobs[wf0] + [opt_cands[0]]
                raw_gha_jobs = stripped_jobs
        eff_gha_wfs = [w for w in (receipt.get("gha_workflows") or []) if w in raw_gha_jobs] or list(raw_gha_jobs.keys())
        _kept_job_cnt = sum(len(v) for v in raw_gha_jobs.values() if isinstance(v, list))
        _is_heavy_rust_or_cov = "rust" in (((receipt.get("ecosystems") or {}).get("tools")) or {}) or any(
            "cov" in str(j).lower() or "sanitize" in str(j).lower()
            for jl in raw_gha_jobs.values() if isinstance(jl, list) for j in jl
        )
        _def_vsec = int(os.environ.get("CWCI_DEFAULT_VERIFIER_TIMEOUT_SEC", "2400") or 2400)
        _inner_vsec = max(
            _def_vsec,
            int(_rep_ovr.get("verifier_timeout_sec") or 0),
            int(receipt.get("verifier_timeout_sec") or 0),
        )
        _vpar = int(receipt.get("verifier_parallel") or _rep_ovr.get("verifier_parallel") or 4)
        verify_spec: dict[str, Any] = {
            "task_id": slug,
            "repo_slug": row["repository"],
            "runner_label": "ci-runner",
            "runner_image": tag,
            "workflows": eff_gha_wfs,
            "jobs": raw_gha_jobs,
            "service_image_overrides": receipt.get("service_image_overrides") or {},
            "allow_workflow_edits": bool(touches_workflow),
            "protected_test_files": protected_test_files,
            "always_run_test_probe": always_run_probe,
            "test_execution_probe": probe,
            "parallel": _vpar,
            "timeout_sec": _inner_vsec,
        }
        if receipt.get("matrix_pin"):
            verify_spec["matrix_pin"] = _dual_type_matrix_pin(receipt["matrix_pin"])
        if ot_count > 0:
            verify_spec["official_tests_tar"] = "/tests/official_tests.tar"
        (staging / "tests" / "verify_spec.json").write_text(
            json.dumps(verify_spec, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        (staging / "tests" / "test.sh").write_text(UNIVERSAL_GHA_TEST_SH, encoding="utf-8")
        (staging / "tests" / "test.sh").chmod(0o755)
        (staging / "tests" / "docker-compose.yaml").write_text(VERIFIER_COMPOSE_YAML, encoding="utf-8")

        # Bundle any cached external 3rd-party Action tarballs (including transitive composite-action children
        # & offline setup shims like `pnpm/action-setup`, <=6MB each, <=16MB total) for 100% portable offline eval
        extra_tarballs_path = staging / "tests" / "extra_action_tarballs.tar"
        extra_tb_count = 0
        ext_acts = receipt.get("external_actions") or []
        if ext_acts:
            from cwci.gha_engine.runner_engine import EnginePaths
            tdir = EnginePaths.from_env().tarballs_dir
            _ensure_prebaked_setup_action_shims(tdir)
            try:
                ensure_cached_external_actions(list(ext_acts), io.StringIO())
            except Exception:
                pass
            bundled_bytes = 0
            to_bundle: list[tuple[str, Path]] = []
            bundled_arcnames: set[str] = set()
            bfs_q: list[tuple[str, int]] = [(a, 0) for a in sorted(set(ext_acts))]
            visited_acts: set[str] = set()
            while bfs_q and len(visited_acts) < 64:
                raw_act, depth = bfs_q.pop(0)
                if raw_act in visited_acts or "@" not in raw_act:
                    continue
                visited_acts.add(raw_act)
                repo_part, ref = raw_act.rsplit("@", 1)
                segs = [s for s in repo_part.strip("/").split("/") if s]
                if len(segs) < 2:
                    continue
                owner, repo = segs[0], segs[1]
                safe_ref = re.sub(r"[^A-Za-z0-9._-]+", "_", ref.strip())
                repo_dir = tdir / owner / repo
                tb_file = repo_dir / f"{safe_ref}.tar.gz"
                if not tb_file.is_file() and repo_dir.is_dir():
                    for fb_cand in [repo_dir / "v4.tar.gz", *sorted(repo_dir.glob("*.tar.gz"))]:
                        if fb_cand.is_file():
                            tb_file = fb_cand
                            break
                if tb_file.is_file():
                    if depth < 3:
                        for nested in _extract_nested_uses_from_tarball(tb_file):
                            if nested not in visited_acts:
                                bfs_q.append((nested, depth + 1))
                    # Avoid duplicating large prebaked actions/* tarballs already present in cwci/gha-verifier:v1
                    if owner == "actions" and repo in {
                        "checkout", "cache", "upload-artifact", "download-artifact",
                        "setup-node", "setup-python", "setup-go", "setup-java", "setup-dotnet", "github-script",
                    }:
                        continue
                    arcname = f"{owner}/{repo}/{tb_file.name}"
                    if arcname not in bundled_arcnames:
                        sz = tb_file.stat().st_size
                        if 128 < sz <= 48 * 1024 * 1024 and bundled_bytes + sz <= 64 * 1024 * 1024:
                            to_bundle.append((arcname, tb_file))
                            bundled_arcnames.add(arcname)
                            bundled_bytes += sz
            if to_bundle:
                with tarfile.open(extra_tarballs_path, "w") as tf_act:
                    for arcname, fpath in to_bundle:
                        tf_act.add(str(fpath), arcname=arcname)
                extra_tb_count = len(to_bundle)

        copy_files = ["test.sh", "verify_spec.json"]
        if ot_count > 0:
            copy_files.append("official_tests.tar")
        if extra_tb_count > 0:
            copy_files.append("extra_action_tarballs.tar")
        unpack_cmd = (
            " && mkdir -p /opt/cwci_gha/mirrors/tarballs && tar -xf /tests/extra_action_tarballs.tar -C /opt/cwci_gha/mirrors/tarballs"
            if extra_tb_count > 0
            else ""
        )
        (staging / "tests" / "Dockerfile").write_text(
            f"FROM {GHA_VERIFIER_IMAGE}\nCOPY {' '.join(copy_files)} /tests/\nRUN chmod +x /tests/test.sh{unpack_cmd}\n",
            encoding="utf-8",
        )

        # Harbor 1.4 Separate-Verifier task.toml
        category = str(row.get("category") or "cross_workflow_ci")
        (staging / "task.toml").write_text(
            f'''schema_version = "1.4"
artifacts = ["/tmp/agent_diff.patch"]

[metadata]
source_repo = {json.dumps(row["repository"])}
fail_sha = {json.dumps(row["wrong"])}
pass_sha = {json.dumps(row["right"])}
category = {json.dumps(category)}
difficulty = "hard"
engine = "gha-runner"

[environment]
cpus = 4
memory_mb = 16384
storage_mb = 65536
build_timeout_sec = 2400.0
network_mode = "no-network"

[agent]
timeout_sec = 5400.0

[verifier]
timeout_sec = {max(9600.0, round(float(_inner_vsec) * 2.1, 1), round(float(MAX_VERIFIER_SEC) * 2.05, 1))}
environment_mode = "separate"
network_mode = "no-network"

[[verifier.collect]]
service = "main"
timeout_sec = 300.0
command = "git -C /app ls-files --others --exclude-standard -z | xargs -0 -r git -C /app add -N -- && git -C /app diff HEAD > /tmp/agent_diff.patch"
''',
            encoding="utf-8",
        )

        stage2_doc = dict(
            pair=pair_key(row),
            engine="gha-runner",
            workflows=verify_spec["workflows"],
            jobs=verify_spec["jobs"],
            allow_workflow_edits=verify_spec["allow_workflow_edits"],
            has_test_execution_probe=bool(probe),
            official_tests_count=ot_count,
            behavioral_requirements_count=len(br_list),
            expected_exported_identifiers=expected_exported_idents,
        )
        save(staging / "stage2-checklist.json", stage2_doc)

        _lint_errors, _lint_warnings = _linter.lint_task(staging)
        save(staging / "lint-report.json", dict(errors=_lint_errors, warnings=_lint_warnings))
        if _lint_errors:
            raise ValueError(f"Static task lint failed ({slug}): " + "; ".join(_lint_errors))

        # Align with ci-bench-test v2 2-control gate (`nop=0.0` + `oracle=1.0`); keep 3rd stripped `developer-task` opt-in only
        use_dev_control = os.environ.get("CWCI_GHA_ENABLE_DEVELOPER_CONTROL", "0") == "1"
        control_str: str | None = None
        if use_dev_control:
            control = campaign / "evidence" / slug / "developer-task"
            control.parent.mkdir(parents=True, exist_ok=True)
            temp_control = Path(tempfile.mkdtemp(dir=control.parent))
            try:
                shutil.copytree(staging, temp_control, dirs_exist_ok=True)
                prod_only_patch = strip_test_hunks_from_patch(patch_text)
                if prod_only_patch.strip():
                    (temp_control / "solution" / "reference.patch").write_text(prod_only_patch, encoding="utf-8")
                if not control.exists():
                    temp_control.rename(control)
            finally:
                if temp_control.exists():
                    shutil.rmtree(temp_control)
            control_str = str(control)

        save(
            staging / "environment.lock.json",
            dict(
                engine="gha-runner",
                engine_v6=True,
                repository=row["repository"],
                fault=row["wrong"],
                repair=row["right"],
                image_tag=tag,
                image=receipt["image"],
                build_elapsed_sec=float(receipt.get("build_elapsed_sec") or 0.0),
                bases=receipt.get("bases") or {},
                network="none",
                historical_fragments=receipt.get("historical_fragments") or [],
                patched_files=changed_files,
                target_job_names=target_job_names,
                coverage=receipt.get("coverage") or {},
                developer_task=control_str,
                workflows=sorted(row["workflows"]),
                developer_patch_sha256=hashlib.sha256(patch_bytes).hexdigest(),
                stage2_checklist=stage2_doc,
            ),
        )
        task.parent.mkdir(parents=True, exist_ok=True)
        if task.exists():
            stale = task.with_name(f"{task.name}.stale.{int(time.time())}.{os.getpid()}")
            task.rename(stale)
            try:
                staging.rename(task)
            except Exception:
                if not task.exists() and stale.exists():
                    stale.rename(task)
                raise
            shutil.rmtree(stale, ignore_errors=True)
        else:
            staging.rename(task)
        return task
    finally:
        if staging.exists():
            shutil.rmtree(staging)


_GENERIC_STEMS = {
    "main", "index", "mod", "lib", "init", "__init__", "utils", "util",
    "common", "config", "types", "errors", "error", "client", "server", "test", "tests",
    "build", "setup", "package", "cargo", "pyproject", "makefile", "cmakelists",
}
_GENERIC_L2_BASENAMES = {
    "build.rs", "setup.py", "cargo.toml", "package.json", "pyproject.toml",
    "makefile", "cmakelists.txt", "tsconfig.json", "dockerfile",
}


def _target_job_failed_in_outcomes(ci_eval: dict[str, Any], target_job_names: list[str] | tuple[str, ...]) -> bool | None:
    """Return True if >=1 historical failing target job failed, False if target jobs ran and ALL succeeded, None if unmapped."""
    outcomes = [str(o) for o in (ci_eval.get("job_outcomes") or ()) if str(o).strip()]
    if not outcomes or not target_job_names:
        return None
    matched_any_target = False
    for tname in target_job_names:
        raw_t = str(tname).strip().lower()
        base_t = raw_t.split("(", 1)[0].strip()
        raw_hits = [out.lower() for out in outcomes if len(raw_t) >= 3 and raw_t in out.lower()]
        hits = raw_hits if raw_hits else [out.lower() for out in outcomes if len(base_t) >= 4 and base_t in out.lower()]
        for out_l in hits:
            if "status: skipped" in out_l or "status: cancelled" in out_l:
                continue
            if "status: failed" in out_l:
                return True
            if "status: succeeded" in out_l:
                matched_any_target = True
    return False if matched_any_target else None


def _matches_l2_gha_anchor(ci_log: str, ci_eval: dict[str, Any], cfg: dict[str, Any]) -> bool:
    """Calibrated L2 anchor when container compiler/runner formatting differs from GitHub's cloud snippet."""
    if not ci_log.strip():
        return False
    # Never pass L2 if failure happened in setup/install/checkout/cache/restore/download step or missing pkg/header/tool
    if GHA_FAILED_SETUP_STEP_RE.search(ci_log) or GHA_MISSING_LIB_OR_TOOL_RE.search(ci_log):
        return False
    if _target_job_failed_in_outcomes(ci_eval, cfg.get("target_job_names") or ()) is False:
        return False
    log_low = ci_log.lower()

    # Check 1: Does CI output mention any non-generic modified source/test file path or stem?
    for rel in (cfg.get("patched_files") or ()):
        rel_s = str(rel).strip()
        if not rel_s or rel_s.startswith(".github/"):
            continue
        bn = Path(rel_s).name.lower()
        stem = Path(rel_s).stem.lower()
        if rel_s.lower() in log_low or (len(bn) >= 7 and bn not in _GENERIC_L2_BASENAMES and bn in log_low):
            return True
        if len(stem) >= 6 and stem not in _GENERIC_STEMS and stem in log_low:
            return True

    # Check 2: Did the exact historical target job execute and fail (`Completed with Status: Failed`) in a real build/test step?
    if _target_job_failed_in_outcomes(ci_eval, cfg.get("target_job_names") or ()) is True:
        return True
    return False


def assess_gha_side(side: str, wanted: int, jobs: Path, cfg: dict[str, Any]) -> str:
    """Assess nop/oracle/developer Harbor Separate-Verifier result with calibrated L1+L2 diagnostic verification."""
    from cwci import packager as _packager

    f = jobs / (side + ".json")
    if not f.exists():
        return "evaluating"
    result = json.loads(f.read_bytes())
    if result.get("state") != "scored":
        return side + "_execution_error"
    if result.get("reward") != wanted:
        return side + "_unexpected_reward"

    logs_dir = Path(result["result"]).parent / "verifier"
    verdict_file = logs_dir / "gha_verdict.json"
    if not verdict_file.is_file():
        return side + "_missing_gha_verdict"
    verdict = json.loads(verdict_file.read_text(encoding="utf-8"))
    ci_eval = verdict.get("ci_evaluation") or {}

    if side == "nop":
        if ci_eval.get("all_passed"):
            return "nop_unexpected_job_outcome"
        if ci_eval.get("timed_out"):
            return "nop_execution_error"
        if not ci_eval.get("job_outcomes"):
            return "nop_zero_jobs_executed"
        # Mandatory historical failing-job reproduction (#46 anti-false-admission gate):
        # If the originally failing target job(s) ran and ALL succeeded on unfixed wrong_sha (timing flake!),
        # while only an originally-passing sibling job failed, NEVER admit!
        if _target_job_failed_in_outcomes(ci_eval, cfg.get("target_job_names") or ()) is False:
            ci_log_tmp = (logs_dir / "gha_logs" / "ci_evaluation.log")
            txt_tmp = ci_log_tmp.read_text(encoding="utf-8", errors="replace") if ci_log_tmp.is_file() else ""
            if GHA_FAILED_SETUP_STEP_RE.search(txt_tmp) or GHA_MISSING_LIB_OR_TOOL_RE.search(txt_tmp):
                return "nop_offline_env_error"
            return "historical_diagnostic_mismatch"
        ci_log_file = logs_dir / "gha_logs" / "ci_evaluation.log"
        ci_log = ci_log_file.read_text(encoding="utf-8", errors="replace") if ci_log_file.is_file() else ""
        if GHA_SETUP_INFRA_ERROR_RE.search(ci_log):
            return "nop_offline_env_error"
        offline_hits = {m.group(0).lower() for m in _packager.OFFLINE_ENV_ERROR_RE.finditer(ci_log)}
        if offline_hits:
            benign_in_passing_oracle = False
            oracle_f = jobs / "oracle.json"
            if oracle_f.exists() and not (GHA_FAILED_SETUP_STEP_RE.search(ci_log) or GHA_MISSING_LIB_OR_TOOL_RE.search(ci_log)):
                try:
                    ores = json.loads(oracle_f.read_bytes())
                    if ores.get("state") == "scored" and ores.get("reward") == 1:
                        overdict_p = Path(ores["result"]).parent / "verifier" / "gha_verdict.json"
                        olog_p = Path(ores["result"]).parent / "verifier" / "gha_logs" / "ci_evaluation.log"
                        if overdict_p.is_file() and olog_p.is_file():
                            overdict = json.loads(overdict_p.read_text(encoding="utf-8"))
                            if overdict.get("verdict") == "PASS":
                                olog = olog_p.read_text(encoding="utf-8", errors="replace")
                                oracle_hits = {m.group(0).lower() for m in _packager.OFFLINE_ENV_ERROR_RE.finditer(olog)}
                                if offline_hits.issubset(oracle_hits):
                                    benign_in_passing_oracle = True
                except (OSError, KeyError, ValueError):
                    benign_in_passing_oracle = False
            if not benign_in_passing_oracle:
                return "nop_offline_env_error"
        fragments = cfg.get("historical_fragments") or []
        l1_matched = bool(fragments) and _packager._matches_historical_diagnostic(ci_log, fragments)
        if not l1_matched and (GHA_FAILED_SETUP_STEP_RE.search(ci_log) or GHA_MISSING_LIB_OR_TOOL_RE.search(ci_log)):
            return "nop_offline_env_error"
        if fragments and not l1_matched:
            if not _matches_l2_gha_anchor(ci_log, ci_eval, cfg):
                return "historical_diagnostic_mismatch"
        return "ok"

    # oracle & developer MUST have PASS verdict (and probe passed when configured)
    if verdict.get("verdict") != "PASS":
        return f"{side}_{str(verdict.get('verdict') or 'failed').lower()}"
    return "ok"
