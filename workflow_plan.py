"""Translate supported Linux Actions jobs into a complete, inspectable offline execution plan."""
from itertools import product
import hashlib
import json
from pathlib import PurePosixPath
import re
import shlex

import harbor_ecosystems
import harbor_model_build
import harbor_linux
from workflow_yaml import load_workflow


class Unsupported(ValueError):
    pass


SETUP = {"actions/setup-node": ("node", "node-version"), "actions/setup-python": ("python", "python-version"),
         "actions/setup-go": ("go", "go-version"), "actions/setup-java": ("java", "java-version"),
         "shivammathur/setup-php": ("php","php-version")}
VERSION = re.compile(r"\d+(?:\.\d+){0,2}")
MATRIX = re.compile(r"\$\{\{\s*matrix\.([\w-]+)\s*\}\}")
MATRIX_DEFAULT = re.compile(r"\$\{\{\s*matrix\.([\w-]+)\s*\|\|\s*'([^']*)'\s*\}\}")
MATRIX_CHOICE = re.compile(
    r"\$\{\{\s*matrix\.([\w-]+)\s*(==|!=)\s*'([^']*)'\s*&&\s*'([^']*)'\s*\|\|\s*'([^']*)'\s*\}\}"
)
ENV_REF = re.compile(r"\$\{\{\s*env\.([A-Za-z_][A-Za-z0-9_]*)\s*\}\}")
SHELL = {"bash", "sh"}
TOOL_BINARIES = {
    "node": ("node", "npm", "npx", "yarn", "pnpm"),
    "python": ("python", "python3", "pip", "pip3", "pytest"),
    "go": ("go",),
    "java": ("java", "javac", "mvn", "gradle"),
    "php": ("php", "composer"),
    "rust": ("cargo", "rustc", "rustup"),
    "uv": ("uv", "uvx"),
    "pnpm": ("pnpm",),
}


def slack_report(wf, job, step):
    """Recognize a side-effect-only webhook; never match shell by its label or URL alone."""
    if set(step) - {"name","env","run","uses","with","if","continue-on-error"}:
        return False
    ref = step.get("uses", "")
    if ref:
        options = step.get("with", {})
        return (re.fullmatch(r"slackapi/slack-github-action@(?:v2(?:\.\d+){0,2}|[0-9a-f]{40})", ref) is not None
                and set(options) == {"webhook","webhook-type","payload"}
                and options["webhook-type"] == "incoming-webhook"
                and re.fullmatch(r"\$\{\{\s*secrets\.[A-Z_]+\s*\}\}", options["webhook"]) is not None)
    env = {**wf.get("env",{}), **job.get("env",{}), **step.get("env",{})}
    if not re.fullmatch(r"\$\{\{\s*secrets\.SLACK_WEBHOOK(?:_URL)?\s*\}\}", env.get("SLACK_WEBHOOK","")):
        return False
    program = step.get("run","").strip().replace("\\\n"," ")
    # Accept only a guard, jq's literal message construction and a single POST.
    # Disallow shell substitutions, redirections or extra commands in the message.
    guard = r'if \[ -z "\$SLACK_WEBHOOK" \]; then echo "SLACK_WEBHOOK not set, skipping"; exit 0; fi'
    payload = r"""PAYLOAD=\$\(jq -n\s+--arg text "(?:[^"\\`$\n]|\$\{[A-Z_]+\})+"\s+'\{text: \$text\}'\)"""
    send = r"""curl -sf -X POST "\$SLACK_WEBHOOK"\s+-H "Content-Type: application/json"\s+-d "\$PAYLOAD" """
    return re.fullmatch(guard+r"\s+"+payload+r"\s+"+send.strip(),program) is not None


DOWNLOAD_CACHE = {
    "~/.m2/repository": r"(?:mvn|\./mvnw)\s+",
    "~/.npm": r"npm ci(?:\s|$)",
    "~/.cache/pip": r"(?:python(?:3)? -m pip|pip3?) install\s+",
    "~/go/pkg/mod": r"go (?:mod download|build|test|vet)\b",
    "~/.cache/go-build": r"go (?:build|test|vet)\b",
}


def download_cache(wf, job, index):
    """A cold download cache is possible only when its consumer can populate it."""
    step = job["steps"][index]
    opts = step.get("with", {})
    action_name = step.get("uses", "").partition("@")[0]
    if action_name == "Swatinem/rust-cache":
        sid = step.get("id")
        if sid and re.search(r"\bsteps\s*(?:\[|\*|\)|\.\s*(?:" + re.escape(sid) + r"\b|\*))", str(wf), re.I):
            return False
        return set(step) <= {"name", "uses", "id", "with", "if", "continue-on-error"}
    if (action_name not in {"actions/cache","actions/cache/restore","actions/cache/save"}
            or set(step) - {"name","uses","id","with"} or set(opts) - {"path","key","restore-keys"}
            or not opts.get("key")):
        return False
    sid = step.get("id")
    if sid:
        # An indirect/whole-context consumer cannot be proven independent of the cache.
        if re.search(r"\bsteps\s*(?:\[|\*|\)|\.\s*(?:"+re.escape(sid)+r"\b|\*))",
                     str(wf),re.I):
            return False
    paths = [p.strip() for p in opts.get("path","").splitlines() if p.strip()]
    remaining = job["steps"][:index] if step["uses"].startswith("actions/cache/save@") else job["steps"][index+1:]
    def populated(p):
        if p in DOWNLOAD_CACHE:
            return any(not s.get("if") and not s.get("continue-on-error")
                       and re.match(DOWNLOAD_CACHE[p], s.get("run", "").strip()) for s in remaining)
        if p.startswith("~/.cache/huggingface"):
            return any(not s.get("if") and not s.get("continue-on-error")
                       and re.search(r"\b(?:pytest|python(?:3)? -m (?:pytest|unittest)|make[ \t]+test(?:-[\w-]+)?)\b", s.get("run", "")) for s in remaining)
        if p == ".venv" or p.endswith("/.venv"):
            unconditional = "\n".join(s.get("run", "") for s in remaining
                                      if not s.get("if") and not s.get("continue-on-error"))
            return bool(re.search(r"\b(?:venv|virtualenv)\s+\.venv\b", unconditional)
                        and re.search(r"\bpip3?\s+install\s+-r\b", unconditional))
        return False
    return bool(paths) and all(populated(p) for p in paths)


def _matrix_scalar(val):
    if isinstance(val, bool):
        return "true" if val else "false"
    if isinstance(val, (int, float)):
        return str(val)
    return val


def expand(matrix):
    if not isinstance(matrix, dict):
        raise Unsupported("dynamic matrix")
    axes = {}
    for k, v in matrix.items():
        if k in ("include", "exclude"):
            continue
        if not isinstance(v, list) or not v:
            raise Unsupported("dynamic or nested matrix axis")
        norm_v = [_matrix_scalar(x) for x in v]
        if any(not isinstance(x, str) for x in norm_v):
            raise Unsupported("dynamic or nested matrix axis")
        axes[k] = norm_v
    original = [dict(zip(axes,values)) for values in product(*axes.values())] if axes else ([{}] if not matrix.get("include") else [])
    def matching(item, row):
        return all(isinstance(v, (str, int, float, bool)) and row.get(k)==_matrix_scalar(v) for k,v in item.items())
    excluded = matrix.get("exclude",[])
    original = [x for x in original if isinstance(x, dict) and not any(isinstance(item, dict) and matching(item,x) for item in excluded)]
    rows = [dict(x) for x in original]
    for item in matrix.get("include",[]):
        if not isinstance(item,dict):
            raise Unsupported("dynamic matrix include")
        norm_item = {k: _matrix_scalar(v) for k, v in item.items()}
        if any(not isinstance(v, str) for v in norm_item.values()):
            raise Unsupported("dynamic matrix include")
        matched=False
        for base,row in zip(original,rows):
            if all(k not in base or base[k]==v for k,v in norm_item.items()):
                row.update(norm_item)
                matched=True
        if not matched:
            rows.append(dict(norm_item))
    if not rows or len(rows)>256:
        raise Unsupported("empty or oversized matrix")
    return rows


def resolve(value, matrix, env_map=None):
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        value = str(value)
    if not isinstance(value,str):
        raise Unsupported("non-string expression")
    def replace(match):
        if match[1] not in matrix:
            raise Unsupported("matrix key " + match[1])
        return matrix[match[1]]
    def choose(match):
        name, operator, expected, yes, no = match.groups()
        if name not in matrix:
            raise Unsupported("matrix key " + name)
        equal = matrix[name].casefold() == expected.casefold()
        return yes if (equal == (operator == "==")) and yes else no
    def replace_default(match):
        name, default = match.groups()
        val = matrix.get(name)
        return val if val else default
    def replace_env(match):
        if not env_map or match[1] not in env_map:
            raise Unsupported("unresolved Actions expression: " + value[:100])
        return env_map[match[1]]

    result = MATRIX.sub(replace, MATRIX_DEFAULT.sub(replace_default, MATRIX_CHOICE.sub(choose, value)))
    if env_map is not None:
        result = ENV_REF.sub(replace_env, result)
    if "${{" in result or "\x00" in result:
        raise Unsupported("unresolved Actions expression: "+value[:100])
    return result


def node_version_from_file(name, read_file):
    location = PurePosixPath(name)
    if read_file is None or not name or location.is_absolute() or ".." in location.parts:
        raise Unsupported(f"cannot resolve historical Node version file {name!r}")
    raw = read_file(name).decode("utf-8").strip()
    if name.endswith("package.json"):
        eng = (json.loads(raw).get("engines") or {}).get("node", "") if raw else ""
        m = re.search(r"(\d+(?:\.\d+){0,2})", str(eng))
        if m:
            return m.group(1)
        raise Unsupported(f"no numeric Node version in {name}")
    line = next((l.strip() for l in raw.splitlines() if l.strip() and not l.strip().startswith("#")), "")
    if line.startswith(("v", "V")):
        line = line[1:].strip()
    if line.endswith(".x") and VERSION.fullmatch(line[:-2]):
        line = line[:-2]
    if VERSION.fullmatch(line):
        return line
    raise Unsupported(f"no numeric Node version in {name}")


def go_version_from_file(name, read_file):
    location = PurePosixPath(name)
    if read_file is None or not name or location.is_absolute() or ".." in location.parts:
        raise Unsupported(f"cannot resolve historical Go version file {name!r}")
    content = read_file(name).decode("utf-8")
    for directive in ("toolchain go", "go "):
        match = re.search(r"(?m)^" + directive + r"(\d+(?:\.\d+){0,2})[ \t]*(?://.*)?$", content)
        if match:
            return match[1]
    raise Unsupported(f"no numeric Go version in {name}")


def plan_workflow(path, source, read_file=None, *, blocked=None, pins=None, adapters=None):
    wf = load_workflow(source)
    if not isinstance(wf, dict) or not isinstance(wf.get("jobs"), dict):
        raise Unsupported(f"{path}: missing jobs")
    plans = []
    for job_id, job in wf["jobs"].items():
        try:
            plans.extend(plan_job(wf, path, job_id, job, read_file, tool_pins=pins, adapters=adapters))
        except Unsupported as exc:
            if blocked is None:
                raise
            blocked.append({"workflow": path, "job": job_id, "reason": str(exc)})
    return sorted(plans, key=lambda p: (p["job"], sorted(p["matrix"].items())))


# A fresh snapshot can compare the working tree with its own index. It cannot
# answer questions about tags, parent commits, remote refs or previous trees.
GIT_CALL = re.compile(r"\bgit[ \t]+")
SNAPSHOT_CALL = re.compile(
    r"(?:--no-pager[ \t]+)?(?:status(?:[ \t]+(?:--porcelain(?:=v1)?|--short|-s))*"
    r"|diff(?:[ \t]+(?:--exit-code|--quiet|--stat|--name-only|--cached))*"
    r"|ls-files(?:[ \t]+(?:--cached|-z))*)[ \t]*(?=$|[;|&)\n])"
)


def uses_git_snapshot(command):
    calls = list(GIT_CALL.finditer(command))
    for call in calls:
        if not SNAPSHOT_CALL.match(command, call.end()):
            raise Unsupported("Git command requires capabilities beyond a clean working-tree snapshot")
    return bool(calls)


def plan_job(wf, path, job_id, job, read_file, *, tool_pins=None, adapters=None):
    php = any(s.get("uses", "").partition("@")[0] == "shivammathur/setup-php" for s in job.get("steps", []))
    raw = job.get("services", {})
    services = []
    # Preserve the existing PHP/MySQL 5.7 runner with its supported mapped-port semantics.
    single = next(iter(raw.values())) if isinstance(raw, dict) and len(raw) == 1 else None
    legacy_mysql = php and isinstance(single, dict) and re.match(r"mysql:5\.7(?:[.@]|$)", single.get("image", ""))
    if raw and not legacy_mysql:
        import harbor_services
        services = harbor_services.service_plan(raw)
        job = harbor_services.resolve_port_expressions({k: v for k, v in job.items() if k != "services"}, services)
        if wf.get("env"):
            wf = {**wf, "env": harbor_services.resolve_port_expressions(wf["env"], services)}
    if php:
        from harbor_php import compile_job
        from functools import partial
        plans = compile_job(wf, path, job_id, job, read_file,
                            partial(plan_plain_job, tool_pins=tool_pins, adapters=adapters))
    else:
        plans = plan_plain_job(wf, path, job_id, job, read_file, tool_pins=tool_pins, adapters=adapters)
    if services:
        for plan in plans:
            plan["services"] = services
    return plans


def plan_plain_job(wf, path, job_id, job, read_file, *, tool_pins=None, adapters=None):
    plans = []
    if "needs" in job and "needs." not in str(job):
        job = {k: v for k, v in job.items() if k != "needs"}
    for key in ("if","needs","services","container","uses","environment","continue-on-error"):
        if key in job:
            raise Unsupported(f"{path}/{job_id}: job requires {key}")
    has_download_artifact = any(
        isinstance(s, dict) and s.get("uses", "").split("@")[0] == "actions/download-artifact"
        for j in wf.get("jobs", {}).values() if isinstance(j, dict)
        for s in (j.get("steps") or [])
    )
    for values in expand(job.get("strategy",{}).get("matrix",{})):
        static_env = {}
        for layer in (wf, job):
            for k, v in (layer.get("env") or {}).items():
                if isinstance(v, (str, int, float)) and not isinstance(v, bool) and re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", str(k)):
                    try:
                        static_env[k] = resolve(v, values, static_env)
                    except Unsupported:
                        pass
        runner=resolve(job.get("runs-on"),values,static_env)
        if not re.fullmatch(r"ubuntu-(?:latest|\d{2}\.\d{2})(?:-(?:\d+-?cores?|slim|m|l|xl|standard))?",str(runner),re.I):
            raise Unsupported(f"{path}/{job_id}: runner {runner}")
        def env(layer):
            result={}
            for k,v in layer.get("env",{}).items():
                if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*",k):
                    raise Unsupported("invalid environment key")
                result[k]=resolve(v,values,static_env)
            return result
        def tool_already_invoked(tool_name):
            bins = TOOL_BINARIES.get(tool_name, (tool_name,))
            pattern = r"\b(?:" + "|".join(re.escape(b) for b in bins) + r")\b"
            return any(re.search(pattern, s.get("command", "")) for s in steps if s.get("kind") == "run")
        tools={}; steps=[]; commands=False; checkout=False
        ecosystems = {}
        maven_version = None
        inherited = {}
        packages = set()
        for i,step in enumerate(job.get("steps",[])):
            step_static_env = dict(static_env)
            for k, v in (step.get("env") or {}).items():
                if isinstance(v, (str, int, float)) and not isinstance(v, bool) and re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", str(k)):
                    try:
                        step_static_env[k] = resolve(v, values, step_static_env)
                    except Unsupported:
                        pass
            action_pre = step.get("uses", "").split("@")[0]
            if action_pre == "actions/upload-artifact" and "id" not in step and not has_download_artifact:
                if_mode = str(step.get("if", "")).strip()
                err_mode = str(step.get("with", {}).get("if-no-files-found", "warn"))
                if err_mode != "error" or if_mode in ("", "always()", "${{ always() }}", "failure()", "${{ failure() }}", "failure() || cancelled()", "${{ !cancelled() }}"):
                    raw_label = step.get("name") or step.get("uses")
                    steps.append(dict(name=resolve(raw_label, values, step_static_env), kind="excluded", reason="artifact upload"))
                    continue
            model_ops = harbor_model_build.step_ops(adapters,path,job_id,i,step)
            if download_cache(wf,job,i):
                steps.append(dict(kind="excluded",name=resolve(step.get("name",step["uses"]), values, step_static_env),
                                  uses=step["uses"],reason="remote dependency cache; an unconditional historical command populates the selected paths"))
                continue
            if slack_report(wf,job,step):
                steps.append(dict(kind="excluded",name=resolve(step.get("name") or step.get("uses") or ("Run "+step["run"].strip().split("\n")[0]),values,step_static_env),
                                  reason="external Slack notification with no exported result"))
                continue
            if "browser_cache" in model_ops:
                steps.append(dict(kind="excluded",name=step.get("name",step["uses"]),reason=model_ops["browser_cache"]))
                continue
            if model_ops.get("default_success"):
                step = {k:v for k,v in step.items() if k != "if"}
            if "if" in step:
                expr = str(step["if"]).strip()
                condition = expr == "true" if expr in {"true","false"} else harbor_linux.linux_condition(expr, values)
                if condition is False:
                    steps.append(dict(name=step.get("name", "conditional step"), kind="excluded",
                                      reason="historical condition is false in the retained event or Linux matrix context"))
                    continue
                if condition is True:
                    step = {k:v for k,v in step.items() if k != "if"}
            raw_name = step.get("name") or step.get("uses") or ("Run " + str(step.get("run","")).strip().split("\n")[0])
            name = resolve(raw_name, values, step_static_env)
            action=step.get("uses","").split("@")[0]
            if action == "jlumbroso/free-disk-space" and "id" not in step:
                steps.append(dict(name=name, kind="excluded", reason="runner disk space cleanup", uses=step["uses"]))
                continue
            # A report upload without outputs or a CI failure gate has
            # no downstream consumer. Keep the preceding coverage commands.
            if (action == "codecov/codecov-action" and commands and "id" not in step
                    and set(step) <= {"name", "uses", "with", "env", "continue-on-error"}
                    and set(step.get("with", {})) <= {
                        "fail_ci_if_error", "files", "file", "flags", "name", "token",
                        "directory", "slug", "verbose", "env_vars", "os", "disable_search",
                        "root_dir", "working-directory", "version", "use_oidc", "binary",
                    }
                    and str(step.get("with", {}).get("fail_ci_if_error", "false")).lower() != "true"):
                steps.append(dict(name=name, kind="excluded", reason="external coverage report upload", uses=step["uses"]))
                continue
            if action == "shogo82148/actions-goveralls" and i == len(job["steps"])-1 and set(step) <= {"uses","name","with"} and set(step.get("with",{})) == {"path-to-profile"}:
                steps.append(dict(name=name,kind="excluded",reason="external coverage report upload"));continue
            if action=="actions/upload-artifact" and "id" not in step and step.get("with",{}).get("if-no-files-found","warn")!="error":
                steps.append(dict(name=name,kind="excluded",reason="artifact upload"));continue
            if not checkout and step.get("continue-on-error") == "true" and not step.get("id"):
                host_cleanup = {
                    "df -h", "sudo swapoff -a", "sudo rm -f /swapfile", "sudo apt clean",
                    'if [ -n "$(docker image ls -q)" ]; then',
                    "docker rmi -f $(docker image ls -aq) || true", "fi",
                }
                operations = {line.strip() for line in step.get("run", "").splitlines() if line.strip()}
                if operations and operations <= host_cleanup:
                    steps.append(dict(name=name, kind="excluded", reason="optional host cleanup before checkout"))
                    continue
            advisory = (step.get("continue-on-error") == "true" and "run" in step and "id" not in step)
            if "if" in step or ("continue-on-error" in step and not advisory) or ("timeout-minutes" in step and not model_ops.get("step_timeout")):
                raise Unsupported(f"{path}/{job_id}/{name}: conditional or timed step")
            ecological_setup = harbor_ecosystems.setup(step, read_file, tool_pins or {}, lambda v: resolve(v, values, static_env))
            if ecological_setup:
                tool, options = ecological_setup
                if tool in ecosystems or (commands and tool_already_invoked(tool)):
                    raise Unsupported(f"{path}/{job_id}/{name}: a tool changes after commands have started")
                ecosystems[tool] = options
                if tool == "rust":
                    tools[tool] = options["version"]
                if tool == "uv" and options.get("python_version"):
                    py_ver = options["python_version"]
                    if not VERSION.fullmatch(py_ver) or ("python" in tools and tools["python"] != py_ver):
                        raise Unsupported(f"{path}/{job_id}/{name}: unresolved or conflicting uv python-version {py_ver!r}")
                    tools["python"] = py_ver
                if options.get("pipx"):
                    # Run the original installer from a version-specific offline wheelhouse.
                    # Pin the bootstrap separately from editable/test dependencies.
                    bootstrap_env = {**env(wf), **env(job), **env(step), "PIP_NO_INDEX":"1",
                                     "PIP_FIND_LINKS":f"/opt/ecosystems/uv-{options['version']}/wheels"}
                    if set(step) - {"run", "name", "env"}:
                        raise Unsupported(f"{path}/{job_id}/{name}: nonstandard pipx bootstrap")
                    steps.append(dict(kind="run", name=name, command=step["run"], original_command=step["run"],
                                      shell="bash", explicit_shell=False, workdir=".", env=bootstrap_env))
                else:
                    steps.append(dict(kind="tool", name=name, tool=tool, version=options["version"],uses=step["uses"]))
                continue
            if (action == "awalsh128/cache-apt-pkgs-action" and "id" not in step
                    and set(step.get("with", {})) <= {"packages", "version", "execute_install_scripts"}):
                apt_pkgs = [p for p in re.split(r"[\s,]+", resolve(step.get("with", {}).get("packages", ""), values, step_static_env)) if p]
                if not apt_pkgs or any(not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9.+:-]*", p) for p in apt_pkgs):
                    raise Unsupported(f"{path}/{job_id}/{name}: invalid cache-apt-pkgs packages")
                packages.update(apt_pkgs)
                steps.append(dict(name=name, kind="excluded", reason="apt package cache translated to system_packages", uses=step["uses"]))
                continue
            if action == "Swatinem/rust-cache" and "id" not in step and set(step.get("with", {})) <= {
                    "workspaces", "cache-on-failure", "shared-key", "key", "cache-all-crates",
                    "save-if", "cache-targets", "cache-provider", "prefix-key"}:
                steps.append(dict(name=name,kind="excluded",reason="shared cargo download and build cache"))
                continue
            if action=="actions/checkout":
                opts=step.get("with",{})
                depth = str(opts.get("fetch-depth", "1")).strip()
                if (checkout or commands
                        or set(opts) - {
                            "persist-credentials", "fetch-depth", "submodules",
                            "sparse-checkout", "sparse-checkout-cone-mode",
                            "token", "clean", "lfs", "show-progress", "filter",
                        }
                        or not re.fullmatch(r"\d+", depth)
                        or str(opts.get("submodules", "false")).lower() != "false"
                        or str(opts.get("lfs", "false")).lower() != "false"):
                    raise Unsupported(f"{path}/{job_id}/{name}: checkout needs additional source or history")
                checkout=True
                steps.append(dict(name=name,kind="checkout",uses=step["uses"]));continue
            if action in SETUP:
                tool,key=SETUP[action]
                opts=step.get("with",{})
                allowed={key,"cache","cache-dependency-path","check-latest","architecture"}
                if tool=="node": allowed.update({"node-version-file", "registry-url", "always-auth", "scope"})
                if tool=="python": allowed.update({"update-environment", "allow-prereleases"})
                if tool=="go": allowed.add("go-version-file")
                if tool=="java": allowed.update({"distribution", "java-package", "server-id", "server-username", "server-password"})
                if tool=="php": allowed.update({"coverage", "extensions", "tools"})
                if ((commands and tool_already_invoked(tool)) or set(opts)-allowed
                        or tool=="java" and opts.get("distribution","temurin") not in {"temurin","zulu","adopt","liberica","corretto","microsoft","oracle"}
                        or tool=="php" and opts.get("coverage","none")!="none"):
                    raise Unsupported(f"{name}: unsupported tool setup options")
                ver=resolve(opts.get(key,""),values,static_env)
                if not ver and tool=="node" and "node-version-file" in opts:
                    ver=node_version_from_file(resolve(opts["node-version-file"],values,static_env), read_file)
                if ver.endswith(".x") and VERSION.fullmatch(ver[:-2]):
                    ver = ver[:-2]
                if tool == "php":
                    ver = (tool_pins or {}).get("php-" + ver, ver)
                if ver == "stable" and tool == "go":
                    ver = (tool_pins or {}).get("go-stable", "")
                    if not ver:
                        raise Unsupported("no historical Go stable version in failed job log")
                if not ver and tool=="go" and "go-version-file" in opts:
                    ver=go_version_from_file(resolve(opts["go-version-file"],values,static_env), read_file)
                is_pypy = tool == "python" and re.fullmatch(r"pypy-?3\.\d+", ver) is not None
                if is_pypy:
                    ver = "pypy" + ver.removeprefix("pypy").lstrip("-")
                elif not VERSION.fullmatch(ver):
                    raise Unsupported(f"{name}: unresolved {tool} version {ver!r}")
                if tool in tools and tools[tool] != ver:
                    raise Unsupported(f"{name}: unsupported tool setup options")
                tools[tool]=ver
                steps.append(dict(name=name,kind="tool",uses=step["uses"],tool=tool,version=ver));continue
            lint_ref = None
            if action == "golangci/golangci-lint-action" and re.search(r"@(?:v[4-9](?:\.\d+){0,2}|[0-9a-f]{40})$", step["uses"]):
                options = step.get("with", {})
                flags = options.get("args","").split()
                if (set(options) - {"args","version","working-directory","only-new-issues"} or
                        any(flag not in {"--verbose","-v"} for flag in flags) or "go" not in tools):
                    raise Unsupported(f"{path}/{job_id}/{name}: additional lint-action capabilities required")
                lint_ref = options.get("version","latest")
                if not re.fullmatch(r"latest|v[0-9]+(?:\.[0-9]+){0,2}",lint_ref):
                    raise Unsupported(f"unresolved lint runtime: {lint_ref}")
                # Do NOT run `golangci-lint config verify`: v2 fetches https://golangci-lint.run/jsonschema/... online.
                step = {**step, "run":("golangci-lint run " + " ".join(flags)).strip()}
                action = ""
            if action or "run" not in step:
                raise Unsupported(f"{path}/{job_id}/{name}: unsupported action {action}")
            defaults={**wf.get("defaults",{}).get("run",{}),**job.get("defaults",{}).get("run",{})}
            shell=resolve(step.get("shell",defaults.get("shell","bash")),values,static_env)
            work=resolve(step.get("working-directory",defaults.get("working-directory",".")),values,static_env)
            if shell not in SHELL or PurePosixPath(work).is_absolute() or ".." in PurePosixPath(work).parts:
                raise Unsupported("unsupported shell or working-directory")
            # A matrix value in a shell program must be a simple literal, never evaluated as shell syntax.
            raw=step["run"]
            def env_literal(match):
                value = {**env(wf), **env(job), **inherited, **env(step)}.get(match[1], "")
                if not re.fullmatch(r"[a-zA-Z0-9_.,= /+-]*", value):
                    raise Unsupported("nonliteral environment interpolation")
                return value
            raw = re.sub(r"\$\{\{\s*env\.([A-Za-z_][A-Za-z_0-9]*)\s*\}\}", env_literal, raw)
            if "${{" in MATRIX.sub("", raw) or any(not re.fullmatch(r"[a-zA-Z0-9_.,= /+-]+",values.get(m[1],"")) for m in MATRIX.finditer(raw)):
                raise Unsupported("nonliteral matrix interpolation in command")
            cmd=resolve(raw,values)
            if re.search(r"(?:^|[;&|]\s*|\n\s*)mvn(?:\s|$)", cmd):
                version = (tool_pins or {}).get("maven","")
                if "java" not in tools or not re.fullmatch(r"\d+\.\d+\.\d+",version):
                    raise Unsupported(f"{path}/{job_id}/{name}: bare mvn requires the historical Maven version and a JDK")
                maven_version = version
            original = cmd
            cli = model_ops.get("registry_cli")
            if cli:
                identity = harbor_ecosystems.historic_cargo_installer(original)
                if (not identity or identity[0] != cli["tool"] or not harbor_ecosystems.EXACT.fullmatch(cli["version"])
                        or not re.fullmatch(r"[a-f0-9]{64}", cli["sha256"]) or "rust" not in tools):
                    raise Unsupported("cannot bind frozen CLI to this historical installer")
                binary = f"/opt/frozen-cli/{tools['rust']}/{cli['tool']}-{cli['version']}"
                cmd = f'install -m 755 {binary} "$CI_JOB_BIN/{cli["tool"]}"'

            cmd, required_packages, updates = harbor_linux.runner_setup(cmd)
            go_installs = []
            converted = []
            for line in cmd.splitlines():
                item = harbor_linux.go_tool_install(line) if "go" in tools else None
                if item:
                    module, requested = item.groups()
                    binary = module.split("/")[-1]
                    go_installs.append(module+"@"+requested)
                    converted.append("install -m 755 /opt/frozen-go/"+tools["go"]+"/"+binary+' "$CI_JOB_BIN/"')
                else:
                    converted.append(line)
            if go_installs:
                cmd = "\n".join(converted)
            packages.update(required_packages)
            try:
                snapshot = uses_git_snapshot(cmd)
            except Unsupported as exc:
                raise Unsupported(f"{path}/{job_id}/{name}: {exc}") from exc
            detected_ctx = sorted(set(model_ops.get("linux_context", [])) |
                                  set(re.findall(r"\bGITHUB_(?:ENV|PATH|STEP_SUMMARY)\b", cmd)))
            remaining_ctx = set(re.findall(r"\bGITHUB_(?:OUTPUT|WORKSPACE|EVENT|REF|SHA|TOKEN)\b|\bRUNNER_(?:TEMP|OS|ARCH)\b", cmd))
            if not model_ops.get("private_cache_output"):
                remaining_ctx -= set(model_ops.get("linux_context", []))
            else:
                remaining_ctx -= {"GITHUB_OUTPUT", *model_ops.get("linux_context", [])}
            if remaining_ctx:
                raise Unsupported("Actions runtime context required")
            commands=True
            steps.append(dict(kind="run",name=name,command=cmd,original_command=original,registry_cli=cli,advisory=advisory,timeout_minutes=model_ops.get("step_timeout"),runner_context=detected_ctx,private_cache_output=model_ops.get("private_cache_output",False),lint_ref=lint_ref,go_installs=go_installs,git_snapshot=snapshot or "pre-commit run" in cmd,shell=shell,explicit_shell="shell" in step or "shell" in defaults,
                              workdir=work,env={**env(wf),**env(job),**inherited,**env(step)}))
            inherited.update(updates)
        if "pnpm" in ecosystems and "node" not in tools:
            inferred_node = None
            if read_file:
                for cand_file in (".nvmrc", ".node-version", "package.json"):
                    try:
                        inferred_node = node_version_from_file(cand_file, read_file)
                        break
                    except Unsupported:
                        pass
            tools["node"] = inferred_node or "22"
            steps.append(dict(kind="tool", name="Runner Node.js runtime", tool="node", version=tools["node"],
                              uses="runner default node"))
        if not tools and any(harbor_ecosystems.pip_install(s.get("command", "")) for s in steps) and read_file:
            fallback = read_file(".python-version").decode().strip()
            if not VERSION.fullmatch(fallback):
                raise Unsupported(f"{path}/{job_id}: unsupported .python-version")
            tools["python"] = fallback
            steps.append(dict(kind="tool", name="Project Python version", tool="python", version=fallback,
                              uses="historical .python-version"))
        if not tools and checkout and commands and packages:
            tools["system"] = "bookworm"
            steps.append(dict(kind="tool", name="Linux system toolchain", tool="system", version="bookworm",
                              uses="debian:bookworm"))
        if not checkout or not commands or not tools:
            raise Unsupported(f"{path}/{job_id}: missing checkout, versioned runtime or commands")
        plans.append(dict(path=path,job=job_id,name=resolve(job.get("name",job_id),values,static_env),matrix=values,
                          runner=runner,tools=tools,maven_version=maven_version,steps=steps,system_packages=sorted(packages),ecosystems=ecosystems))
    return plans



def step_shell(step):
    opts=" -eo pipefail" if step["shell"]=="bash" and step["explicit_shell"] else " -e"
    cmd=step["shell"]+opts+" -c "+shlex.quote(step["command"])
    if step.get("timeout_minutes"):
        cmd="timeout --kill-after=10s "+str(step["timeout_minutes"]*60)+"s "+cmd
    exports=["export "+k+"="+shlex.quote(v) for k,v in step["env"].items()]
    if step.get("private_cache_output"):
        exports.append('export GITHUB_OUTPUT="$(mktemp)"')
    return "\n".join(["(", "set -e", "cd -- "+shlex.quote(step["workdir"]), *exports, cmd, ")"])


def only_external_actions(wf):
    """Recognize side-effect-only workflows without discarding local checks in mixed jobs."""
    actions = {"actions/deploy-pages", "actions/labeler", "actions/stale",
               "toshimaru/auto-author-assign", "actions/add-to-project",
               "appleboy/ssh-action", "git-town/action"}
    jobs = wf.get("jobs")
    if not isinstance(jobs, dict) or not jobs:
        return False
    for job in jobs.values():
        if not isinstance(job, dict) or job.get("uses") or not job.get("steps"):
            return False
        if any("run" in step or step.get("uses", "").partition("@")[0] not in actions
               for step in job["steps"]):
            return False
    return True


def required_workflows(dest, src, changed, reviewed=None):
    """Keep observed failures, plus possible regressions in PR/push workflows on either tree."""
    from fnmatch import fnmatchcase
    requested = set(src["workflows"])
    required = set(requested)
    exclusions = {}
    for side in ("wrong","right"):
        directory = dest/side/".github/workflows"
        for f in sorted(directory.glob("*")):
            if f.suffix not in (".yml",".yaml"):
                continue
            name = ".github/workflows/"+f.name
            if name in requested:
                continue
            content = f.read_bytes()
            entry = (reviewed or {}).get(name, {})
            if (name not in changed and entry.get("category") in
                    {"external_deployment", "repository_metadata", "external_review"}
                    and isinstance(entry.get("reason"), str) and entry["reason"].strip()
                    and entry.get(side + "_sha256") == hashlib.sha256(content).hexdigest()):
                exclusions[side+"/"+name] = entry["reason"]
                continue
            definition = load_workflow(content)
            if only_external_actions(definition):
                exclusions[side+"/"+name] = "only external publication or repository metadata actions"
                continue
            trigger = definition.get("on",{})
            if isinstance(trigger,str): trigger={trigger:{}}
            if isinstance(trigger,list): trigger={key:{} for key in trigger}
            if not isinstance(trigger,dict): raise Unsupported("unresolved event filter in "+name)
            events = [key for key in trigger if key in ("push","pull_request","pull_request_target","merge_group","workflow_run")]
            reason = "no push/PR event"
            for event in events:
                options=trigger[event] or {}
                paths=options.get("paths") if isinstance(options,dict) else None
                # Unknown glob syntax may widen coverage but must never silently exclude a workflow.
                if not isinstance(paths,list) or not paths or any(not isinstance(p,str) or
                        any(c in p for c in "![]?+\\") for p in paths) or any(
                        fnmatchcase(c,p) or fnmatchcase(c,p.replace("**/","")) for c in changed for p in paths):
                    required.add(name); break
                reason = "changed paths outside trigger"
            if name not in required: exclusions[side+"/"+name]=reason
    return sorted(required),exclusions
