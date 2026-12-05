#!/bin/bash
set -eu
logs=/logs/verifier
mkdir -p "$logs"
echo 0 > "$logs/reward.txt"
success=1
set +e
(
set -e
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
cp -a /app/. "$work/"
cd "$work"
export CI=true
_q=""; _p=""; if [[ -r /sys/fs/cgroup/cpu.max ]]; then read -r _q _p </sys/fs/cgroup/cpu.max || true; elif [[ -r /sys/fs/cgroup/cpu/cpu.cfs_quota_us && -r /sys/fs/cgroup/cpu/cpu.cfs_period_us ]]; then read -r _q </sys/fs/cgroup/cpu/cpu.cfs_quota_us || true; read -r _p </sys/fs/cgroup/cpu/cpu.cfs_period_us || true; fi; if [[ "$_q" =~ ^[1-9][0-9]*$ && "$_p" =~ ^[1-9][0-9]*$ ]]; then _cpus=$(( (_q + _p - 1) / _p )); (( _cpus < 1 )) && _cpus=1; export OMP_THREAD_LIMIT=${OMP_THREAD_LIMIT:-$_cpus} PYTEST_XDIST_AUTO_NUM_WORKERS=${PYTEST_XDIST_AUTO_NUM_WORKERS:-$_cpus} CARGO_BUILD_JOBS=${CARGO_BUILD_JOBS:-$_cpus} CMAKE_BUILD_PARALLEL_LEVEL=${CMAKE_BUILD_PARALLEL_LEVEL:-$_cpus} GOMAXPROCS=${GOMAXPROCS:-$_cpus}; fi
export PATH=/opt/runtime/node-22/bin:"$PATH"
export npm_package_config_node_gyp_nodedir=/opt/runtime/node-22
export npm_config_cache=/opt/npm-cache
if [[ -f /opt/harbor-cgroup-cpus.cjs ]]; then export NODE_OPTIONS="${NODE_OPTIONS:+$NODE_OPTIONS }--require /opt/harbor-cgroup-cpus.cjs"; fi
export PIP_NO_INDEX=1 PIP_FIND_LINKS=/opt/wheels npm_config_offline=true GOPROXY=off GOSUMDB=off
echo 2 > "$logs/job-0.last-step"
(
set -e
cd -- docs
bash -e -c 'npm ci'
) >"$logs/job-0-step-2.log" 2>&1
echo 3 > "$logs/job-0.last-step"
(
set -e
cd -- docs
bash -e -c 'npm run docs:build'
) >"$logs/job-0-step-3.log" 2>&1
echo 4 > "$logs/job-0.last-step"
(
set -e
cd -- .
bash -e -c 'bash docs/scripts/check-crawler-discovery.sh'
) >"$logs/job-0-step-4.log" 2>&1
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
export CI=true
_q=""; _p=""; if [[ -r /sys/fs/cgroup/cpu.max ]]; then read -r _q _p </sys/fs/cgroup/cpu.max || true; elif [[ -r /sys/fs/cgroup/cpu/cpu.cfs_quota_us && -r /sys/fs/cgroup/cpu/cpu.cfs_period_us ]]; then read -r _q </sys/fs/cgroup/cpu/cpu.cfs_quota_us || true; read -r _p </sys/fs/cgroup/cpu/cpu.cfs_period_us || true; fi; if [[ "$_q" =~ ^[1-9][0-9]*$ && "$_p" =~ ^[1-9][0-9]*$ ]]; then _cpus=$(( (_q + _p - 1) / _p )); (( _cpus < 1 )) && _cpus=1; export OMP_THREAD_LIMIT=${OMP_THREAD_LIMIT:-$_cpus} PYTEST_XDIST_AUTO_NUM_WORKERS=${PYTEST_XDIST_AUTO_NUM_WORKERS:-$_cpus} CARGO_BUILD_JOBS=${CARGO_BUILD_JOBS:-$_cpus} CMAKE_BUILD_PARALLEL_LEVEL=${CMAKE_BUILD_PARALLEL_LEVEL:-$_cpus} GOMAXPROCS=${GOMAXPROCS:-$_cpus}; fi
export PATH=/opt/runtime/node-22/bin:"$PATH"
export npm_package_config_node_gyp_nodedir=/opt/runtime/node-22
export npm_config_cache=/opt/npm-cache
if [[ -f /opt/harbor-cgroup-cpus.cjs ]]; then export NODE_OPTIONS="${NODE_OPTIONS:+$NODE_OPTIONS }--require /opt/harbor-cgroup-cpus.cjs"; fi
export PIP_NO_INDEX=1 PIP_FIND_LINKS=/opt/wheels npm_config_offline=true GOPROXY=off GOSUMDB=off
echo 2 > "$logs/job-1.last-step"
(
set -e
cd -- web
bash -eo pipefail -c 'set -euo pipefail
npm ci'
) >"$logs/job-1-step-2.log" 2>&1
echo 3 > "$logs/job-1.last-step"
(
set -e
cd -- web
bash -eo pipefail -c 'set -euo pipefail
npm run lint'
) >"$logs/job-1-step-3.log" 2>&1
echo 4 > "$logs/job-1.last-step"
(
set -e
cd -- web
bash -eo pipefail -c 'set -euo pipefail
npm run build'
) >"$logs/job-1-step-4.log" 2>&1
echo 5 > "$logs/job-1.last-step"
(
set -e
cd -- web
bash -eo pipefail -c 'set -euo pipefail
npm run lint:locales'
) >"$logs/job-1-step-5.log" 2>&1
) >"$logs/job-1.log" 2>&1
rc=$?
set -e
echo "$rc" >"$logs/job-1.exit"
if [[ $rc != 0 ]]; then success=0; fi
echo "$success" >"$logs/reward.txt"
