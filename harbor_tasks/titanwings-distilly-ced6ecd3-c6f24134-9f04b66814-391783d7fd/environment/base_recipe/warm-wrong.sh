#!/bin/bash
set -eu
export npm_config_fetch_retries=5 npm_config_fetch_retry_maxtimeout=30000 PIP_RETRIES=5 CARGO_NET_RETRY=5 PIP_INDEX_URL=https://mirrors.aliyun.com/pypi/simple/ PIP_EXTRA_INDEX_URL=https://pypi.org/simple PIP_DEFAULT_TIMEOUT=180 UV_INDEX_URL=https://mirrors.aliyun.com/pypi/simple/ UV_EXTRA_INDEX_URL=https://pypi.org/simple UV_HTTP_TIMEOUT=180
(
export CI=true
_q=""; _p=""; if [[ -r /sys/fs/cgroup/cpu.max ]]; then read -r _q _p </sys/fs/cgroup/cpu.max || true; elif [[ -r /sys/fs/cgroup/cpu/cpu.cfs_quota_us && -r /sys/fs/cgroup/cpu/cpu.cfs_period_us ]]; then read -r _q </sys/fs/cgroup/cpu/cpu.cfs_quota_us || true; read -r _p </sys/fs/cgroup/cpu/cpu.cfs_period_us || true; fi; if [[ "$_q" =~ ^[1-9][0-9]*$ && "$_p" =~ ^[1-9][0-9]*$ ]]; then _cpus=$(( (_q + _p - 1) / _p )); (( _cpus < 1 )) && _cpus=1; export OMP_THREAD_LIMIT=${OMP_THREAD_LIMIT:-$_cpus} PYTEST_XDIST_AUTO_NUM_WORKERS=${PYTEST_XDIST_AUTO_NUM_WORKERS:-$_cpus} CARGO_BUILD_JOBS=${CARGO_BUILD_JOBS:-$_cpus} CMAKE_BUILD_PARALLEL_LEVEL=${CMAKE_BUILD_PARALLEL_LEVEL:-$_cpus} GOMAXPROCS=${GOMAXPROCS:-$_cpus}; fi
export PATH=/opt/runtime/python-3.11/bin:"$PATH"
export LD_LIBRARY_PATH=/opt/runtime/python-3.11/lib:"${LD_LIBRARY_PATH:-}"
export PRE_COMMIT_HOME=/opt/eco-cache/pre-commit-3.11
python -m pip wheel -w /opt/wheels ruff==0.16.8
)
(
export CI=true
_q=""; _p=""; if [[ -r /sys/fs/cgroup/cpu.max ]]; then read -r _q _p </sys/fs/cgroup/cpu.max || true; elif [[ -r /sys/fs/cgroup/cpu/cpu.cfs_quota_us && -r /sys/fs/cgroup/cpu/cpu.cfs_period_us ]]; then read -r _q </sys/fs/cgroup/cpu/cpu.cfs_quota_us || true; read -r _p </sys/fs/cgroup/cpu/cpu.cfs_period_us || true; fi; if [[ "$_q" =~ ^[1-9][0-9]*$ && "$_p" =~ ^[1-9][0-9]*$ ]]; then _cpus=$(( (_q + _p - 1) / _p )); (( _cpus < 1 )) && _cpus=1; export OMP_THREAD_LIMIT=${OMP_THREAD_LIMIT:-$_cpus} PYTEST_XDIST_AUTO_NUM_WORKERS=${PYTEST_XDIST_AUTO_NUM_WORKERS:-$_cpus} CARGO_BUILD_JOBS=${CARGO_BUILD_JOBS:-$_cpus} CMAKE_BUILD_PARALLEL_LEVEL=${CMAKE_BUILD_PARALLEL_LEVEL:-$_cpus} GOMAXPROCS=${GOMAXPROCS:-$_cpus}; fi
export PATH=/opt/runtime/python-3.11/bin:"$PATH"
export LD_LIBRARY_PATH=/opt/runtime/python-3.11/lib:"${LD_LIBRARY_PATH:-}"
export PRE_COMMIT_HOME=/opt/eco-cache/pre-commit-3.11
(cd . && python -m pip wheel -w /opt/wheels -r requirements.txt)
)
(
export CI=true
_q=""; _p=""; if [[ -r /sys/fs/cgroup/cpu.max ]]; then read -r _q _p </sys/fs/cgroup/cpu.max || true; elif [[ -r /sys/fs/cgroup/cpu/cpu.cfs_quota_us && -r /sys/fs/cgroup/cpu/cpu.cfs_period_us ]]; then read -r _q </sys/fs/cgroup/cpu/cpu.cfs_quota_us || true; read -r _p </sys/fs/cgroup/cpu/cpu.cfs_period_us || true; fi; if [[ "$_q" =~ ^[1-9][0-9]*$ && "$_p" =~ ^[1-9][0-9]*$ ]]; then _cpus=$(( (_q + _p - 1) / _p )); (( _cpus < 1 )) && _cpus=1; export OMP_THREAD_LIMIT=${OMP_THREAD_LIMIT:-$_cpus} PYTEST_XDIST_AUTO_NUM_WORKERS=${PYTEST_XDIST_AUTO_NUM_WORKERS:-$_cpus} CARGO_BUILD_JOBS=${CARGO_BUILD_JOBS:-$_cpus} CMAKE_BUILD_PARALLEL_LEVEL=${CMAKE_BUILD_PARALLEL_LEVEL:-$_cpus} GOMAXPROCS=${GOMAXPROCS:-$_cpus}; fi
export PATH=/opt/runtime/python-3.11/bin:"$PATH"
export LD_LIBRARY_PATH=/opt/runtime/python-3.11/lib:"${LD_LIBRARY_PATH:-}"
export PRE_COMMIT_HOME=/opt/eco-cache/pre-commit-3.11
(cd . && python -m pip wheel -w /opt/wheels -r requirements-optional.txt)
)
(
export CI=true
_q=""; _p=""; if [[ -r /sys/fs/cgroup/cpu.max ]]; then read -r _q _p </sys/fs/cgroup/cpu.max || true; elif [[ -r /sys/fs/cgroup/cpu/cpu.cfs_quota_us && -r /sys/fs/cgroup/cpu/cpu.cfs_period_us ]]; then read -r _q </sys/fs/cgroup/cpu/cpu.cfs_quota_us || true; read -r _p </sys/fs/cgroup/cpu/cpu.cfs_period_us || true; fi; if [[ "$_q" =~ ^[1-9][0-9]*$ && "$_p" =~ ^[1-9][0-9]*$ ]]; then _cpus=$(( (_q + _p - 1) / _p )); (( _cpus < 1 )) && _cpus=1; export OMP_THREAD_LIMIT=${OMP_THREAD_LIMIT:-$_cpus} PYTEST_XDIST_AUTO_NUM_WORKERS=${PYTEST_XDIST_AUTO_NUM_WORKERS:-$_cpus} CARGO_BUILD_JOBS=${CARGO_BUILD_JOBS:-$_cpus} CMAKE_BUILD_PARALLEL_LEVEL=${CMAKE_BUILD_PARALLEL_LEVEL:-$_cpus} GOMAXPROCS=${GOMAXPROCS:-$_cpus}; fi
export PATH=/opt/runtime/python-3.9/bin:"$PATH"
export LD_LIBRARY_PATH=/opt/runtime/python-3.9/lib:"${LD_LIBRARY_PATH:-}"
export PRE_COMMIT_HOME=/opt/eco-cache/pre-commit-3.9
(cd . && python -m pip wheel -w /opt/wheels -r requirements.txt)
)
(
export CI=true
_q=""; _p=""; if [[ -r /sys/fs/cgroup/cpu.max ]]; then read -r _q _p </sys/fs/cgroup/cpu.max || true; elif [[ -r /sys/fs/cgroup/cpu/cpu.cfs_quota_us && -r /sys/fs/cgroup/cpu/cpu.cfs_period_us ]]; then read -r _q </sys/fs/cgroup/cpu/cpu.cfs_quota_us || true; read -r _p </sys/fs/cgroup/cpu/cpu.cfs_period_us || true; fi; if [[ "$_q" =~ ^[1-9][0-9]*$ && "$_p" =~ ^[1-9][0-9]*$ ]]; then _cpus=$(( (_q + _p - 1) / _p )); (( _cpus < 1 )) && _cpus=1; export OMP_THREAD_LIMIT=${OMP_THREAD_LIMIT:-$_cpus} PYTEST_XDIST_AUTO_NUM_WORKERS=${PYTEST_XDIST_AUTO_NUM_WORKERS:-$_cpus} CARGO_BUILD_JOBS=${CARGO_BUILD_JOBS:-$_cpus} CMAKE_BUILD_PARALLEL_LEVEL=${CMAKE_BUILD_PARALLEL_LEVEL:-$_cpus} GOMAXPROCS=${GOMAXPROCS:-$_cpus}; fi
export PATH=/opt/runtime/python-3.9/bin:"$PATH"
export LD_LIBRARY_PATH=/opt/runtime/python-3.9/lib:"${LD_LIBRARY_PATH:-}"
export PRE_COMMIT_HOME=/opt/eco-cache/pre-commit-3.9
(cd . && python -m pip wheel -w /opt/wheels -r requirements-optional.txt)
)
