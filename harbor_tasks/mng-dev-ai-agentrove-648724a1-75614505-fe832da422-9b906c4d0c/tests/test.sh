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
if [[ -r /sys/fs/cgroup/cpu.max ]]; then read -r _q _p </sys/fs/cgroup/cpu.max; if [[ "$_q" =~ ^[0-9]+$ && "$_p" =~ ^[1-9][0-9]*$ ]]; then _cpus=$(( (_q + _p - 1) / _p )); (( _cpus < 1 )) && _cpus=1; export OMP_THREAD_LIMIT=${OMP_THREAD_LIMIT:-$_cpus} PYTEST_XDIST_AUTO_NUM_WORKERS=${PYTEST_XDIST_AUTO_NUM_WORKERS:-$_cpus} CARGO_BUILD_JOBS=${CARGO_BUILD_JOBS:-$_cpus} CMAKE_BUILD_PARALLEL_LEVEL=${CMAKE_BUILD_PARALLEL_LEVEL:-$_cpus} GOMAXPROCS=${GOMAXPROCS:-$_cpus}; fi; fi
export PATH=/opt/runtime/python-3.12/bin:"$PATH"
export LD_LIBRARY_PATH=/opt/runtime/python-3.12/lib:"${LD_LIBRARY_PATH:-}"
export PRE_COMMIT_HOME=/opt/eco-cache/pre-commit-3.12
export PIP_NO_INDEX=1 PIP_FIND_LINKS=/opt/wheels npm_config_offline=true GOPROXY=off GOSUMDB=off
echo 3 > "$logs/job-0.last-step"
(
set -e
cd -- .
bash -e -c 'pip install ruff==0.15.0 mypy types-redis deptry pip-audit'
) >"$logs/job-0-step-3.log" 2>&1
echo 4 > "$logs/job-0.last-step"
(
set -e
cd -- .
bash -e -c 'cd backend
ruff check .'
) >"$logs/job-0-step-4.log" 2>&1
echo 5 > "$logs/job-0.last-step"
(
set -e
cd -- .
bash -e -c 'cd backend
ruff format --check .'
) >"$logs/job-0-step-5.log" 2>&1
echo 6 > "$logs/job-0.last-step"
(
set -e
cd -- .
bash -e -c 'cd backend
mypy app/'
) >"$logs/job-0-step-6.log" 2>&1
echo 7 > "$logs/job-0.last-step"
(
set -e
cd -- .
bash -e -c 'cd backend
deptry . --requirements-files requirements.txt'
) >"$logs/job-0-step-7.log" 2>&1
echo 8 > "$logs/job-0.last-step"
(
set -e
cd -- .
bash -e -c 'pip-audit -r backend/requirements.lock'
) >"$logs/job-0-step-8.log" 2>&1 || true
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
if [[ -r /sys/fs/cgroup/cpu.max ]]; then read -r _q _p </sys/fs/cgroup/cpu.max; if [[ "$_q" =~ ^[0-9]+$ && "$_p" =~ ^[1-9][0-9]*$ ]]; then _cpus=$(( (_q + _p - 1) / _p )); (( _cpus < 1 )) && _cpus=1; export OMP_THREAD_LIMIT=${OMP_THREAD_LIMIT:-$_cpus} PYTEST_XDIST_AUTO_NUM_WORKERS=${PYTEST_XDIST_AUTO_NUM_WORKERS:-$_cpus} CARGO_BUILD_JOBS=${CARGO_BUILD_JOBS:-$_cpus} CMAKE_BUILD_PARALLEL_LEVEL=${CMAKE_BUILD_PARALLEL_LEVEL:-$_cpus} GOMAXPROCS=${GOMAXPROCS:-$_cpus}; fi; fi
export PATH=/opt/runtime/python-3.12/bin:"$PATH"
export LD_LIBRARY_PATH=/opt/runtime/python-3.12/lib:"${LD_LIBRARY_PATH:-}"
export PRE_COMMIT_HOME=/opt/eco-cache/pre-commit-3.12
export PATH=/opt/ecosystems/uv-0.13.7/bin:"$PATH"
export UV_CACHE_DIR=/opt/eco-cache/uv UV_PYTHON_DOWNLOADS=never UV_VENV_CLEAR=1
_uv_venv="$(realpath -m .venv)"
if [[ ! -x "$_uv_venv/bin/python" ]]; then uv venv "$_uv_venv"; fi
export VIRTUAL_ENV="$_uv_venv" PATH="$_uv_venv/bin:$PATH"
export UV_OFFLINE=1
export PIP_NO_INDEX=1 PIP_FIND_LINKS=/opt/wheels npm_config_offline=true GOPROXY=off GOSUMDB=off
echo 2 > "$logs/job-1.last-step"
(
set -e
cd -- .
bash -e -c 'uv pip install -r backend/requirements.txt pytest pytest-asyncio pytest-cov pytest-xdist'
) >"$logs/job-1-step-2.log" 2>&1
echo 3 > "$logs/job-1.last-step"
(
set -e
cd -- .
export COVERAGE_CORE=sysmon
bash -e -c 'cd backend
pytest tests -n auto --cov=app --cov-report=term-missing:skip-covered --cov-fail-under=85 --durations=20'
) >"$logs/job-1-step-3.log" 2>&1
) >"$logs/job-1.log" 2>&1
rc=$?
set -e
echo "$rc" >"$logs/job-1.exit"
if [[ $rc != 0 ]]; then success=0; fi
echo "$success" >"$logs/reward.txt"
