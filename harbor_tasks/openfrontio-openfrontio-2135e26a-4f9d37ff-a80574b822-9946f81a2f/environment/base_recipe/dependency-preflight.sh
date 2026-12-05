#!/bin/bash
set -euo pipefail
work=$(mktemp -d)
cd "$work"
tar -xf -
(
export CI=true
_q=""; _p=""; if [[ -r /sys/fs/cgroup/cpu.max ]]; then read -r _q _p </sys/fs/cgroup/cpu.max || true; elif [[ -r /sys/fs/cgroup/cpu/cpu.cfs_quota_us && -r /sys/fs/cgroup/cpu/cpu.cfs_period_us ]]; then read -r _q </sys/fs/cgroup/cpu/cpu.cfs_quota_us || true; read -r _p </sys/fs/cgroup/cpu/cpu.cfs_period_us || true; fi; if [[ "$_q" =~ ^[1-9][0-9]*$ && "$_p" =~ ^[1-9][0-9]*$ ]]; then _cpus=$(( (_q + _p - 1) / _p )); (( _cpus < 1 )) && _cpus=1; export OMP_THREAD_LIMIT=${OMP_THREAD_LIMIT:-$_cpus} PYTEST_XDIST_AUTO_NUM_WORKERS=${PYTEST_XDIST_AUTO_NUM_WORKERS:-$_cpus} CARGO_BUILD_JOBS=${CARGO_BUILD_JOBS:-$_cpus} CMAKE_BUILD_PARALLEL_LEVEL=${CMAKE_BUILD_PARALLEL_LEVEL:-$_cpus} GOMAXPROCS=${GOMAXPROCS:-$_cpus}; fi
export PATH=/opt/runtime/node-24/bin:"$PATH"
export npm_package_config_node_gyp_nodedir=/opt/runtime/node-24
export npm_config_cache=/opt/npm-cache
export COREPACK_HOME=/opt/eco-cache/corepack
export YARN_CACHE_FOLDER=/opt/npm-cache/yarn
export YARN_ENABLE_GLOBAL_CACHE=true
export YARN_GLOBAL_FOLDER=/opt/npm-cache/yarn
export npm_config_registry=https://registry.npmmirror.com
if [[ -f /opt/harbor-cgroup-cpus.cjs ]]; then export NODE_OPTIONS="${NODE_OPTIONS:+$NODE_OPTIONS }--require /opt/harbor-cgroup-cpus.cjs"; fi
export npm_config_offline=true
(
set -e
cd -- .
bash -e -c 'npm ci'
)
)
echo "offline dependency preflight passed"
