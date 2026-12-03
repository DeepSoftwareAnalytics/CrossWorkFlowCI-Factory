#!/bin/bash
set -eu
export npm_config_fetch_retries=5 npm_config_fetch_retry_maxtimeout=30000 PIP_RETRIES=5 CARGO_NET_RETRY=5 npm_config_registry=https://registry.npmmirror.com npm_config_ignore_scripts=true PIP_INDEX_URL=https://mirrors.aliyun.com/pypi/simple/ PIP_EXTRA_INDEX_URL=https://pypi.org/simple PIP_DEFAULT_TIMEOUT=180 UV_INDEX_URL=https://mirrors.aliyun.com/pypi/simple/ UV_EXTRA_INDEX_URL=https://pypi.org/simple UV_HTTP_TIMEOUT=180
(
export CI=true
_q=""; _p=""; if [[ -r /sys/fs/cgroup/cpu.max ]]; then read -r _q _p </sys/fs/cgroup/cpu.max || true; elif [[ -r /sys/fs/cgroup/cpu/cpu.cfs_quota_us && -r /sys/fs/cgroup/cpu/cpu.cfs_period_us ]]; then read -r _q </sys/fs/cgroup/cpu/cpu.cfs_quota_us || true; read -r _p </sys/fs/cgroup/cpu/cpu.cfs_period_us || true; fi; if [[ "$_q" =~ ^[1-9][0-9]*$ && "$_p" =~ ^[1-9][0-9]*$ ]]; then _cpus=$(( (_q + _p - 1) / _p )); (( _cpus < 1 )) && _cpus=1; export OMP_THREAD_LIMIT=${OMP_THREAD_LIMIT:-$_cpus} PYTEST_XDIST_AUTO_NUM_WORKERS=${PYTEST_XDIST_AUTO_NUM_WORKERS:-$_cpus} CARGO_BUILD_JOBS=${CARGO_BUILD_JOBS:-$_cpus} CMAKE_BUILD_PARALLEL_LEVEL=${CMAKE_BUILD_PARALLEL_LEVEL:-$_cpus} GOMAXPROCS=${GOMAXPROCS:-$_cpus}; fi
export PATH=/opt/runtime/python-3.12/bin:"$PATH"
export LD_LIBRARY_PATH=/opt/runtime/python-3.12/lib:"${LD_LIBRARY_PATH:-}"
export PRE_COMMIT_HOME=/opt/eco-cache/pre-commit-3.12
export PATH=/opt/ecosystems/uv-0.6.14/bin:"$PATH"
export UV_CACHE_DIR=/opt/eco-cache/uv UV_PYTHON_DOWNLOADS=never UV_VENV_CLEAR=1
(cd -- backend && python -c 'import pathlib,subprocess,sys
try:
 import tomllib
except ImportError:
 sys.exit(0)
p=pathlib.Path("pyproject.toml")
if not p.is_file(): sys.exit(0)
d=tomllib.loads(p.read_text(errors="replace"))
reqs=list((d.get("build-system") or {}).get("requires") or [])
proj=d.get("project") or {}
reqs+=list(proj.get("dependencies") or [])
for v in (proj.get("optional-dependencies") or {}).values():
 if isinstance(v,list): reqs+=[x for x in v if isinstance(x,str)]
for v in (d.get("dependency-groups") or {}).values():
 if isinstance(v,list): reqs+=[x for x in v if isinstance(x,str)]
clean=[r.strip() for r in reqs if isinstance(r,str) and r.strip() and "git+" not in r and "@ file:" not in r]
if clean:
 subprocess.run([sys.executable,"-m","pip","download","-d","/opt/wheels",*clean],check=False)
' || true)
)
(
export CI=true
_q=""; _p=""; if [[ -r /sys/fs/cgroup/cpu.max ]]; then read -r _q _p </sys/fs/cgroup/cpu.max || true; elif [[ -r /sys/fs/cgroup/cpu/cpu.cfs_quota_us && -r /sys/fs/cgroup/cpu/cpu.cfs_period_us ]]; then read -r _q </sys/fs/cgroup/cpu/cpu.cfs_quota_us || true; read -r _p </sys/fs/cgroup/cpu/cpu.cfs_period_us || true; fi; if [[ "$_q" =~ ^[1-9][0-9]*$ && "$_p" =~ ^[1-9][0-9]*$ ]]; then _cpus=$(( (_q + _p - 1) / _p )); (( _cpus < 1 )) && _cpus=1; export OMP_THREAD_LIMIT=${OMP_THREAD_LIMIT:-$_cpus} PYTEST_XDIST_AUTO_NUM_WORKERS=${PYTEST_XDIST_AUTO_NUM_WORKERS:-$_cpus} CARGO_BUILD_JOBS=${CARGO_BUILD_JOBS:-$_cpus} CMAKE_BUILD_PARALLEL_LEVEL=${CMAKE_BUILD_PARALLEL_LEVEL:-$_cpus} GOMAXPROCS=${GOMAXPROCS:-$_cpus}; fi
export PATH=/opt/runtime/python-3.12/bin:"$PATH"
export LD_LIBRARY_PATH=/opt/runtime/python-3.12/lib:"${LD_LIBRARY_PATH:-}"
export PRE_COMMIT_HOME=/opt/eco-cache/pre-commit-3.12
export PATH=/opt/ecosystems/uv-0.6.14/bin:"$PATH"
export UV_CACHE_DIR=/opt/eco-cache/uv UV_PYTHON_DOWNLOADS=never UV_VENV_CLEAR=1
(cd -- integrations/autogen && python -c 'import pathlib,subprocess,sys
try:
 import tomllib
except ImportError:
 sys.exit(0)
p=pathlib.Path("pyproject.toml")
if not p.is_file(): sys.exit(0)
d=tomllib.loads(p.read_text(errors="replace"))
reqs=list((d.get("build-system") or {}).get("requires") or [])
proj=d.get("project") or {}
reqs+=list(proj.get("dependencies") or [])
for v in (proj.get("optional-dependencies") or {}).values():
 if isinstance(v,list): reqs+=[x for x in v if isinstance(x,str)]
for v in (d.get("dependency-groups") or {}).values():
 if isinstance(v,list): reqs+=[x for x in v if isinstance(x,str)]
clean=[r.strip() for r in reqs if isinstance(r,str) and r.strip() and "git+" not in r and "@ file:" not in r]
if clean:
 subprocess.run([sys.executable,"-m","pip","download","-d","/opt/wheels",*clean],check=False)
' || true)
)
(
export CI=true
_q=""; _p=""; if [[ -r /sys/fs/cgroup/cpu.max ]]; then read -r _q _p </sys/fs/cgroup/cpu.max || true; elif [[ -r /sys/fs/cgroup/cpu/cpu.cfs_quota_us && -r /sys/fs/cgroup/cpu/cpu.cfs_period_us ]]; then read -r _q </sys/fs/cgroup/cpu/cpu.cfs_quota_us || true; read -r _p </sys/fs/cgroup/cpu/cpu.cfs_period_us || true; fi; if [[ "$_q" =~ ^[1-9][0-9]*$ && "$_p" =~ ^[1-9][0-9]*$ ]]; then _cpus=$(( (_q + _p - 1) / _p )); (( _cpus < 1 )) && _cpus=1; export OMP_THREAD_LIMIT=${OMP_THREAD_LIMIT:-$_cpus} PYTEST_XDIST_AUTO_NUM_WORKERS=${PYTEST_XDIST_AUTO_NUM_WORKERS:-$_cpus} CARGO_BUILD_JOBS=${CARGO_BUILD_JOBS:-$_cpus} CMAKE_BUILD_PARALLEL_LEVEL=${CMAKE_BUILD_PARALLEL_LEVEL:-$_cpus} GOMAXPROCS=${GOMAXPROCS:-$_cpus}; fi
export PATH=/opt/runtime/python-3.12/bin:"$PATH"
export LD_LIBRARY_PATH=/opt/runtime/python-3.12/lib:"${LD_LIBRARY_PATH:-}"
export PRE_COMMIT_HOME=/opt/eco-cache/pre-commit-3.12
export PATH=/opt/ecosystems/uv-0.6.14/bin:"$PATH"
export UV_CACHE_DIR=/opt/eco-cache/uv UV_PYTHON_DOWNLOADS=never UV_VENV_CLEAR=1
(cd -- integrations/pydantic-ai && python -c 'import pathlib,subprocess,sys
try:
 import tomllib
except ImportError:
 sys.exit(0)
p=pathlib.Path("pyproject.toml")
if not p.is_file(): sys.exit(0)
d=tomllib.loads(p.read_text(errors="replace"))
reqs=list((d.get("build-system") or {}).get("requires") or [])
proj=d.get("project") or {}
reqs+=list(proj.get("dependencies") or [])
for v in (proj.get("optional-dependencies") or {}).values():
 if isinstance(v,list): reqs+=[x for x in v if isinstance(x,str)]
for v in (d.get("dependency-groups") or {}).values():
 if isinstance(v,list): reqs+=[x for x in v if isinstance(x,str)]
clean=[r.strip() for r in reqs if isinstance(r,str) and r.strip() and "git+" not in r and "@ file:" not in r]
if clean:
 subprocess.run([sys.executable,"-m","pip","download","-d","/opt/wheels",*clean],check=False)
' || true)
)
(
export CI=true
_q=""; _p=""; if [[ -r /sys/fs/cgroup/cpu.max ]]; then read -r _q _p </sys/fs/cgroup/cpu.max || true; elif [[ -r /sys/fs/cgroup/cpu/cpu.cfs_quota_us && -r /sys/fs/cgroup/cpu/cpu.cfs_period_us ]]; then read -r _q </sys/fs/cgroup/cpu/cpu.cfs_quota_us || true; read -r _p </sys/fs/cgroup/cpu/cpu.cfs_period_us || true; fi; if [[ "$_q" =~ ^[1-9][0-9]*$ && "$_p" =~ ^[1-9][0-9]*$ ]]; then _cpus=$(( (_q + _p - 1) / _p )); (( _cpus < 1 )) && _cpus=1; export OMP_THREAD_LIMIT=${OMP_THREAD_LIMIT:-$_cpus} PYTEST_XDIST_AUTO_NUM_WORKERS=${PYTEST_XDIST_AUTO_NUM_WORKERS:-$_cpus} CARGO_BUILD_JOBS=${CARGO_BUILD_JOBS:-$_cpus} CMAKE_BUILD_PARALLEL_LEVEL=${CMAKE_BUILD_PARALLEL_LEVEL:-$_cpus} GOMAXPROCS=${GOMAXPROCS:-$_cpus}; fi
export PATH=/opt/runtime/python-3.12/bin:"$PATH"
export LD_LIBRARY_PATH=/opt/runtime/python-3.12/lib:"${LD_LIBRARY_PATH:-}"
export PRE_COMMIT_HOME=/opt/eco-cache/pre-commit-3.12
export PATH=/opt/ecosystems/uv-0.6.14/bin:"$PATH"
export UV_CACHE_DIR=/opt/eco-cache/uv UV_PYTHON_DOWNLOADS=never UV_VENV_CLEAR=1
(cd -- sdk/python && python -c 'import pathlib,subprocess,sys
try:
 import tomllib
except ImportError:
 sys.exit(0)
p=pathlib.Path("pyproject.toml")
if not p.is_file(): sys.exit(0)
d=tomllib.loads(p.read_text(errors="replace"))
reqs=list((d.get("build-system") or {}).get("requires") or [])
proj=d.get("project") or {}
reqs+=list(proj.get("dependencies") or [])
for v in (proj.get("optional-dependencies") or {}).values():
 if isinstance(v,list): reqs+=[x for x in v if isinstance(x,str)]
for v in (d.get("dependency-groups") or {}).values():
 if isinstance(v,list): reqs+=[x for x in v if isinstance(x,str)]
clean=[r.strip() for r in reqs if isinstance(r,str) and r.strip() and "git+" not in r and "@ file:" not in r]
if clean:
 subprocess.run([sys.executable,"-m","pip","download","-d","/opt/wheels",*clean],check=False)
' || true)
)
(
export CI=true
_q=""; _p=""; if [[ -r /sys/fs/cgroup/cpu.max ]]; then read -r _q _p </sys/fs/cgroup/cpu.max || true; elif [[ -r /sys/fs/cgroup/cpu/cpu.cfs_quota_us && -r /sys/fs/cgroup/cpu/cpu.cfs_period_us ]]; then read -r _q </sys/fs/cgroup/cpu/cpu.cfs_quota_us || true; read -r _p </sys/fs/cgroup/cpu/cpu.cfs_period_us || true; fi; if [[ "$_q" =~ ^[1-9][0-9]*$ && "$_p" =~ ^[1-9][0-9]*$ ]]; then _cpus=$(( (_q + _p - 1) / _p )); (( _cpus < 1 )) && _cpus=1; export OMP_THREAD_LIMIT=${OMP_THREAD_LIMIT:-$_cpus} PYTEST_XDIST_AUTO_NUM_WORKERS=${PYTEST_XDIST_AUTO_NUM_WORKERS:-$_cpus} CARGO_BUILD_JOBS=${CARGO_BUILD_JOBS:-$_cpus} CMAKE_BUILD_PARALLEL_LEVEL=${CMAKE_BUILD_PARALLEL_LEVEL:-$_cpus} GOMAXPROCS=${GOMAXPROCS:-$_cpus}; fi
export PATH=/opt/runtime/python-3.12/bin:"$PATH"
export LD_LIBRARY_PATH=/opt/runtime/python-3.12/lib:"${LD_LIBRARY_PATH:-}"
export PRE_COMMIT_HOME=/opt/eco-cache/pre-commit-3.12
export PATH=/opt/ecosystems/uv-0.6.14/bin:"$PATH"
export UV_CACHE_DIR=/opt/eco-cache/uv UV_PYTHON_DOWNLOADS=never UV_VENV_CLEAR=1
(cd -- backend && uv sync --all-extras)
)
(
export CI=true
_q=""; _p=""; if [[ -r /sys/fs/cgroup/cpu.max ]]; then read -r _q _p </sys/fs/cgroup/cpu.max || true; elif [[ -r /sys/fs/cgroup/cpu/cpu.cfs_quota_us && -r /sys/fs/cgroup/cpu/cpu.cfs_period_us ]]; then read -r _q </sys/fs/cgroup/cpu/cpu.cfs_quota_us || true; read -r _p </sys/fs/cgroup/cpu/cpu.cfs_period_us || true; fi; if [[ "$_q" =~ ^[1-9][0-9]*$ && "$_p" =~ ^[1-9][0-9]*$ ]]; then _cpus=$(( (_q + _p - 1) / _p )); (( _cpus < 1 )) && _cpus=1; export OMP_THREAD_LIMIT=${OMP_THREAD_LIMIT:-$_cpus} PYTEST_XDIST_AUTO_NUM_WORKERS=${PYTEST_XDIST_AUTO_NUM_WORKERS:-$_cpus} CARGO_BUILD_JOBS=${CARGO_BUILD_JOBS:-$_cpus} CMAKE_BUILD_PARALLEL_LEVEL=${CMAKE_BUILD_PARALLEL_LEVEL:-$_cpus} GOMAXPROCS=${GOMAXPROCS:-$_cpus}; fi
export PATH=/opt/runtime/node-22/bin:"$PATH"
export npm_package_config_node_gyp_nodedir=/opt/runtime/node-22
export npm_config_cache=/opt/npm-cache
if [[ -f /opt/harbor-cgroup-cpus.cjs ]]; then export NODE_OPTIONS="${NODE_OPTIONS:+$NODE_OPTIONS }--require /opt/harbor-cgroup-cpus.cjs"; fi
(cd -- frontend && npm ci --ignore-scripts --no-audit --no-fund)
)
(
export CI=true
_q=""; _p=""; if [[ -r /sys/fs/cgroup/cpu.max ]]; then read -r _q _p </sys/fs/cgroup/cpu.max || true; elif [[ -r /sys/fs/cgroup/cpu/cpu.cfs_quota_us && -r /sys/fs/cgroup/cpu/cpu.cfs_period_us ]]; then read -r _q </sys/fs/cgroup/cpu/cpu.cfs_quota_us || true; read -r _p </sys/fs/cgroup/cpu/cpu.cfs_period_us || true; fi; if [[ "$_q" =~ ^[1-9][0-9]*$ && "$_p" =~ ^[1-9][0-9]*$ ]]; then _cpus=$(( (_q + _p - 1) / _p )); (( _cpus < 1 )) && _cpus=1; export OMP_THREAD_LIMIT=${OMP_THREAD_LIMIT:-$_cpus} PYTEST_XDIST_AUTO_NUM_WORKERS=${PYTEST_XDIST_AUTO_NUM_WORKERS:-$_cpus} CARGO_BUILD_JOBS=${CARGO_BUILD_JOBS:-$_cpus} CMAKE_BUILD_PARALLEL_LEVEL=${CMAKE_BUILD_PARALLEL_LEVEL:-$_cpus} GOMAXPROCS=${GOMAXPROCS:-$_cpus}; fi
export PATH=/opt/runtime/node-22/bin:"$PATH"
export npm_package_config_node_gyp_nodedir=/opt/runtime/node-22
export npm_config_cache=/opt/npm-cache
if [[ -f /opt/harbor-cgroup-cpus.cjs ]]; then export NODE_OPTIONS="${NODE_OPTIONS:+$NODE_OPTIONS }--require /opt/harbor-cgroup-cpus.cjs"; fi
(cd -- sdk/typescript && npm ci --ignore-scripts --no-audit --no-fund)
)
(
export CI=true
_q=""; _p=""; if [[ -r /sys/fs/cgroup/cpu.max ]]; then read -r _q _p </sys/fs/cgroup/cpu.max || true; elif [[ -r /sys/fs/cgroup/cpu/cpu.cfs_quota_us && -r /sys/fs/cgroup/cpu/cpu.cfs_period_us ]]; then read -r _q </sys/fs/cgroup/cpu/cpu.cfs_quota_us || true; read -r _p </sys/fs/cgroup/cpu/cpu.cfs_period_us || true; fi; if [[ "$_q" =~ ^[1-9][0-9]*$ && "$_p" =~ ^[1-9][0-9]*$ ]]; then _cpus=$(( (_q + _p - 1) / _p )); (( _cpus < 1 )) && _cpus=1; export OMP_THREAD_LIMIT=${OMP_THREAD_LIMIT:-$_cpus} PYTEST_XDIST_AUTO_NUM_WORKERS=${PYTEST_XDIST_AUTO_NUM_WORKERS:-$_cpus} CARGO_BUILD_JOBS=${CARGO_BUILD_JOBS:-$_cpus} CMAKE_BUILD_PARALLEL_LEVEL=${CMAKE_BUILD_PARALLEL_LEVEL:-$_cpus} GOMAXPROCS=${GOMAXPROCS:-$_cpus}; fi
export PATH=/opt/runtime/node-22/bin:"$PATH"
export npm_package_config_node_gyp_nodedir=/opt/runtime/node-22
export npm_config_cache=/opt/npm-cache
if [[ -f /opt/harbor-cgroup-cpus.cjs ]]; then export NODE_OPTIONS="${NODE_OPTIONS:+$NODE_OPTIONS }--require /opt/harbor-cgroup-cpus.cjs"; fi
(cd sdk/typescript && npm ci --ignore-scripts --no-audit --no-fund)
)
