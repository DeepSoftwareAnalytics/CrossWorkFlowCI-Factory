#!/bin/bash
set -eu
export npm_config_fetch_retries=5 npm_config_fetch_retry_maxtimeout=30000 PIP_RETRIES=5 CARGO_NET_RETRY=5 PIP_INDEX_URL=https://mirrors.aliyun.com/pypi/simple/ PIP_EXTRA_INDEX_URL=https://pypi.org/simple PIP_DEFAULT_TIMEOUT=180 UV_INDEX_URL=https://mirrors.aliyun.com/pypi/simple/ UV_EXTRA_INDEX_URL=https://pypi.org/simple UV_HTTP_TIMEOUT=180
(
export CI=true
if [[ -r /sys/fs/cgroup/cpu.max ]]; then read -r _q _p </sys/fs/cgroup/cpu.max; if [[ "$_q" =~ ^[0-9]+$ && "$_p" =~ ^[1-9][0-9]*$ ]]; then _cpus=$(( (_q + _p - 1) / _p )); (( _cpus < 1 )) && _cpus=1; export OMP_THREAD_LIMIT=${OMP_THREAD_LIMIT:-$_cpus} PYTEST_XDIST_AUTO_NUM_WORKERS=${PYTEST_XDIST_AUTO_NUM_WORKERS:-$_cpus} CARGO_BUILD_JOBS=${CARGO_BUILD_JOBS:-$_cpus} CMAKE_BUILD_PARALLEL_LEVEL=${CMAKE_BUILD_PARALLEL_LEVEL:-$_cpus} GOMAXPROCS=${GOMAXPROCS:-$_cpus}; fi; fi
export PATH=/opt/runtime/python-3.12/bin:"$PATH"
export LD_LIBRARY_PATH=/opt/runtime/python-3.12/lib:"${LD_LIBRARY_PATH:-}"
export PRE_COMMIT_HOME=/opt/eco-cache/pre-commit-3.12
python -m pip wheel -w /opt/wheels deptry mypy pip-audit ruff==0.15.0 types-redis
)
(
export CI=true
if [[ -r /sys/fs/cgroup/cpu.max ]]; then read -r _q _p </sys/fs/cgroup/cpu.max; if [[ "$_q" =~ ^[0-9]+$ && "$_p" =~ ^[1-9][0-9]*$ ]]; then _cpus=$(( (_q + _p - 1) / _p )); (( _cpus < 1 )) && _cpus=1; export OMP_THREAD_LIMIT=${OMP_THREAD_LIMIT:-$_cpus} PYTEST_XDIST_AUTO_NUM_WORKERS=${PYTEST_XDIST_AUTO_NUM_WORKERS:-$_cpus} CARGO_BUILD_JOBS=${CARGO_BUILD_JOBS:-$_cpus} CMAKE_BUILD_PARALLEL_LEVEL=${CMAKE_BUILD_PARALLEL_LEVEL:-$_cpus} GOMAXPROCS=${GOMAXPROCS:-$_cpus}; fi; fi
export PATH=/opt/runtime/python-3.12/bin:"$PATH"
export LD_LIBRARY_PATH=/opt/runtime/python-3.12/lib:"${LD_LIBRARY_PATH:-}"
export PRE_COMMIT_HOME=/opt/eco-cache/pre-commit-3.12
export PATH=/opt/ecosystems/uv-0.13.7/bin:"$PATH"
export UV_CACHE_DIR=/opt/eco-cache/uv UV_PYTHON_DOWNLOADS=never UV_VENV_CLEAR=1
_uv_venv="$(realpath -m .venv)"
if [[ ! -x "$_uv_venv/bin/python" ]]; then uv venv "$_uv_venv"; fi
export VIRTUAL_ENV="$_uv_venv" PATH="$_uv_venv/bin:$PATH"
(cd -- backend && uv sync --locked)
)
(
export CI=true
if [[ -r /sys/fs/cgroup/cpu.max ]]; then read -r _q _p </sys/fs/cgroup/cpu.max; if [[ "$_q" =~ ^[0-9]+$ && "$_p" =~ ^[1-9][0-9]*$ ]]; then _cpus=$(( (_q + _p - 1) / _p )); (( _cpus < 1 )) && _cpus=1; export OMP_THREAD_LIMIT=${OMP_THREAD_LIMIT:-$_cpus} PYTEST_XDIST_AUTO_NUM_WORKERS=${PYTEST_XDIST_AUTO_NUM_WORKERS:-$_cpus} CARGO_BUILD_JOBS=${CARGO_BUILD_JOBS:-$_cpus} CMAKE_BUILD_PARALLEL_LEVEL=${CMAKE_BUILD_PARALLEL_LEVEL:-$_cpus} GOMAXPROCS=${GOMAXPROCS:-$_cpus}; fi; fi
export PATH=/opt/runtime/python-3.12/bin:"$PATH"
export LD_LIBRARY_PATH=/opt/runtime/python-3.12/lib:"${LD_LIBRARY_PATH:-}"
export PRE_COMMIT_HOME=/opt/eco-cache/pre-commit-3.12
export PATH=/opt/ecosystems/uv-0.13.7/bin:"$PATH"
export UV_CACHE_DIR=/opt/eco-cache/uv UV_PYTHON_DOWNLOADS=never UV_VENV_CLEAR=1
_uv_venv="$(realpath -m .venv)"
if [[ ! -x "$_uv_venv/bin/python" ]]; then uv venv "$_uv_venv"; fi
export VIRTUAL_ENV="$_uv_venv" PATH="$_uv_venv/bin:$PATH"
(cd -- . && uv pip install -r backend/requirements.txt pytest pytest-asyncio pytest-cov pytest-xdist)
)
