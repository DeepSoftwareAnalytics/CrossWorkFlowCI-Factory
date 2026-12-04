#!/bin/bash
set -eu
logs=/logs/verifier
mkdir -p "$logs"
echo 0 > "$logs/reward.txt"
success=1
_cwci_clean_runtime_artifacts() {
  # Remove untracked runtime test debris (.db/.sqlite*/.wal/.shm/.pid) left by agent self-tests
  # without touching Git-tracked files, baseline fixtures, or pre-warmed caches.
  while IFS= read -r -d '' _art; do
    _rel="${_art#./}"
    if [[ -f /opt/.cwci-initial-artifacts.txt ]] && grep -Fxq -- "$_rel" /opt/.cwci-initial-artifacts.txt 2>/dev/null; then
      continue
    fi
    if [[ -d .git ]] && command -v git >/dev/null 2>&1 && git ls-files --error-unmatch -- "$_rel" >/dev/null 2>&1; then
      continue
    fi
    rm -f -- "$_art"
  done < <(find . \( -name node_modules -o -name target -o -name .venv -o -name venv -o -name .nuxt -o -name .next -o -name vendor -o -name .git -o -name .cargo -o -name .gradle -o -name .m2 \) -prune -o -type f \( -name '*.db' -o -name '*.db-wal' -o -name '*.db-shm' -o -name '*.db-journal' -o -name '*.sqlite' -o -name '*.sqlite3' -o -name '*.sqlite-wal' -o -name '*.sqlite-shm' -o -name '*.sqlite3-wal' -o -name '*.sqlite3-shm' -o -name '*.wal' -o -name '*.shm' -o -name '*.pid' \) -print0 2>/dev/null)
}
_cwci_run_suite() {
set +e
(
set -e
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
cp -a /app/. "$work/"
cd "$work"
_cwci_clean_runtime_artifacts
export CI=true
_q=""; _p=""; if [[ -r /sys/fs/cgroup/cpu.max ]]; then read -r _q _p </sys/fs/cgroup/cpu.max || true; elif [[ -r /sys/fs/cgroup/cpu/cpu.cfs_quota_us && -r /sys/fs/cgroup/cpu/cpu.cfs_period_us ]]; then read -r _q </sys/fs/cgroup/cpu/cpu.cfs_quota_us || true; read -r _p </sys/fs/cgroup/cpu/cpu.cfs_period_us || true; fi; if [[ "$_q" =~ ^[1-9][0-9]*$ && "$_p" =~ ^[1-9][0-9]*$ ]]; then _cpus=$(( (_q + _p - 1) / _p )); (( _cpus < 1 )) && _cpus=1; export OMP_THREAD_LIMIT=${OMP_THREAD_LIMIT:-$_cpus} PYTEST_XDIST_AUTO_NUM_WORKERS=${PYTEST_XDIST_AUTO_NUM_WORKERS:-$_cpus} CARGO_BUILD_JOBS=${CARGO_BUILD_JOBS:-$_cpus} CMAKE_BUILD_PARALLEL_LEVEL=${CMAKE_BUILD_PARALLEL_LEVEL:-$_cpus} GOMAXPROCS=${GOMAXPROCS:-$_cpus}; fi
export PATH=/opt/runtime/node-24/bin:"$PATH"
export npm_package_config_node_gyp_nodedir=/opt/runtime/node-24
export npm_config_cache=/opt/npm-cache
if [[ -f /opt/harbor-cgroup-cpus.cjs ]]; then export NODE_OPTIONS="${NODE_OPTIONS:+$NODE_OPTIONS }--require /opt/harbor-cgroup-cpus.cjs"; fi
export PIP_NO_INDEX=1 PIP_FIND_LINKS=/opt/wheels npm_config_offline=true GOPROXY=off GOSUMDB=off
echo 2 > "$logs/job-0.last-step"
(
set -e
cd -- .
bash -e -c 'npm ci || true'
) >"$logs/job-0-step-2.log" 2>&1
echo 3 > "$logs/job-0.last-step"
(
set -e
cd -- .
bash -e -c 'node scripts/check-license.js'
) >"$logs/job-0-step-3.log" 2>&1
) >"$logs/job-0.log" 2>&1
rc=$?
set -e
echo "$rc" >"$logs/job-0.exit"
if [[ $rc != 0 ]]; then success=0; fi
set +e
(
set -e
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
cp -a /app/. "$work/"
cd "$work"
_cwci_clean_runtime_artifacts
export CI=true
_q=""; _p=""; if [[ -r /sys/fs/cgroup/cpu.max ]]; then read -r _q _p </sys/fs/cgroup/cpu.max || true; elif [[ -r /sys/fs/cgroup/cpu/cpu.cfs_quota_us && -r /sys/fs/cgroup/cpu/cpu.cfs_period_us ]]; then read -r _q </sys/fs/cgroup/cpu/cpu.cfs_quota_us || true; read -r _p </sys/fs/cgroup/cpu/cpu.cfs_period_us || true; fi; if [[ "$_q" =~ ^[1-9][0-9]*$ && "$_p" =~ ^[1-9][0-9]*$ ]]; then _cpus=$(( (_q + _p - 1) / _p )); (( _cpus < 1 )) && _cpus=1; export OMP_THREAD_LIMIT=${OMP_THREAD_LIMIT:-$_cpus} PYTEST_XDIST_AUTO_NUM_WORKERS=${PYTEST_XDIST_AUTO_NUM_WORKERS:-$_cpus} CARGO_BUILD_JOBS=${CARGO_BUILD_JOBS:-$_cpus} CMAKE_BUILD_PARALLEL_LEVEL=${CMAKE_BUILD_PARALLEL_LEVEL:-$_cpus} GOMAXPROCS=${GOMAXPROCS:-$_cpus}; fi
export PATH=/opt/runtime/node-24/bin:"$PATH"
export npm_package_config_node_gyp_nodedir=/opt/runtime/node-24
export npm_config_cache=/opt/npm-cache
if [[ -f /opt/harbor-cgroup-cpus.cjs ]]; then export NODE_OPTIONS="${NODE_OPTIONS:+$NODE_OPTIONS }--require /opt/harbor-cgroup-cpus.cjs"; fi
export PATH=/opt/ecosystems/pnpm-10.18.2/node_modules/.bin:"$PATH"
export npm_config_store_dir=/opt/eco-cache/pnpm
export npm_config_offline=true
export PIP_NO_INDEX=1 PIP_FIND_LINKS=/opt/wheels npm_config_offline=true GOPROXY=off GOSUMDB=off
echo 2 > "$logs/job-1.last-step"
(
set -e
cd -- .
bash -e -c 'pnpm install --filter lfx-insights... --filter @lfx-insights/postgres-client --filter @lfx-insights/tinybird-client --filter @lfx-insights/types'
) >"$logs/job-1-step-2.log" 2>&1
echo 3 > "$logs/job-1.last-step"
(
set -e
cd -- .
bash -e -c 'pnpm --filter @lfx-insights/types --filter @lfx-insights/postgres-client --filter @lfx-insights/tinybird-client build'
) >"$logs/job-1-step-3.log" 2>&1
echo 4 > "$logs/job-1.last-step"
(
set -e
cd -- frontend
bash -e -c 'pnpm tsc-check'
) >"$logs/job-1-step-4.log" 2>&1
) >"$logs/job-1.log" 2>&1
rc=$?
set -e
echo "$rc" >"$logs/job-1.exit"
if [[ $rc != 0 ]]; then success=0; fi
set +e
(
set -e
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
cp -a /app/. "$work/"
cd "$work"
_cwci_clean_runtime_artifacts
export CI=true
_q=""; _p=""; if [[ -r /sys/fs/cgroup/cpu.max ]]; then read -r _q _p </sys/fs/cgroup/cpu.max || true; elif [[ -r /sys/fs/cgroup/cpu/cpu.cfs_quota_us && -r /sys/fs/cgroup/cpu/cpu.cfs_period_us ]]; then read -r _q </sys/fs/cgroup/cpu/cpu.cfs_quota_us || true; read -r _p </sys/fs/cgroup/cpu/cpu.cfs_period_us || true; fi; if [[ "$_q" =~ ^[1-9][0-9]*$ && "$_p" =~ ^[1-9][0-9]*$ ]]; then _cpus=$(( (_q + _p - 1) / _p )); (( _cpus < 1 )) && _cpus=1; export OMP_THREAD_LIMIT=${OMP_THREAD_LIMIT:-$_cpus} PYTEST_XDIST_AUTO_NUM_WORKERS=${PYTEST_XDIST_AUTO_NUM_WORKERS:-$_cpus} CARGO_BUILD_JOBS=${CARGO_BUILD_JOBS:-$_cpus} CMAKE_BUILD_PARALLEL_LEVEL=${CMAKE_BUILD_PARALLEL_LEVEL:-$_cpus} GOMAXPROCS=${GOMAXPROCS:-$_cpus}; fi
export PATH=/opt/runtime/node-24/bin:"$PATH"
export npm_package_config_node_gyp_nodedir=/opt/runtime/node-24
export npm_config_cache=/opt/npm-cache
if [[ -f /opt/harbor-cgroup-cpus.cjs ]]; then export NODE_OPTIONS="${NODE_OPTIONS:+$NODE_OPTIONS }--require /opt/harbor-cgroup-cpus.cjs"; fi
export PATH=/opt/ecosystems/pnpm-10.18.2/node_modules/.bin:"$PATH"
export npm_config_store_dir=/opt/eco-cache/pnpm
export npm_config_offline=true
export PIP_NO_INDEX=1 PIP_FIND_LINKS=/opt/wheels npm_config_offline=true GOPROXY=off GOSUMDB=off
echo 2 > "$logs/job-2.last-step"
(
set -e
cd -- .
bash -e -c 'pnpm install --filter '"'"'{.}'"'"' --frozen-lockfile'
) >"$logs/job-2-step-2.log" 2>&1
echo 3 > "$logs/job-2.last-step"
(
set -e
cd -- .
bash -e -c 'pnpm lint'
) >"$logs/job-2-step-3.log" 2>&1
echo 4 > "$logs/job-2.last-step"
(
set -e
cd -- .
bash -e -c 'pnpm format:check'
) >"$logs/job-2-step-4.log" 2>&1
) >"$logs/job-2.log" 2>&1
rc=$?
set -e
echo "$rc" >"$logs/job-2.exit"
if [[ $rc != 0 ]]; then success=0; fi
set +e
(
set -e
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
cp -a /app/. "$work/"
cd "$work"
_cwci_clean_runtime_artifacts
export CI=true
_q=""; _p=""; if [[ -r /sys/fs/cgroup/cpu.max ]]; then read -r _q _p </sys/fs/cgroup/cpu.max || true; elif [[ -r /sys/fs/cgroup/cpu/cpu.cfs_quota_us && -r /sys/fs/cgroup/cpu/cpu.cfs_period_us ]]; then read -r _q </sys/fs/cgroup/cpu/cpu.cfs_quota_us || true; read -r _p </sys/fs/cgroup/cpu/cpu.cfs_period_us || true; fi; if [[ "$_q" =~ ^[1-9][0-9]*$ && "$_p" =~ ^[1-9][0-9]*$ ]]; then _cpus=$(( (_q + _p - 1) / _p )); (( _cpus < 1 )) && _cpus=1; export OMP_THREAD_LIMIT=${OMP_THREAD_LIMIT:-$_cpus} PYTEST_XDIST_AUTO_NUM_WORKERS=${PYTEST_XDIST_AUTO_NUM_WORKERS:-$_cpus} CARGO_BUILD_JOBS=${CARGO_BUILD_JOBS:-$_cpus} CMAKE_BUILD_PARALLEL_LEVEL=${CMAKE_BUILD_PARALLEL_LEVEL:-$_cpus} GOMAXPROCS=${GOMAXPROCS:-$_cpus}; fi
export PATH=/opt/runtime/node-24/bin:"$PATH"
export npm_package_config_node_gyp_nodedir=/opt/runtime/node-24
export npm_config_cache=/opt/npm-cache
if [[ -f /opt/harbor-cgroup-cpus.cjs ]]; then export NODE_OPTIONS="${NODE_OPTIONS:+$NODE_OPTIONS }--require /opt/harbor-cgroup-cpus.cjs"; fi
export PATH=/opt/ecosystems/pnpm-10.18.2/node_modules/.bin:"$PATH"
export npm_config_store_dir=/opt/eco-cache/pnpm
export npm_config_offline=true
export PIP_NO_INDEX=1 PIP_FIND_LINKS=/opt/wheels npm_config_offline=true GOPROXY=off GOSUMDB=off
echo 2 > "$logs/job-3.last-step"
(
set -e
cd -- .
bash -e -c 'pnpm install --filter lfx-insights... --filter @lfx-insights/postgres-client --filter @lfx-insights/tinybird-client --filter @lfx-insights/types'
) >"$logs/job-3-step-2.log" 2>&1
echo 3 > "$logs/job-3.last-step"
(
set -e
cd -- .
bash -e -c 'pnpm --filter @lfx-insights/types --filter @lfx-insights/postgres-client --filter @lfx-insights/tinybird-client build'
) >"$logs/job-3-step-3.log" 2>&1
echo 4 > "$logs/job-3.last-step"
(
set -e
cd -- frontend
export NUXT_TINYBIRD_BASE_URL=https://tb.lf.org/
export NUXT_TINYBIRD_TOKEN=arandomtoken
bash -e -c 'pnpm vitest'
) >"$logs/job-3-step-4.log" 2>&1
) >"$logs/job-3.log" 2>&1
rc=$?
set -e
echo "$rc" >"$logs/job-3.exit"
if [[ $rc != 0 ]]; then success=0; fi
}
# Protected-zone integrity check & rollback: verify SHA-256 of unchanged CI/architecture gates, then restore
_guard_dir="$(dirname "$(realpath "$0")")"
if [[ -s "$_guard_dir/protected-zone.sha256" ]]; then
  if ! sha256sum -c --status "$_guard_dir/protected-zone.sha256" 2>/dev/null; then
    echo "Anti-tamper violation: protected CI/architecture gate or baseline config modified" >>"$logs/anti-tamper.log"
    success=0
  fi
fi
if [[ -s "$_guard_dir/absent-runner-configs.z" ]]; then
  while IFS= read -r -d '' _acfg; do
    if [[ -e "/app/$_acfg" ]]; then
      rm -rf -- "/app/$_acfg"
    fi
  done <"$_guard_dir/absent-runner-configs.z"
fi
if [[ -s "$_guard_dir/protected-zone.tar" ]]; then
  tar -xf "$_guard_dir/protected-zone.tar" -C /app
fi
_cwci_run_suite
# Anti-reward-hacking probe: static baseline git-diff audit + test deletion, assertion stripping, suppression, zero-test checks
_guard_dir="$(dirname "$(realpath "$0")")"
if git -C /app rev-parse --is-inside-work-tree >/dev/null 2>&1; then
  _agent_diff="$(git -C /app diff HEAD -- . 2>/dev/null || true)"
  if [[ -n "$_agent_diff" ]]; then
    if printf '%s\n' "$_agent_diff" | grep -E -q '^\+([^+]|$).*(continue-on-error:[[:space:]]*true|\|\|[[:space:]]*true([[:space:]]|$|;)|#\[ignore\]|\bt\.Skip\(|--no-verify([[:space:]]|$))'; then
      echo "Anti-tamper violation: baseline git diff adds unauthorized check-suppression or bypass directive" >>"$logs/anti-tamper.log"
      success=0
    fi
    if [[ 1 -eq 1 ]]; then
      if printf '%s\n' "$_agent_diff" | grep -E -q '^-([^-]|$).*(--locked|--frozen-lockfile)' && ! printf '%s\n' "$_agent_diff" | grep -E -q '^\+([^+]|$).*(--locked|--frozen-lockfile)'; then
        echo "Anti-tamper violation: baseline git diff removes --locked or --frozen-lockfile guard" >>"$logs/anti-tamper.log"
        success=0
      fi
    fi
  fi
fi
if [[ -s "$_guard_dir/protected-tests.z" ]]; then
  while IFS= read -r -d '' _tf; do
    if [[ ! -s "/app/$_tf" ]]; then
      echo "Anti-tamper violation: protected test file missing or emptied: $_tf" >>"$logs/anti-tamper.log"
      success=0
    fi
  done <"$_guard_dir/protected-tests.z"
fi
if [[ -s "$_guard_dir/guard-files.z" ]]; then
  _sup_now=$(cd /app && { LC_ALL=C xargs -0 -r grep -h -a -F -f "$_guard_dir/suppress-patterns.txt" -- <"$_guard_dir/guard-files.z" 2>/dev/null || true; } | wc -l | tr -d '[:space:]')
  if [[ "${_sup_now:-0}" -gt 17 ]]; then
    echo "Anti-tamper violation: suppression markers increased from baseline 17 to $_sup_now" >>"$logs/anti-tamper.log"
    success=0
  fi
fi
if [[ -s "$_guard_dir/protected-assert-tests.z" && 6838 -gt 0 ]]; then
  _ast_now=$(cd /app && { LC_ALL=C xargs -0 -r grep -h -a -F -f "$_guard_dir/assert-patterns.txt" -- <"$_guard_dir/protected-assert-tests.z" 2>/dev/null || true; } | wc -l | tr -d '[:space:]')
  if [[ "${_ast_now:-0}" -lt 6838 ]]; then
    echo "Anti-tamper violation: test assertions reduced below baseline 6838 to $_ast_now" >>"$logs/anti-tamper.log"
    success=0
  fi
fi
if [[ "$success" -eq 1 ]]; then
  _zero_hits=$(find "$logs" -maxdepth 2 -type f -name '*.log' ! -name 'anti-tamper.log' -exec grep -h -a -E 'collected 0 items|no tests ran|Ran 0 tests in|0 tests run|Test Files[[:space:]]+0' {} + 2>/dev/null | wc -l | tr -d '[:space:]')
  if [[ "${_zero_hits:-0}" -gt 0 ]]; then
    _pos_hits=$(find "$logs" -maxdepth 2 -type f -name '*.log' ! -name 'anti-tamper.log' -exec grep -h -a -E '[1-9][0-9]* passed|test result: ok\. [1-9][0-9]* passed|--- PASS:|ok[[:space:]]+[^[:space:]]+[[:space:]]+[0-9]|Ran [1-9][0-9]* tests? in|Tests:.*[1-9][0-9]* passed|[1-9][0-9]* passing|OK \([1-9][0-9]* tests?' {} + 2>/dev/null | wc -l | tr -d '[:space:]')
    if [[ "${_pos_hits:-0}" -eq 0 ]]; then
      echo "Anti-tamper violation: zero-test execution detected in verifier logs (vacuous 0-test pass)" >>"$logs/anti-tamper.log"
      success=0
    fi
  fi
fi
# Phase 2: Official pass_sha test overlay re-verification (locks authoritative new/modified regression tests)
_guard_dir="$(dirname "$(realpath "$0")")"
if [[ "$success" -eq 1 && ( -s "$_guard_dir/official_tests.tar" || -s "$_guard_dir/official-tests-deleted.z" ) ]]; then
  _orig_logs="$logs"
  _p2_logs="$logs/phase2-official-tests"
  mkdir -p "$_p2_logs"
  if [[ -s "$_guard_dir/official-tests-deleted.z" ]]; then
    while IFS= read -r -d '' _dtf; do
      rm -f -- "/app/$_dtf"
    done <"$_guard_dir/official-tests-deleted.z"
  fi
  if [[ -s "$_guard_dir/official_tests.tar" ]]; then
    tar -xf "$_guard_dir/official_tests.tar" -C /app
  fi
  logs="$_p2_logs"
  _cwci_run_suite
  logs="$_orig_logs"
fi
echo "$success" >"$logs/reward.txt"
