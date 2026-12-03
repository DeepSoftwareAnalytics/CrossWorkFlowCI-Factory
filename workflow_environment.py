"""Build frozen toolchain images and generate verifiers from an execution plan."""
import hashlib
import json
from pathlib import Path
import re
import shlex
import subprocess

import harbor_php
import harbor_services
from workflow_plan import Unsupported, step_shell
from harbor_dependencies import directories
import harbor_ecosystems


def _ver_tuple(version: str) -> tuple[int, ...]:
    nums = [int(p) for p in re.findall(r"\d+", version)[:3]]
    return tuple(nums) if nums else (999,)


def image_spec(tool, version):
    vt = _ver_tuple(version)
    if tool=="node":
        distro = "buster" if vt < (14,) else "bullseye" if vt < (18,) else "bookworm"
        return f"node:{version}-{distro}","/usr/local"
    if tool=="python":
        if version.startswith("pypy"):
            return "pypy:"+version.removeprefix("pypy").lstrip("-")+"-bookworm","/opt/pypy"
        distro = "buster" if vt < (3, 7) else "bullseye" if vt < (3, 8) else "bookworm"
        return f"python:{version}-{distro}","/usr/local"
    if tool=="go":
        distro = "buster" if vt < (1, 16) else "bullseye" if vt < (1, 20) else "bookworm"
        return f"golang:{version}-{distro}","/usr/local/go"
    if tool=="java": return "maven:3.9-eclipse-temurin-"+version,"/opt/java/openjdk"
    if tool=="rust":
        distro = "buster" if vt < (1, 55) else "bullseye" if vt < (1, 70) else "bookworm"
        return f"rust:{version}-{distro}","/usr/local/cargo"
    if tool=="php":
        norm = "8.4" if version.startswith("8.5") else version
        return "php:"+norm+"-cli-bookworm","/usr/local"
    if tool=="system": return "debian:"+version,""
    raise Unsupported("unknown toolchain "+tool)


def runtime_env(job):
    result=[
        "export CI=true",
        '_q=""; _p=""; '
        'if [[ -r /sys/fs/cgroup/cpu.max ]]; then read -r _q _p </sys/fs/cgroup/cpu.max || true; '
        'elif [[ -r /sys/fs/cgroup/cpu/cpu.cfs_quota_us && -r /sys/fs/cgroup/cpu/cpu.cfs_period_us ]]; then '
        'read -r _q </sys/fs/cgroup/cpu/cpu.cfs_quota_us || true; read -r _p </sys/fs/cgroup/cpu/cpu.cfs_period_us || true; fi; '
        'if [[ "$_q" =~ ^[1-9][0-9]*$ && "$_p" =~ ^[1-9][0-9]*$ ]]; then _cpus=$(( (_q + _p - 1) / _p )); '
        '(( _cpus < 1 )) && _cpus=1; '
        'export OMP_THREAD_LIMIT=${OMP_THREAD_LIMIT:-$_cpus} '
        'PYTEST_XDIST_AUTO_NUM_WORKERS=${PYTEST_XDIST_AUTO_NUM_WORKERS:-$_cpus} '
        'CARGO_BUILD_JOBS=${CARGO_BUILD_JOBS:-$_cpus} '
        'CMAKE_BUILD_PARALLEL_LEVEL=${CMAKE_BUILD_PARALLEL_LEVEL:-$_cpus} '
        'GOMAXPROCS=${GOMAXPROCS:-$_cpus}; fi',
    ]
    context = {name for step in job["steps"] for name in step.get("runner_context",[])}
    if "GITHUB_WORKSPACE" in context:
        result.append('export GITHUB_WORKSPACE="$PWD"')
    if "RUNNER_TEMP" in context:
        result.append('export RUNNER_TEMP="$(mktemp -d)"')
    if "RUNNER_OS" in context:
        result.append('export RUNNER_OS=Linux')
    if "RUNNER_ARCH" in context:
        result.append('case "$(uname -m)" in x86_64) export RUNNER_ARCH=X64;; aarch64) export RUNNER_ARCH=ARM64;; *) exit 1;; esac')
    if "GITHUB_ENV" in context:
        result.append('export GITHUB_ENV="$(mktemp)"')
    if "GITHUB_PATH" in context:
        result.append('export GITHUB_PATH="$(mktemp)"')
    if "GITHUB_STEP_SUMMARY" in context:
        result.append('export GITHUB_STEP_SUMMARY="$(mktemp)"')
    for tool,version in job["tools"].items():
        if tool == "system":
            continue
        prefix="/opt/runtime/"+tool+"-"+version
        result.append('export PATH='+prefix+'/bin:"$PATH"')
        if tool=="python":
            result.extend(['export LD_LIBRARY_PATH='+prefix+'/lib:"${LD_LIBRARY_PATH:-}"',
                           'export PRE_COMMIT_HOME=/opt/eco-cache/pre-commit-' + version])
        if tool=="go": result.extend(["export GOROOT="+prefix,"export GOTOOLCHAIN=local", "export GOMODCACHE=/opt/go-mod"])
        if tool=="node":
            result.extend(["export npm_package_config_node_gyp_nodedir="+prefix,
                           "export npm_config_cache=/opt/npm-cache",
                           'if [[ -f /opt/harbor-cgroup-cpus.cjs ]]; then export NODE_OPTIONS="${NODE_OPTIONS:+$NODE_OPTIONS }--require /opt/harbor-cgroup-cpus.cjs"; fi'])

        if tool=="java":
            result.append("export JAVA_HOME="+prefix)
            if job.get("maven_version"):
                result.append('export PATH=/opt/maven-'+job["maven_version"]+'/bin:"$PATH"')
    result.extend(harbor_ecosystems.exports(job))
    result.extend(harbor_php.runtime_lines(job))
    return "\n".join(result)


def warm_commands(step):
    """Only fetch declaratively identifiable dependencies. Run historical scripts offline."""
    work=shlex.quote(step["workdir"])
    result=[]
    for raw_line in step["command"].splitlines():
        for part in raw_line.split("&&"):
            line=part.strip()
            # Unrecognised/local install commands will execute only in offline controls.
            if re.fullmatch(r"npm ci(?: (?:--no-audit|--no-fund|--prefer-offline|--no-progress|--silent))*",line):
                result.append("(cd "+work+" && npm ci --ignore-scripts --no-audit --no-fund)")
            elif re.match(r"(?:[\w./-]*python[\w.-]* -m |[\w./-]+/)?pip(?:3)? install\b", line):
                for req_m in re.finditer(r"(?:^|\s)-r\s+([\w./-]+)", line):
                    name = req_m.group(1)
                    if ".." not in Path(name).parts and not name.startswith("/"):
                        result.append("(cd "+work+" && python -m pip wheel -w /opt/wheels -r "+shlex.quote(name)+")")
                for local_m in re.finditer(r"(?:^|\s)(?:-e\s+)?((?:\./[\w./-]+|\.)(?:\[[a-zA-Z0-9_,.-]+\])?)(?:\s|$)", line):
                    spec = local_m.group(1)
                    base_path = spec.split("[", 1)[0]
                    if ".." in Path(base_path).parts:
                        continue
                    result.append("(cd "+work+" && python -m pip wheel -w /opt/wheels setuptools wheel hatchling flit-core poetry-core "
                                  "&& (python -m pip download -d /opt/wheels "+shlex.quote(spec)+" || "
                                  "python -m pip wheel -w /opt/wheels "+shlex.quote(spec)+" || true))")
            elif re.match(r"go (?:mod download|test|build|vet)(?: |$)",line):
                result.append("(cd "+work+" && go mod download)")
            elif re.fullmatch(r"mvn(?:[ \t]+[a-zA-Z0-9_./:=+-]+)+",line):
                args = line.split()
                pom = next((args[i+1] for i in range(len(args)-1) if args[i] in ("--file","-f")), "pom.xml")
                if not Path(pom).is_absolute() and ".." not in Path(pom).parts:
                    result.append("(cd "+work+" && mvn -B -DskipTests -f "+shlex.quote(pom)+" dependency:go-offline)")
            elif re.match(r"(?:\./mvnw)(?: |$)",line):
                result.append("(cd "+work+" && ./mvnw -B -DskipTests dependency:go-offline)")
    return list(dict.fromkeys(result))


def warm_script(plan, inputs):
    extra_env = ""
    if any("node" in job["tools"] or "pnpm" in job.get("ecosystems", {}) for job in plan):
        extra_env += " npm_config_registry=https://registry.npmmirror.com npm_config_ignore_scripts=true"
    if any("go" in job["tools"] for job in plan):
        extra_env += " GOPROXY=https://goproxy.cn,https://proxy.golang.org,direct"
    if any("python" in job["tools"] or "uv" in job.get("ecosystems", {}) for job in plan):
        extra_env += (" PIP_INDEX_URL=https://pypi.tuna.tsinghua.edu.cn/simple"
                      " PIP_EXTRA_INDEX_URL=https://mirrors.aliyun.com/pypi/simple/"
                      " PIP_DEFAULT_TIMEOUT=180"
                      " UV_INDEX_URL=https://pypi.tuna.tsinghua.edu.cn/simple"
                      " UV_EXTRA_INDEX_URL=https://mirrors.aliyun.com/pypi/simple/"
                      " UV_HTTP_TIMEOUT=180")
    lines = ["#!/bin/bash", "set -eu",
             "export npm_config_fetch_retries=5 npm_config_fetch_retry_maxtimeout=30000 PIP_RETRIES=5 CARGO_NET_RETRY=5" + extra_env]
    has_java = any("java" in job["tools"] for job in plan)
    if has_java:
        lines.append(
            "mkdir -p /root/.m2 && cat >/root/.m2/settings.xml <<'EOF'\n"
            "<settings><mirrors><mirror><id>aliyunmaven</id><mirrorOf>central</mirrorOf>"
            "<name>aliyun</name><url>https://maven.aliyun.com/repository/public</url></mirror></mirrors></settings>\n"
            "EOF"
        )
    groups = set()
    for job in plan:
        commands = []
        if "node" in job["tools"]:
            for directory in directories(inputs, {"package-lock.json", "npm-shrinkwrap.json"}):
                commands.append("(cd -- " + shlex.quote(directory) + " && npm ci --ignore-scripts --no-audit --no-fund)")
        if "python" in job["tools"]:
            for directory in directories(inputs, {"pyproject.toml"}):
                py_extras = (
                    "python -c 'import pathlib,subprocess,sys\n"
                    "try:\n import tomllib\nexcept ImportError:\n sys.exit(0)\n"
                    "p=pathlib.Path(\"pyproject.toml\")\n"
                    "if not p.is_file(): sys.exit(0)\n"
                    "d=tomllib.loads(p.read_text(errors=\"replace\"))\n"
                    "reqs=list((d.get(\"build-system\") or {}).get(\"requires\") or [])\n"
                    "proj=d.get(\"project\") or {}\n"
                    "reqs+=list(proj.get(\"dependencies\") or [])\n"
                    "for v in (proj.get(\"optional-dependencies\") or {}).values():\n"
                    " if isinstance(v,list): reqs+=[x for x in v if isinstance(x,str)]\n"
                    "for v in (d.get(\"dependency-groups\") or {}).values():\n"
                    " if isinstance(v,list): reqs+=[x for x in v if isinstance(x,str)]\n"
                    "clean=[r.strip() for r in reqs if isinstance(r,str) and r.strip() and \"git+\" not in r and \"@ file:\" not in r]\n"
                    "if clean:\n"
                    " subprocess.run([sys.executable,\"-m\",\"pip\",\"download\",\"-d\",\"/opt/wheels\",*clean],check=False)\n"
                    "' || true"
                )
                commands.append("(cd -- " + shlex.quote(directory) + " && " + py_extras + ")")
            req_files = sorted(
                name for name in inputs.get("files", {})
                if name.endswith(".txt") and (
                    Path(name).name.startswith("requirements") or "requirements" in Path(name).parts
                )
            )
            for req_file in req_files:
                req_q = shlex.quote(req_file)
                req_fallback = (
                    f"(python -m pip download -d /opt/wheels -r {req_q} || "
                    f"python -m pip wheel -w /opt/wheels -r {req_q} || "
                    f"python -c 'import pathlib,subprocess,sys\n"
                    f"for raw in pathlib.Path({req_file!r}).read_text(errors=\"replace\").splitlines():\n"
                    f" line=raw.split(\"#\",1)[0].strip()\n"
                    f" if line and not line.startswith((\"-\",\"git+\",\"http:\",\"https:\")):\n"
                    f"  subprocess.run([sys.executable,\"-m\",\"pip\",\"download\",\"-d\",\"/opt/wheels\",line],check=False)\n"
                    f"' || true)"
                )
                commands.append(req_fallback)
        if "go" in job["tools"]:
            for step in job["steps"]:
                for module in step.get("go_installs", []):
                    folder = "/opt/frozen-go/" + job["tools"]["go"]
                    commands.append("mkdir -p "+folder+" && GOBIN="+folder+" go install "+shlex.quote(module))
            for directory in directories(inputs, {"go.mod"}):
                commands.append("(cd -- "+shlex.quote(directory)+" && go mod download all && go mod verify)")
        commands.extend(harbor_ecosystems.dependency_commands(job, inputs))
        if "php" in job["tools"]:
            for directory in directories(inputs, {"composer.lock"}):
                commands.append("(cd -- " + shlex.quote(directory) + " && composer install --download-only "
                                "--no-scripts --no-plugins --no-interaction --prefer-dist --no-progress)")
        for step in job["steps"]:
            if step["kind"] == "run":
                commands.extend(warm_commands(step))
        for command in dict.fromkeys(commands):
            # Go dependencies and npm archives are shared across compatible job variants.
            key = (tuple(sorted(job["tools"].items())), json.dumps(job.get("ecosystems", {}), sort_keys=True), command)
            if key not in groups:
                groups.add(key)
                lines.extend(["(", runtime_env(job), command, ")"])
    if has_java:
        lines.append("rm -f /root/.m2/settings.xml && find /root/.m2/repository -name '_remote.repositories' -delete 2>/dev/null || true")
    return "\n".join(lines) + "\n"


def preflight_script(plan):
    lines = ["#!/bin/bash", "set -euo pipefail", 'work=$(mktemp -d)', 'cd "$work"', "tar -xf -"]
    seen = set()
    for job in plan:
        if job.get("services"):
            key = ("services", json.dumps(job["services"], sort_keys=True))
            if key not in seen:
                seen.add(key)
                lines.extend(["(", *harbor_services.startup(job), ")"])
        for command in harbor_ecosystems.preflight_commands(job):
            key = (json.dumps(job["tools"], sort_keys=True), json.dumps(job.get("ecosystems", {}), sort_keys=True), command)
            if key not in seen:
                seen.add(key)
                lines.extend(["(", runtime_env(job), *harbor_ecosystems.exports(job, offline=True), command, ")"])
        for step in job["steps"]:
            if step["kind"] != "run":
                continue
            cmd = step["command"].strip()
            if "php" in job["tools"] and harbor_php.composer_preflight(cmd):
                key = (job["tools"]["php"], json.dumps(step["env"],sort_keys=True),step["workdir"],cmd)
                if key not in seen:
                    seen.add(key)
                    lines.extend(["(", 'isolated=$(mktemp -d)', '''trap 'rm -rf -- "$isolated"' EXIT''', 'cp -a . "$isolated/tree"', 'cd "$isolated/tree"',runtime_env(job),"export COMPOSER_DISABLE_NETWORK=1",step_shell(step),")"])
                continue
            if not re.fullmatch(r"npm ci(?: (?:--no-audit|--no-fund|--prefer-offline|--no-progress|--silent))*", cmd):
                continue
            key = (job["tools"].get("node"), json.dumps(step["env"], sort_keys=True), step["workdir"], cmd)
            if key not in seen:
                seen.add(key)
                lines.extend(["(",runtime_env(job),"export npm_config_offline=true",step_shell(step),")"])
    lines.append('echo "offline dependency preflight passed"')
    return "\n".join(lines) + "\n", bool(seen)


def node_header_cache(prefix):
    # Use this pinned npm's bundled node-gyp cache format and Node's exact version.
    # node-gyp can discover these headers even when npm stops forwarding legacy env flags.
    return (f'node_home={shlex.quote(prefix)} && '
            'node_version=$("$node_home/bin/node" -p process.versions.node) && '
            'cache="${XDG_CACHE_HOME:-$HOME/.cache}/node-gyp/$node_version" && '
            'test -f "$node_home/include/node/node.h" && mkdir -p "$cache" && '
            'ln -sfnT "$node_home/include" "$cache/include" && '
            '"$node_home/bin/node" -e \'const v=require(process.argv[1]).installVersion; '
            'if(!Number.isInteger(v))process.exit(1); console.log(v)\' '
            '"$node_home/lib/node_modules/npm/node_modules/node-gyp/package.json" > "$cache/installVersion"')


def make_inputs(plan, context, base, log, inventories=None):
    runtimes=sorted({(tool,ver) for job in plan for tool,ver in job["tools"].items()})
    stages=[];copies=[];pins={}
    stage_helpers, copy_helpers = harbor_php.supporting_stages(plan, base, log, pins)
    stages.extend(stage_helpers)
    copies.extend(copy_helpers)
    service_stages, service_copies, service_pins = harbor_services.image_layers(plan, context, base, log)
    stages.extend(service_stages)
    copies.extend(service_copies)
    pins.update(service_pins)
    for i,(tool,ver) in enumerate(runtimes):
        ref,src=image_spec(tool,ver)
        if tool == "php":
            ref = harbor_php.php_image_ref(ver)
        pins[ref]=base(ref,log)
        if tool == "php":
            stages.extend(harbor_php.runtime_stages(f"runtime{i}",ver,pins[ref]))
        else:
            stages.append(f"FROM {pins[ref]} AS runtime{i}")
        if src:
            copies.append(f"COPY --from=runtime{i} {src}/ /opt/runtime/{tool}-{ver}/")
    maven_runtimes=sorted({(job["maven_version"],job["tools"]["java"])
                           for job in plan if job.get("maven_version")})
    for i,(version,jdk) in enumerate(maven_runtimes):
        ref=f"maven:{version}-eclipse-temurin-{jdk}"
        pins[ref]=base(ref,log)
        stages.append(f"FROM {pins[ref]} AS maven{i}")
        copies.append(f"COPY --from=maven{i} /usr/share/maven/ /opt/maven-{version}/")
    extra_stages, extra_copies, extra_pins = harbor_ecosystems.image_layers(plan, base, log)
    stages.extend(extra_stages)
    copies.extend(extra_copies)
    pins.update(extra_pins)
    cli_stages, cli_copies, cli_pins = harbor_ecosystems.frozen_cli_layers(plan, base, log)
    stages.extend(cli_stages)
    copies.extend(cli_copies)
    pins.update(cli_pins)
    families={tool for tool,_ in runtimes if tool != "system"}
    if len(families)>1 and not (families.issubset({"python","node","go","rust","java"}) or families == {"php","node"}):
        raise Unsupported("mixed base images require a compatible runtime adapter")
    lint_versions = {step["lint_ref"] for job in plan for step in job["steps"] if step.get("lint_ref")}
    if len(lint_versions)>1:
        raise Unsupported("multiple lint versions require isolated runners")
    for version in lint_versions:
        ref = "golangci/golangci-lint:"+version
        pins[ref] = base(ref, log)
        stages.append(f"FROM {pins[ref]} AS lint_runtime")
        copies.append("COPY --from=lint_runtime /usr/bin/golangci-lint /usr/local/bin/golangci-lint")
    inputs = inventories or {"wrong":{"files":{}, "native":[]}}
    common = ["FROM runtime0 AS toolchains", *copies, "WORKDIR /app",
              "RUN mkdir -p /opt/frozen-go /opt/wheels /opt/go-mod /opt/npm-cache /opt/eco-cache /root/.m2 /root/.npm"]
    for tool, ver in runtimes:
        if tool == "python":
            interp = "pypy3" if ver.startswith("pypy") else "python3"
            common.append(
                f"RUN for f in /opt/runtime/python-{ver}/bin/*; do "
                f"[ -f \"$f\" ] && [ ! -L \"$f\" ] && head -c 2 \"$f\" | grep -q '^#!' && "
                f"sed -i '1s|^#!/usr/local/bin/python.*|#!/opt/runtime/python-{ver}/bin/{interp}|; "
                f"1s|^#!/opt/pypy/bin/pypy.*|#!/opt/runtime/python-{ver}/bin/{interp}|' \"$f\" || true; done"
            )
    common.extend("RUN "+node_header_cache("/opt/runtime/node-"+ver) for tool,ver in runtimes if tool=="node")
    packages = {package for job in plan for package in job.get("system_packages", [])}
    packages.update(("jq", "bc", "zip", "unzip", "file", "procps"))
    if service_stages:
        packages.update(("proot", "util-linux", "coreutils"))
    apt_mirror = harbor_php.APT_MIRROR
    apt_direct = harbor_php.APT_DIRECT
    if packages:
        locale = "language-pack-en" in packages
        if locale:
            packages.remove("language-pack-en")
            packages.add("locales")
        if any("xvfb-run" in step.get("command","") for job in plan for step in job["steps"]):
            packages.update(("xvfb","xauth"))
        needs_i386 = any(p.endswith(":i386") or "i386" in p or "multilib" in p for p in packages)
        i386_prefix = "dpkg --add-architecture i386 && " if needs_i386 else ""
        common.append("RUN " + apt_mirror + " && " + i386_prefix + apt_direct + "apt-get -o Acquire::Retries=5 update && "
                      + apt_direct + "apt-get install -y --no-install-recommends "
                      + " ".join(sorted(packages)) + (" && localedef -i en_US -f UTF-8 en_US.UTF-8" if locale else "")
                      + " && rm -rf /var/lib/apt/lists/*")
    if any("canvas" in item["native"] for item in inputs.values()):
        common.append("RUN " + apt_mirror + " && " + apt_direct + "apt-get -o Acquire::Retries=5 update && "
                      + apt_direct + "apt-get install -y --no-install-recommends "
                      "pkg-config libcairo2-dev libpango1.0-dev libjpeg-dev libgif-dev librsvg2-dev "
                      "&& rm -rf /var/lib/apt/lists/*")
    dockerfile = stages + common + ["FROM toolchains AS warm"]
    if "php" in families:
        dockerfile.append(harbor_php.seed_composer(context))
    for side, data in inputs.items():
        if side == "right" and inputs["wrong"] == data:
            continue
        name = "fault" if side == "wrong" else "repair"
        (context/f"warm-{side}.sh").write_text(warm_script(plan, data))
        dockerfile.extend([f"ADD {name}.tar /build-{side}/", f"COPY warm-{side}.sh /tmp/warm-{side}.sh",
                           f"RUN cd /build-{side} && bash /tmp/warm-{side}.sh"])
    dockerfile += ["FROM toolchains"]
    for folder in ["/opt/frozen-go","/opt/wheels","/opt/go-mod","/opt/npm-cache","/opt/eco-cache","/root/.m2"]:
        dockerfile.append(f"COPY --from=warm {folder}/ {folder}/")
    if "php" in families:
        dockerfile.append("COPY --from=warm /opt/composer-cache/ /opt/composer-cache/")
    preflight, _ = preflight_script(plan)
    (context/"dependency-preflight.sh").write_text(preflight)
    (context/"cgroup-nproc").write_text(
        '#!/bin/sh\nn=$(/usr/bin/nproc "$@")\n'
        'if [ -r /sys/fs/cgroup/cpu.max ]; then\n'
        '  read -r q p </sys/fs/cgroup/cpu.max || true\n'
        '  case "$q:$p" in [0-9]*:[1-9]*) c=$(( (q + p - 1) / p )); [ "$c" -lt 1 ] && c=1; [ "$c" -lt "$n" ] && n=$c ;; esac\n'
        'elif [ -r /sys/fs/cgroup/cpu/cpu.cfs_quota_us ] && [ -r /sys/fs/cgroup/cpu/cpu.cfs_period_us ]; then\n'
        '  read -r q </sys/fs/cgroup/cpu/cpu.cfs_quota_us || true\n'
        '  read -r p </sys/fs/cgroup/cpu/cpu.cfs_period_us || true\n'
        '  case "$q:$p" in [1-9]*:[1-9]*) c=$(( (q + p - 1) / p )); [ "$c" -lt 1 ] && c=1; [ "$c" -lt "$n" ] && n=$c ;; esac\n'
        'fi\nprintf "%s\\n" "$n"\n'
    )
    (context/"harbor-cgroup-cpus.cjs").write_text(
        "const fs=require('node:fs'),os=require('node:os');\n"
        "try{let q='',p='';\n"
        "if(fs.existsSync('/sys/fs/cgroup/cpu.max')){[q,p]=fs.readFileSync('/sys/fs/cgroup/cpu.max','utf8').trim().split(/\\s+/);}\n"
        "else if(fs.existsSync('/sys/fs/cgroup/cpu/cpu.cfs_quota_us')){q=fs.readFileSync('/sys/fs/cgroup/cpu/cpu.cfs_quota_us','utf8').trim();p=fs.readFileSync('/sys/fs/cgroup/cpu/cpu.cfs_period_us','utf8').trim();}\n"
        "if(/^[1-9]\\d*$/.test(q)&&/^[1-9]\\d*$/.test(p)){const lim=Math.max(1,Math.ceil(Number(q)/Number(p)));\n"
        "const orig=os.cpus.bind(os);os.cpus=()=>{const c=orig();return c.length>lim?c.slice(0,lim):c;};\n"
        "if(typeof os.availableParallelism==='function'){const op=os.availableParallelism.bind(os);os.availableParallelism=()=>Math.min(op(),lim);}}}\n"
        "catch{}\n"
    )
    (context/"harbor-sudo").write_text(
        '#!/bin/sh\n'
        'while [ $# -gt 0 ]; do\n'
        '  case "$1" in\n'
        '    -u|-g|-C|-D|-R|-T) shift 2 ;;\n'
        '    --) shift; break ;;\n'
        '    -*) shift ;;\n'
        '    *) break ;;\n'
        '  esac\n'
        'done\n'
        'exec "$@"\n'
    )
    dockerfile += ["COPY cgroup-nproc /usr/local/bin/nproc", "COPY harbor-cgroup-cpus.cjs /opt/harbor-cgroup-cpus.cjs",
                   "COPY harbor-sudo /opt/harbor-sudo",
                   "RUN chmod 755 /usr/local/bin/nproc /opt/harbor-sudo && chmod 644 /opt/harbor-cgroup-cpus.cjs "
                   "&& ([ -x /usr/bin/sudo ] || ln -sf /opt/harbor-sudo /usr/local/bin/sudo)",
                   "ADD fault.tar /app/", "COPY dependency-preflight.sh /opt/dependency-preflight.sh"]
    (context/"Dockerfile").write_text("\n".join(dockerfile)+"\n")
    return pins


def needs_git_snapshot(plan):
    return any(step.get("git_snapshot") for job in plan for step in job["steps"])


def initialize_git_snapshot():
    # update-index also registers tracked files matched by .gitignore. The manifest
    # is from the applicable historical tree, not from the submitted workspace.
    return [
        'git init -q --template= .',
        'git -c core.hooksPath=/dev/null update-index --add --remove -z --stdin < "$tracked_paths"',
        'git -c core.hooksPath=/dev/null add -A',
        'git -c core.hooksPath=/dev/null -c commit.gpgSign=false -c user.name=Harbor '
        '-c user.email=verifier@localhost commit -qm evaluated-tree --allow-empty',
    ]


def verifier(plan):
    lines=["#!/bin/bash","set -eu","logs=/logs/verifier","mkdir -p \"$logs\"","echo 0 > \"$logs/reward.txt\"","success=1"]
    if needs_git_snapshot(plan):
        lines.append('tracked_paths="$(dirname "$(realpath "$0")")/historical-tracked.z"')
    for i,job in enumerate(plan):
        lines+=["set +e","(","set -e","work=$(mktemp -d)", """trap 'rm -rf -- "$work"' EXIT""",
                'cp -a /app/. "$work/"','cd "$work"']
        if needs_git_snapshot([job]):
            # Only replace Git metadata in the disposable job copy.
            lines += ['rm -rf -- .git', *initialize_git_snapshot()]
        else:
            # Many build/test configs (e.g. vite.config.ts, webpack, go -buildvcs) call
            # `git rev-parse --short HEAD` inside the disposable verifier copy.
            lines += [
                'if [ ! -d .git ] && command -v git >/dev/null 2>&1; then '
                'git init -q --template= . && '
                'git -c core.hooksPath=/dev/null -c commit.gpgSign=false '
                '-c user.name=Harbor -c user.email=verifier@localhost commit -qm evaluated-tree --allow-empty >/dev/null 2>&1 || true; '
                'fi'
            ]
        if any(s.get("go_installs") or s.get("registry_cli") for s in job["steps"]):
            lines += ['export CI_JOB_BIN="$(mktemp -d)"', 'mkdir -p "$CI_JOB_BIN"', 'export PATH="$CI_JOB_BIN:$PATH"']
        lines += [runtime_env(job), *harbor_ecosystems.exports(job, offline=True),
                "export PIP_NO_INDEX=1 PIP_FIND_LINKS=/opt/wheels npm_config_offline=true GOPROXY=off GOSUMDB=off"]
        if "php" in job["tools"]:
            lines.extend(["export COMPOSER_DISABLE_NETWORK=1", *harbor_php.job_setup(job)])
        lines.extend(harbor_services.startup(job, workspace=True))
        job_ctx = {name for s in job["steps"] for name in s.get("runner_context", [])}
        sync_needed = bool(job_ctx & {"GITHUB_ENV", "GITHUB_PATH"})
        if sync_needed:
            lines.append(r"""_sync_gh_env() {
  if [[ -n "${GITHUB_PATH:-}" && -s "$GITHUB_PATH" ]]; then
    while IFS= read -r _p || [[ -n "$_p" ]]; do [[ -n "$_p" ]] && export PATH="$_p:$PATH"; done <"$GITHUB_PATH"
    : >"$GITHUB_PATH"
  fi
  if [[ -n "${GITHUB_ENV:-}" && -s "$GITHUB_ENV" ]]; then
    while IFS= read -r _line || [[ -n "$_line" ]]; do
      if [[ "$_line" =~ ^([A-Za-z_][A-Za-z0-9_]*)\<\<(.+)$ ]]; then
        _k="${BASH_REMATCH[1]}"; _eof="${BASH_REMATCH[2]}"; _val=""
        while IFS= read -r _sub && [[ "$_sub" != "$_eof" ]]; do _val="${_val:+$_val$'\n'}$_sub"; done
        export "$_k=$_val"
      elif [[ "$_line" =~ ^([A-Za-z_][A-Za-z0-9_]*)=(.*)$ ]]; then
        export "${BASH_REMATCH[1]}=${BASH_REMATCH[2]}"
      fi
    done <"$GITHUB_ENV"
    : >"$GITHUB_ENV"
  fi
}""")
        # Steps have independent shells and share the job workspace, as in Actions.
        for n,step in enumerate(job["steps"]):
            if step["kind"]=="run":
                run = step_shell(step) + f' >"$logs/job-{i}-step-{n}.log" 2>&1'
                if step.get("advisory"):
                    run += " || true"
                lines += [f'echo {n} > "$logs/job-{i}.last-step"', run]
                if sync_needed:
                    lines.append("_sync_gh_env")
        lines += [f') >"$logs/job-{i}.log" 2>&1',"rc=$?","set -e",f'echo "$rc" >"$logs/job-{i}.exit"',
                  'if [[ $rc != 0 ]]; then success=0; fi']
    return "\n".join(lines+['echo "$success" >"$logs/reward.txt"',""])
