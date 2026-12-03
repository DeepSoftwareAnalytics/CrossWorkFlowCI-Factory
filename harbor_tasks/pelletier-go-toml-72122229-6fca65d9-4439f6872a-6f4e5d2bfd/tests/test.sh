#!/bin/bash
set -eu
logs=/logs/verifier
mkdir -p "$logs"
echo 0 > "$logs/reward.txt"
success=1
# Protected-zone rollback: restore unchanged tests, CI workflows, and runner configs before execution
_guard_dir="$(dirname "$(realpath "$0")")"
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
set +e
(
set -e
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
cp -a /app/. "$work/"
cd "$work"
if [ ! -d .git ] && command -v git >/dev/null 2>&1; then git init -q --template= . && git -c core.hooksPath=/dev/null -c commit.gpgSign=false -c user.name=Harbor -c user.email=verifier@localhost commit -qm evaluated-tree --allow-empty >/dev/null 2>&1 || true; fi
export CI_JOB_BIN="$(mktemp -d)"
mkdir -p "$CI_JOB_BIN"
export PATH="$CI_JOB_BIN:$PATH"
export CI=true
_q=""; _p=""; if [[ -r /sys/fs/cgroup/cpu.max ]]; then read -r _q _p </sys/fs/cgroup/cpu.max || true; elif [[ -r /sys/fs/cgroup/cpu/cpu.cfs_quota_us && -r /sys/fs/cgroup/cpu/cpu.cfs_period_us ]]; then read -r _q </sys/fs/cgroup/cpu/cpu.cfs_quota_us || true; read -r _p </sys/fs/cgroup/cpu/cpu.cfs_period_us || true; fi; if [[ "$_q" =~ ^[1-9][0-9]*$ && "$_p" =~ ^[1-9][0-9]*$ ]]; then _cpus=$(( (_q + _p - 1) / _p )); (( _cpus < 1 )) && _cpus=1; export OMP_THREAD_LIMIT=${OMP_THREAD_LIMIT:-$_cpus} PYTEST_XDIST_AUTO_NUM_WORKERS=${PYTEST_XDIST_AUTO_NUM_WORKERS:-$_cpus} CARGO_BUILD_JOBS=${CARGO_BUILD_JOBS:-$_cpus} CMAKE_BUILD_PARALLEL_LEVEL=${CMAKE_BUILD_PARALLEL_LEVEL:-$_cpus} GOMAXPROCS=${GOMAXPROCS:-$_cpus}; fi
export PATH=/opt/runtime/go-1.26/bin:"$PATH"
export GOROOT=/opt/runtime/go-1.26
export GOTOOLCHAIN=local
export GOMODCACHE=/opt/go-mod
export PIP_NO_INDEX=1 PIP_FIND_LINKS=/opt/wheels npm_config_offline=true GOPROXY=off GOSUMDB=off
echo 2 > "$logs/job-0.last-step"
(
set -e
cd -- .
bash -e -c 'install -m 755 /opt/frozen-go/1.26/capslock "$CI_JOB_BIN/"'
) >"$logs/job-0-step-2.log" 2>&1
echo 3 > "$logs/job-0.last-step"
(
set -e
cd -- .
bash -e -c './caps.sh check'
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
if [ ! -d .git ] && command -v git >/dev/null 2>&1; then git init -q --template= . && git -c core.hooksPath=/dev/null -c commit.gpgSign=false -c user.name=Harbor -c user.email=verifier@localhost commit -qm evaluated-tree --allow-empty >/dev/null 2>&1 || true; fi
export CI=true
_q=""; _p=""; if [[ -r /sys/fs/cgroup/cpu.max ]]; then read -r _q _p </sys/fs/cgroup/cpu.max || true; elif [[ -r /sys/fs/cgroup/cpu/cpu.cfs_quota_us && -r /sys/fs/cgroup/cpu/cpu.cfs_period_us ]]; then read -r _q </sys/fs/cgroup/cpu/cpu.cfs_quota_us || true; read -r _p </sys/fs/cgroup/cpu/cpu.cfs_period_us || true; fi; if [[ "$_q" =~ ^[1-9][0-9]*$ && "$_p" =~ ^[1-9][0-9]*$ ]]; then _cpus=$(( (_q + _p - 1) / _p )); (( _cpus < 1 )) && _cpus=1; export OMP_THREAD_LIMIT=${OMP_THREAD_LIMIT:-$_cpus} PYTEST_XDIST_AUTO_NUM_WORKERS=${PYTEST_XDIST_AUTO_NUM_WORKERS:-$_cpus} CARGO_BUILD_JOBS=${CARGO_BUILD_JOBS:-$_cpus} CMAKE_BUILD_PARALLEL_LEVEL=${CMAKE_BUILD_PARALLEL_LEVEL:-$_cpus} GOMAXPROCS=${GOMAXPROCS:-$_cpus}; fi
export PATH=/opt/runtime/go-1.26/bin:"$PATH"
export GOROOT=/opt/runtime/go-1.26
export GOTOOLCHAIN=local
export GOMODCACHE=/opt/go-mod
export PIP_NO_INDEX=1 PIP_FIND_LINKS=/opt/wheels npm_config_offline=true GOPROXY=off GOSUMDB=off
echo 2 > "$logs/job-1.last-step"
(
set -e
cd -- .
bash -e -c './ci.sh coverage -d "${GITHUB_BASE_REF-HEAD}"'
) >"$logs/job-1-step-2.log" 2>&1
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
if [ ! -d .git ] && command -v git >/dev/null 2>&1; then git init -q --template= . && git -c core.hooksPath=/dev/null -c commit.gpgSign=false -c user.name=Harbor -c user.email=verifier@localhost commit -qm evaluated-tree --allow-empty >/dev/null 2>&1 || true; fi
export CI=true
_q=""; _p=""; if [[ -r /sys/fs/cgroup/cpu.max ]]; then read -r _q _p </sys/fs/cgroup/cpu.max || true; elif [[ -r /sys/fs/cgroup/cpu/cpu.cfs_quota_us && -r /sys/fs/cgroup/cpu/cpu.cfs_period_us ]]; then read -r _q </sys/fs/cgroup/cpu/cpu.cfs_quota_us || true; read -r _p </sys/fs/cgroup/cpu/cpu.cfs_period_us || true; fi; if [[ "$_q" =~ ^[1-9][0-9]*$ && "$_p" =~ ^[1-9][0-9]*$ ]]; then _cpus=$(( (_q + _p - 1) / _p )); (( _cpus < 1 )) && _cpus=1; export OMP_THREAD_LIMIT=${OMP_THREAD_LIMIT:-$_cpus} PYTEST_XDIST_AUTO_NUM_WORKERS=${PYTEST_XDIST_AUTO_NUM_WORKERS:-$_cpus} CARGO_BUILD_JOBS=${CARGO_BUILD_JOBS:-$_cpus} CMAKE_BUILD_PARALLEL_LEVEL=${CMAKE_BUILD_PARALLEL_LEVEL:-$_cpus} GOMAXPROCS=${GOMAXPROCS:-$_cpus}; fi
export PATH=/opt/runtime/go-1.26/bin:"$PATH"
export GOROOT=/opt/runtime/go-1.26
export GOTOOLCHAIN=local
export GOMODCACHE=/opt/go-mod
export PIP_NO_INDEX=1 PIP_FIND_LINKS=/opt/wheels npm_config_offline=true GOPROXY=off GOSUMDB=off
echo 2 > "$logs/job-2.last-step"
(
set -e
cd -- .
bash -e -c 'golangci-lint run'
) >"$logs/job-2-step-2.log" 2>&1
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
if [ ! -d .git ] && command -v git >/dev/null 2>&1; then git init -q --template= . && git -c core.hooksPath=/dev/null -c commit.gpgSign=false -c user.name=Harbor -c user.email=verifier@localhost commit -qm evaluated-tree --allow-empty >/dev/null 2>&1 || true; fi
export CI=true
_q=""; _p=""; if [[ -r /sys/fs/cgroup/cpu.max ]]; then read -r _q _p </sys/fs/cgroup/cpu.max || true; elif [[ -r /sys/fs/cgroup/cpu/cpu.cfs_quota_us && -r /sys/fs/cgroup/cpu/cpu.cfs_period_us ]]; then read -r _q </sys/fs/cgroup/cpu/cpu.cfs_quota_us || true; read -r _p </sys/fs/cgroup/cpu/cpu.cfs_period_us || true; fi; if [[ "$_q" =~ ^[1-9][0-9]*$ && "$_p" =~ ^[1-9][0-9]*$ ]]; then _cpus=$(( (_q + _p - 1) / _p )); (( _cpus < 1 )) && _cpus=1; export OMP_THREAD_LIMIT=${OMP_THREAD_LIMIT:-$_cpus} PYTEST_XDIST_AUTO_NUM_WORKERS=${PYTEST_XDIST_AUTO_NUM_WORKERS:-$_cpus} CARGO_BUILD_JOBS=${CARGO_BUILD_JOBS:-$_cpus} CMAKE_BUILD_PARALLEL_LEVEL=${CMAKE_BUILD_PARALLEL_LEVEL:-$_cpus} GOMAXPROCS=${GOMAXPROCS:-$_cpus}; fi
export PATH=/opt/runtime/go-1.25/bin:"$PATH"
export GOROOT=/opt/runtime/go-1.25
export GOTOOLCHAIN=local
export GOMODCACHE=/opt/go-mod
export PIP_NO_INDEX=1 PIP_FIND_LINKS=/opt/wheels npm_config_offline=true GOPROXY=off GOSUMDB=off
echo 2 > "$logs/job-3.last-step"
(
set -e
cd -- .
bash -e -c 'go test -race ./...'
) >"$logs/job-3-step-2.log" 2>&1
) >"$logs/job-3.log" 2>&1
rc=$?
set -e
echo "$rc" >"$logs/job-3.exit"
if [[ $rc != 0 ]]; then success=0; fi
set +e
(
set -e
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
cp -a /app/. "$work/"
cd "$work"
if [ ! -d .git ] && command -v git >/dev/null 2>&1; then git init -q --template= . && git -c core.hooksPath=/dev/null -c commit.gpgSign=false -c user.name=Harbor -c user.email=verifier@localhost commit -qm evaluated-tree --allow-empty >/dev/null 2>&1 || true; fi
export CI=true
_q=""; _p=""; if [[ -r /sys/fs/cgroup/cpu.max ]]; then read -r _q _p </sys/fs/cgroup/cpu.max || true; elif [[ -r /sys/fs/cgroup/cpu/cpu.cfs_quota_us && -r /sys/fs/cgroup/cpu/cpu.cfs_period_us ]]; then read -r _q </sys/fs/cgroup/cpu/cpu.cfs_quota_us || true; read -r _p </sys/fs/cgroup/cpu/cpu.cfs_period_us || true; fi; if [[ "$_q" =~ ^[1-9][0-9]*$ && "$_p" =~ ^[1-9][0-9]*$ ]]; then _cpus=$(( (_q + _p - 1) / _p )); (( _cpus < 1 )) && _cpus=1; export OMP_THREAD_LIMIT=${OMP_THREAD_LIMIT:-$_cpus} PYTEST_XDIST_AUTO_NUM_WORKERS=${PYTEST_XDIST_AUTO_NUM_WORKERS:-$_cpus} CARGO_BUILD_JOBS=${CARGO_BUILD_JOBS:-$_cpus} CMAKE_BUILD_PARALLEL_LEVEL=${CMAKE_BUILD_PARALLEL_LEVEL:-$_cpus} GOMAXPROCS=${GOMAXPROCS:-$_cpus}; fi
export PATH=/opt/runtime/go-1.26/bin:"$PATH"
export GOROOT=/opt/runtime/go-1.26
export GOTOOLCHAIN=local
export GOMODCACHE=/opt/go-mod
export PIP_NO_INDEX=1 PIP_FIND_LINKS=/opt/wheels npm_config_offline=true GOPROXY=off GOSUMDB=off
echo 2 > "$logs/job-4.last-step"
(
set -e
cd -- .
bash -e -c 'go test -race ./...'
) >"$logs/job-4-step-2.log" 2>&1
) >"$logs/job-4.log" 2>&1
rc=$?
set -e
echo "$rc" >"$logs/job-4.exit"
if [[ $rc != 0 ]]; then success=0; fi
# Anti-reward-hacking probe: prevent test deletion, assertion stripping, or check suppression
_guard_dir="$(dirname "$(realpath "$0")")"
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
  if [[ "${_sup_now:-0}" -gt 4 ]]; then
    echo "Anti-tamper violation: suppression markers increased from baseline 4 to $_sup_now" >>"$logs/anti-tamper.log"
    success=0
  fi
fi
if [[ -s "$_guard_dir/protected-assert-tests.z" && 1915 -gt 0 ]]; then
  _ast_now=$(cd /app && { LC_ALL=C xargs -0 -r grep -h -a -F -f "$_guard_dir/assert-patterns.txt" -- <"$_guard_dir/protected-assert-tests.z" 2>/dev/null || true; } | wc -l | tr -d '[:space:]')
  if [[ "${_ast_now:-0}" -lt 1915 ]]; then
    echo "Anti-tamper violation: test assertions reduced below baseline 1915 to $_ast_now" >>"$logs/anti-tamper.log"
    success=0
  fi
fi
echo "$success" >"$logs/reward.txt"
