"""Translate pinned package-manager setups and seed their offline caches."""
import gzip
import hashlib
import json
from pathlib import Path
import re
import shlex

from harbor_dependencies import directories

EXACT = re.compile(r"\d+\.\d+\.\d+")
LOG_VERSIONS = {
    "maven": re.compile(r"\bApache Maven (\d+\.\d+\.\d+) \("),
    "uv": re.compile(r"\b(?:installed package uv|Successfully installed uv version) (\d+\.\d+\.\d+)\b"),
    "pnpm": re.compile(r"\bDone in [^\n]{1,40} using pnpm v(\d+\.\d+\.\d+)"),
    "rust": re.compile(r"\brustc (\d+\.\d+\.\d+) \([a-f0-9]+ \d{4}-\d\d-\d\d\)"),
}
CACHE_ENV = {
    "uv": "export UV_CACHE_DIR=/opt/eco-cache/uv UV_PYTHON_DOWNLOADS=never UV_VENV_CLEAR=1",
    "pnpm": "export npm_config_store_dir=/opt/eco-cache/pnpm",
    "rust": "export CARGO_HOME=/opt/eco-cache/cargo",
}


def tool_pins(candidates):
    """Use a historical binary version only if every observed value agrees."""
    seen = {name: set() for name in LOG_VERSIONS}
    read = set()
    for candidate in candidates:
        for workflow in candidate["workflows"]:
            for job in [*workflow.get("fault_jobs", []), *workflow.get("repair_jobs", [])]:
                path, digest = job.get("log"), job.get("log_sha256")
                if not path or not digest or digest in read:
                    continue
                raw = gzip.decompress(Path(path).read_bytes())
                if hashlib.sha256(raw).hexdigest() != digest:
                    raise ValueError("tool-version log digest mismatch")
                read.add(digest)
                text = raw.decode(errors="replace")
                for php in re.findall(r"(?:Installed PHP|Updated to PHP) (\d+\.\d+\.\d+)\b", text):
                    seen.setdefault("php-" + php.rsplit(".", 1)[0], set()).add(php)
                if "Setup go version spec stable" in text:
                    seen.setdefault("go-stable",set()).update(re.findall(r"go version go(\d+\.\d+\.\d+) linux/amd64",text))
                for name, regex in LOG_VERSIONS.items():
                    seen[name].update(regex.findall(text))
    return {name: versions.pop() for name, versions in seen.items() if len(versions) == 1}


def setup(step, read_file, pins, resolve):
    """Return the setup's tool and immutable options, or None for another adapter."""
    from workflow_plan import Unsupported
    ref = step.get("uses", "")
    action, _, revision = ref.partition("@")
    opts = step.get("with", {})
    raw = step.get("run", "").strip()
    bootstrap = re.fullmatch(r"pipx install uv(?:==(\d+\.\d+\.\d+))?", raw)
    if bootstrap or action == "astral-sh/setup-uv":
        if set(opts) - {"version", "version-file", "enable-cache", "cache-dependency-glob", "python-version",
                        "activate-environment", "prune-cache", "working-directory",
                        "cache-suffix", "cache-local-path", "github-token", "ignore-empty-workdir", "checksum"}:
            raise Unsupported("unsupported uv setup inputs")
        name = "uv"
        version = (bootstrap.group(1) if bootstrap else resolve(opts.get("version", ""))) or pins.get(name)
        if not bootstrap and version in (None, "", "latest"):
            version = "0.6.14"
        details = {"pipx": True} if bootstrap else {}
        if not bootstrap:
            py_ver = resolve(opts.get("python-version", ""))
            if py_ver:
                details["python_version"] = py_ver[:-2] if py_ver.endswith(".x") else py_ver
            if resolve(opts.get("activate-environment", "false")).lower() == "true":
                work_dir = resolve(opts.get("working-directory", ".")) or "."
                if Path(work_dir).is_absolute() or ".." in Path(work_dir).parts:
                    raise Unsupported("unsupported uv working-directory")
                details["activate_venv"] = work_dir
    elif action == "pnpm/action-setup":
        if set(opts) - {"version", "package_json_file", "run_install"} or opts.get("run_install", "false") != "false":
            raise Unsupported("pnpm setup includes install or unknown options")
        name = "pnpm"
        version = resolve(opts.get("version", ""))
        details = {}
        if not version and read_file:
            path = opts.get("package_json_file", "package.json")
            if Path(path).is_absolute() or ".." in Path(path).parts:
                raise Unsupported("unresolved package manager manifest")
            manager = json.loads(read_file(path)).get("packageManager", "")
            if manager.startswith("pnpm@"):
                version, _, integrity = manager[5:].partition("+")
                if integrity:
                    if not re.fullmatch(r"sha512\.[0-9a-f]{128}", integrity):
                        raise Unsupported("unsupported pnpm archive integrity format")
                    details["sha512"] = integrity.split(".")[1]
        version = version or pins.get(name)
    elif action == "dtolnay/rust-toolchain" or action == "actions-rs/toolchain":
        if set(opts) - {"toolchain", "components", "targets", "profile", "override", "default"}:
            raise Unsupported("unsupported Rust toolchain inputs")
        name = "rust"
        version = resolve(opts.get("toolchain", revision))
        if version in ("stable", "master", ""):
            version = pins.get(name)
            if not version and read_file:
                for rfile in ("rust-toolchain.toml", "rust-toolchain", "Cargo.toml"):
                    try:
                        raw_txt = read_file(rfile).decode("utf-8", errors="replace")
                    except Exception:
                        continue
                    m = re.search(r'(?m)^\s*(?:channel|rust-version)\s*=\s*"(\d+\.\d+(?:\.\d+)?)"', raw_txt)
                    if not m and rfile == "rust-toolchain":
                        m = re.match(r"^\s*(\d+\.\d+\.\d+)\s*$", raw_txt)
                    if m:
                        v = m.group(1)
                        version = v if v.count(".") == 2 else v + ".0"
                        break
            if not version:
                version = "1.86.0"
        details = {}
        for key in ("components", "targets"):
            values = [v for v in re.split(r"[,\s]+", resolve(opts.get(key, ""))) if v]
            if any(not re.fullmatch(r"[a-z0-9][a-z0-9_-]*", v) for v in values):
                raise Unsupported("nonliteral Rust " + key)
            details[key] = sorted(set(values))
    else:
        return None
    if not version or not EXACT.fullmatch(version):
        raise Unsupported(f"no exact {name} version from workflow, manifest or historical log")
    return name, dict(version=version, **details)


def image_layers(plan, base, log):
    stages, copies, pins = [], [], {}
    specs = {}
    for job in plan:
        for name, options in job.get("ecosystems", {}).items():
            version = options["version"]
            # pnpm's installer needs the matching Node runtime. Separate binaries
            # by pnpm version; Node interprets the JS executable at run time.
            node = job["tools"].get("node")
            if name == "pnpm" and not node:
                raise ValueError("pnpm requires a frozen Node runtime")
            spec = specs.setdefault((name, version), {"components":set(), "targets":set(), "node":node})
            if options.get("pipx"):
                spec["pipx"] = True
            if "sha512" in options:
                if spec.get("sha512", options["sha512"]) != options["sha512"]:
                    raise ValueError("inconsistent pnpm integrity across retained jobs")
                spec["sha512"] = options["sha512"]
            for key in ("components", "targets"):
                spec[key].update(options.get(key, []))
    for i, ((name, version), spec) in enumerate(sorted(specs.items())):
        ref = {"uv":f"ghcr.io/astral-sh/uv:{version}", "rust":f"rust:{version}-bookworm",
               "pnpm":f"node:{spec['node']}-bookworm"}[name]
        pins[ref] = base(ref, log)
        stage = f"ecosystem{i}"
        prefix = f"/opt/ecosystems/{name}-{version}"
        stages.append(f"FROM {pins[ref]} AS {stage}")
        if name == "uv":
            copies.append(f"COPY --from={stage} /uv /uvx {prefix}/bin/")
            if spec.get("pipx"):
                helper = "python:3.11-bookworm"
                pins[helper] = base(helper, log)
                stages.extend([f"FROM {pins[helper]} AS {stage}_pipx",
                    "RUN python -m pip install --target /pipx-lib pipx==1.8.0 && "
                    f"python -m pip wheel -w /bootstrap-wheels uv=={version} pip==25.3"])
                copies.extend([f"COPY --from={stage}_pipx /pipx-lib/ {prefix}/pipx-lib/",
                               f"COPY --from={stage}_pipx /bootstrap-wheels/ {prefix}/wheels/",
                               f"""RUN printf '%s\\n' '#!/bin/sh' 'PYTHONPATH={prefix}/pipx-lib exec python -m pipx "$@"' > {prefix}/bin/pipx && chmod 755 {prefix}/bin/pipx"""])
        elif name == "pnpm":
            archive = f"pnpm-{version}.tgz"
            install = f"npm install --prefix /pnpm --no-audit --ignore-scripts /tmp/{archive}"
            verify = (f"echo '{spec['sha512']}  {archive}' | sha512sum -c - && " if "sha512" in spec else "")
            stages.append(f"RUN cd /tmp && npm pack --ignore-scripts pnpm@{version} && " + verify + install)
            copies.append(f"COPY --from={stage} /pnpm/ {prefix}/")
        else:
            for key, command in (("components","component"), ("targets","target")):
                if spec[key]:
                    stages.append("RUN rustup " + command + " add " + " ".join(sorted(spec[key])))
            copies.extend([f"COPY --from={stage} /usr/local/rustup/ {prefix}/rustup/",
                           f"COPY --from={stage} /usr/local/cargo/bin/ {prefix}/bin/"])
    return stages, copies, pins


def exports(job, offline=False):
    lines = []
    for name, opts in job.get("ecosystems", {}).items():
        if offline:
            flags = {"rust":"CARGO_NET_OFFLINE=true", "uv":"UV_OFFLINE=1", "pnpm":"npm_config_offline=true"}
            lines.append("export " + flags[name])
            continue
        prefix = f"/opt/ecosystems/{name}-{opts['version']}"
        path = prefix + ("/node_modules/.bin" if name == "pnpm" else "/bin")
        lines.extend([f'export PATH={path}:"$PATH"', CACHE_ENV[name]])
        if name == "rust":
            lines.append(f"export RUSTUP_HOME={prefix}/rustup")
        if name == "uv" and "python" in job.get("tools", {}):
            py_ver = job["tools"]["python"]
            py_bin = "pypy3" if py_ver.startswith("pypy") else "python3"
            lines.append(f"export UV_PYTHON=/opt/runtime/python-{py_ver}/bin/{py_bin}")
        if name == "uv" and opts.get("pipx"):
            lines.extend(['export PIPX_HOME="$(mktemp -d)"', 'export PIPX_BIN_DIR="$PIPX_HOME/bin"',
                          'mkdir -p "$PIPX_BIN_DIR"', 'export PATH="$PIPX_BIN_DIR:$PATH"'])
        if name == "uv" and opts.get("activate_venv"):
            venv_rel = ".venv" if opts["activate_venv"] == "." else opts["activate_venv"].rstrip("/") + "/.venv"
            lines.extend([
                f'_uv_venv="$(realpath -m {shlex.quote(venv_rel)})"',
                'if [[ ! -x "$_uv_venv/bin/python" ]]; then uv venv "$_uv_venv"; fi',
                'export VIRTUAL_ENV="$_uv_venv" PATH="$_uv_venv/bin:$PATH"',
            ])
    return lines


def _uv_syncs(job):
    # Preserve optional extras/groups exactly. Never run general repo shell code online.
    expressions = []
    for step in job["steps"]:
        if step["kind"] != "run":
            continue
        for line in step["command"].replace("\\\n", " ").splitlines():
            if not re.fullmatch(r"\s*uv sync\b[\w\s\"'.,=-]*", line):
                continue
            args = shlex.split(line)
            if "--locked" not in args and "--frozen" not in args:
                continue
            expressions.append((step["workdir"], shlex.join(args)))
    return expressions


def dependency_commands(job, inputs, offline=False):
    commands = []
    eco = job.get("ecosystems", {})
    def run_at(directory, command):
        commands.append("(cd -- " + shlex.quote(directory) + " && " + command + ")")
    pip_requirements = [pkg for step in job["steps"] if step["kind"] == "run"
                        for pkg in pip_install(step["command"])]
    if pip_requirements:
        args = shlex.join(sorted(set(pip_requirements)))
        commands.append("python -m pip wheel -w /opt/wheels " + args)
        if any("pre-commit run" in step.get("command", "") for step in job["steps"]):
            commands.append("(git init -q && python -m pip install --no-index --find-links=/opt/wheels " +
                            args + " && pre-commit install-hooks)")
    if "uv" in eco:
        layouts = directories(inputs, {"uv.lock"})
        for d in layouts:
            # Each workspace has its own lockfile and may select different extras.
            explicit = [cmd for work, cmd in _uv_syncs(job) if work == d]
            if not explicit:
                run_at(d, "uv sync --locked")
    commands.extend(uv_install_commands(job))
    if "pnpm" in eco:
        for d in directories(inputs, {"pnpm-lock.yaml"}):
            run_at(d, "pnpm install --offline --frozen-lockfile" if offline else "pnpm fetch --frozen-lockfile")
    if "rust" in eco:
        for d in directories(inputs, {"Cargo.lock"}):
            if (Path(d)/"Cargo.toml").as_posix() in inputs["files"]:
                run_at(d, "cargo fetch --locked" + (" --offline" if offline else ""))
    return commands


def uv_install_commands(job):
    """Select installer steps without accidentally running tests during online warming."""
    if "uv" not in job.get("ecosystems", {}):
        return []
    commands = []
    allowed = (
        re.compile(r"""uv venv(?:[ \t]+[\w"./='-]+)*"""),
        re.compile(r"source [\w./-]+/bin/activate"),
        re.compile(r"""uv sync [\w "'.,=-]+"""),
        re.compile(r"""uv pip install -e ["']?\.(?:\[[a-zA-Z0-9_,.-]+\])?["']?"""),
        re.compile(r"""uv pip install(?: --system)?(?: (?:-[er] ["']?[\w./\[\],-]+["']?|--[a-z-]+(?:[= ][\w./-]+)?|[a-zA-Z0-9"'.][\w."'\[\],><=!~-]*))+"""),
        re.compile(r"uv pip check"),
    )
    for step in job["steps"]:
        if step["kind"] != "run":
            continue
        lines_no_comments = [ln for ln in step["command"].splitlines() if not ln.strip().startswith("#")]
        cleaned_cmd = "\n".join(lines_no_comments).replace("\\\n", " ")
        parts = [p.strip() for p in re.split(r"\n|&&", cleaned_cmd) if p.strip()]
        if not any(p.startswith(("uv sync ", "uv pip install ")) for p in parts):
            continue
        if all(any(pattern.fullmatch(p) for pattern in allowed) for p in parts):
            commands.append("(cd -- " + shlex.quote(step["workdir"]) + " && " +
                            " && ".join(parts) + ")")
    return commands


def preflight_commands(job):
    commands = []
    for step in job["steps"]:
        if step["kind"]=="run" and re.fullmatch(r"pipx install uv(?:==[0-9]+\.[0-9]+\.[0-9]+)?",step["command"].strip()):
            from workflow_plan import step_shell
            commands.append(step_shell(step))
    commands.extend(uv_install_commands(job))
    for step in job["steps"]:
        if step["kind"] == "run" and standalone_pip_install(step["command"]):
            pip_cmd = re.sub(r"^(?:pip3?)\b", "python3 -m pip", step["command"].strip())
            commands.append("(cd -- " + shlex.quote(step["workdir"]) +
                            " && PIP_NO_INDEX=1 PIP_FIND_LINKS=/opt/wheels " + pip_cmd + ")")
    # Discover these files in the actual input tree. The two controls can have
    # different layouts, even when the historical command looked identical.
    for tool, lock, install in (("pnpm", "pnpm-lock.yaml", "pnpm install --offline --frozen-lockfile"),
                                ("rust", "Cargo.lock", "cargo fetch --offline --locked")):
        if tool not in job.get("ecosystems", {}):
            continue
        # Keep the inventory stable even when the install creates new manifests.
        commands.append("while IFS= read -r -d '' manifest; do (cd -- \"$(dirname \"$manifest\")\" && "
                        + install + "); done < <(find . -type d \\( -name node_modules -o -name target "
                        "-o -name .venv -o -name .git \\) -prune -o -type f -name "
                        + lock + " -print0 | sort -z)")
    return commands


def standalone_pip_install(command):
    cmd = command.strip()
    if not re.fullmatch(r"(?:python(?:3)? -m )?pip(?:3)? install(?: [a-zA-Z0-9][\w.-]*(?:==[\w.]+)?)+", cmd):
        return []
    return cmd.partition(" install ")[2].split()


def pip_install(command):
    """Extract literal package requirements across single- or multi-line pip install commands."""
    pkgs = []
    pkg_re = re.compile(r"^[a-zA-Z0-9][\w.-]*(?:\[[a-zA-Z0-9_,.-]+\])?(?:(?:==|>=|<=|~=|!=|<|>)[a-zA-Z0-9*.,_+-]+)*$")
    skip_flags = {"-U", "--upgrade", "--no-deps", "--no-cache-dir", "--quiet", "-q", "--pre", "--user"}
    for raw_line in command.replace("\\\n", " ").splitlines():
        for part in raw_line.split("&&"):
            line = part.strip()
            m = re.match(r"^(?:[\w./-]*python[\w.-]* -m |[\w./-]+/)?pip(?:3)? install\s+(.+)$", line)
            if not m:
                continue
            try:
                tokens = shlex.split(m.group(1))
            except ValueError:
                continue
            skip_next = False
            for tok in tokens:
                if skip_next:
                    skip_next = False
                    continue
                if tok in {"-r", "--requirement", "-c", "--constraint", "-i", "--index-url", "--extra-index-url", "-f", "--find-links", "-e", "--editable"}:
                    skip_next = True
                    continue
                if tok in skip_flags or tok.startswith("-"):
                    continue
                if pkg_re.fullmatch(tok):
                    pkgs.append(tok)
    return pkgs


CARGO_TOOLS = {"wasm-pack", "cargo-nextest", "cargo-llvm-cov", "mdbook", "wasm-bindgen-cli"}


def historic_cargo_installer(command):
    """Recognize official wasm bootstrap and a restricted, ordinary Cargo CLI installation."""
    if re.fullmatch(r"curl https://rustwasm\.github\.io/wasm-pack/installer/init\.sh -sSf \| sh", command.strip()):
        return "wasm-pack", None
    match = re.fullmatch(r"cargo install ([a-z0-9-]+) --version =?(\d+\.\d+\.\d+) --locked", command.strip())
    if match and match[1] in CARGO_TOOLS:
        return match[1], match[2]
    return None


def frozen_cli_layers(plan, base, log):
    """Compile trusted, checksummed CLI sources in an isolated builder stage."""
    stages, copies, pins, tools = [], [], {}, {}
    for job in plan:
        for step in job["steps"]:
            cli = step.get("registry_cli")
            if not cli:
                continue
            tool, version, checksum = cli["tool"], cli["version"], cli["sha256"]
            rust = job["tools"].get("rust")
            if (tool not in CARGO_TOOLS or not EXACT.fullmatch(version) or not re.fullmatch("[a-f0-9]{64}",checksum)
                    or not rust or not EXACT.fullmatch(rust)):
                raise ValueError("invalid or unpinned registry CLI")
            key = (tool,version,rust)
            if key in tools and tools[key]!=checksum:
                raise ValueError("conflicting historical crate checksum")
            tools[key] = checksum
    for n, ((tool,version,rust), checksum) in enumerate(sorted(tools.items())):
        ref = f"rust:{rust}-bookworm"
        pins[ref] = base(ref,log)
        stage = f"registry_cli{n}"
        archive = f"{tool}-{version}.crate"
        stages.extend([f"FROM {pins[ref]} AS {stage}",
            f"RUN curl --retry 3 --fail --location --proto '=https' 'https://static.crates.io/crates/{tool}/{archive}' "
            f"-o /tmp/package.crate && echo '{checksum}  /tmp/package.crate' | sha256sum -c - && "
            f"mkdir /tmp/src && tar -xzf /tmp/package.crate --strip-components=1 -C /tmp/src && "
            f"cargo install --locked --path /tmp/src --root /frozen && test -x /frozen/bin/{tool}"])
        copies.append(f"COPY --from={stage} /frozen/bin/{tool} /opt/frozen-cli/{rust}/{tool}-{version}")
    return stages,copies,pins
