"""Automatic Warm-Snapshot runner_image builder, verify_spec generator, and Harbor 1.4 Separate-Verifier packager (Engine B)."""
from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import shlex
import shutil
import subprocess
import tarfile
import tempfile
import time
from pathlib import Path
from typing import Any

import yaml

from cwci import auditor, compiler, core, runtimes
from cwci.auditor import TEST_OR_DATA_PATH_RE, pair_key, read, save
from cwci.config import mirror_settings
from cwci.core import load_workflow, render_task_instruction
from cwci.gha_engine.normalizer import normalize_repo_workflows

MAX_VERIFIER_SEC = float(os.environ.get("HARDCI_MAX_VERIFIER_SEC", "900.0"))


def test_path(path: str) -> bool:
    return bool(TEST_OR_DATA_PATH_RE.search(path))

GHA_VERIFIER_IMAGE = os.environ.get("CWCI_GHA_VERIFIER_IMAGE", "cwci/gha-verifier:v1")

UNIVERSAL_GHA_TEST_SH = """#!/usr/bin/env bash
set -euo pipefail

# 1. Kernel air-gap self-check (enforced by Harbor [verifier] network_mode = "no-network")
if python3 -c "import urllib.request; urllib.request.urlopen('https://github.com', timeout=2)" 2>/dev/null; then
  echo "FATAL: verifier container has external internet access!" >&2
  exit 1
fi

# 2. Locate agent patch collected by Harbor [[verifier.collect]]
PATCH_FILE=""
if [ -f /tmp/agent_diff.patch ]; then
  PATCH_FILE="/tmp/agent_diff.patch"
else
  PATCH_FILE=$(find /logs/artifacts -name "agent_diff.patch" 2>/dev/null | head -n 1 || true)
fi
if [ -z "$PATCH_FILE" ]; then
  PATCH_FILE="/tmp/empty.patch"
  : > "$PATCH_FILE"
fi

EXTRA_ARGS=()
if [ -s /tests/official_tests.tar ]; then
  EXTRA_ARGS+=(--official-tests /tests/official_tests.tar)
fi

# 3. Execute real normalized `.github/workflows/*.yml` + official tests + Dual-Oracle anti-cheat probes
python3 -m cwci.gha_engine.verifier \\
  --spec /tests/verify_spec.json \\
  --patch "$PATCH_FILE" \\
  --reward-dir /logs/verifier \\
  "${EXTRA_ARGS[@]}"
"""

VERIFIER_COMPOSE_YAML = """services:
  main:
    environment:
      - CWCI_GHA_WORK_ROOT=${CWCI_GHA_WORK_ROOT:-/tmp/cwci_gha_work}
    volumes:
      - /var/run/docker.sock:/var/run/docker.sock
      - ${CWCI_GHA_WORK_HOST_DIR:-/tmp/cwci_gha_work}:${CWCI_GHA_WORK_ROOT:-/tmp/cwci_gha_work}
"""

CGROUP_NPROC_SCRIPT = (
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

HARBOR_SUDO_SCRIPT = (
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

APT_INSTALL_CMD_RE = re.compile(r"apt-get\s+install\b([^\n;&|]+)", re.I)
SAFE_APT_PKG_RE = re.compile(r"^[a-z0-9][a-z0-9.+:-]{1,60}$")


def _git_ls_tree(repo_git: Path, sha: str) -> list[str]:
    res = subprocess.run(
        ["git", "-C", str(repo_git), "ls-tree", "-r", "--name-only", sha],
        capture_output=True,
        text=True,
        timeout=60,
    )
    if res.returncode != 0:
        return []
    return [ln.strip() for ln in res.stdout.splitlines() if ln.strip()]


def _git_show_text(repo_git: Path, sha: str, rel: str, limit: int = 65536) -> str:
    res = subprocess.run(
        ["git", "-C", str(repo_git), "show", f"{sha}:{rel}"],
        capture_output=True,
        timeout=30,
    )
    if res.returncode != 0:
        return ""
    return res.stdout[:limit].decode("utf-8", errors="replace")


def _extract_apt_packages_from_workflows(wf_texts: dict[str, str]) -> list[str]:
    pkgs: set[str] = set()
    for text in wf_texts.values():
        for m in APT_INSTALL_CMD_RE.finditer(text):
            chunk = m.group(1)
            for tok in chunk.replace("\\", " ").split():
                if tok.startswith("-") or "$" in tok or "{" in tok or "}" in tok:
                    continue
                if tok in ("update", "upgrade", "yes", "sudo", "apt-get", "install"):
                    continue
                if SAFE_APT_PKG_RE.fullmatch(tok):
                    pkgs.add(tok)
    # Cap to avoid giant exotic installs from unrelated jobs
    return sorted(pkgs)[:24]


def _pick_cached_or_pinned_version(tool: str, detected: str | None, pins: dict[str, str]) -> str:
    ver = detected or pins.get(tool)
    if tool == "go":
        if ver and re.match(r"^1\.\d+", ver):
            m = re.match(r"^1\.(\d+)", ver)
            if m and int(m.group(1)) >= 22:
                return f"1.{m.group(1)}"
        return "1.26"
    if tool == "python":
        if ver and re.match(r"^3\.(9|10|11|12|13|14)", ver):
            m = re.match(r"^(3\.\d+)", ver)
            if m:
                return m.group(1)
        return "3.12"
    if tool == "node":
        if ver and re.match(r"^(18|20|22|24)\b", ver):
            m = re.match(r"^(\d+)", ver)
            if m:
                return m.group(1)
        return "22"
    if tool == "rust":
        if ver and re.match(r"^1\.\d+", ver):
            return ver
        return "1.100.0"
    if tool == "php":
        if ver and re.match(r"^8\.(2|3|4)", ver):
            m = re.match(r"^(8\.\d+)", ver)
            if m:
                return m.group(1)
        return "8.3"
    if tool == "java":
        if ver and re.match(r"^(17|21)\b", ver):
            return ver
        return "21"
    return ver or "bookworm"


def detect_repo_ecosystems(
    repo_git: Path,
    sha: str,
    wf_texts: dict[str, str],
    candidates: list[dict[str, Any]],
) -> dict[str, Any]:
    """Detect repo languages, pinned versions, package managers, and extra system packages."""
    files = _git_ls_tree(repo_git, sha)
    fset = set(files)
    basenames = {Path(f).name for f in files}
    wf_blob = "\n".join(wf_texts.values())
    pins = runtimes.tool_pins(candidates)

    tools: dict[str, str] = {}
    has_go = "go.mod" in basenames or bool(re.search(r"setup-go|go test\b", wf_blob))
    has_rust = "Cargo.toml" in basenames or bool(re.search(r"rust-toolchain|cargo test\b|cargo nextest", wf_blob))
    has_node = "package.json" in basenames or bool(re.search(r"setup-node|pnpm|yarn|npm (?:ci|test|run)", wf_blob))
    has_python = (
        bool({"pyproject.toml", "setup.py", "setup.cfg", "requirements.txt", "uv.lock"} & basenames)
        or bool(re.search(r"setup-python|setup-uv|pytest\b|unittest\b", wf_blob))
    )
    has_php = "composer.json" in basenames
    has_java = bool({"pom.xml", "build.gradle", "build.gradle.kts"} & basenames)
    has_cpp = bool({"CMakeLists.txt", "meson.build", "configure.ac"} & basenames)

    if has_go:
        go_ver = None
        if "go.mod" in fset:
            gm = _git_show_text(repo_git, sha, "go.mod", 4096)
            m = re.search(r"^go\s+(\d+\.\d+)", gm, re.M)
            if m:
                go_ver = m.group(1)
        m_wf = re.search(r"go-version:\s*['\"]?(\d+\.\d+)", wf_blob)
        if not go_ver and m_wf:
            go_ver = m_wf.group(1)
        tools["go"] = _pick_cached_or_pinned_version("go", go_ver, pins)

    if has_rust:
        rs_ver = None
        if "rust-toolchain.toml" in fset:
            rt = _git_show_text(repo_git, sha, "rust-toolchain.toml", 2048)
            m = re.search(r'channel\s*=\s*"(1\.\d+(?:\.\d+)?)"', rt)
            if m:
                rs_ver = m.group(1)
        tools["rust"] = _pick_cached_or_pinned_version("rust", rs_ver, pins)

    if has_python:
        py_ver = None
        m_wf = re.search(r"python-version:\s*['\"]?(3\.\d+)", wf_blob)
        if m_wf:
            py_ver = m_wf.group(1)
        tools["python"] = _pick_cached_or_pinned_version("python", py_ver, pins)

    if has_node:
        nd_ver = None
        if "package.json" in fset:
            pj_txt = _git_show_text(repo_git, sha, "package.json", 8192)
            m_eng = re.search(r'"engines"\s*:\s*\{[^}]*"node"\s*:\s*"[^"]*?(24|22|20|18)\b', pj_txt, re.S)
            if m_eng:
                nd_ver = m_eng.group(1)
        m_wf = re.search(r"node-version:\s*['\"]?(\d+)", wf_blob)
        if not nd_ver and m_wf:
            nd_ver = m_wf.group(1)
        tools["node"] = _pick_cached_or_pinned_version("node", nd_ver, pins)

    if has_php:
        tools["php"] = _pick_cached_or_pinned_version("php", None, pins)

    if has_java:
        tools["java"] = _pick_cached_or_pinned_version("java", None, pins)

    if not tools:
        tools["python"] = "3.12"

    # Prioritize primary runtime that drives the failing workflow commands
    order = []
    for lang, pat in (
        ("go", r"\bgo\s+(?:test|build|vet|run)\b"),
        ("rust", r"\bcargo\s+(?:test|nextest|check|clippy|build)\b"),
        ("python", r"\b(?:pytest|uv\s+run|python3?\s+-m)\b"),
        ("node", r"\b(?:pnpm|yarn|npm|vitest|jest|bun)\b"),
        ("java", r"\b(?:mvn|gradle|./gradlew)\b"),
        ("php", r"\b(?:phpunit|composer|phpstan)\b"),
    ):
        if lang in tools and re.search(pat, wf_blob):
            order.append(lang)
    for lang in ("go", "rust", "python", "node", "java", "php"):
        if lang in tools and lang not in order:
            order.append(lang)

    apt_pkgs = set(_extract_apt_packages_from_workflows(wf_texts))
    if has_cpp or has_rust or has_python:
        apt_pkgs.update(("build-essential", "pkg-config"))
    if has_rust:
        apt_pkgs.add("clang")
    if has_cpp:
        apt_pkgs.update(("cmake", "ninja-build"))
    if "redis-cli" in wf_blob or "setup-redis" in wf_blob:
        apt_pkgs.add("redis-tools")
    if "setup-mold" in wf_blob or re.search(r"\bmold\b", wf_blob):
        apt_pkgs.add("mold")
    if has_rust:
        for cc_path in (".cargo/config.toml", ".cargo/config"):
            if cc_path in fset:
                cc_txt = _git_show_text(repo_git, sha, cc_path, 8192)
                if "clang" in cc_txt:
                    apt_pkgs.add("clang")
                if "lld" in cc_txt:
                    apt_pkgs.add("lld")
                if "mold" in cc_txt:
                    apt_pkgs.add("mold")

    return {
        "tools": tools,
        "primary": order[0] if order else "python",
        "order": order,
        "has_pnpm": "pnpm-lock.yaml" in basenames or "pnpm" in wf_blob,
        "has_yarn": "yarn.lock" in basenames or "yarn " in wf_blob,
        "has_bun": "bun.lock" in basenames or "bun.lockb" in basenames or "setup-bun" in wf_blob or bool(re.search(r"\bbun\s+(?:install|test|run)\b", wf_blob)),
        "has_uv": "uv.lock" in basenames or "setup-uv" in wf_blob or "uv " in wf_blob,
        "has_golangci": "golangci-lint" in wf_blob,
        "has_nextest": "cargo-nextest" in wf_blob or "cargo nextest" in wf_blob,
        "apt_packages": sorted(apt_pkgs),
        "go_mod_dirs": sorted({str(Path(f).parent) for f in files if Path(f).name == "go.mod"})[:12],
        "pkg_json_dirs": sorted({str(Path(f).parent) for f in files if Path(f).name == "package.json" and "node_modules" not in f})[:8],
    }


def _build_warm_script(eco: dict[str, Any]) -> str:
    ms = mirror_settings()
    lines = [
        "#!/usr/bin/env bash",
        "set -uo pipefail",
        "export DEBIAN_FRONTEND=noninteractive",
        f'export GOPROXY={shlex.quote(ms.get("goproxy") or "https://goproxy.cn,direct")}',
        "export GOSUMDB=off",
    ]
    if ms.get("pypi_index"):
        lines.append(f'export PIP_INDEX_URL={shlex.quote(ms["pypi_index"])}')
        lines.append(f'export UV_DEFAULT_INDEX={shlex.quote(ms["pypi_index"])}')
    if ms.get("npm_registry"):
        lines.append(f'export npm_config_registry={shlex.quote(ms["npm_registry"])}')
        lines.append(f'export YARN_NPM_REGISTRY_SERVER={shlex.quote(ms["npm_registry"])}')
    if ms.get("cargo_mirror"):
        lines.extend([
            "mkdir -p /root/.cargo",
            f"cat <<'CARGO_CFG' > /root/.cargo/config.toml\n"
            "[source.crates-io]\nreplace-with = 'mirror'\n"
            "[source.mirror]\nregistry = \"sparse+https://rsproxy.cn/index/\"\n"
            "[net]\ngit-fetch-with-cli = true\nCARGO_CFG",
        ])

    tools = eco["tools"]
    if "go" in tools:
        go_dirs = eco.get("go_mod_dirs") or ["."]
        lines.append("echo '[cwci-gha-warm] Warming Go modules...'")
        for gd in go_dirs:
            qgd = shlex.quote(gd)
            lines.append(
                f"if [ -f {qgd}/go.mod ]; then (cd {qgd} && timeout 300 go mod download all || timeout 300 go mod download || true); fi"
            )
    if "rust" in tools:
        lines.append("echo '[cwci-gha-warm] Warming Cargo crates...'")
        lines.append("if [ -f Cargo.toml ]; then (timeout 420 cargo fetch --locked || timeout 420 cargo fetch || true); fi")
    if "python" in tools:
        lines.append("echo '[cwci-gha-warm] Warming Python environment & wheels...'")
        lines.append("if [ ! -d /opt/venv ]; then python3 -m venv /opt/venv; fi")
        lines.append('export PATH="/opt/venv/bin:$PATH" VIRTUAL_ENV=/opt/venv')
        lines.append("if command -v uv >/dev/null 2>&1 && [ -f uv.lock ]; then "
                     "UV_PYTHON_DOWNLOADS=automatic timeout 360 uv sync --all-extras --all-groups --frozen || "
                     "UV_PYTHON_DOWNLOADS=automatic timeout 360 uv sync --all-extras || true; fi")
        lines.append("if [ -f pyproject.toml ]; then "
                     "(command -v uv >/dev/null 2>&1 && timeout 360 uv pip install --python /opt/venv/bin/python -e '.[dev,test]' || "
                     "command -v uv >/dev/null 2>&1 && timeout 360 uv pip install --python /opt/venv/bin/python -e . || "
                     "timeout 360 pip install --cache-dir /opt/wheels -e '.[dev,test]' || "
                     "timeout 360 pip install --cache-dir /opt/wheels -e . || true); fi")
        lines.append("for req in requirements.txt requirements-dev.txt requirements-test.txt dev-requirements.txt test-requirements.txt; do "
                     '[ -f "$req" ] && (timeout 240 pip install --cache-dir /opt/wheels -r "$req" || true); done')
        lines.append("pip install --cache-dir /opt/wheels pytest pytest-asyncio || true")
    if "node" in tools:
        lines.append("echo '[cwci-gha-warm] Warming Node/pnpm/yarn caches...'")
        if eco.get("has_pnpm"):
            lines.append("if [ -f pnpm-lock.yaml ]; then "
                         "(command -v pnpm >/dev/null 2>&1 || corepack enable || npm install -g pnpm || true); "
                         "(timeout 300 pnpm fetch --frozen-lockfile || timeout 300 pnpm fetch || true); "
                         "(timeout 300 pnpm install --frozen-lockfile --ignore-scripts || timeout 300 pnpm install --ignore-scripts || true); fi")
        if eco.get("has_yarn"):
            lines.append("if [ -f yarn.lock ]; then "
                         "(corepack enable || true); "
                         "(timeout 300 yarn install --immutable --mode=skip-build || timeout 300 yarn install --frozen-lockfile --ignore-scripts || timeout 300 yarn install --ignore-scripts || true); fi")
        lines.append("if [ -f package-lock.json ]; then (timeout 300 npm ci --ignore-scripts || timeout 300 npm install --ignore-scripts || true); fi")
    if eco.get("has_bun"):
        lines.append("echo '[cwci-gha-warm] Installing Bun and warming bun cache...'")
        lines.append("if ! command -v bun >/dev/null 2>&1; then (npm install -g bun || true); fi")
        lines.append("if command -v bun >/dev/null 2>&1 && ([ -f bun.lock ] || [ -f bun.lockb ]); then (timeout 240 bun install --frozen-lockfile || timeout 240 bun install || true); fi")
    if "php" in tools:
        lines.append("if [ -f composer.json ] && command -v composer >/dev/null 2>&1; then "
                     "(timeout 300 composer install --no-interaction --no-progress || true); fi")
    if "java" in tools:
        lines.append("if [ -f pom.xml ] && command -v mvn >/dev/null 2>&1; then (timeout 300 mvn -B -q dependency:go-offline || true); fi")
        lines.append("if [ -x ./gradlew ]; then (timeout 300 ./gradlew --no-daemon dependencies || true); fi")
    lines.append("exit 0")
    return "\n".join(lines) + "\n"


def generate_gha_dockerfile(
    context: Path,
    eco: dict[str, Any],
    base_fn,
    log,
) -> dict[str, str]:
    """Write a multi-stage Warm-Snapshot Dockerfile for Engine B `runner_image` and return pinned base digests."""
    tools = eco["tools"]
    order = eco["order"]
    pins: dict[str, str] = {}
    stages: list[str] = []
    copies: list[str] = []
    path_parts: list[str] = ["/usr/local/bin", "/usr/bin", "/bin"]

    for idx, tool in enumerate(order):
        ver = tools[tool]
        ref, src_dir = compiler.image_spec(tool, ver)
        if tool == "php":
            ref = runtimes.php_image_ref(ver)
        pins[ref] = base_fn(ref, log)
        stages.append(f"FROM {pins[ref]} AS rt{idx}")
        if idx > 0 and src_dir:
            copies.append(f"COPY --from=rt{idx} {src_dir}/ /opt/runtime/{tool}-{ver}/")
            path_parts.insert(0, f"/opt/runtime/{tool}-{ver}/bin")
            if tool == "rust":
                copies.append(f"COPY --from=rt{idx} /usr/local/rustup/ /usr/local/rustup/")

    if "node" not in tools:
        node_ref = "node:22-bookworm"
        pins[node_ref] = base_fn(node_ref, log)
        stages.append(f"FROM {pins[node_ref]} AS helper_node")
        copies.append("COPY --from=helper_node /usr/local/bin/node /usr/local/bin/node")
        copies.append("COPY --from=helper_node /usr/local/lib/node_modules /usr/local/lib/node_modules")

    if eco.get("has_uv") or "python" in tools:
        uv_ref = "ghcr.io/astral-sh/uv:0.13.10"
        try:
            pins[uv_ref] = base_fn(uv_ref, log)
            stages.append(f"FROM {pins[uv_ref]} AS helper_uv")
            copies.append("COPY --from=helper_uv /uv /uvx /usr/local/bin/")
        except Exception:
            pass

    if eco.get("has_golangci"):
        gl_ref = "golangci/golangci-lint:v2.15.0"
        try:
            pins[gl_ref] = base_fn(gl_ref, log)
            stages.append(f"FROM {pins[gl_ref]} AS helper_gl")
            copies.append("COPY --from=helper_gl /usr/bin/golangci-lint /usr/local/bin/golangci-lint")
        except Exception:
            pass

    if "php" in tools:
        comp_ref = "composer:2"
        pins[comp_ref] = base_fn(comp_ref, log)
        stages.append(f"FROM {pins[comp_ref]} AS helper_composer")
        copies.append("COPY --from=helper_composer /usr/bin/composer /usr/local/bin/composer")

    # Ensure primary runtime bin paths are at front of PATH
    primary = order[0]
    if primary == "go":
        path_parts = ["/go/bin", "/usr/local/go/bin"] + path_parts
    elif primary == "rust":
        path_parts = ["/usr/local/cargo/bin", "/root/.cargo/bin"] + path_parts
    elif primary == "python":
        path_parts = ["/opt/venv/bin", "/usr/local/bin"] + path_parts
    elif primary == "node":
        path_parts = ["/opt/eco-cache/pnpm", "/usr/local/bin"] + path_parts
    if "python" in tools and "/opt/venv/bin" not in path_parts:
        path_parts.insert(0, "/opt/venv/bin")
    if "go" in tools and "/go/bin" not in path_parts:
        path_parts.insert(0, "/go/bin")
    if "rust" in tools and "/root/.cargo/bin" not in path_parts:
        path_parts.insert(0, "/root/.cargo/bin")

    dedup_path = ":".join(dict.fromkeys(path_parts))

    base_pkgs = {"git", "bash", "curl", "ca-certificates", "procps", "jq", "zip", "unzip", "make", "iproute2"}
    base_pkgs.update(eco.get("apt_packages") or ())
    apt_mirror = runtimes.APT_MIRROR
    apt_direct = runtimes.APT_DIRECT

    common = [
        "FROM rt0 AS toolchains",
        *copies,
        "WORKDIR /app",
        "RUN mkdir -p /go/pkg/mod /go/bin /opt/go-build-cache /opt/cargo-target /opt/npm-cache/yarn "
        "/opt/npm-cache/pnpm-store /opt/eco-cache/corepack /opt/eco-cache/uv /opt/eco-cache/uv-python "
        "/opt/wheels /root/.cargo /root/.m2 /root/.npm /opt/composer-cache",
        "RUN " + apt_mirror + " && " + apt_direct + "apt-get -o Acquire::Retries=5 update && "
        + apt_direct + "apt-get install -y --no-install-recommends " + " ".join(sorted(base_pkgs))
        + " && rm -rf /var/lib/apt/lists/*",
    ]
    if "node" not in tools:
        common.append(
            "RUN ln -sf /usr/local/lib/node_modules/npm/bin/npm-cli.js /usr/local/bin/npm && "
            "ln -sf /usr/local/lib/node_modules/npm/bin/npx-cli.js /usr/local/bin/npx || true"
        )

    env_lines = [
        f"ENV PATH=\"{dedup_path}:$PATH\"",
        "ENV GOPATH=/go",
        "ENV GOMODCACHE=/go/pkg/mod",
        "ENV GOCACHE=/opt/go-build-cache",
        "ENV GOPROXY=file:///go/pkg/mod/cache/download",
        "ENV GOSUMDB=off",
        "ENV GOTOOLCHAIN=local",
        "ENV CARGO_HOME=/root/.cargo",
        "ENV CARGO_TARGET_DIR=/opt/cargo-target",
        "ENV CARGO_NET_OFFLINE=true",
        "ENV NPM_CONFIG_CACHE=/opt/npm-cache",
        "ENV NPM_CONFIG_OFFLINE=true",
        "ENV COREPACK_HOME=/opt/eco-cache/corepack",
        "ENV YARN_CACHE_FOLDER=/opt/npm-cache/yarn",
        "ENV YARN_GLOBAL_FOLDER=/opt/npm-cache/yarn",
        "ENV YARN_ENABLE_GLOBAL_CACHE=true",
        "ENV PNPM_STORE_DIR=/opt/npm-cache/pnpm-store",
        "ENV npm_config_store_dir=/opt/npm-cache/pnpm-store",
        "ENV npm_config_cache=/opt/npm-cache",
        "ENV npm_config_manage_package_manager_versions=false",
        "ENV PNPM_MANAGE_PACKAGE_MANAGER_VERSIONS=false",
        "ENV npm_config_engine_strict=false",
        "ENV COREPACK_ENABLE_STRICT=0",
        "ENV PIP_CACHE_DIR=/opt/pip-cache",
        "ENV UV_CACHE_DIR=/opt/eco-cache/uv",
        "ENV UV_PYTHON_INSTALL_DIR=/opt/eco-cache/uv-python",
        "ENV PIP_FIND_LINKS=/opt/wheels",
        "ENV COMPOSER_CACHE_DIR=/opt/composer-cache",
    ]
    if "rust" in tools:
        env_lines.append("ENV RUSTUP_HOME=/usr/local/rustup")
    if "python" in tools:
        env_lines.append("ENV VIRTUAL_ENV=/opt/venv")
    common.extend(env_lines)

    warm_sh = _build_warm_script(eco)
    (context / "warm-gha.sh").write_text(warm_sh, encoding="utf-8")

    warm_stage = [
        "FROM toolchains AS warm",
        "ENV CARGO_NET_OFFLINE=false NPM_CONFIG_OFFLINE=false UV_OFFLINE=0 PIP_NO_INDEX=0",
        "ADD fault.tar /tmp/warm-wrong/",
        "ADD repair.tar /tmp/warm-right/",
        "COPY warm-gha.sh /tmp/warm-gha.sh",
        "RUN cd /tmp/warm-wrong && bash /tmp/warm-gha.sh",
        "RUN cd /tmp/warm-right && bash /tmp/warm-gha.sh",
    ]

    (context / "cgroup-nproc").write_text(CGROUP_NPROC_SCRIPT, encoding="utf-8")
    (context / "harbor-sudo").write_text(HARBOR_SUDO_SCRIPT, encoding="utf-8")

    final_stage = [
        "FROM toolchains",
        "COPY --from=warm /go/pkg/mod/ /go/pkg/mod/",
        "COPY --from=warm /opt/go-build-cache/ /opt/go-build-cache/",
        "COPY --from=warm /opt/npm-cache/ /opt/npm-cache/",
        "COPY --from=warm /opt/eco-cache/ /opt/eco-cache/",
        "COPY --from=warm /opt/wheels/ /opt/wheels/",
        "COPY --from=warm /root/.cargo/ /root/.cargo/",
        "COPY --from=warm /root/.m2/ /root/.m2/",
        "COPY --from=warm /opt/composer-cache/ /opt/composer-cache/",
    ]
    if "python" in tools:
        final_stage.append("COPY --from=warm /opt/venv/ /opt/venv/")
    if "rust" in tools:
        final_stage.append("COPY --from=warm /opt/cargo-target/ /opt/cargo-target/")

    final_stage.extend([
        "COPY cgroup-nproc /usr/local/bin/nproc",
        "COPY harbor-sudo /opt/harbor-sudo",
        "RUN chmod 755 /usr/local/bin/nproc /opt/harbor-sudo && "
        "([ -x /usr/bin/sudo ] || ln -sf /opt/harbor-sudo /usr/local/bin/sudo)",
        "ADD fault.tar /app/",
        "RUN cd /app && rm -rf .git && git init -q --template= . && "
        "git symbolic-ref HEAD refs/heads/main && "
        "git -c core.hooksPath=/dev/null add -f -A && "
        "git -c core.hooksPath=/dev/null -c commit.gpgSign=false "
        "-c user.name=Baseline -c user.email=baseline@localhost commit -qm baseline --allow-empty",
    ])

    (context / "Dockerfile").write_text(
        "\n".join(stages + common + warm_stage + final_stage) + "\n",
        encoding="utf-8",
    )
    return pins


def select_target_workflows_and_jobs(
    dest: Path,
    row: dict[str, Any],
    candidates: list[dict[str, Any]],
    scope: dict[str, Any],
) -> tuple[list[str], dict[str, list[str]], list[list[str]]]:
    """Extract target workflow basenames, required job IDs (+ transitive `needs:`), and historical error fragments."""
    wf_names: list[str] = []
    jobs_map: dict[str, list[str]] = {}
    fragments: list[list[str]] = []

    for cand in candidates:
        # 1. Collect historical diagnostic signatures directly from candidate.json
        for sig_group in (cand.get("signatures") or []):
            clean = [str(x).strip() for x in (sig_group if isinstance(sig_group, list) else [sig_group]) if str(x).strip()]
            if clean and clean not in fragments:
                fragments.append(clean)

        # 2. Extract workflow paths & failed job names from candidate["workflows"] (real schema)
        wf_entries = cand.get("workflows") or []
        if not wf_entries and isinstance(cand.get("workflow"), dict) and cand["workflow"].get("path"):
            wf_entries = [{"workflow": cand["workflow"]["path"], "fault_jobs": cand.get("matching_jobs") or []}]

        target_job_name = str((cand.get("target_job") or {}).get("name") or "")
        for wf_entry in wf_entries:
            if not isinstance(wf_entry, dict):
                continue
            wf_rel = str(wf_entry.get("workflow") or wf_entry.get("path") or "")
            if not wf_rel:
                continue
            wf_base = Path(wf_rel).name
            if wf_base not in wf_names:
                wf_names.append(wf_base)

            wf_file = dest / "wrong" / wf_rel
            wf_doc = load_workflow(wf_file.read_bytes()) if wf_file.is_file() else {}
            all_jobs = (wf_doc.get("jobs") or {}) if isinstance(wf_doc, dict) else {}

            hist_names: set[str] = set()
            if target_job_name:
                hist_names.add(target_job_name)
            for fj in (wf_entry.get("fault_jobs") or []):
                if isinstance(fj, dict) and fj.get("conclusion") == "failure" and fj.get("name"):
                    hist_names.add(str(fj["name"]))
                    for sig_group in (fj.get("signatures") or []):
                        clean = [str(x).strip() for x in (sig_group if isinstance(sig_group, list) else [sig_group]) if str(x).strip()]
                        if clean and clean not in fragments:
                            fragments.append(clean)

            matched_ids: set[str] = set()
            # First trust scope's protected_historical_failure job IDs (already bound accurately!)
            scope_jobs = (scope.get("workflows") or {}).get("wrong", {}).get(wf_rel, {}).get("jobs", {})
            for jid, jinfo in scope_jobs.items():
                if jinfo.get("protected_historical_failure") and jid in all_jobs:
                    matched_ids.add(jid)

            # Fallback: match historical job display names (including matrix expanded names & ${{ matrix.* }})
            if not matched_ids and all_jobs:
                for hname in hist_names:
                    h_low = hname.lower()
                    for jid, jdef in all_jobs.items():
                        if not isinstance(jdef, dict):
                            continue
                        jdisp = str(jdef.get("name") or jid)
                        jdisp_low = jdisp.lower()
                        # Strip template expressions `${{ ... }}` to match static prefix
                        jprefix = re.split(r"\$\{\{", jdisp_low, 1)[0].strip()
                        if (
                            h_low == jid.lower()
                            or h_low == jdisp_low
                            or h_low.startswith(jdisp_low + " (")
                            or h_low.startswith(jid.lower() + " (")
                            or (len(jprefix) >= 6 and h_low.startswith(jprefix))
                        ):
                            matched_ids.add(jid)

            # Include transitive `needs:` dependencies so the job DAG executes completely
            closure = set(matched_ids)
            stack = list(matched_ids)
            while stack:
                cur = stack.pop()
                jdef = all_jobs.get(cur)
                if not isinstance(jdef, dict):
                    continue
                needs = jdef.get("needs")
                deps = [needs] if isinstance(needs, str) else (list(needs) if isinstance(needs, list) else [])
                for d in deps:
                    if d in all_jobs and d not in closure:
                        closure.add(d)
                        stack.append(d)
            if closure:
                prev = set(jobs_map.get(wf_base, []))
                jobs_map[wf_base] = sorted(prev | closure)

    # Fallback: if row["workflows"] keys exist and wf_names is still empty
    if not wf_names:
        for wf_rel in sorted((row.get("workflows") or {}).keys()):
            wf_base = Path(wf_rel).name
            if wf_base not in wf_names:
                wf_names.append(wf_base)

    return wf_names, jobs_map, fragments


def build_auto_test_probe(
    repo_git: Path,
    wrong_sha: str,
    patch_bytes: bytes,
    historical_logs_text: str,
    eco: dict[str, Any],
    historical_fragments: list[list[str]] | None = None,
    workflow_texts: dict[str, str] | None = None,
    jobs_map: dict[str, list[str]] | None = None,
) -> dict[str, Any] | None:
    """Automatically construct a compile-clean runtime failing test_execution_probe for the repo."""
    files = _git_ls_tree(repo_git, wrong_sha)
    if not files:
        return None
    primary = eco.get("primary", "python")
    patch_text = patch_bytes.decode("utf-8", errors="replace")
    patch_files = [
        ln.partition(" b/")[2].strip()
        for ln in patch_text.splitlines()
        if ln.startswith("diff --git a/") and ln.partition(" b/")[2].strip()
    ]
    patch_dirs = {str(Path(f).parent) for f in patch_files}
    frag_blob = "\n".join(str(x) for g in (historical_fragments or ()) for x in g)

    # Prefer test files directly named in historical failure diagnostic fragments first!
    def _rank(path: str) -> tuple[int, int, int, int, str]:
        bn = Path(path).name
        in_frag = 0 if (frag_blob and (path in frag_blob or (len(bn) >= 8 and bn in frag_blob))) else 1
        in_log = 0 if (path in historical_logs_text or (len(bn) >= 10 and bn in historical_logs_text)) else 1
        in_patch = 0 if path in patch_files else (1 if str(Path(path).parent) in patch_dirs else 2)
        depth = len(Path(path).parts)
        return (in_frag, in_log, in_patch, depth, path)

    if primary == "go":
        go_tests = [f for f in files if f.endswith("_test.go") and "/vendor/" not in f and not f.startswith("vendor/")]
        if go_tests:
            best = sorted(go_tests, key=_rank)[0]
            src = _git_show_text(repo_git, wrong_sha, best, 4096)
            m_pkg = re.search(r"^\s*package\s+([A-Za-z0-9_]+)", src, re.M)
            pkg = m_pkg.group(1) if m_pkg else "main"
            probe_rel = str(Path(best).parent / "cwci_runtime_probe_test.go")
            return {
                "create_files": {
                    probe_rel: (
                        f"package {pkg}\n\n"
                        'import "testing"\n\n'
                        "func TestCWCIRuntimeProbe(t *testing.T) {\n"
                        '\tt.Fatal("CWCI_RUNTIME_TEST_PROBE")\n'
                        "}\n"
                    )
                }
            }

    if primary == "rust":
        rs_targets = [
            f for f in files
            if (f.endswith("/src/lib.rs") or f == "src/lib.rs" or f.endswith("/src/main.rs") or f == "src/main.rs")
        ]
        if rs_targets:
            # Prefer crate explicitly targeted by `cargo test -p <crate>` / `--manifest-path <dir>/Cargo.toml`
            # scoped to the target job(s) when `jobs_map` is known, and always prefer `lib.rs` over `main.rs`.
            scoped_chunks: list[str] = []
            for wf_rel, wtxt in (workflow_texts or {}).items():
                wf_base = Path(wf_rel).name
                allowed = (jobs_map or {}).get(wf_base) or (jobs_map or {}).get(wf_rel)
                if allowed:
                    try:
                        wdoc = yaml.safe_load(wtxt) or {}
                        wjobs = wdoc.get("jobs") or {}
                        for jid in allowed:
                            if jid in wjobs:
                                scoped_chunks.append(yaml.safe_dump(wjobs[jid], sort_keys=False))
                        continue
                    except Exception:
                        pass
                scoped_chunks.append(wtxt)
            wf_blob = "\n".join(scoped_chunks)
            targeted_crates = {
                m.group(1).strip().strip("'\"").removeprefix("./").removesuffix("/Cargo.toml")
                for m in re.finditer(r"cargo\s+(?:test|nextest\s+run)[^\n]*?(?:-p|--package|--manifest-path)\s+([A-Za-z0-9_./-]+)", wf_blob)
            }
            def _rs_rank(path: str):
                parts = Path(path).parts
                in_crate = 0 if (targeted_crates and any(c in parts[:-2] or path.startswith(c + "/") for c in targeted_crates)) else 1
                is_main = 1 if path.endswith("main.rs") else 0
                return (in_crate, is_main, *_rank(path))
            best = sorted(rs_targets, key=_rs_rank)[0]
            return {
                "append_files": {
                    best: (
                        "\n#[cfg(test)]\n"
                        "mod _cwci_runtime_test_probe {\n"
                        "    #[test]\n"
                        "    fn must_fail_when_tests_run() {\n"
                        '        assert_eq!(1, 2, "CWCI_RUNTIME_TEST_PROBE");\n'
                        "    }\n"
                        "}\n"
                    )
                }
            }

    if primary == "python":
        py_tests = [
            f for f in files
            if f.endswith(".py") and (Path(f).name.startswith("test_") or Path(f).name.endswith("_test.py"))
        ]
        if py_tests:
            best = sorted(py_tests, key=_rank)[0]
            return {
                "append_files": {
                    best: (
                        "\nimport unittest as _cwci_unittest\n\n"
                        "class _CWCIRuntimeProbeTest(_cwci_unittest.TestCase):\n"
                        "    def test_cwci_runtime_probe(self):\n"
                        '        self.fail("CWCI_RUNTIME_TEST_PROBE")\n\n'
                        "def test_cwci_runtime_probe():\n"
                        '    assert False, "CWCI_RUNTIME_TEST_PROBE"\n'
                    )
                }
            }

    if primary == "node":
        js_tests = [
            f for f in files
            if re.search(r"\.(?:test|spec)\.(?:ts|tsx|js|jsx|mts|mjs|cjs)$", f)
            and "node_modules/" not in f
        ]
        if js_tests:
            best = sorted(js_tests, key=_rank)[0]
            return {
                "append_files": {
                    best: (
                        '\nif (typeof test === "function") {\n'
                        '  test("cwci_runtime_probe", () => { throw new Error("CWCI_RUNTIME_TEST_PROBE"); });\n'
                        '} else if (typeof it === "function") {\n'
                        '  it("cwci_runtime_probe", () => { throw new Error("CWCI_RUNTIME_TEST_PROBE"); });\n'
                        "}\n"
                    )
                }
            }

    return None


def strip_test_hunks_from_patch(patch_text: str) -> str:
    """Keep only non-test production source hunks from a unified git diff (for `developer` control)."""
    chunks = re.split(r"(?=^diff --git )", patch_text, flags=re.M)
    kept: list[str] = []
    for ch in chunks:
        if not ch.startswith("diff --git "):
            continue
        first = ch.splitlines()[0]
        rel = first.partition(" b/")[2].strip()
        if rel and not test_path(rel):
            kept.append(ch)
    return "".join(kept)


def merge_workflow_env_case_insensitive(
    existing: Any,
    overrides: dict[str, str],
) -> dict[str, Any]:
    """Merge workflow `env:` keys case-insensitively (actions/runner rejects case-colliding keys)."""
    merged: dict[str, Any] = {}
    lower_to_key: dict[str, str] = {}
    if isinstance(existing, dict):
        for k, v in existing.items():
            ks = str(k)
            kl = ks.lower()
            if kl in lower_to_key:
                del merged[lower_to_key[kl]]
            merged[ks] = v
            lower_to_key[kl] = ks
    for k, v in overrides.items():
        ks = str(k)
        kl = ks.lower()
        if kl in lower_to_key:
            del merged[lower_to_key[kl]]
        merged[ks] = v
        lower_to_key[kl] = ks
    return merged


def record_once_freeze_image(
    row: dict[str, Any],
    dest: Path,
    context: Path,
    base_tag: str,
    final_tag: str,
    kept_wfs: list[str],
    jobs_map: dict[str, list[str]],
    log,
    *,
    timeout_sec: int = 900,
) -> str:
    """Stage 2.5 Online Runner.Client Record-Once Freeze.

    Runs the repository's real workflows ONLINE once via `Runner.Client -P ci-runner=-self-hosted`
    inside a disposable recording container so the repo's own setup actions / apt-get / pnpm / uv /
    cargo / go commands install every required system tool and dependency into global caches.
    Then strictly wipes `/app`, `/_rec`, `/_work`, `/github`, `/tmp/*`, restores exact clean
    `fail_sha` (`fault.tar`) as a single orphan `baseline` commit, asserts ZERO `pass_sha` leakage,
    commits into `final_tag`, and unconditionally removes the recording container.
    """
    from cwci.gha_engine.runner_engine import EnginePaths

    ep = EnginePaths.from_env()
    rt_root = ep.runner_client.parents[2]
    work_root = ep.shared_work_root
    work_root.mkdir(parents=True, exist_ok=True)

    run_id = hashlib.sha256(f"{row['repository']}:{row['wrong']}:{row['right']}:{time.time_ns()}".encode()).hexdigest()[:12]
    cname = f"cwci-rec-{run_id}"
    stage_dir = Path(tempfile.mkdtemp(prefix=f"rec_stage_{run_id}_", dir=str(work_root)))

    try:
        ms = mirror_settings()
        # Normalize workflows for online Record-Once pass: keep prebaked base toolchains (go/node/python/rust/pnpm)
        # while allowing every real `run:` step (pnpm build, go run linters, cargo/pytest/make) to execute ONLINE!
        norm_wf = stage_dir / "norm_wf"
        normalize_repo_workflows(
            dest / "right",
            norm_wf,
            action_mirror_mode="passthrough",
            runner_label="ci-runner",
            use_prebaked_toolchains=True,
            allowed_workflows=kept_wfs,
            allowed_jobs=jobs_map or None,
            normalize_local_actions_in_place=False,
            online_record_mode=True,
            image_env={
                "CARGO_HOME": "/root/.cargo",
                "GOPROXY": ms.get("goproxy") or "https://goproxy.cn,direct",
                "NPM_CONFIG_CACHE": "/opt/npm-cache",
                "npm_config_store_dir": "/opt/npm-cache/pnpm-store",
                "YARN_CACHE_FOLDER": "/opt/npm-cache/yarn",
                "YARN_GLOBAL_FOLDER": "/opt/npm-cache/yarn",
                "COREPACK_HOME": "/opt/eco-cache/corepack",
                "UV_PYTHON_INSTALL_DIR": "/opt/eco-cache/uv-python",
            },
        )
        proxy_url = os.environ.get("CWCI_GHA_RECORD_PROXY") or os.environ.get("https_proxy") or os.environ.get("http_proxy") or ""
        if "127.0.0.1" in proxy_url or "localhost" in proxy_url:
            for djson in (
                Path("/mnt/sda/home/jiangty9/CrossWorkflowCIBench/dind/etc/daemon.json"),
                Path("/etc/docker/daemon.json"),
            ):
                if djson.is_file():
                    try:
                        dp = (json.loads(djson.read_text(encoding="utf-8")).get("proxies") or {}).get("https-proxy")
                        if dp:
                            proxy_url = str(dp)
                            break
                    except Exception:
                        pass
        no_proxy = os.environ.get("no_proxy") or "localhost,127.0.0.1,::1,10.0.0.0/8,172.16.0.0/12,192.168.0.0/16,goproxy.cn,mirrors.aliyun.com,registry.npmmirror.com"

        # Override offline flags in norm_wf back to online & inject step-level proxy for Record-Once
        # (so Runner.Client itself runs with proxy unset to register locally, while every workflow step has internet!)
        # Note: GitHub Actions YAML `env:` keys are CASE-INSENSITIVE in actions/runner TemplateEvaluator,
        # so we MUST deduplicate case-insensitively (never emit both `http_proxy` and `HTTP_PROXY`!).
        overrides: dict[str, str] = {
            "CARGO_NET_OFFLINE": "false",
            "NPM_CONFIG_OFFLINE": "false",
            "UV_OFFLINE": "0",
            "PIP_NO_INDEX": "0",
            "GOPROXY": ms.get("goproxy") or "https://goproxy.cn,direct",
            "GOTOOLCHAIN": "auto",
            "DEBIAN_FRONTEND": "noninteractive",
            "CI": "true",
            "PNPM_STORE_DIR": "/opt/npm-cache/pnpm-store",
            "npm_config_store_dir": "/opt/npm-cache/pnpm-store",
            "npm_config_manage_package_manager_versions": "false",
            "COREPACK_ENABLE_STRICT": "0",
            "no_proxy": no_proxy,
        }
        if proxy_url:
            overrides["http_proxy"] = proxy_url
            overrides["https_proxy"] = proxy_url
        for wf_f in sorted(norm_wf.glob("*.y*ml")):
            wf_doc = yaml.safe_load(wf_f.read_text(encoding="utf-8", errors="replace"))
            if isinstance(wf_doc, dict):
                if True in wf_doc and "on" not in wf_doc:
                    wf_doc["on"] = wf_doc.pop(True)
                wf_doc["env"] = merge_workflow_env_case_insensitive(wf_doc.get("env"), overrides)
                wf_f.write_text(yaml.safe_dump(wf_doc, sort_keys=False), encoding="utf-8")
        shutil.copy2(context / "fault.tar", stage_dir / "fault.tar")
        shutil.copy2(context / "repair.tar", stage_dir / "repair.tar")
        shutil.copy2(context / "warm-gha.sh", stage_dir / "warm-gha.sh")

        pass_prefix = str(row["right"])[:12]

        # Extract pinned pnpm exact/major version from package.json `packageManager` or workflow YAML
        pnpm_ver = "10"
        pkg_json = dest / "right" / "package.json"
        if pkg_json.is_file():
            m_pm = re.search(r'"packageManager"\s*:\s*"pnpm@(\d+(?:\.\d+)*)', pkg_json.read_text(encoding="utf-8", errors="replace"))
            if m_pm:
                pnpm_ver = m_pm.group(1)
        if pnpm_ver == "10":
            orig_wf_dir = dest / "right" / ".github" / "workflows"
            if orig_wf_dir.is_dir():
                for wf_f in sorted(orig_wf_dir.glob("*.y*ml")):
                    wtxt = wf_f.read_text(encoding="utf-8", errors="replace")
                    m_pv = re.search(r"pnpm/action-setup[^\n]*\n(?:[ \t]+[^\n]*\n){0,4}?[ \t]+version:\s*['\"]?(\d+(?:\.\d+)*)", wtxt)
                    if m_pv:
                        pnpm_ver = m_pv.group(1)
                        break

        docker_cmd = [
            "docker", "run", "-d",
            "--name", cname,
            "--label", "cwci.gha=1",
            "--label", f"cwci.gha.run={run_id}",
            "--cpus", os.environ.get("CWCI_GHA_JOB_CPUS", "4"),
            "--memory", os.environ.get("CWCI_GHA_JOB_MEMORY", "12g"),
            "-e", "DOTNET_SYSTEM_GLOBALIZATION_INVARIANT=1",
            "-e", "RUNNER_ALLOW_RUNASROOT=1",
            "-e", "DEBIAN_FRONTEND=noninteractive",
            "-e", "CI=true",
            "-e", "PNPM_STORE_DIR=/opt/npm-cache/pnpm-store",
            "-e", "npm_config_store_dir=/opt/npm-cache/pnpm-store",
            "-e", "npm_config_manage_package_manager_versions=false",
            "-e", "PNPM_MANAGE_PACKAGE_MANAGER_VERSIONS=false",
            "-e", "npm_config_engine_strict=false",
            "-e", "COREPACK_ENABLE_STRICT=0",
            "-e", "PIP_CACHE_DIR=/opt/pip-cache",
            "-e", "CARGO_NET_OFFLINE=false",
            "-e", "NPM_CONFIG_OFFLINE=false",
            "-e", "UV_OFFLINE=0",
            "-e", "PIP_NO_INDEX=0",
            "-e", f"GOPROXY={ms.get('goproxy') or 'https://goproxy.cn,direct'}",
            "-e", "GOSUMDB=off",
            "-e", "GOTOOLCHAIN=auto",
            "-e", f"NO_PROXY={no_proxy}",
            "-e", f"no_proxy={no_proxy}",
            "-v", f"{rt_root}:/_cwci_rt:ro",
            "-v", f"{stage_dir}:/_cwci_stage:ro",
        ]
        if proxy_url:
            docker_cmd.extend([
                "-e", f"http_proxy={proxy_url}",
                "-e", f"https_proxy={proxy_url}",
                "-e", f"HTTP_PROXY={proxy_url}",
                "-e", f"HTTPS_PROXY={proxy_url}",
            ])
        if ms.get("pypi_index"):
            docker_cmd.extend(["-e", f"PIP_INDEX_URL={ms['pypi_index']}", "-e", f"UV_DEFAULT_INDEX={ms['pypi_index']}"])
        if ms.get("npm_registry"):
            docker_cmd.extend(["-e", f"npm_config_registry={ms['npm_registry']}", "-e", f"YARN_NPM_REGISTRY_SERVER={ms['npm_registry']}"])

        docker_cmd.extend([base_tag, "sleep", str(timeout_sec + 300)])
        subprocess.run(docker_cmd, stdout=log, stderr=subprocess.STDOUT, check=True, timeout=60)

        # Phase 1: Pre-warm base package managers/caches FIRST so online Runner.Client pass reaches EVERY step!
        record_script = f"""set -uo pipefail
mkdir -p /_rec/repo /_rec/art /_rec/logs /_rec/run /_rec/xdg/runner.server /opt/cwci-toolcache
tar -xf /_cwci_stage/repair.tar -C /_rec/repo
git -C /_rec/repo init -q --template= .
git -C /_rec/repo symbolic-ref HEAD refs/heads/main
git -C /_rec/repo -c core.hooksPath=/dev/null add -f -A
git -C /_rec/repo -c core.hooksPath=/dev/null -c commit.gpgSign=false -c gc.auto=0 -c user.name=rec -c user.email=rec@local commit -qm rec --allow-empty

# Pre-install standalone pnpm@<pinned> (avoiding Corepack online shim) & warm caches BEFORE Runner.Client
if find /_rec/repo -maxdepth 3 -name pnpm-lock.yaml 2>/dev/null | grep -q .; then
  npm install -g --force pnpm@{pnpm_ver} || true
  for pdir in $(find /_rec/repo -maxdepth 3 -name pnpm-lock.yaml -exec dirname {{}} \\; 2>/dev/null); do
    (cd "$pdir" && timeout 240 pnpm fetch --frozen-lockfile || timeout 240 pnpm fetch || true)
    (cd "$pdir" && timeout 240 pnpm install --frozen-lockfile --ignore-scripts || timeout 240 pnpm install --ignore-scripts || true)
  done
fi
# Pre-install cargo-nextest binary if referenced by repo workflows
if grep -rqE 'cargo-nextest|cargo nextest' /_cwci_stage/norm_wf /_rec/repo/.github/workflows 2>/dev/null && ! command -v cargo-nextest >/dev/null 2>&1; then
  timeout 120 bash -lc 'curl -LsSf https://get.nexte.st/latest/linux | tar zxf - -C /usr/local/bin' || true
fi
# Pre-populate PEP 517 build-backend wheels into /opt/wheels when Python is present
if command -v python3 >/dev/null 2>&1 && find /_rec/repo -maxdepth 3 \\( -name pyproject.toml -o -name requirements.txt -o -name setup.py \\) 2>/dev/null | grep -q .; then
  mkdir -p /opt/wheels /opt/pip-cache
  timeout 180 python3 -m pip download -d /opt/wheels setuptools wheel hatchling flit-core poetry-core 2>/dev/null || true
fi
(cd /_rec/repo && bash /_cwci_stage/warm-gha.sh) || true
mkdir -p /_rec/wrong_warm && tar -xf /_cwci_stage/fault.tar -C /_rec/wrong_warm
(cd /_rec/wrong_warm && bash /_cwci_stage/warm-gha.sh) || true

cp -a /_cwci_rt/bin/runner_server /_rec/rs
ln -sfn /_cwci_rt/bin/node20 /_rec/xdg/runner.server/node20

echo "[cwci-record-once] Starting online Runner.Client pass for {row['repository']}..."
env -u http_proxy -u https_proxy -u HTTP_PROXY -u HTTPS_PROXY \\
  XDG_DATA_HOME=/_rec/xdg timeout {int(timeout_sec)} /_rec/rs/Runner.Client \\
  -C /_rec/repo \\
  -W /_cwci_stage/norm_wf \\
  -P ci-runner=-self-hosted \\
  --repository {shlex.quote(row['repository'])} \\
  --local-repository actions/checkout@v4=/_cwci_rt/mirrors/actions/actions__checkout__v4 \\
  --local-repository actions/upload-artifact@v4=/_cwci_rt/mirrors/actions/actions__upload-artifact__v4 \\
  --local-repository actions/download-artifact@v4=/_cwci_rt/mirrors/actions/actions__download-artifact__v4 \\
  --local-repository actions/cache@v4=/_cwci_rt/mirrors/actions/actions__cache__v4 \\
  --artifact-output-dir /_rec/art \\
  --log-output-dir /_rec/logs \\
  --runner-directory /_rec/run \\
  --var system.runner.server.allow_dind=false \\
  push || true

# Promote tools installed by setup actions (pnpm, bun, uv, golangci-lint, cargo-nextest, etc.) onto /usr/local/bin
if [ -d /_rec/run/_tool ]; then
  cp -a /_rec/run/_tool/. /opt/cwci-toolcache/ 2>/dev/null || true
fi
# Harvest any wheels downloaded into pip caches during Record-Once into /opt/wheels for offline PIP_FIND_LINKS
mkdir -p /opt/wheels
for pcache in /opt/pip-cache /root/.cache/pip; do
  if [ -d "$pcache" ]; then
    find "$pcache" -type f \\( -name '*.whl' -o -name '*.tar.gz' \\) -exec cp -n {{}} /opt/wheels/ \\; 2>/dev/null || true
  fi
done
for bindir in /opt/cwci-toolcache/*/*/*/bin /opt/cwci-toolcache/*/*/bin /root/setup-pnpm/node_modules/.bin /root/.local/share/pnpm /root/.bun/bin /root/.local/bin /root/.cargo/bin /go/bin /opt/eco-cache/pnpm; do
  if [ -d "$bindir" ]; then
    for exe in "$bindir"/*; do
      [ -f "$exe" ] && [ -x "$exe" ] || continue
      bn=$(basename "$exe")
      if [ ! -e "/usr/local/bin/$bn" ]; then
        ln -sf "$exe" "/usr/local/bin/$bn"
      fi
    done
  fi
done
echo "[cwci-record-once] Record pass finished; starting strict zero-leak sanitization..."
"""
        subprocess.run(
            ["docker", "exec", cname, "bash", "-c", record_script],
            stdout=log, stderr=subprocess.STDOUT, check=False, timeout=timeout_sec + 360,
        )

        # Phase 2: STRICT ZERO-LEAK SANITIZATION + RESET TO CLEAN `fail_sha` + FAIL-CLOSED ASSERTIONS
        sanitize_script = f"""set -euo pipefail
rm -rf /app /_rec /_work /github /tmp/* /tmp/.[!.]* /var/tmp/* /root/.bash_history /root/.gitconfig /root/.aspnet /var/cache/apt/archives/* /var/lib/apt/lists/* 2>/dev/null || true
mkdir -p /app
tar -xf /_cwci_stage/fault.tar -C /app
cd /app
rm -rf .git
git init -q --template= .
git symbolic-ref HEAD refs/heads/main
git -c core.hooksPath=/dev/null add -f -A
git -c core.hooksPath=/dev/null -c commit.gpgSign=false -c gc.auto=0 -c user.name=Baseline -c user.email=baseline@localhost commit -qm baseline --allow-empty
git remote | xargs -r -n1 git remote remove 2>/dev/null || true
git reflog expire --expire=now --all
git gc --force --prune=now --quiet

# Mandatory fail-closed zero-leak assertions before docker commit
COMMIT_CNT=$(git -C /app rev-list --count HEAD)
if [ "$COMMIT_CNT" -ne 1 ]; then
  echo "FATAL ZERO-LEAK ASSERTION: expected 1 orphan baseline commit, got $COMMIT_CNT" >&2
  exit 1
fi
if [ -n "$(git -C /app remote)" ]; then
  echo "FATAL ZERO-LEAK ASSERTION: git remote not empty" >&2
  exit 1
fi
if git -C /app log --all --format='%H %s' | grep -qi {shlex.quote(pass_prefix)}; then
  echo "FATAL ZERO-LEAK ASSERTION: pass_sha prefix leaked into /app/.git" >&2
  exit 1
fi
for forbidden in /_rec /_work /github; do
  if [ -e "$forbidden" ]; then
    echo "FATAL ZERO-LEAK ASSERTION: forbidden recording dir still exists: $forbidden" >&2
    exit 1
  fi
done
echo "[cwci-record-once] Zero-leak assertions PASSED (orphan baseline commit=1, remotes=0, workdirs=clean)."
"""
        subprocess.run(
            ["docker", "exec", cname, "bash", "-c", sanitize_script],
            stdout=log, stderr=subprocess.STDOUT, check=True, timeout=180,
        )

        # Phase 3: Commit clean air-gapped runner_image with offline cache ENV restored
        commit_cmd = [
            "docker", "commit",
            "--change", "WORKDIR /app",
            "--change", "LABEL cwci.gha.record=0",
            "--change", "LABEL cwci.gha.run=",
            "--change", "ENV CARGO_NET_OFFLINE=true",
            "--change", "ENV NPM_CONFIG_OFFLINE=true",
            "--change", "ENV GOPROXY=file:///go/pkg/mod/cache/download",
            "--change", "ENV GOSUMDB=off",
            "--change", "ENV GOTOOLCHAIN=local",
            "--change", "ENV UV_OFFLINE=1",
            "--change", "ENV PIP_NO_INDEX=1",
            "--change", "ENV YARN_ENABLE_GLOBAL_CACHE=true",
            "--change", "ENV PNPM_STORE_DIR=/opt/npm-cache/pnpm-store",
            "--change", "ENV npm_config_store_dir=/opt/npm-cache/pnpm-store",
            "--change", "ENV npm_config_cache=/opt/npm-cache",
            "--change", "ENV npm_config_manage_package_manager_versions=false",
            "--change", "ENV PNPM_MANAGE_PACKAGE_MANAGER_VERSIONS=false",
            "--change", "ENV npm_config_engine_strict=false",
            "--change", "ENV COREPACK_ENABLE_STRICT=0",
            "--change", "ENV PIP_FIND_LINKS=/opt/wheels",
            *(["--change", f"ENV npm_config_registry={ms['npm_registry']}"] if ms.get("npm_registry") else []),
            "--change", "ENV http_proxy=",
            "--change", "ENV https_proxy=",
            "--change", "ENV HTTP_PROXY=",
            "--change", "ENV HTTPS_PROXY=",
            cname,
            final_tag,
        ]
        res = subprocess.run(commit_cmd, capture_output=True, text=True, check=True, timeout=300)
        image_id = res.stdout.strip()
        log.write(f"[cwci-record-once] Committed frozen air-gapped runner_image {final_tag} ({image_id})\n")
        return image_id
    finally:
        subprocess.run(["docker", "rm", "-f", cname], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=30)
        shutil.rmtree(stage_dir, ignore_errors=True)


def build_gha_image(
    row: dict[str, Any],
    dest: Path,
    src: dict[str, Any],
    candidates: list[dict[str, Any]],
    scope: dict[str, Any],
    base_fn,
    fingerprint: str,
    compiler_version: str,
) -> dict[str, Any]:
    """Build a Warm-Snapshot `runner_image` for Engine B (`recipe='gha-runner'`), pre-pulling service images."""
    package = dest / "workflow-build"
    receipt = package / "status.json"
    key = pair_key(row)
    package.mkdir(exist_ok=True)

    prior_receipt = read(receipt) if receipt.exists() else {}
    previous = prior_receipt if prior_receipt.get("fingerprint") == fingerprint else {}
    if (
        previous.get("state") in ("image_ready", "filtered_out")
        or previous.get("retry_after", 0) > time.time()
        or (previous.get("state") == "build_failed" and previous.get("attempt", 0) >= 3)
    ):
        return previous

    wf_names, jobs_map, historical_fragments = select_target_workflows_and_jobs(dest, row, candidates, scope)
    if not wf_names:
        out = dict(
            pair=key, fingerprint=fingerprint, compiler=compiler_version, trees=src["trees"],
            recipe="gha-runner", state="unsupported", reason="no target workflows found for gha-runner",
            updated=time.time(),
        )
        save(receipt, out)
        return out

    # Collect target workflow YAML texts
    wf_texts: dict[str, str] = {}
    for wf_rel in sorted(set(row["workflows"].keys())):
        wf_file = dest / "wrong" / wf_rel
        if wf_file.is_file():
            wf_texts[wf_rel] = wf_file.read_text(encoding="utf-8", errors="replace")

    eco = detect_repo_ecosystems(dest / "source.git", row["wrong"], wf_texts, candidates)

    # Dry-run normalizer on `wrong` tree to discover service images and validate at least 1 kept workflow
    norm_check_dir = package / "gha-norm-check"
    norm_report = normalize_repo_workflows(
        dest / "wrong",
        norm_check_dir,
        runner_label="ci-runner",
        use_prebaked_toolchains=True,
        allowed_workflows=wf_names,
        allowed_jobs=jobs_map or None,
        normalize_local_actions_in_place=False,
    )
    kept_wfs = [w["file"] for w in norm_report.get("workflows", []) if w.get("status") == "kept"]
    if not kept_wfs:
        reasons = "; ".join(f"{w['file']}: {w.get('reason')}" for w in norm_report.get("workflows", []))
        out = dict(
            pair=key, fingerprint=fingerprint, compiler=compiler_version, trees=src["trees"],
            recipe="gha-runner", state="unsupported",
            reason=f"gha normalizer kept 0 workflows ({reasons[:240]})",
            updated=time.time(),
        )
        save(receipt, out)
        return out

    frozen_scope = dest / "workflow-scopes" / (scope["fingerprint"] + ".json")
    coverage = dict(
        required=scope.get("required") or sorted(set(row["workflows"].keys())),
        excluded=scope.get("excluded") or {},
        scope_sha256=hashlib.sha256(frozen_scope.read_bytes()).hexdigest() if frozen_scope.is_file() else "",
        scope_file=str(frozen_scope) if frozen_scope.is_file() else "",
    )
    frozen = package / "generations" / fingerprint
    frozen.mkdir(parents=True, exist_ok=True)
    attempt = previous.get("attempt", 0) + 1
    logpath = frozen / f"build-gha-{attempt}.log"

    common = dict(
        pair=key,
        fingerprint=fingerprint,
        compiler=compiler_version,
        trees=src["trees"],
        recipe="gha-runner",
        coverage=coverage,
        generation=str(frozen),
        ecosystems=eco,
        gha_workflows=kept_wfs,
        gha_jobs=jobs_map,
        historical_fragments=historical_fragments,
        attempt=attempt,
        started=time.time(),
        log=str(logpath),
    )
    save(receipt, dict(common, state="preparing_image"))

    try:
        with logpath.open("w") as log:
            # Pre-pull any service images into DinD so airgap_docker_shim finds them locally
            svc_overrides: dict[str, str] = {}
            for svc_img in norm_report.get("discovered_service_images", []):
                if "${{" in svc_img:
                    continue
                try:
                    base_fn(svc_img, log)
                    svc_overrides[re.escape(svc_img)] = svc_img
                except Exception as exc:
                    log.write(f"[cwci-gha] warning: failed pre-pulling service image {svc_img}: {exc}\n")
            common["service_image_overrides"] = svc_overrides

            context = package / "gha-context"
            if context.exists():
                shutil.rmtree(context)
            context.mkdir(parents=True)
            common["bases"] = generate_gha_dockerfile(context, eco, base_fn, log)

            for side, filename in (("wrong", "fault.tar"), ("right", "repair.tar")):
                with (context / filename).open("wb") as stream:
                    subprocess.run(
                        ["git", "-C", str(dest / "source.git"), "archive", row[side]],
                        stdout=stream, stderr=log, check=True, timeout=300,
                    )

            tag = "hardci-gha:" + hashlib.sha256(fingerprint.encode()).hexdigest()[:20]
            warm_mode = os.environ.get("HARDCI_GHA_WARM_MODE", "record_once").strip().lower()
            save(receipt, dict(common, state="building", tag=tag, warm_mode=warm_mode))
            build_env = {**os.environ, "DOCKER_BUILDKIT": "1"}
            if warm_mode == "record_once":
                base_tag = f"hardci-gha-base:{hashlib.sha256(fingerprint.encode()).hexdigest()[:16]}"
                try:
                    subprocess.run(
                        ["docker", "build", "--pull=false", "--progress=plain", "--target", "toolchains",
                         "-t", base_tag, str(context)],
                        stdout=log, stderr=subprocess.STDOUT, check=True, timeout=600, env=build_env,
                    )
                    # Copy cgroup-nproc and harbor-sudo into base_tag via a tiny 1s overlay build before recording
                    rec_ctx = package / "gha-rec-base"
                    if rec_ctx.exists():
                        shutil.rmtree(rec_ctx)
                    rec_ctx.mkdir(parents=True)
                    shutil.copy2(context / "cgroup-nproc", rec_ctx / "cgroup-nproc")
                    shutil.copy2(context / "harbor-sudo", rec_ctx / "harbor-sudo")
                    (rec_ctx / "Dockerfile").write_text(
                        f"FROM {base_tag}\n"
                        "COPY cgroup-nproc /usr/local/bin/nproc\n"
                        "COPY harbor-sudo /opt/harbor-sudo\n"
                        "RUN chmod 755 /usr/local/bin/nproc /opt/harbor-sudo && "
                        "([ -x /usr/bin/sudo ] || ln -sf /opt/harbor-sudo /usr/local/bin/sudo)\n",
                        encoding="utf-8",
                    )
                    subprocess.run(
                        ["docker", "build", "--pull=false", "--progress=plain", "-t", base_tag, str(rec_ctx)],
                        stdout=log, stderr=subprocess.STDOUT, check=True, timeout=180, env=build_env,
                    )
                    image_id = record_once_freeze_image(
                        row, dest, context, base_tag, tag, kept_wfs, jobs_map, log,
                        timeout_sec=int(os.environ.get("HARDCI_GHA_RECORD_TIMEOUT", "900")),
                    )
                finally:
                    subprocess.run(["docker", "image", "rm", "-f", base_tag], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            else:
                subprocess.run(
                    ["docker", "build", "--pull=false", "--progress=plain", "--iidfile", str(package / "gha-image-id"),
                     "-t", tag, str(context)],
                    stdout=log, stderr=subprocess.STDOUT, check=True, timeout=900, env=build_env,
                )
                image_id = (package / "gha-image-id").read_text().strip()
            done_doc = dict(common, state="image_ready", tag=tag, image=image_id, warm_mode=warm_mode, finished=time.time())
            save(receipt, done_doc)
            return done_doc
    except (subprocess.SubprocessError, OSError, ValueError) as exc:
        fail_doc = dict(
            common,
            state="build_failed",
            error=str(exc),
            finished=time.time(),
            retry_after=time.time() + min(900, 60 * 2 ** (attempt - 1)),
        )
        save(receipt, fail_doc)
        return fail_doc


def publish_gha_task(row: dict[str, Any], build: Path, receipt: dict[str, Any], campaign: Path) -> Path:
    """Package an Engine B (`gha-runner`) Harbor 1.4 Separate-Verifier task + `developer-task` control."""
    from cwci import linter as _linter
    from cwci import packager as _packager

    slug = (
        row["repository"].lower().replace("/", "-")
        + "-" + row["wrong"][:8]
        + "-" + row["right"][:8]
        + "-" + receipt["fingerprint"][:10]
        + "-gha"
    )
    task = campaign / "tasks" / slug
    if task.exists():
        return task

    staging = Path(tempfile.mkdtemp(prefix="pack-gha-", dir=campaign))
    try:
        for sub in ("environment", "tests", "solution"):
            (staging / sub).mkdir()

        candidates = [json.loads(Path(p).read_bytes()) for p in sorted(set(row["workflows"].values()))]
        render_task_instruction(candidates, staging)
        historical_logs_text = "\n".join(
            lp.read_text(encoding="utf-8", errors="replace")
            for lp in sorted((staging / "environment" / "ci_context" / "logs").glob("*.log"))
        )

        patch_path = build / "developer.patch"
        patch_bytes = patch_path.read_bytes()
        patch_text = patch_bytes.decode("utf-8", errors="replace")
        changed_files = [
            ln.partition(" b/")[2].strip()
            for ln in patch_text.splitlines()
            if ln.startswith("diff --git a/") and ln.partition(" b/")[2].strip()
        ]
        touches_workflow = any(f.startswith(".github/") for f in changed_files)

        # Tier-2 (Strategy C): Default backbone is locked fail_sha native full CI.
        # Only overlay pass_sha test files in official_tests.tar when 100% bound to EXISTING public APIs
        # (0 newly added private symbols, 0 newly added unknown exported symbols, 0 white-box mocks).
        test_files_changed = [f for f in changed_files if test_path(f)]
        official_tests_path = staging / "tests" / "official_tests.tar"
        ot_count = 0
        expected_exported_idents: list[str] = []
        priv_violations: dict[str, list[str]] = {}
        wb_violations: dict[str, list[str]] = {}
        if test_files_changed:
            new_private = _packager.extract_new_private_symbols(patch_text)
            new_exported = _packager.extract_new_exported_symbols(patch_text)
            wrong_blobs: dict[str, bytes] = {}
            right_blobs: dict[str, bytes] = {}
            for tf in test_files_changed:
                r_res = subprocess.run(
                    ["git", "-C", str(build / "source.git"), "show", f"{row['right']}:{tf}"],
                    capture_output=True,
                    timeout=30,
                )
                if r_res.returncode == 0 and r_res.stdout:
                    right_blobs[tf] = r_res.stdout
                    w_res = subprocess.run(
                        ["git", "-C", str(build / "source.git"), "show", f"{row['wrong']}:{tf}"],
                        capture_output=True,
                        timeout=30,
                    )
                    if w_res.returncode == 0:
                        wrong_blobs[tf] = w_res.stdout
            ot_paths = sorted(right_blobs.keys())
            kept_paths, priv_violations, wb_violations = _packager.scan_official_tests_quality(
                ot_paths, wrong_blobs, right_blobs, new_private,
            )
            # Strategy C strict filter: exclude any test file referencing newly introduced exported symbols
            # that did not exist in fail_sha (0 unknown new exported symbols -> zero mind-reading).
            strategy_c_kept: list[str] = []
            for p_cand in kept_paths:
                unknown_exp = _packager.find_expected_exported_identifiers(
                    [p_cand],
                    wrong_blobs,
                    right_blobs,
                    new_exported,
                    git_dir=build / "source.git",
                    wrong_sha=row["wrong"],
                    historical_logs_text=historical_logs_text,
                )
                if not unknown_exp:
                    strategy_c_kept.append(p_cand)
            if strategy_c_kept:
                import io
                with tarfile.open(official_tests_path, "w") as tf_out:
                    for rel in strategy_c_kept:
                        data = right_blobs[rel]
                        info = tarfile.TarInfo(name=rel)
                        info.size = len(data)
                        info.mode = 0o644
                        tf_out.addfile(info, io.BytesIO(data))
                ot_count = len(strategy_c_kept)

        # Tier-1 & Tier-3: Check no_piggyback_feature against causal review & wire zero-spoiler behavioral requirements
        reviews_file = campaign.parent / "difficulty-reviews.json"
        _rev_doc: dict[str, Any] = {}
        br_list: list[str] = []
        if reviews_file.is_file():
            try:
                _rev_doc = json.loads(reviews_file.read_bytes()).get(pair_key(row)) or {}
                for _s in (_rev_doc.get("behavioral_requirements") or ()):
                    _txt = str(_s or "").strip()
                    if _txt and not core.validate_behavioral_requirements([_txt]):
                        br_list.append(_txt)
                    if len(br_list) >= 2:
                        break
            except Exception:
                _rev_doc = {}
                br_list = []

        pf_err = _packager.check_no_piggyback_feature(
            patch_text,
            {},
            {"official_tests_overlay_files": ot_count},
            review=_rev_doc if _rev_doc else None,
        )
        if pf_err:
            raise ValueError(f"Tier-1 piggyback-feature check failed: {pf_err}")

        if br_list or expected_exported_idents:
            render_task_instruction(
                candidates,
                staging,
                behavioral_requirements=br_list,
                expected_exported_identifiers=expected_exported_idents,
            )

        tag = receipt["tag"]
        # Agent environment Dockerfile wraps Warm-Snapshot runner_image + read-only /ci_context
        (staging / "environment" / "Dockerfile").write_text(
            f"FROM {tag}\nWORKDIR /app\nCOPY ci_context /ci_context\nRUN chmod -R a-w /ci_context\n",
            encoding="utf-8",
        )

        # Solution
        (staging / "solution" / "solve.sh").write_text(
            '#!/usr/bin/env bash\nset -euo pipefail\ncd /app\ngit apply --whitespace=nowarn /solution/reference.patch\n',
            encoding="utf-8",
        )
        (staging / "solution" / "solve.sh").chmod(0o755)
        shutil.copyfile(patch_path, staging / "solution" / "reference.patch")

        # Auto-generated verify_spec.json + protected fail_sha test files + compile-clean test_execution_probe
        eco = receipt.get("ecosystems") or {}
        wf_texts_for_probe: dict[str, str] = {}
        for wf_rel in sorted(set(row["workflows"].keys())):
            wf_f = build / "wrong" / wf_rel
            if wf_f.is_file():
                wf_texts_for_probe[wf_rel] = wf_f.read_text(encoding="utf-8", errors="replace")
        probe = build_auto_test_probe(
            build / "source.git",
            row["wrong"],
            patch_bytes,
            historical_logs_text,
            eco,
            historical_fragments=receipt.get("historical_fragments") or [],
            workflow_texts=wf_texts_for_probe,
            jobs_map=receipt.get("gha_jobs") or {},
        )
        all_wrong_tests = [f for f in _git_ls_tree(build / "source.git", row["wrong"]) if test_path(f)]
        changed_test_set = set(test_files_changed)
        protected_test_files = sorted(f for f in all_wrong_tests if f not in changed_test_set)
        verify_spec: dict[str, Any] = {
            "task_id": slug,
            "repo_slug": row["repository"],
            "runner_label": "ci-runner",
            "runner_image": tag,
            "workflows": receipt.get("gha_workflows") or [],
            "jobs": receipt.get("gha_jobs") or {},
            "service_image_overrides": receipt.get("service_image_overrides") or {},
            "allow_workflow_edits": bool(touches_workflow),
            "protected_test_files": protected_test_files,
            "always_run_test_probe": bool(probe),
            "test_execution_probe": probe,
            "parallel": 4,
            "timeout_sec": 540,
        }
        if ot_count > 0:
            verify_spec["official_tests_tar"] = "/tests/official_tests.tar"
        (staging / "tests" / "verify_spec.json").write_text(
            json.dumps(verify_spec, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        (staging / "tests" / "test.sh").write_text(UNIVERSAL_GHA_TEST_SH, encoding="utf-8")
        (staging / "tests" / "test.sh").chmod(0o755)
        (staging / "tests" / "docker-compose.yaml").write_text(VERIFIER_COMPOSE_YAML, encoding="utf-8")

        copy_files = ["test.sh", "verify_spec.json"]
        if ot_count > 0:
            copy_files.append("official_tests.tar")
        (staging / "tests" / "Dockerfile").write_text(
            f"FROM {GHA_VERIFIER_IMAGE}\nCOPY {' '.join(copy_files)} /tests/\nRUN chmod +x /tests/test.sh\n",
            encoding="utf-8",
        )

        # Harbor 1.4 Separate-Verifier task.toml
        category = str(row.get("category") or "cross_workflow_ci")
        (staging / "task.toml").write_text(
            f'''schema_version = "1.4"
artifacts = ["/tmp/agent_diff.patch"]

[metadata]
source_repo = {json.dumps(row["repository"])}
fail_sha = {json.dumps(row["wrong"])}
pass_sha = {json.dumps(row["right"])}
category = {json.dumps(category)}
difficulty = "hard"
engine = "gha-runner"

[environment]
cpus = 4
memory_mb = 16384
storage_mb = 65536
network_mode = "no-network"

[agent]
timeout_sec = 5400.0

[verifier]
timeout_sec = {MAX_VERIFIER_SEC}
environment_mode = "separate"
network_mode = "no-network"

[[verifier.collect]]
service = "main"
command = "git -C /app add -N . && git -C /app diff HEAD > /tmp/agent_diff.patch"
''',
            encoding="utf-8",
        )

        stage2_doc = dict(
            pair=pair_key(row),
            engine="gha-runner",
            workflows=verify_spec["workflows"],
            jobs=verify_spec["jobs"],
            allow_workflow_edits=verify_spec["allow_workflow_edits"],
            has_test_execution_probe=bool(probe),
            official_tests_count=ot_count,
            behavioral_requirements_count=len(br_list),
            expected_exported_identifiers=expected_exported_idents,
        )
        save(staging / "stage2-checklist.json", stage2_doc)

        _lint_errors, _lint_warnings = _linter.lint_task(staging)
        save(staging / "lint-report.json", dict(errors=_lint_errors, warnings=_lint_warnings))
        if _lint_errors:
            raise ValueError(f"Static task lint failed ({slug}): " + "; ".join(_lint_errors))

        # Build independent `developer-task` control (applies ONLY non-test production source hunks!)
        control = campaign / "evidence" / slug / "developer-task"
        control.parent.mkdir(parents=True, exist_ok=True)
        temp_control = Path(tempfile.mkdtemp(dir=control.parent))
        try:
            shutil.copytree(staging, temp_control, dirs_exist_ok=True)
            prod_only_patch = strip_test_hunks_from_patch(patch_text)
            if prod_only_patch.strip():
                (temp_control / "solution" / "reference.patch").write_text(prod_only_patch, encoding="utf-8")
            if not control.exists():
                temp_control.rename(control)
        finally:
            if temp_control.exists():
                shutil.rmtree(temp_control)

        save(
            staging / "environment.lock.json",
            dict(
                engine="gha-runner",
                repository=row["repository"],
                fault=row["wrong"],
                repair=row["right"],
                image_tag=tag,
                image=receipt["image"],
                bases=receipt.get("bases") or {},
                network="none",
                historical_fragments=receipt.get("historical_fragments") or [],
                coverage=receipt.get("coverage") or {},
                developer_task=str(control),
                workflows=sorted(row["workflows"]),
                developer_patch_sha256=hashlib.sha256(patch_bytes).hexdigest(),
                stage2_checklist=stage2_doc,
            ),
        )
        task.parent.mkdir(parents=True, exist_ok=True)
        staging.rename(task)
        return task
    finally:
        if staging.exists():
            shutil.rmtree(staging)


def assess_gha_side(side: str, wanted: int, jobs: Path, cfg: dict[str, Any]) -> str:
    """Assess nop/oracle/developer Harbor Separate-Verifier result with historical diagnostic anchor verification."""
    from cwci import packager as _packager

    f = jobs / (side + ".json")
    if not f.exists():
        return "evaluating"
    result = json.loads(f.read_bytes())
    if result.get("state") != "scored":
        return side + "_execution_error"
    if result.get("reward") != wanted:
        return side + "_unexpected_reward"

    logs_dir = Path(result["result"]).parent / "verifier"
    verdict_file = logs_dir / "gha_verdict.json"
    if not verdict_file.is_file():
        return side + "_missing_gha_verdict"
    verdict = json.loads(verdict_file.read_text(encoding="utf-8"))
    ci_eval = verdict.get("ci_evaluation") or {}

    if side == "nop":
        if ci_eval.get("all_passed"):
            return "nop_unexpected_job_outcome"
        if not ci_eval.get("job_outcomes"):
            return "nop_zero_jobs_executed"
        ci_log_file = logs_dir / "gha_logs" / "ci_evaluation.log"
        ci_log = ci_log_file.read_text(encoding="utf-8", errors="replace") if ci_log_file.is_file() else ""
        if _packager.OFFLINE_ENV_ERROR_RE.search(ci_log):
            return "nop_offline_env_error"
        fragments = cfg.get("historical_fragments") or []
        if fragments and not _packager._matches_historical_diagnostic(ci_log, fragments):
            return "historical_diagnostic_mismatch"
        return "ok"

    # oracle & developer MUST have PASS verdict (and probe passed when configured)
    if verdict.get("verdict") != "PASS":
        return f"{side}_{str(verdict.get('verdict') or 'failed').lower()}"
    return "ok"
