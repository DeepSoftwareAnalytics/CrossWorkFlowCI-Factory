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
#    (Normalizes harmless .NET Runner.Server MemoryCache ObjectDisposedException SIGABRT exit_code=-6/134
#     ONLY when every workflow & job succeeded and "All Workflows finished successfully" was logged.)
python3 -c '
import os
import cwci.gha_engine.runner_engine as runner_engine
import cwci.gha_engine.verifier as verifier
for _ek, _ev in (("npm_config_fetch_retries", "0"), ("NPM_CONFIG_FETCH_RETRIES", "0"), ("PNPM_FETCH_RETRIES", "0"), ("PNPM_CONFIG_FETCH_RETRIES", "0"), ("npm_config_fetch_timeout", "1500")):
    os.environ[_ek] = _ev
if "PNPM_CONFIG_FETCH_RETRIES=" not in runner_engine._OFFLINE_ENV_SH:
    runner_engine._OFFLINE_ENV_SH += (
        "
if [ -d /_cwci_offline_bin ]; then export PATH="/_cwci_offline_bin:${PATH//\/_cwci_offline_bin:/}"; fi
"
        "export CARGO_BUILD_JOBS=" + os.environ.get("CWCI_CARGO_BUILD_JOBS", "16") + "
"
        "export npm_config_fetch_retries=0 NPM_CONFIG_FETCH_RETRIES=0 npm_config_fetch_timeout=1500
"
        "export PNPM_FETCH_RETRIES=0 PNPM_CONFIG_OFFLINE=true pnpm_config_offline=true PNPM_CONFIG_FETCH_RETRIES=0 pnpm_config_fetch_retries=0 PNPM_CONFIG_FETCH_TIMEOUT=1500
"
    )
_orig_helpers = runner_engine._ensure_offline_runtime_helpers
def _patched_helpers(sw):
    env_sh, bin_dir = _orig_helpers(sw)
    bun_p = bin_dir / "bun"
    bun_body = (
        "#!/usr/bin/env bash
"
        "_cp=":${PATH}:"; _cp="${_cp//:\/_cwci_offline_bin:/:}"; _cp="${_cp#:}"; _cp="${_cp%:}"
"
        "_rb="$(PATH="$_cp" command -v bun 2>/dev/null || true)"
"
        "if [ -z "$_rb" ]; then echo "bash: bun: command not found" >&2; exit 127; fi
"
        "case "${1:-}" in install|i|ci)
"
        "  for _a in "$@"; do case "$_a" in --offline|--backend=*) exec "$_rb" "$@" ;; esac; done
"
        "  exec "$_rb" "$@" --offline ;;
"
        "esac
"
        "exec "$_rb" "$@"
"
    )
    if not bun_p.exists() or bun_p.read_text(encoding="utf-8", errors="ignore") != bun_body:
        bun_p.write_text(bun_body, encoding="utf-8"); bun_p.chmod(0o755)
    pnpm_p = bin_dir / "pnpm"
    pnpm_body = (
        "#!/usr/bin/env bash
"
        "_cp=":${PATH}:"; _cp="${_cp//:\/_cwci_offline_bin:/:}"; _cp="${_cp#:}"; _cp="${_cp%:}"
"
        "_rp="$(PATH="$_cp" command -v pnpm 2>/dev/null || true)"
"
        "if [ -z "$_rp" ]; then echo "bash: pnpm: command not found" >&2; exit 127; fi
"
        "_args=()
"
        "for _a in "$@"; do
"
        "  case "$_a" in --fetch-retries=*|--fetch-timeout=*|--fetch-retry-mintimeout=*|--fetch-retry-maxtimeout=*|--config.minimum-release-age=*|--config.trust-policy=*|--config.verify-signatures=*) ;; *) _args+=("$_a") ;; esac
"
        "done
"
        "case "${1:-}" in install|i|fetch|ci) _args+=(--config.fetch-retries=0 --config.fetch-timeout=1500 --config.fetch-retry-mintimeout=10 --config.fetch-retry-maxtimeout=50 --config.minimum-release-age=0 --config.trust-policy=off --config.verify-signatures=false --config.manage-package-manager-versions=false --config.verify-deps-before-run=false) ;; esac
"
        "exec "$_rp" "${_args[@]}"
"
    )
    if not pnpm_p.exists() or pnpm_p.read_text(encoding="utf-8", errors="ignore") != pnpm_body:
        pnpm_p.write_text(pnpm_body, encoding="utf-8"); pnpm_p.chmod(0o755)
    return env_sh, bin_dir
runner_engine._ensure_offline_runtime_helpers = _patched_helpers
_orig_shim = runner_engine.ensure_airgap_docker_shim
def _patched_shim(paths):
    sp = _orig_shim(paths)
    st = sp.read_text(encoding="utf-8")
    _ah = "--add-host registry.npmjs.org:127.0.0.1 --add-host registry.npmmirror.com:127.0.0.1 --add-host registry.yarnpkg.com:127.0.0.1 --add-host pypi.org:127.0.0.1 --add-host files.pythonhosted.org:127.0.0.1 --add-host index.crates.io:127.0.0.1"
    changed = False
    if "sha256:[0-9a-f]*" not in st:
        st = st.replace("hardci-gha:*|*/hardci-gha:*) is_job_img=1 ;;", "hardci-gha:*|*/hardci-gha:*|sha256:[0-9a-f]*) is_job_img=1 ;;", 1)
        changed = True
    if "registry.npmjs.org:127.0.0.1" not in st:
        st = st.replace("extra_args+=(--cap-drop=DAC_OVERRIDE", f"extra_args+=({_ah} --cap-drop=DAC_OVERRIDE")
        changed = True
    _old_my = '  if [ "$is_mysql_db" = "1" ] && [ -f "$FAST_INNODB_CNF" ]; then
    extra_args+=(-v "${FAST_INNODB_CNF}:/etc/mysql/conf.d/zz-ci-fast.cnf:ro")
  fi'
    _new_my = '  if [ "$is_mysql_db" = "1" ]; then
    extra_args+=(--tmpfs /var/lib/mysql:rw,size=1g,mode=1777)
    if [ -f "$FAST_INNODB_CNF" ]; then
      extra_args+=(-v "${FAST_INNODB_CNF}:/etc/mysql/conf.d/zz-ci-fast.cnf:ro" -v "${FAST_INNODB_CNF}:/etc/my.cnf.d/zz-ci-fast.cnf:ro")
    fi
  fi'
    if _old_my in st:
        st = st.replace(_old_my, _new_my)
        changed = True
    if changed:
        sp.write_text(st, encoding="utf-8"); sp.chmod(0o755)
    return sp
runner_engine.ensure_airgap_docker_shim = _patched_shim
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
' \
  --spec "$SPEC_FILE" \
  --patch "$PATCH_FILE" \
  --reward-dir /logs/verifier \
  "${EXTRA_ARGS[@]}"
