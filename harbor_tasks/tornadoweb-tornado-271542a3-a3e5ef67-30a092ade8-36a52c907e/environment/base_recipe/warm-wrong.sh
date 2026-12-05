#!/bin/bash
set -eu
export npm_config_fetch_retries=5 npm_config_fetch_retry_maxtimeout=30000 PIP_RETRIES=5 CARGO_NET_RETRY=5 PIP_INDEX_URL=https://pypi.tuna.tsinghua.edu.cn/simple UV_INDEX_URL=https://pypi.tuna.tsinghua.edu.cn/simple PIP_EXTRA_INDEX_URL=https://mirrors.aliyun.com/pypi/simple/ UV_EXTRA_INDEX_URL=https://mirrors.aliyun.com/pypi/simple/ PIP_DEFAULT_TIMEOUT=180 UV_HTTP_TIMEOUT=180
(
export CI=true
_q=""; _p=""; if [[ -r /sys/fs/cgroup/cpu.max ]]; then read -r _q _p </sys/fs/cgroup/cpu.max || true; elif [[ -r /sys/fs/cgroup/cpu/cpu.cfs_quota_us && -r /sys/fs/cgroup/cpu/cpu.cfs_period_us ]]; then read -r _q </sys/fs/cgroup/cpu/cpu.cfs_quota_us || true; read -r _p </sys/fs/cgroup/cpu/cpu.cfs_period_us || true; fi; if [[ "$_q" =~ ^[1-9][0-9]*$ && "$_p" =~ ^[1-9][0-9]*$ ]]; then _cpus=$(( (_q + _p - 1) / _p )); (( _cpus < 1 )) && _cpus=1; export OMP_THREAD_LIMIT=${OMP_THREAD_LIMIT:-$_cpus} PYTEST_XDIST_AUTO_NUM_WORKERS=${PYTEST_XDIST_AUTO_NUM_WORKERS:-$_cpus} CARGO_BUILD_JOBS=${CARGO_BUILD_JOBS:-$_cpus} CMAKE_BUILD_PARALLEL_LEVEL=${CMAKE_BUILD_PARALLEL_LEVEL:-$_cpus} GOMAXPROCS=${GOMAXPROCS:-$_cpus}; fi
export PATH=/opt/runtime/python-3.13/bin:"$PATH"
export LD_LIBRARY_PATH=/opt/runtime/python-3.13/lib:"${LD_LIBRARY_PATH:-}"
export PRE_COMMIT_HOME=/opt/eco-cache/pre-commit-3.13
(cd -- . && python -c 'import pathlib,subprocess,sys
try:
 import tomllib
except ImportError:
 sys.exit(0)
p=pathlib.Path("pyproject.toml")
if not p.is_file(): sys.exit(0)
d=tomllib.loads(p.read_text(errors="replace"))
build=list((d.get("build-system") or {}).get("requires") or [])
reqs=[]
proj=d.get("project") or {}
reqs+=list(proj.get("dependencies") or [])
for v in (proj.get("optional-dependencies") or {}).values():
 if isinstance(v,list): reqs+=[x for x in v if isinstance(x,str)]
for v in (d.get("dependency-groups") or {}).values():
 if isinstance(v,list): reqs+=[x for x in v if isinstance(x,str)]
ok=lambda r: isinstance(r,str) and r.strip() and "git+" not in r and "@ file:" not in r
dl=lambda items: subprocess.run([sys.executable,"-m","pip","download","-d","/opt/wheels",*items],check=False).returncode==0
for group in ([r.strip() for r in build if ok(r)], [r.strip() for r in reqs if ok(r)]):
 if group and not dl(group):
  [dl([r]) for r in group]
' || true)
)
(
export CI=true
_q=""; _p=""; if [[ -r /sys/fs/cgroup/cpu.max ]]; then read -r _q _p </sys/fs/cgroup/cpu.max || true; elif [[ -r /sys/fs/cgroup/cpu/cpu.cfs_quota_us && -r /sys/fs/cgroup/cpu/cpu.cfs_period_us ]]; then read -r _q </sys/fs/cgroup/cpu/cpu.cfs_quota_us || true; read -r _p </sys/fs/cgroup/cpu/cpu.cfs_period_us || true; fi; if [[ "$_q" =~ ^[1-9][0-9]*$ && "$_p" =~ ^[1-9][0-9]*$ ]]; then _cpus=$(( (_q + _p - 1) / _p )); (( _cpus < 1 )) && _cpus=1; export OMP_THREAD_LIMIT=${OMP_THREAD_LIMIT:-$_cpus} PYTEST_XDIST_AUTO_NUM_WORKERS=${PYTEST_XDIST_AUTO_NUM_WORKERS:-$_cpus} CARGO_BUILD_JOBS=${CARGO_BUILD_JOBS:-$_cpus} CMAKE_BUILD_PARALLEL_LEVEL=${CMAKE_BUILD_PARALLEL_LEVEL:-$_cpus} GOMAXPROCS=${GOMAXPROCS:-$_cpus}; fi
export PATH=/opt/runtime/python-3.13/bin:"$PATH"
export LD_LIBRARY_PATH=/opt/runtime/python-3.13/lib:"${LD_LIBRARY_PATH:-}"
export PRE_COMMIT_HOME=/opt/eco-cache/pre-commit-3.13
(python -m pip download -d /opt/wheels -r demos/blog/requirements.txt || python -m pip wheel -w /opt/wheels -r demos/blog/requirements.txt || python -c 'import pathlib,subprocess,sys
for raw in pathlib.Path('demos/blog/requirements.txt').read_text(errors="replace").splitlines():
 line=raw.split("#",1)[0].strip()
 if line and not line.startswith(("-","git+","http:","https:")):
  subprocess.run([sys.executable,"-m","pip","download","-d","/opt/wheels",line],check=False)
' || true)
)
(
export CI=true
_q=""; _p=""; if [[ -r /sys/fs/cgroup/cpu.max ]]; then read -r _q _p </sys/fs/cgroup/cpu.max || true; elif [[ -r /sys/fs/cgroup/cpu/cpu.cfs_quota_us && -r /sys/fs/cgroup/cpu/cpu.cfs_period_us ]]; then read -r _q </sys/fs/cgroup/cpu/cpu.cfs_quota_us || true; read -r _p </sys/fs/cgroup/cpu/cpu.cfs_period_us || true; fi; if [[ "$_q" =~ ^[1-9][0-9]*$ && "$_p" =~ ^[1-9][0-9]*$ ]]; then _cpus=$(( (_q + _p - 1) / _p )); (( _cpus < 1 )) && _cpus=1; export OMP_THREAD_LIMIT=${OMP_THREAD_LIMIT:-$_cpus} PYTEST_XDIST_AUTO_NUM_WORKERS=${PYTEST_XDIST_AUTO_NUM_WORKERS:-$_cpus} CARGO_BUILD_JOBS=${CARGO_BUILD_JOBS:-$_cpus} CMAKE_BUILD_PARALLEL_LEVEL=${CMAKE_BUILD_PARALLEL_LEVEL:-$_cpus} GOMAXPROCS=${GOMAXPROCS:-$_cpus}; fi
export PATH=/opt/runtime/python-3.13/bin:"$PATH"
export LD_LIBRARY_PATH=/opt/runtime/python-3.13/lib:"${LD_LIBRARY_PATH:-}"
export PRE_COMMIT_HOME=/opt/eco-cache/pre-commit-3.13
(python -m pip download -d /opt/wheels -r maint/fuzz/requirements.txt || python -m pip wheel -w /opt/wheels -r maint/fuzz/requirements.txt || python -c 'import pathlib,subprocess,sys
for raw in pathlib.Path('maint/fuzz/requirements.txt').read_text(errors="replace").splitlines():
 line=raw.split("#",1)[0].strip()
 if line and not line.startswith(("-","git+","http:","https:")):
  subprocess.run([sys.executable,"-m","pip","download","-d","/opt/wheels",line],check=False)
' || true)
)
(
export CI=true
_q=""; _p=""; if [[ -r /sys/fs/cgroup/cpu.max ]]; then read -r _q _p </sys/fs/cgroup/cpu.max || true; elif [[ -r /sys/fs/cgroup/cpu/cpu.cfs_quota_us && -r /sys/fs/cgroup/cpu/cpu.cfs_period_us ]]; then read -r _q </sys/fs/cgroup/cpu/cpu.cfs_quota_us || true; read -r _p </sys/fs/cgroup/cpu/cpu.cfs_period_us || true; fi; if [[ "$_q" =~ ^[1-9][0-9]*$ && "$_p" =~ ^[1-9][0-9]*$ ]]; then _cpus=$(( (_q + _p - 1) / _p )); (( _cpus < 1 )) && _cpus=1; export OMP_THREAD_LIMIT=${OMP_THREAD_LIMIT:-$_cpus} PYTEST_XDIST_AUTO_NUM_WORKERS=${PYTEST_XDIST_AUTO_NUM_WORKERS:-$_cpus} CARGO_BUILD_JOBS=${CARGO_BUILD_JOBS:-$_cpus} CMAKE_BUILD_PARALLEL_LEVEL=${CMAKE_BUILD_PARALLEL_LEVEL:-$_cpus} GOMAXPROCS=${GOMAXPROCS:-$_cpus}; fi
export PATH=/opt/runtime/python-3.13/bin:"$PATH"
export LD_LIBRARY_PATH=/opt/runtime/python-3.13/lib:"${LD_LIBRARY_PATH:-}"
export PRE_COMMIT_HOME=/opt/eco-cache/pre-commit-3.13
(python -m pip download -d /opt/wheels -r requirements.txt || python -m pip wheel -w /opt/wheels -r requirements.txt || python -c 'import pathlib,subprocess,sys
for raw in pathlib.Path('requirements.txt').read_text(errors="replace").splitlines():
 line=raw.split("#",1)[0].strip()
 if line and not line.startswith(("-","git+","http:","https:")):
  subprocess.run([sys.executable,"-m","pip","download","-d","/opt/wheels",line],check=False)
' || true)
)
(
export CI=true
_q=""; _p=""; if [[ -r /sys/fs/cgroup/cpu.max ]]; then read -r _q _p </sys/fs/cgroup/cpu.max || true; elif [[ -r /sys/fs/cgroup/cpu/cpu.cfs_quota_us && -r /sys/fs/cgroup/cpu/cpu.cfs_period_us ]]; then read -r _q </sys/fs/cgroup/cpu/cpu.cfs_quota_us || true; read -r _p </sys/fs/cgroup/cpu/cpu.cfs_period_us || true; fi; if [[ "$_q" =~ ^[1-9][0-9]*$ && "$_p" =~ ^[1-9][0-9]*$ ]]; then _cpus=$(( (_q + _p - 1) / _p )); (( _cpus < 1 )) && _cpus=1; export OMP_THREAD_LIMIT=${OMP_THREAD_LIMIT:-$_cpus} PYTEST_XDIST_AUTO_NUM_WORKERS=${PYTEST_XDIST_AUTO_NUM_WORKERS:-$_cpus} CARGO_BUILD_JOBS=${CARGO_BUILD_JOBS:-$_cpus} CMAKE_BUILD_PARALLEL_LEVEL=${CMAKE_BUILD_PARALLEL_LEVEL:-$_cpus} GOMAXPROCS=${GOMAXPROCS:-$_cpus}; fi
export PATH=/opt/runtime/python-3.13/bin:"$PATH"
export LD_LIBRARY_PATH=/opt/runtime/python-3.13/lib:"${LD_LIBRARY_PATH:-}"
export PRE_COMMIT_HOME=/opt/eco-cache/pre-commit-3.13
(cd . && python -m pip wheel -w /opt/wheels -r maint/fuzz/requirements.txt)
)
(
export CI=true
_q=""; _p=""; if [[ -r /sys/fs/cgroup/cpu.max ]]; then read -r _q _p </sys/fs/cgroup/cpu.max || true; elif [[ -r /sys/fs/cgroup/cpu/cpu.cfs_quota_us && -r /sys/fs/cgroup/cpu/cpu.cfs_period_us ]]; then read -r _q </sys/fs/cgroup/cpu/cpu.cfs_quota_us || true; read -r _p </sys/fs/cgroup/cpu/cpu.cfs_period_us || true; fi; if [[ "$_q" =~ ^[1-9][0-9]*$ && "$_p" =~ ^[1-9][0-9]*$ ]]; then _cpus=$(( (_q + _p - 1) / _p )); (( _cpus < 1 )) && _cpus=1; export OMP_THREAD_LIMIT=${OMP_THREAD_LIMIT:-$_cpus} PYTEST_XDIST_AUTO_NUM_WORKERS=${PYTEST_XDIST_AUTO_NUM_WORKERS:-$_cpus} CARGO_BUILD_JOBS=${CARGO_BUILD_JOBS:-$_cpus} CMAKE_BUILD_PARALLEL_LEVEL=${CMAKE_BUILD_PARALLEL_LEVEL:-$_cpus} GOMAXPROCS=${GOMAXPROCS:-$_cpus}; fi
export PATH=/opt/runtime/python-3.13/bin:"$PATH"
export LD_LIBRARY_PATH=/opt/runtime/python-3.13/lib:"${LD_LIBRARY_PATH:-}"
export PRE_COMMIT_HOME=/opt/eco-cache/pre-commit-3.13
python -m pip wheel -w /opt/wheels tox
)
