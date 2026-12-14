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
    runner_engine._OFFLINE_ENV_SH += (
        "\nif [ -d /_cwci_offline_bin ]; then case \"$PATH\" in /_cwci_offline_bin:*) ;; *) export PATH=\"/_cwci_offline_bin:$PATH\" ;; esac; fi\n"
        "if [ -d /root/.cache/mongodb-binaries ]; then export MONGOMS_DOWNLOAD_DIR=/root/.cache/mongodb-binaries npm_config_mongoms_download_dir=/root/.cache/mongodb-binaries; fi\n"
        "export TURBO_CONCURRENCY=\"${TURBO_CONCURRENCY:-4}\"\n"
        "unset UV_PYTHON\n"
        "export CARGO_BUILD_JOBS=" + os.environ.get("CWCI_CARGO_BUILD_JOBS", "16") + "\n"
        "export npm_config_fetch_retries=0 NPM_CONFIG_FETCH_RETRIES=0 npm_config_fetch_timeout=1500 npm_config_minimum_release_age=0 npm_config_verify_signatures=false\n"
        "export PNPM_FETCH_RETRIES=0 PNPM_CONFIG_OFFLINE=true pnpm_config_offline=true PNPM_CONFIG_FETCH_RETRIES=0 pnpm_config_fetch_retries=0 PNPM_CONFIG_FETCH_TIMEOUT=1500 pnpm_config_minimum_release_age=0 PNPM_CONFIG_MINIMUM_RELEASE_AGE=0 pnpm_config_trust_policy=off PNPM_CONFIG_TRUST_POLICY=off pnpm_config_verify_signatures=false PNPM_CONFIG_VERIFY_SIGNATURES=false pnpm_config_manage_package_manager_versions=false PNPM_CONFIG_MANAGE_PACKAGE_MANAGER_VERSIONS=false pnpm_config_verify_deps_before_run=false\n"
    )
_orig_helpers = runner_engine._ensure_offline_runtime_helpers
def _patched_helpers(sw):
    env_sh, bin_dir = _orig_helpers(sw)
    bun_p = bin_dir / "bun"
    bun_body = (
        "#!/usr/bin/env bash\n"
        "_sd=\"$(cd \"$(dirname \"$0\")\" && pwd)\"; _cp=\":${PATH}:\"; _cp=\"${_cp//:${_sd}:/:}\"; _cp=\"${_cp#:}\"; _cp=\"${_cp%:}\"\n"
        "_rb=\"$(PATH=\"$_cp\" command -v bun 2>/dev/null || true)\"\n"
        "if [ -z \"$_rb\" ]; then echo \"bash: bun: command not found\" >&2; exit 127; fi\n"
        "case \"${1:-}\" in install|i|ci)\n"
        "  for _a in \"$@\"; do case \"$_a\" in --offline|--backend=*) exec \"$_rb\" \"$@\" ;; esac; done\n"
        "  exec \"$_rb\" \"$@\" --offline ;;\n"
        "esac\n"
        "exec \"$_rb\" \"$@\"\n"
    )
    if not bun_p.exists() or bun_p.read_text(encoding="utf-8", errors="ignore") != bun_body:
        bun_p.write_text(bun_body, encoding="utf-8"); bun_p.chmod(0o755)
    pnpm_p = bin_dir / "pnpm"
    pnpm_body = (
        "#!/usr/bin/env bash\n"
        "_sd=\"$(cd \"$(dirname \"$0\")\" && pwd)\"; _cp=\":${PATH}:\"; _cp=\"${_cp//:${_sd}:/:}\"; _cp=\"${_cp#:}\"; _cp=\"${_cp%:}\"\n"
        "_rp=\"\"; IFS=: read -ra _pdirs <<< \"$_cp\"\n"
        "for _pd in \"${_pdirs[@]}\" /opt/eco-cache/pnpm; do\n"
        "  if [ -n \"$_pd\" ] && [ -f \"$_pd/pnpm\" ] && \"$_pd/pnpm\" --version >/dev/null 2>&1; then _rp=\"$_pd/pnpm\"; break; fi\n"
        "done\n"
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
        "if ! \"$_rp\" --version >/dev/null 2>&1 && head -c 2 \"$_rp\" 2>/dev/null | grep -q '#!'; then exec node \"$_rp\" \"${_args[@]}\"; fi\n"
        "exec \"$_rp\" \"${_args[@]}\"\n"
    )
    if not pnpm_p.exists() or pnpm_p.read_text(encoding="utf-8", errors="ignore") != pnpm_body:
        pnpm_p.write_text(pnpm_body, encoding="utf-8"); pnpm_p.chmod(0o755)
    npm_p = bin_dir / "npm"
    npm_body = (
        "#!/usr/bin/env bash\n"
        "_sd=\"$(cd \"$(dirname \"$0\")\" && pwd)\"; _cp=\":${PATH}:\"; _cp=\"${_cp//:${_sd}:/:}\"; _cp=\"${_cp#:}\"; _cp=\"${_cp%:}\"\n"
        "_rn=\"$(PATH=\"$_cp\" command -v npm 2>/dev/null || true)\"\n"
        "if [ -z \"$_rn\" ]; then echo \"bash: npm: command not found\" >&2; exit 127; fi\n"
        "_is_inst=0; _is_glob=0; _pkgs=()\n"
        "for _a in \"$@\"; do\n"
        "  case \"$_a\" in install|i|add) _is_inst=1 ;; -g|--global|--location=global) _is_glob=1 ;; -*) ;; *) [ \"$_is_inst\" = \"1\" ] && _pkgs+=(\"$_a\") ;; esac\n"
        "done\n"
        "if [ \"$_is_inst\" = \"1\" ] && [ \"$_is_glob\" = \"1\" ] && [ \"${#_pkgs[@]}\" -gt 0 ]; then\n"
        "  _all_have=1\n"
        "  for _p in \"${_pkgs[@]}\"; do\n"
        "    _b=\"$_p\"; case \"$_b\" in @*/*@*) _b=\"${_b%@*}\" ;; @*/*) ;; *@*) _b=\"${_b%%@*}\" ;; esac\n"
        "    _bin=\"\"; case \"$_b\" in corepack) _bin=corepack ;; pnpm|@pnpm/exe) _bin=pnpm ;; yarn) _bin=yarn ;; npm) _bin=npm ;; typescript) _bin=tsc ;; tsx) _bin=tsx ;; turbo) _bin=turbo ;; esac\n"
        "    if [ -z \"$_bin\" ] || ! PATH=\"$_cp\" command -v \"$_bin\" >/dev/null 2>&1; then _all_have=0; break; fi\n"
        "  done\n"
        "  if [ \"$_all_have\" = \"1\" ]; then\n"
        "    if \"$_rn\" \"$@\"; then exit 0; fi\n"
        "    echo \"[cwci offline] using pre-baked global tool(s) for: npm $*\" >&2; exit 0\n"
        "  fi\n"
        "fi\n"
        "exec \"$_rn\" \"$@\"\n"
    )
    if not npm_p.exists() or npm_p.read_text(encoding="utf-8", errors="ignore") != npm_body:
        npm_p.write_text(npm_body, encoding="utf-8"); npm_p.chmod(0o755)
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
    sp.write_text(st, encoding="utf-8"); sp.chmod(0o755)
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
            if "paths-filter" not in _ot: continue
            try: _od = _y.safe_load(_ot); _nd = _y.safe_load(_nwf.read_text(encoding="utf-8", errors="replace"))
            except Exception: continue
            if not isinstance(_od, dict) or not isinstance(_nd, dict): continue
            _dt = False
            for _jid, _oj in (_od.get("jobs") or {}).items():
                _nj = (_nd.get("jobs") or {}).get(_jid)
                if not isinstance(_oj, dict) or not isinstance(_nj, dict): continue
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
    res = _orig_run(*a, **kw)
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
