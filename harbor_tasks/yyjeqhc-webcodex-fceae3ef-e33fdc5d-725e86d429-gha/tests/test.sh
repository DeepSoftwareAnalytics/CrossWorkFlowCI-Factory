#!/usr/bin/env bash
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
