"""Repository-wide multi-workflow scope analyzer, matrix/step planner, and Dockerfile/verifier synthesizer."""
from __future__ import annotations

from fnmatch import fnmatchcase
import hashlib
from itertools import product
import json
import os
from pathlib import Path, PurePosixPath
import re
import shlex
import subprocess

from cwci.auditor import pair_key
from cwci.config import FILTERS
from cwci.core import Unsupported, load_workflow, save, step_shell
import cwci.runtimes as _runtimes
from cwci.runtimes import compile_job, directories


# --- [workflow_plan] ---
from itertools import product
import hashlib
import json
from pathlib import PurePosixPath
import re
import shlex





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
GITHUB_WORKSPACE_REF = re.compile(r"\$\{\{\s*github\.workspace\s*\}\}")
RUNNER_TEMP_REF = re.compile(r"\$\{\{\s*runner\.temp\s*\}\}")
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
        if not isinstance(options, dict):
            return False
        return (re.fullmatch(r"slackapi/slack-github-action@(?:v2(?:\.\d+){0,2}|[0-9a-f]{40})", ref) is not None
                and set(options) == {"webhook","webhook-type","payload"}
                and options["webhook-type"] == "incoming-webhook"
                and re.fullmatch(r"\$\{\{\s*secrets\.[A-Z_]+\s*\}\}", str(options["webhook"])) is not None)
    wf_env = wf.get("env") if isinstance(wf.get("env"), dict) else {}
    job_env = job.get("env") if isinstance(job.get("env"), dict) else {}
    step_env = step.get("env") if isinstance(step.get("env"), dict) else {}
    env = {**wf_env, **job_env, **step_env}
    if not re.fullmatch(r"\$\{\{\s*secrets\.SLACK_WEBHOOK(?:_URL)?\s*\}\}", str(env.get("SLACK_WEBHOOK",""))):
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
    "~/.npm": r"npm (?:ci|install)\b",
    "~/.cache/pip": r"(?:python(?:3)? -m pip|pip3?|uv pip) install\s+",
    "~/.cache/uv": r"\buv (?:sync|pip|run|venv)\b",
    ".uv-cache": r"\buv (?:sync|pip|run|venv)\b",
    "~/.cache/poetry": r"\bpoetry\s+",
    "~/.cache/pdm": r"\bpdm\s+",
    "~/.cache/pnpm": r"\bpnpm (?:install|i|test|build)\b",
    "~/.local/share/pnpm": r"\bpnpm (?:install|i|test|build)\b",
    "~/.pnpm-store": r"\bpnpm (?:install|i|test|build)\b",
    "~/.cache/yarn": r"\byarn(?:\s|$)",
    "~/.yarn": r"\byarn(?:\s|$)",
    "~/.composer/cache": r"\bcomposer (?:install|update)\b",
    "~/.cache/composer": r"\bcomposer (?:install|update)\b",
    "~/.cargo": r"\bcargo (?:build|test|check|clippy|nextest)\b",
    "~/.cargo/registry": r"\bcargo (?:build|test|check|clippy|nextest)\b",
    "~/.cargo/git": r"\bcargo (?:build|test|check|clippy|nextest)\b",
    "~/.rustup": r"\b(?:cargo|rustc|rustup)\b",
    "target": r"\bcargo (?:build|test|check|clippy|nextest)\b",
    "~/.gradle/caches": r"(?:gradle|\./gradlew)\s+",
    "~/.gradle": r"(?:gradle|\./gradlew)\s+",
    "~/.sbt": r"\bsbt\b",
    "~/.ivy2": r"\bsbt\b",
    "~/.cache/pre-commit": r"\bpre-commit\b",
    "~/.cache/ccache": r"\b(?:cmake|make|ninja|meson|cc|gcc|clang|g\+\+|cargo|ctest)\b",
    "~/.cache/sccache": r"\b(?:cmake|make|ninja|meson|cargo|rustc)\b",
    "~/.cache/bazel": r"\bbazel\b",
    "~/.cache/turborepo": r"\b(?:turbo|pnpm|npm|yarn)\b",
    ".turbo": r"\b(?:turbo|pnpm|npm|yarn)\b",
    ".pytest_cache": r"\bpytest\b",
    ".mypy_cache": r"\bmypy\b",
    ".ruff_cache": r"\bruff\b",
    "~/go/pkg/mod": r"\bgo (?:mod download|build|test|vet)\b",
    "~/.cache/go-build": r"\bgo (?:build|test|vet)\b",
    "~/.m2": r"(?:mvn|\./mvnw)\s+",
}

# On-demand dependency caches: Go, Maven, Gradle, Cargo and sbt fetch missing modules automatically
# whenever they build, so restored content only saves download time and never changes semantics
# (the offline image pre-warms them). A cold cache is safe whenever an unconditional command runs
# after it, even through a wrapper script (e.g. `./tests/tests_all.sh`).
PURE_DEPENDENCY_CACHES = {
    "~/go/pkg/mod", "~/.cache/go-build", "~/.m2", "~/.m2/repository",
    "~/.cargo/registry", "~/.cargo/git", "~/.gradle/caches", "~/.gradle/wrapper",
    "~/.ivy2", "~/.sbt",
}

HARMLESS_BUILD_CACHE_ACTIONS = {
    "Swatinem/rust-cache",
    "mozilla-actions/sccache-action",
    "hendrikmuhs/ccache-action",
    "jlumbroso/free-disk-space",
    "easimon/maximize-build-space",
    "endersonmenezes/free-disk-space",
    "step-security/harden-runner",
}

TAIKI_TOOL_ALIASES = {
    "nextest": "cargo-nextest",
    "cargo-nextest": "cargo-nextest",
    "hack": "cargo-hack",
    "cargo-hack": "cargo-hack",
    "deny": "cargo-deny",
    "cargo-deny": "cargo-deny",
    "llvm-cov": "cargo-llvm-cov",
    "cargo-llvm-cov": "cargo-llvm-cov",
    "audit": "cargo-audit",
    "cargo-audit": "cargo-audit",
    "taplo": "taplo-cli",
    "taplo-cli": "taplo-cli",
    "just": "just",
    "cargo-expand": "cargo-expand",
    "cargo-semver-checks": "cargo-semver-checks",
    "cargo-msrv": "cargo-msrv",
    "cargo-make": "cargo-make",
    "cargo-binstall": "cargo-binstall",
    "wasm-pack": "wasm-pack",
    "wasm-bindgen-cli": "wasm-bindgen-cli",
    "mdbook": "mdbook",
    "cbindgen": "cbindgen",
    "sqlx-cli": "sqlx-cli",
}


def _parse_taiki_tools(step, resolve_fn):
    ref = str(step.get("uses", "") or "")
    action, _, rev = ref.partition("@")
    if action != "taiki-e/install-action" or "id" in step:
        return None
    opts = step.get("with") or {}
    if set(opts) - {"tool", "checksum"}:
        return None
    raw = resolve_fn(opts["tool"]) if "tool" in opts else rev
    if not raw or re.fullmatch(r"v\d+(?:\.\d+)*|[0-9a-f]{40}", raw):
        return None
    tools = []
    for item in re.split(r"[\s,]+", raw.strip()):
        if not item:
            continue
        name, _, ver = item.partition("@")
        crate = TAIKI_TOOL_ALIASES.get(name.strip().lower())
        if not crate:
            return None
        if ver and not re.fullmatch(r"\d+(?:\.\d+){0,2}", ver):
            return None
        tools.append(f"{crate}@{ver}" if ver else crate)
    return tools or None

HARMLESS_REPORT_ACTIONS = {
    "coverallsapp/github-action",
    "dorny/test-reporter",
    "EnricoMi/publish-unit-test-result-action",
    "mikepenz/action-junit-reporter",
    "phoenix-actions/test-reporting",
}


def _is_cache_miss_guard(expr, cache_id):
    """True iff `expr` strictly gates a step on a cold cache miss (`steps.<id>.outputs.cache-hit != 'true'`)."""
    text = str(expr or "").strip()
    if text.startswith("${{") and text.endswith("}}"):
        text = text[3:-2].strip()
    pat = re.escape(cache_id)
    return bool(re.fullmatch(
        rf"steps\.{pat}\.outputs\.cache-hit\s*(?:!=\s*['\"]true['\"]|==\s*['\"]false['\"])",
        text,
        re.I,
    ))


def _is_readonly_diagnostic_step(step):
    """True for pure read-only host diagnostic steps gated on `always()` or `failure()` (e.g. `df -h`, `du -sh`)."""
    if not isinstance(step, dict) or "uses" in step or "id" in step or "run" not in step or "if" not in step:
        return False
    cond = str(step.get("if") or "").strip()
    if cond.startswith("${{") and cond.endswith("}}"):
        cond = cond[3:-2].strip()
    if cond not in ("always()", "failure()"):
        return False
    cmd = str(step.get("run") or "").strip()
    if not cmd:
        return False
    # Reject any file writes/redirections other than `/dev/null` and any command substitution.
    cleaned = re.sub(r"(?:\d?>|&>)\s*/dev/null", "", cmd)
    if re.search(r"[<>`]|[$]\(", cleaned):
        return False
    allowed_bins = {
        "df", "du", "free", "ls", "echo", "env", "printenv", "uname", "uptime",
        "ps", "lscpu", "nproc", "true", "cat", "head", "tail", "sort", "grep",
        "awk", "wc", "pwd", "id", "whoami", "date",
    }
    saw_cmd = False
    for line in cleaned.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        for seg in re.split(r"\s*(?:&&|\|\||[;|])\s*", line):
            seg = seg.strip().lstrip("(").rstrip(")").strip()
            if not seg:
                continue
            try:
                toks = shlex.split(seg)
            except ValueError:
                return False
            if not toks:
                continue
            idx = 0
            while idx < len(toks) and re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*=.*", toks[idx]):
                idx += 1
            if idx < len(toks) and toks[idx] == "sudo":
                idx += 1
            if idx >= len(toks):
                return False
            head = toks[idx]
            if head not in allowed_bins:
                return False
            if head == "cat" and any(not a.startswith(("/proc/", "/sys/", "-")) for a in toks[idx + 1:]):
                return False
            saw_cmd = True
    return saw_cmd


def _parse_step_timeout(step, values, static_env):
    """Parse static positive integer `timeout-minutes` on a step (1..360)."""
    raw = step.get("timeout-minutes")
    if raw is None or isinstance(raw, bool):
        return None
    val = resolve(str(raw), values, static_env).strip()
    if re.fullmatch(r"\d+", val):
        mins = int(val)
        if 1 <= mins <= 360:
            return mins
    return None


def download_cache(wf, job, index):
    """A cold download cache is possible only when its consumer can populate it."""
    step = job["steps"][index]
    opts = step.get("with", {})
    action_name = step.get("uses", "").partition("@")[0]
    if action_name in HARMLESS_BUILD_CACHE_ACTIONS:
        sid = step.get("id")
        if sid and re.search(r"\bsteps\s*(?:\[|\*|\)|\.\s*(?:" + re.escape(sid) + r"\b|\*))", str(wf), re.I):
            return False
        return set(step) <= {"name", "uses", "id", "with", "if", "continue-on-error"}
    if action_name == "actions/cache/save":
        # Write-only cache uploads never produce artifacts consumed by the current job.
        return (
            "id" not in step
            and set(step) <= {"name", "uses", "with", "if", "continue-on-error"}
            and str(opts.get("fail-on-cache-miss", "false")).lower() != "true"
        )
    if (action_name not in {"actions/cache","actions/cache/restore"}
            or set(step) - {"name","uses","id","with","if","continue-on-error"}
            or set(opts) - {"path","key","restore-keys","lookup-only","enableCrossOsArchive","save-always","fail-on-cache-miss"}
            or str(opts.get("fail-on-cache-miss", "false")).lower() == "true"
            or not opts.get("key")):
        return False
    sid = step.get("id")
    if sid:
        sid_re = re.compile(r"\bsteps\s*(?:\[|\*|\)|\.\s*(?:" + re.escape(sid) + r"\b|\*))", re.I)
        # Allow `sid` only when every non-`actions/cache/save` reference in the workflow is a
        # cold-cache-miss step guard (`if: steps.<sid>.outputs.cache-hit != 'true'`) in this job.
        for jn, jd in (wf.get("jobs") or {}).items():
            if not isinstance(jd, dict):
                continue
            other_meta = {k: v for k, v in jd.items() if k != "steps"}
            if sid_re.search(str(other_meta)):
                return False
            for idx2, s2 in enumerate(jd.get("steps") or []):
                if not isinstance(s2, dict):
                    continue
                if jd is job and idx2 == index:
                    continue
                if str(s2.get("uses", "")).partition("@")[0] == "actions/cache/save":
                    continue
                s2_no_if = {k: v for k, v in s2.items() if k != "if"}
                if sid_re.search(str(s2_no_if)):
                    return False
                if "if" in s2 and sid_re.search(str(s2["if"])):
                    if jd is not job or not _is_cache_miss_guard(s2["if"], sid):
                        return False
    paths = [p.strip().rstrip("/") for p in opts.get("path","").splitlines() if p.strip()]
    remaining = job["steps"][index+1:]
    def _step_cmd(s):
        if s.get("run"):
            return str(s["run"])
        u = str(s.get("uses", "")).partition("@")[0]
        w = s.get("with") or {}
        if u in ("nick-fields/retry", "wandalen/wretry.action"):
            return str(w.get("command", ""))
        if u == "actions-rs/cargo":
            return f"cargo {w.get('command', '')} {w.get('args', '')}"
        return ""

    def _runs_on_cold_cache(s):
        if s.get("continue-on-error"):
            return False
        if not s.get("if"):
            return True
        return bool(sid and _is_cache_miss_guard(s["if"], sid))

    def populated(p):
        if p in DOWNLOAD_CACHE and any(_runs_on_cold_cache(s)
                                       and re.search(DOWNLOAD_CACHE[p], _step_cmd(s)) for s in remaining):
            return True
        if (p in PURE_DEPENDENCY_CACHES
                or p.startswith(("~/.cargo/", "$HOME/.cargo/", "~/.m2/", "$HOME/.m2/", "~/go/pkg/mod", "~/.gradle/"))
                or p == "target" or p.endswith("/target")):
            return any(_runs_on_cold_cache(s) and s.get("run") for s in remaining)
        if p == "node_modules" or p.endswith("/node_modules"):
            return any(_runs_on_cold_cache(s)
                       and re.search(r"\b(?:npm\s+(?:ci|install)|pnpm\s+install|yarn\s+install|bun\s+install)\b", _step_cmd(s))
                       for s in remaining)
        if p in DOWNLOAD_CACHE:
            return False
        if p.startswith("~/.cache/huggingface"):
            return any(_runs_on_cold_cache(s)
                       and re.search(r"\b(?:pytest|python(?:3)? -m (?:pytest|unittest)|uv run\b[^\n]*pytest|make[ \t]+test(?:-[\w-]+)?)\b", _step_cmd(s)) for s in remaining)
        if p.startswith("~/.cache/") or p.startswith("$HOME/.cache/"):
            return any(_runs_on_cold_cache(s) and _step_cmd(s) for s in remaining)
        if p == ".venv" or p.endswith("/.venv"):
            unconditional = "\n".join(_step_cmd(s) for s in remaining if _runs_on_cold_cache(s))
            return bool(re.search(r"\b(?:(?:venv|virtualenv)\s+\.venv|uv\s+(?:venv|sync))\b", unconditional)
                        and re.search(r"\b(?:pip3?\s+install|uv\s+(?:pip\s+install|sync))\b", unconditional))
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
    result = GITHUB_WORKSPACE_REF.sub("$GITHUB_WORKSPACE", result)
    result = RUNNER_TEMP_REF.sub("$RUNNER_TEMP", result)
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


def _resolve_inputs_expr(obj, inputs_map):
    """Recursively substitute static ${{ inputs.<name> }} expressions inside a local reusable workflow."""
    if isinstance(obj, str):
        def _sub(match):
            key = match.group(1)
            if key not in inputs_map:
                raise Unsupported(f"unresolved reusable workflow input {key!r}")
            return str(inputs_map[key])
        return re.sub(r"\$\{\{\s*inputs\.([\w-]+)\s*\}\}", _sub, obj)
    if isinstance(obj, list):
        return [_resolve_inputs_expr(x, inputs_map) for x in obj]
    if isinstance(obj, dict):
        return {k: _resolve_inputs_expr(v, inputs_map) for k, v in obj.items()}
    return obj


def _eval_composite_if(expr, values):
    """Evaluate simple static step conditions inside a local composite action after inputs substitution."""
    text = str(expr).strip()
    if text.startswith("${{") and text.endswith("}}"):
        text = text[3:-2].strip()
    if text in ("true", "false"):
        return text == "true"
    lit = re.fullmatch(r"(['\"])([^'\"]*)\1\s*(==|!=)\s*(['\"])([^'\"]*)\4", text)
    if lit:
        same = lit.group(2).casefold() == lit.group(5).casefold()
        return same if lit.group(3) == "==" else not same
    bare = re.fullmatch(r"([A-Za-z0-9_.-]+)\s*(==|!=)\s*(['\"])([^'\"]*)\3", text)
    if bare:
        same = bare.group(1).casefold() == bare.group(4).casefold()
        return same if bare.group(2) == "==" else not same
    return _runtimes.linux_condition(expr, values)


def _expand_local_composite_steps(step, read_file, values, static_env, *, depth=0):
    """Recursively expand a local composite action (`uses: ./.github/actions/...`) into flat sub-steps."""
    if read_file is None or depth >= 3 or "id" in step:
        return None
    uses = str(step.get("uses", "") or "").strip()
    if not uses.startswith("./"):
        return None
    rel = uses.removeprefix("./").rstrip("/")
    if not rel or ".." in PurePosixPath(rel).parts:
        return None
    raw = None
    for cand in (f"{rel}/action.yml", f"{rel}/action.yaml"):
        try:
            raw = read_file(cand)
            if raw:
                break
        except Exception:
            continue
    if not raw:
        return None
    try:
        meta = load_workflow(raw)
    except Exception:
        return None
    runs = meta.get("runs") if isinstance(meta, dict) else None
    if not isinstance(runs, dict) or str(runs.get("using", "")).strip() != "composite" or not isinstance(runs.get("steps"), list):
        return None
    inputs_map = {}
    for k, spec in (meta.get("inputs") or {}).items():
        if isinstance(spec, dict) and "default" in spec and spec["default"] is not None:
            val = spec["default"]
            inputs_map[k] = ("true" if val else "false") if isinstance(val, bool) else str(val)
        elif isinstance(spec, dict):
            inputs_map[k] = ""
    for k, v in (step.get("with") or {}).items():
        if v is not None:
            if isinstance(v, bool):
                inputs_map[k] = "true" if v else "false"
            else:
                try:
                    inputs_map[k] = resolve(v, values, static_env)
                except Unsupported:
                    inputs_map[k] = str(v)
    parent_env = dict(step.get("env") or {})
    flat = []
    for raw_sub in runs["steps"]:
        if not isinstance(raw_sub, dict):
            continue
        sub = _resolve_inputs_expr(raw_sub, inputs_map)
        if "if" in sub:
            cond = _eval_composite_if(sub["if"], values)
            if cond is False:
                continue
            if cond is True:
                sub = {k: v for k, v in sub.items() if k != "if"}
        if parent_env:
            sub = {**sub, "env": {**parent_env, **(sub.get("env") or {})}}
        sub_uses = str(sub.get("uses", "") or "").strip()
        if sub_uses.startswith("./"):
            nested = _expand_local_composite_steps(sub, read_file, values, static_env, depth=depth + 1)
            if nested is None:
                return None
            flat.extend(nested)
        else:
            flat.append(sub)
    return flat


def _expand_local_reusable_jobs(wf, read_file):
    """Statically inline same-repo reusable workflows (`uses: ./.github/workflows/...`) when read_file is available."""
    if read_file is None or not isinstance(wf, dict) or not isinstance(wf.get("jobs"), dict):
        return wf
    expanded_jobs = {}
    changed = False
    for job_id, job in wf["jobs"].items():
        if not isinstance(job, dict):
            expanded_jobs[job_id] = job
            continue
        uses = str(job.get("uses", "") or "").strip()
        if not uses.startswith("./.github/workflows/") or "steps" in job:
            expanded_jobs[job_id] = job
            continue
        if job.get("secrets") and job.get("secrets") != "inherit":
            expanded_jobs[job_id] = job
            continue
        rel_path = uses.removeprefix("./")
        try:
            raw = read_file(rel_path)
            callee = load_workflow(raw) if raw else None
        except Exception:
            callee = None
        if not isinstance(callee, dict) or not isinstance(callee.get("jobs"), dict):
            expanded_jobs[job_id] = job
            continue
        wf_call = callee.get("on", {}).get("workflow_call", {}) if isinstance(callee.get("on"), dict) else {}
        input_defs = (wf_call.get("inputs") or {}) if isinstance(wf_call, dict) else {}
        inputs_map = {}
        for k, spec in input_defs.items():
            if isinstance(spec, dict) and "default" in spec and spec["default"] is not None:
                val = spec["default"]
                inputs_map[k] = ("true" if val else "false") if isinstance(val, bool) else str(val)
        for k, v in (job.get("with") or {}).items():
            if v is not None:
                inputs_map[k] = ("true" if v else "false") if isinstance(v, bool) else str(v)
        caller_env = {**(callee.get("env") or {}), **(job.get("env") or {})}
        try:
            for sub_id, sub_job in callee["jobs"].items():
                if not isinstance(sub_job, dict):
                    continue
                resolved_sub = _resolve_inputs_expr(sub_job, inputs_map)
                if caller_env:
                    resolved_sub = {**resolved_sub, "env": {**caller_env, **(resolved_sub.get("env") or {})}}
                if "strategy" in job and "strategy" not in resolved_sub:
                    resolved_sub["strategy"] = job["strategy"]
                expanded_jobs[f"{job_id}__{sub_id}"] = resolved_sub
            changed = True
        except Unsupported:
            expanded_jobs[job_id] = job
    return {**wf, "jobs": expanded_jobs} if changed else wf


def plan_workflow(path, source, read_file=None, *, blocked=None, pins=None, adapters=None):
    wf = _expand_local_reusable_jobs(load_workflow(source), read_file)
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
    r"|ls-files(?:[ \t]+(?:--cached|-z))*)"
    # Optional working-tree pathspec, e.g. `git diff --exit-code -- src/web/assets`.
    r"(?:[ \t]+--(?:[ \t]+[A-Za-z0-9_./*-]+)+)?[ \t]*(?=$|[;|&)\n])"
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
        pass
        services = _runtimes.service_plan(raw)
        job = _runtimes.resolve_port_expressions({k: v for k, v in job.items() if k != "services"}, services)
        if wf.get("env"):
            wf = {**wf, "env": _runtimes.resolve_port_expressions(wf["env"], services)}
    if php:
        pass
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
        taiki_installs = []
        excluded_cache_ids = set()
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
            model_ops = _runtimes.step_ops(adapters,path,job_id,i,step)
            if download_cache(wf,job,i):
                if step.get("id"):
                    excluded_cache_ids.add(step["id"])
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
            if _is_readonly_diagnostic_step(step):
                steps.append(dict(kind="excluded", name=resolve(step.get("name") or "diagnostic step", values, step_static_env),
                                  reason="read-only host diagnostic step gated on always()/failure()"))
                continue
            if "if" in step:
                expr = str(step["if"]).strip()
                if any(_is_cache_miss_guard(expr, cid) for cid in excluded_cache_ids):
                    condition = True
                else:
                    condition = expr == "true" if expr in {"true","false"} else _runtimes.linux_condition(expr, values)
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
            if (action.casefold() in ("codecov/codecov-action", "coverallsapp/github-action")
                    and commands and "id" not in step
                    and set(step) <= {"name", "uses", "with", "env", "continue-on-error", "if"}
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
            step_timeout = model_ops.get("step_timeout")
            if "timeout-minutes" in step and not step_timeout:
                step_timeout = _parse_step_timeout(step, values, step_static_env)
            if "if" in step or ("continue-on-error" in step and not advisory) or ("timeout-minutes" in step and not step_timeout):
                raise Unsupported(f"{path}/{job_id}/{name}: conditional or timed step")
            ecological_setup = _runtimes.setup_ecosystem(step, read_file, tool_pins or {}, lambda v: resolve(v, values, static_env))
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
            if action in {"gradle/actions/setup-gradle", "gradle/gradle-build-action"} and "id" not in step:
                g_opts = step.get("with", {})
                if (set(g_opts) <= {"gradle-version", "cache-read-only", "cache-disabled", "cache-write-only",
                                    "gradle-home-cache-cleanup", "dependency-graph", "add-job-summary",
                                    "arguments", "build-root-directory"}
                        and not g_opts.get("arguments")
                        and str(g_opts.get("gradle-version", "")).strip() in ("", "wrapper")):
                    steps.append(dict(name=name, kind="excluded", reason="gradle wrapper cache setup", uses=step["uses"]))
                    continue
            if (action == "awalsh128/cache-apt-pkgs-action" and "id" not in step
                    and set(step.get("with", {})) <= {"packages", "version", "execute_install_scripts", "refresh", "debug", "cache_tag"}):
                apt_pkgs = [p for p in re.split(r"[\s,]+", resolve(step.get("with", {}).get("packages", ""), values, step_static_env)) if p]
                if not apt_pkgs or any(not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9.+:-]*", p) for p in apt_pkgs):
                    raise Unsupported(f"{path}/{job_id}/{name}: invalid cache-apt-pkgs packages")
                packages.update(apt_pkgs)
                steps.append(dict(name=name, kind="excluded", reason="apt package cache translated to system_packages", uses=step["uses"]))
                continue
            if action.casefold() == "swatinem/rust-cache" and "id" not in step and set(step.get("with", {})) <= {
                    "workspaces", "cache-on-failure", "shared-key", "key", "cache-all-crates",
                    "save-if", "cache-targets", "cache-provider", "prefix-key",
                    "cache-directories", "lookup-only", "cache-workspaces"}:
                steps.append(dict(name=name,kind="excluded",reason="shared cargo download and build cache"))
                continue
            if action=="actions/checkout":
                opts=step.get("with",{})
                depth = str(opts.get("fetch-depth", "1")).strip()
                ref_val = str(opts.get("ref", "")).strip()
                ref_ok = (not ref_val) or bool(re.fullmatch(
                    r"\$\{\{\s*(?:github\.sha|github\.event\.pull_request\.head\.sha(?:\s*\|\|\s*github\.sha)?)\s*\}\}",
                    ref_val,
                ))
                if (checkout or commands
                        or set(opts) - {
                            "persist-credentials", "fetch-depth", "submodules",
                            "sparse-checkout", "sparse-checkout-cone-mode",
                            "token", "clean", "lfs", "show-progress", "filter", "ref",
                        }
                        or not ref_ok
                        or not re.fullmatch(r"\d+", depth)
                        or str(opts.get("submodules", "false")).lower() != "false"
                        or str(opts.get("lfs", "false")).lower() != "false"):
                    raise Unsupported(f"{path}/{job_id}/{name}: checkout needs additional source or history")
                checkout=True
                steps.append(dict(name=name,kind="checkout",uses=step["uses"]));continue
            if action == "rui314/setup-mold" and "id" not in step:
                packages.update({"mold", "clang"})
                steps.append(dict(name=name, kind="excluded", reason="mold linker installed via system_packages", uses=step["uses"]))
                continue
            if action == "taiki-e/install-action":
                t_tools = _parse_taiki_tools(step, lambda v: resolve(v, values, step_static_env))
                if t_tools:
                    taiki_installs.extend(t_tools)
                    steps.append(dict(name=name, kind="excluded",
                                      reason="preinstalled CLI tool from taiki-e/install-action", uses=step["uses"]))
                    continue
            if action in HARMLESS_REPORT_ACTIONS and "id" not in step:
                r_opts = step.get("with", {})
                if str(r_opts.get("fail-on-error", "false")).lower() != "true":
                    steps.append(dict(name=name, kind="excluded", reason="external test/coverage report upload", uses=step["uses"]))
                    continue
            if action in {"nick-fields/retry", "wandalen/wretry.action"} and "id" not in step:
                r_opts = step.get("with", {})
                rcmd = r_opts.get("command") or r_opts.get("action")
                if isinstance(rcmd, str) and rcmd.strip() and "action" not in r_opts:
                    unwrapped = {k: v for k, v in step.items() if k not in ("uses", "with")}
                    unwrapped["run"] = rcmd
                    if r_opts.get("shell"):
                        unwrapped["shell"] = r_opts["shell"]
                    if r_opts.get("command_working_directory"):
                        unwrapped["working-directory"] = r_opts["command_working_directory"]
                    step = unwrapped
                    action = ""
            if action == "actions-rs/cargo" and "id" not in step:
                c_opts = step.get("with", {})
                ccmd = str(c_opts.get("command", "") or "").strip()
                cargs = str(c_opts.get("args", "") or "").strip()
                if ccmd and re.fullmatch(r"[a-zA-Z0-9_-]+", ccmd) and not c_opts.get("use-cross"):
                    unwrapped = {k: v for k, v in step.items() if k not in ("uses", "with")}
                    unwrapped["run"] = f"cargo {ccmd} {cargs}".strip()
                    step = unwrapped
                    action = ""
            if action in SETUP:
                tool,key=SETUP[action]
                opts=step.get("with",{})
                allowed={key,"cache","cache-dependency-path","check-latest","architecture","token","github-token"}
                if tool=="node": allowed.update({"node-version-file", "registry-url", "always-auth", "scope"})
                if tool=="python": allowed.update({"update-environment", "allow-prereleases"})
                if tool=="go": allowed.add("go-version-file")
                if tool=="java": allowed.update({"distribution", "java-package", "server-id", "server-username", "server-password", "overwrite-settings", "job-status"})
                if tool=="php": allowed.update({"coverage", "extensions", "tools", "ini-values"})
                if ((commands and tool_already_invoked(tool)) or set(opts)-allowed
                        or tool=="java" and opts.get("distribution","temurin") not in {"temurin","zulu","adopt","liberica","corretto","microsoft","oracle"}
                        or tool=="php" and opts.get("coverage","none")!="none"):
                    raise Unsupported(f"{name}: unsupported tool setup options")
                ver=resolve(opts.get(key,""),values,static_env)
                # A tilde/caret range (`~1.27.4`, `^20.11.0`) is satisfied by its lower bound.
                if re.fullmatch(r"[~^]\d+(?:\.\d+){1,2}", ver):
                    ver = ver[1:]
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
                lint_ref = resolve(str(options.get("version","latest")), values, step_static_env).strip()
                if not re.fullmatch(r"latest|v[0-9]+(?:\.[0-9]+){0,2}",lint_ref):
                    raise Unsupported(f"unresolved lint runtime: {lint_ref}")
                # Do NOT run `golangci-lint config verify`: v2 fetches https://golangci-lint.run/jsonschema/... online.
                step = {**step, "run":("golangci-lint run " + " ".join(flags)).strip()}
                action = ""
            if action.startswith("./") and read_file is not None and "id" not in step:
                comp_steps = _expand_local_composite_steps(step, read_file, values, step_static_env)
                if comp_steps is not None:
                    comp_runs = []
                    comp_tool = None
                    comp_checkout = False
                    comp_ctx = set()
                    comp_go_installs = []
                    comp_env = {**env(wf), **env(job), **inherited, **env(step)}
                    comp_snapshot = False
                    comp_defaults = {**wf.get("defaults", {}).get("run", {}), **job.get("defaults", {}).get("run", {})}
                    comp_shell = resolve(comp_defaults.get("shell", "bash"), values, step_static_env)
                    comp_work = resolve(comp_defaults.get("working-directory", "."), values, step_static_env)
                    if comp_shell not in SHELL or PurePosixPath(comp_work).is_absolute() or ".." in PurePosixPath(comp_work).parts:
                        raise Unsupported("unsupported shell or working-directory")
                    for sub in comp_steps:
                        if "if" in sub:
                            raise Unsupported(f"{path}/{job_id}/{name}: conditional step inside local composite action")
                        sub_action = str(sub.get("uses", "") or "").split("@")[0]
                        if sub_action in HARMLESS_BUILD_CACHE_ACTIONS or sub_action in HARMLESS_REPORT_ACTIONS:
                            continue
                        if sub_action in {"actions/cache", "actions/cache/restore", "actions/cache/save", "actions/upload-artifact"}:
                            if str((sub.get("with") or {}).get("fail-on-cache-miss", "false")).lower() == "true":
                                raise Unsupported(f"{path}/{job_id}/{name}: fail-on-cache-miss cache in composite action")
                            continue
                        if sub_action == "taiki-e/install-action":
                            t_tools = _parse_taiki_tools(sub, lambda v: resolve(v, values, step_static_env))
                            if not t_tools:
                                raise Unsupported(f"{path}/{job_id}/{name}: unsupported taiki-e/install-action in composite action")
                            taiki_installs.extend(t_tools)
                            continue
                        if sub_action == "awalsh128/cache-apt-pkgs-action":
                            apt_pkgs = [p for p in re.split(r"[\s,]+", resolve((sub.get("with") or {}).get("packages", ""), values, step_static_env)) if p]
                            if not apt_pkgs or any(not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9.+:-]*", p) for p in apt_pkgs):
                                raise Unsupported(f"{path}/{job_id}/{name}: invalid cache-apt-pkgs packages")
                            packages.update(apt_pkgs)
                            continue
                        if sub_action == "actions/checkout":
                            opts = sub.get("with", {})
                            depth = str(opts.get("fetch-depth", "1")).strip()
                            if (checkout or commands or not re.fullmatch(r"\d+", depth)
                                    or str(opts.get("submodules", "false")).lower() != "false"
                                    or str(opts.get("lfs", "false")).lower() != "false"):
                                raise Unsupported(f"{path}/{job_id}/{name}: checkout in composite action needs additional source")
                            checkout = True
                            comp_checkout = True
                            continue
                        sub_eco = _runtimes.setup_ecosystem(sub, read_file, tool_pins or {}, lambda v: resolve(v, values, static_env))
                        if sub_eco:
                            tool, options = sub_eco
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
                            comp_tool = (tool, options["version"], sub.get("uses", step["uses"]))
                            continue
                        if sub_action in SETUP:
                            tool, key = SETUP[sub_action]
                            opts = sub.get("with", {})
                            ver = resolve(opts.get(key, ""), values, static_env)
                            if re.fullmatch(r"[~^]\d+(?:\.\d+){1,2}", ver):
                                ver = ver[1:]
                            if not ver and tool == "node" and "node-version-file" in opts:
                                ver = node_version_from_file(resolve(opts["node-version-file"], values, static_env), read_file)
                            if ver.endswith(".x") and VERSION.fullmatch(ver[:-2]):
                                ver = ver[:-2]
                            if tool == "php":
                                ver = (tool_pins or {}).get("php-" + ver, ver)
                            if ver == "stable" and tool == "go":
                                ver = (tool_pins or {}).get("go-stable", "")
                                if not ver:
                                    raise Unsupported("no historical Go stable version in failed job log")
                            if not ver and tool == "go" and "go-version-file" in opts:
                                ver = go_version_from_file(resolve(opts["go-version-file"], values, static_env), read_file)
                            if not VERSION.fullmatch(ver):
                                raise Unsupported(f"{name}: unresolved {tool} version {ver!r}")
                            if tool in tools and tools[tool] != ver:
                                raise Unsupported(f"{name}: unsupported tool setup options")
                            tools[tool] = ver
                            comp_tool = (tool, ver, sub["uses"])
                            continue
                        if sub_action or "run" not in sub:
                            raise Unsupported(f"{path}/{job_id}/{name}: unsupported action {sub_action} in composite action")
                        sub_raw = RUNNER_TEMP_REF.sub("$RUNNER_TEMP", GITHUB_WORKSPACE_REF.sub("$GITHUB_WORKSPACE", str(sub["run"])))
                        sub_env = {**comp_env, **env(sub)}
                        if "${{" in MATRIX.sub("", sub_raw):
                            raise Unsupported(f"{path}/{job_id}/{name}: unresolved expression in composite action run")
                        sub_cmd = resolve(sub_raw, values, step_static_env)
                        sub_cmd, req_pkgs, sub_updates = _runtimes.runner_setup(sub_cmd)
                        packages.update(req_pkgs)
                        inherited.update(sub_updates)
                        comp_env.update(sub_env)
                        comp_env.update(sub_updates)
                        if uses_git_snapshot(sub_cmd):
                            comp_snapshot = True
                        comp_ctx.update(re.findall(r"\bGITHUB_(?:ENV|PATH|STEP_SUMMARY|OUTPUT|WORKSPACE)\b|\bRUNNER_(?:TEMP|OS|ARCH)\b", sub_cmd))
                        if re.search(r"\bGITHUB_(?:EVENT|REF|SHA|TOKEN)\b", sub_cmd):
                            raise Unsupported("Actions runtime context required")
                        sub_wd = resolve(sub.get("working-directory", comp_work), values, step_static_env)
                        if PurePosixPath(sub_wd).is_absolute() or ".." in PurePosixPath(sub_wd).parts:
                            raise Unsupported("unsupported working-directory in composite action")
                        if sub_wd != comp_work:
                            sub_cmd = f"(cd -- {shlex.quote(sub_wd)} && {sub_cmd})"
                        comp_runs.append(sub_cmd)
                    if any("$GITHUB_WORKSPACE" in v for v in comp_env.values()):
                        comp_ctx.add("GITHUB_WORKSPACE")
                    if any("$RUNNER_TEMP" in v for v in comp_env.values()):
                        comp_ctx.add("RUNNER_TEMP")
                    if comp_runs:
                        joined = "\n".join(comp_runs)
                        commands = True
                        steps.append(dict(kind="run", name=name, command=joined, original_command=joined, registry_cli=None,
                                          advisory=advisory, timeout_minutes=step_timeout,
                                          runner_context=sorted(comp_ctx), private_cache_output=False, lint_ref=None,
                                          go_installs=comp_go_installs, git_snapshot=comp_snapshot, shell=comp_shell,
                                          explicit_shell=True, workdir=comp_work, env=comp_env))
                    elif comp_tool is not None:
                        steps.append(dict(kind="tool", name=name, tool=comp_tool[0], version=comp_tool[1], uses=comp_tool[2]))
                    elif comp_checkout:
                        steps.append(dict(kind="checkout", name=name, uses=step["uses"]))
                    else:
                        steps.append(dict(kind="excluded", name=name, reason="inlined local composite action (setup/cache only)", uses=step["uses"]))
                    continue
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
            raw = GITHUB_WORKSPACE_REF.sub("$GITHUB_WORKSPACE", raw)
            raw = RUNNER_TEMP_REF.sub("$RUNNER_TEMP", raw)
            if "${{" in MATRIX.sub("", raw) or any(not re.fullmatch(r"[a-zA-Z0-9_.,= /+:@~-]*",values.get(m[1],"")) for m in MATRIX.finditer(raw)):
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
                identity = _runtimes.historic_cargo_installer(original)
                if (not identity or identity[0] != cli["tool"] or not _runtimes.EXACT.fullmatch(cli["version"])
                        or not re.fullmatch(r"[a-f0-9]{64}", cli["sha256"]) or "rust" not in tools):
                    raise Unsupported("cannot bind frozen CLI to this historical installer")
                binary = f"/opt/frozen-cli/{tools['rust']}/{cli['tool']}-{cli['version']}"
                cmd = f'install -m 755 {binary} "$CI_JOB_BIN/{cli["tool"]}"'

            cmd, required_packages, updates = _runtimes.runner_setup(cmd)
            go_installs = []
            converted = []
            for line in cmd.splitlines():
                item = _runtimes.go_tool_install(line) if "go" in tools else None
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
            step_env = {**env(wf), **env(job), **inherited, **env(step)}
            detected_ctx = sorted(set(model_ops.get("linux_context", [])) |
                                  set(re.findall(r"\bGITHUB_(?:ENV|PATH|STEP_SUMMARY|OUTPUT|WORKSPACE)\b|\bRUNNER_(?:TEMP|OS|ARCH)\b", cmd)) |
                                  ({"GITHUB_WORKSPACE"} if any("$GITHUB_WORKSPACE" in v for v in step_env.values()) else set()) |
                                  ({"RUNNER_TEMP"} if any("$RUNNER_TEMP" in v for v in step_env.values()) else set()))
            # Deterministic runner context (workspace, temp dir, OS/arch, scratch output files) is exported
            # by the verifier; event/ref/SHA/token context remains unavailable offline.
            remaining_ctx = set(re.findall(r"\bGITHUB_(?:EVENT|REF|SHA|TOKEN)\b", cmd))
            if not model_ops.get("private_cache_output"):
                remaining_ctx -= set(model_ops.get("linux_context", []))
            else:
                remaining_ctx -= {"GITHUB_OUTPUT", *model_ops.get("linux_context", [])}
            if remaining_ctx:
                raise Unsupported("Actions runtime context required")
            commands=True
            steps.append(dict(kind="run",name=name,command=cmd,original_command=original,registry_cli=cli,advisory=advisory,timeout_minutes=step_timeout,runner_context=detected_ctx,private_cache_output=model_ops.get("private_cache_output",False),lint_ref=lint_ref,go_installs=go_installs,git_snapshot=snapshot or "pre-commit run" in cmd,shell=shell,explicit_shell="shell" in step or "shell" in defaults,
                              workdir=work,env=step_env))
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
        if not tools and any(_runtimes.pip_install(s.get("command", "")) for s in steps) and read_file:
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
        all_run_cmds = "\n".join(s.get("command", "") for s in steps if s.get("kind") == "run")
        if ("system" in tools
                or re.search(r"(?:^|[;&|\s])(?:make|gmake|gcc|g\+\+|clang|pkg-config|autoconf|automake|autoreconf)\b", all_run_cmds, re.M)):
            packages.update({"build-essential", "pkg-config"})
            if re.search(r"\b(?:BUILD_TLS=yes|libssl|openssl)\b", all_run_cmds):
                packages.add("libssl-dev")
        if not checkout or not commands or not tools:
            raise Unsupported(f"{path}/{job_id}: missing checkout, versioned runtime or commands")
        plans.append(dict(path=path,job=job_id,name=resolve(job.get("name",job_id),values,static_env),matrix=values,
                          runner=runner,tools=tools,maven_version=maven_version,steps=steps,system_packages=sorted(packages),
                          ecosystems=ecosystems,taiki_installs=sorted(set(taiki_installs))))
    return plans





def only_external_actions(wf):
    """Recognize side-effect-only workflows without discarding local checks in mixed jobs."""
    if not isinstance(wf, dict):
        return False
    actions = {"actions/deploy-pages", "actions/labeler", "actions/stale",
               "toshimaru/auto-author-assign", "actions/add-to-project",
               "appleboy/ssh-action", "git-town/action"}
    jobs = wf.get("jobs")
    if not isinstance(jobs, dict) or not jobs:
        return False
    for job in jobs.values():
        steps = job.get("steps") if isinstance(job, dict) else None
        if not isinstance(job, dict) or job.get("uses") or not isinstance(steps, list) or not steps:
            return False
        if any(not isinstance(step, dict) or "run" in step or str(step.get("uses") or "").partition("@")[0] not in actions
               for step in steps):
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
            if not isinstance(definition, dict) or not definition:
                exclusions[side+"/"+name] = "empty or non-mapping workflow"
                continue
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


# --- [workflow_scope] ---
from datetime import date, timedelta
from fnmatch import fnmatchcase
import hashlib
import json
from pathlib import Path
import re
import shlex
import subprocess
import time

import yaml


SIDES = ("wrong", "right")
SCHEMA = 1
# Hash the implementation loaded by this worker once. A still-running worker
# must not stamp its old decisions with a newer implementation's on-disk hash.
SCOPE_IMPLEMENTATION = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()


def digest(data):
    return hashlib.sha256(data).hexdigest()


def encoded(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":")).encode()


def cached_context(cache, candidate, wf, side):
    """Bind cached run metadata to the exact repository, SHA, workflow and run id."""
    repo, sha, path = candidate["repository"], candidate[side], wf["workflow"]
    run = wf.get(side+"_run", "").rstrip("/").split("/")[-1]
    if not run.isdecimal():
        return None
    def matched(row, evidence):
        if (str(row.get("id")) != run or row.get("head_sha") != sha or row.get("path") != path
                or ((row.get("repository") or {}).get("full_name") or "").casefold() != repo.casefold()
                or row.get("event") not in ("push","pull_request") or not row.get("head_branch")):
            return None
        return dict(event=row["event"], head_branch=row["head_branch"], run_id=run, workflow=path,
                    base_branches=sorted({pr["base"]["ref"] for pr in row.get("pull_requests", [])
                                          if pr.get("base",{}).get("ref")}), evidence=evidence)

    attached = matched(wf.get(side+"_context", {}), wf[side+"_run"])
    if attached:
        return attached
    endpoint = f"repos/{repo}/actions/runs/{run}"
    endpoints = [endpoint]
    archive = Path(candidate.get("patch", "")).parent.name
    wid = archive.rsplit("_", 1)[-1]
    jobs = wf.get("fault_jobs" if side == "wrong" else "repair_jobs", [])
    dates = [step["started_at"][:10] for job in jobs for step in job.get("steps", [])
             if step.get("started_at")]
    if dates and wid.isdecimal():
        # The discovery worker queries overlapping seven-day windows. Reopen its local pages.
        day = date.fromisoformat(min(dates))
        for offset in range(-8, 2):
            start = day + timedelta(days=offset)
            end = start + timedelta(days=6)
            url = f"repos/{repo}/actions/workflows/{wid}/runs?status=completed&created={start}..{end}"
            endpoints.extend(f"{url}&per_page=100&page={page}" for page in range(1, 5))
    for url in endpoints:
        artifact = cache / (digest(url.encode()) + ".json")
        if not artifact.is_file():
            continue
        payload = json.loads(artifact.read_bytes())
        for row in payload.get("workflow_runs", [payload]):
            context = matched(row,str(artifact))
            if context:
                return context
    return None


def allow_ref(patterns, refs):
    # A false answer is only valid for patterns evaluated faithfully. Complex patterns widen scope.
    if not patterns or not refs or not isinstance(patterns, list):
        return True
    if any(not isinstance(p, str) or not re.fullmatch(r"[\w./*-]+", p) for p in patterns):
        return True
    return any(fnmatchcase(ref, p) for ref in refs for p in patterns)


def ref_exclusion(wf, contexts):
    if not contexts or any(context is None for context in contexts):
        return None
    trigger = wf.get("on")
    if isinstance(trigger, str):
        trigger = {trigger: {}}
    if isinstance(trigger, list):
        trigger = dict.fromkeys(trigger, {})
    if not isinstance(trigger, dict):
        return None
    for event, options in trigger.items():
        options = options or {}
        if not isinstance(options, dict):
            return None
        if event == "push":
            if ("tags" in options or "tags-ignore" in options) and not (
                    "branches" in options or "branches-ignore" in options):
                # A known PR run is a branch episode. For a push, the archived
                # head_branch alone does not distinguish refs/heads from refs/tags.
                if any(c["event"] != "pull_request" for c in contexts):
                    return None
                continue
            if allow_ref(options.get("branches"), [c["head_branch"] for c in contexts]):
                return None
        elif event in ("pull_request", "pull_request_target"):
            # For a push with no recorded associated PR, its possible base is unknown.
            if any(not c["base_branches"] for c in contexts):
                return None
            if allow_ref(options.get("branches"), [b for c in contexts for b in c["base_branches"]]):
                return None
        elif event in ("merge_group", "workflow_run"):
            return None
    return "Triggers exclude the evidenced branch/PR context: " + ", ".join(
        sorted({c["event"]+" "+c["head_branch"] for c in contexts}))


def installation_hooks_are_packaging(composer):
    """Composer install may invoke arbitrary repository scripts, even in production mode."""
    for hook in ("pre-install-cmd", "post-install-cmd", "pre-autoload-dump", "post-autoload-dump",
                 "pre-operations-exec", "pre-package-install", "post-package-install"):
        commands = composer.get("scripts", {}).get(hook, [])
        if isinstance(commands, str):
            commands = [commands]
        for command in commands:
            if (command == r"Illuminate\Foundation\ComposerScripts::postAutoloadDump" or
                    re.fullmatch(r"@php artisan (?:package:discover|vendor:publish)(?: --[a-z0-9:=-]+)*", command)):
                continue
            return False
    return True


def production_packaging(recipe, read_blob):
    """Recognize OS setup and a production Composer install; unknown shell blocks retain the job."""
    text = recipe.decode(errors="strict").replace("\\\n", " ")
    known_instructions = {"FROM","MAINTAINER","ARG","ENV","WORKDIR","USER","COPY","LABEL",
                          "VOLUME","EXPOSE","ENTRYPOINT","CMD","STOPSIGNAL"}
    install = False
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        instruction, _, args = line.partition(" ")
        if instruction.upper() in known_instructions:
            continue
        if instruction.upper() != "RUN" or any(token in args for token in ("$(", "`", "<<", "\n")):
            return False
        for part in re.split(r"&&|[;|]", args):
            try:
                words = shlex.split(part)
            except ValueError:
                return False
            while words and re.fullmatch(r"[A-Z_]+=[a-zA-Z0-9_./-]+", words[0]):
                words.pop(0)
            if not words:
                continue
            if words[0] == "composer":
                if words[1:2] != ["install"]:
                    return False
                if "--no-scripts" not in words:
                    manifest = read_blob("composer.json")
                    if not manifest or not installation_hooks_are_packaging(json.loads(manifest)):
                        return False
                install = True
            elif words[0] == "php":
                # Upstream PEAR's installer used by official PHP packaging recipes.
                if (words[1:] != ["go-pear.phar"] or
                        "https://github.com/pear/pearweb_phars/raw/master/go-pear.phar" not in text):
                    return False
            elif words[0] not in {"apk","apt-get","mkdir","chmod","chown","ln","rm","sed","echo",
                                  "export","debconf-set-selections","curl","phpenmod","useradd","a2enmod",
                                  "a2ensite","a2enconf"}:
                return False
            elif words[0] == "sed" and "-i" not in words:
                return False
            elif words[0] in {"apk","apt-get"} and not set(words[1:]).intersection({"add","update","install"}):
                return False
            elif words[0] == "curl" and words[1:] != ["-L","-O","https://github.com/pear/pearweb_phars/raw/master/go-pear.phar"]:
                return False
    return install


def docker_publication(job, contexts, changed, read_blob):
    if not contexts or any(c is None or c.get("event") not in ("push", "pull_request") for c in contexts):
        return None
    if not changed or not all(
            p in {"phpstan-baseline.neon", "phpstan.neon", "phpstan.neon.dist"}
            or p.startswith(("app/", "src/", "tests/", "resources/lang/", "database/", "config/", "routes/"))
            and p.endswith((".php", ".java", ".go", ".rs", ".py"))
            for p in changed):
        return None
    publisher = None
    for step in job.get("steps", []):
        action = step.get("uses", "").split("@")[0]
        if step.get("if") in ("github.event_name == 'schedule'", "${{ github.event_name == 'schedule' }}"):
            continue
        if action in {"actions/checkout","docker/login-action","docker/metadata-action","docker/setup-buildx-action",
                      "docker/setup-qemu-action"} and "run" not in step:
            continue
        if action == "docker/build-push-action" and publisher is None and "run" not in step:
            publisher = step.get("with", {})
        else:
            return None
    push_mode = (publisher or {}).get("push")
    if not publisher or push_mode not in ("true", "${{ github.event_name != 'pull_request' }}"):
        return None
    if push_mode == "true" and any(c["event"] != "push" for c in contexts):
        return None
    path = publisher.get("file", "Dockerfile").removeprefix("./")
    if (publisher.get("context", ".") != "." or not re.fullmatch(r"[A-Za-z0-9_./-]+", path)
            or Path(path).is_absolute() or ".." in Path(path).parts):
        return None
    recipe = read_blob(path)
    if recipe and production_packaging(recipe, read_blob):
        composer = read_blob("composer.json")
        return (f"Observed push publishes production image; {path} ({digest(recipe)}) provisions runtime and dependencies. "
                f"Composer install hooks inspected at composer.json ({digest(composer) if composer else 'unused'}); no program check.")
    return None


def job_exclusion(job, contexts, changed, read_blob, wf=None):
    if job.get("continue-on-error") == "true":
        return "Historical job explicitly allows failure"
    publication = docker_publication(job, contexts, changed, read_blob)
    if publication:
        return publication
    steps = job.get("steps", [])
    if (steps and not job.get("uses") and not job.get("outputs") and
            any(slack_report(wf or {},job,step) for step in steps) and
            all(slack_report(wf or {},job,step) or
                set(step) <= {"uses","name","with"} and step.get("uses","").startswith("actions/checkout@")
                and set(step.get("with",{})) <= {"persist-credentials"} for step in steps)):
        return "Only sends a Slack webhook notification; no program check or exported result"
    if job.get("uses") or not steps or any("run" in s or "uses" not in s for s in steps):
        return None
    actions = [s["uses"].split("@")[0].lower() for s in steps]
    known = {"actions/checkout", "actions/deploy-pages", "actions/labeler", "actions/stale",
             "toshimaru/auto-author-assign", "actions/add-to-project", "crowdin/github-action",
             "apisec-inc/ethicalcheck-action", "github/codeql-action/upload-sarif",
             "git-town/action", "appleboy/ssh-action", "anthropics/claude-code-action",
             "mheap/github-action-required-labels"}
    if not job.get("outputs") and set(actions) <= known and set(actions) - {"actions/checkout"}:
        return "Only external metadata, publication or service reporting actions: " + ", ".join(actions)
    # An externally published CodeQL alert report for an interpreted language, with
    # no custom local commands, queries, database consumers or SARIF assertions.
    if (actions == ["actions/checkout", "github/codeql-action/init", "github/codeql-action/autobuild",
                    "github/codeql-action/analyze"] and job.get("permissions", {}).get("security-events") == "write"
            and set(steps[1].get("with", {})) == {"languages"} and not steps[2].get("with")
            and not steps[3].get("with") and not job.get("outputs")
            and set(steps[0].get("with",{})) <= {"persist-credentials","fetch-depth"}
            and all(set(s) <= {"uses","name","with"} for s in steps)):
        langs = steps[1]["with"]["languages"]
        if langs == "${{ matrix.language }}":
            langs = job.get("strategy", {}).get("matrix", {}).get("language", [])
        if isinstance(langs, str):
            langs = [langs]
        if (langs and set(langs) == {"javascript"} and changed
                and all(p in {"phpstan-baseline.neon", "phpstan.neon", "phpstan.neon.dist"} or
                        p.startswith(("app/", "tests/", "src/", "resources/lang/")) and p.endswith(".php") and "/views/" not in p.lower()
                        and not p.endswith(".blade.php") and "generat" not in p.lower()
                        and ("view" not in p.lower() or (
                            p.startswith("app/Http/Controllers/") and
                            (data := read_blob(p)) and data.lstrip().startswith(b"<?php")
                            and b"<?=" not in data and b"?>" not in data and b"<script" not in data.lower()))
                        for p in changed)):
            return "JavaScript-only CodeQL scan with hosted alerts; changes are backend PHP sources, tests or PHP static-analysis configuration/translation files"
    return None


def fault_job_ids(wf, historical):
    """An unknown historical name protects the entire workflow until admission resolves it."""
    jobs = wf.get("jobs", {})
    if historical is None:
        return set(jobs)
    if not historical:
        return set()
    labels = {}
    for name, job in jobs.items():
        try:
            for values in expand(job.get("strategy", {}).get("matrix", {})):
                label = resolve(job.get("name", name), values)
                options = [v for v in values.values() if v]
                for actual in {label, label+" ("+", ".join(options)+")" if options else label}:
                    labels.setdefault(actual,set()).add(name)
        except (Unsupported, TypeError, AttributeError, KeyError):
            return set(jobs)
    if any(len(labels.get(label, [])) != 1 for label in historical):
        return set(jobs)
    return set().union(*(labels[label] for label in historical))


EXTERNAL_STEP_ACTIONS = (
    "docker/setup-qemu-action", "docker/setup-buildx-action", "docker/build-push-action",
    "docker/login-action", "aws-actions/", "google-github-actions/", "azure/",
    "appleboy/ssh-action", "pypa/gh-action-pypi-publish", "actions/configure-pages",
    "actions/upload-pages-artifact", "actions/deploy-pages", "github/codeql-action/",
    "returntocorp/semgrep-action", "zizmorcore/zizmor-action", "jpr5/sentinel",
    "vale-cli/vale-action", "tj-actions/changed-files", "oven-sh/setup-bun",
    "pre-commit/action", "git-town/action", "peter-evans/", "softprops/action-gh-release",
    "google/oss-fuzz/", "actions/dependency-review-action", "anthropics/claude-code-action",
    "mheap/github-action-required-labels", "codspeedhq/action", "docker/metadata-action",
)
AUX_WORKFLOW_NAME_RE = re.compile(
    r"(?:^|/)(?:deploy|release|publish|docker|codeql|semgrep|gitleaks|sentinel|zizmor|"
    r"govulncheck|vulncheck|trivy|snyk|osv[-_]?scanner|"
    r"benchmark|drift|citation|pr-title|pr-quality|code-review|claude[-_]?(?:code[-_]?)?review|"
    r"codspeed|cache-cleanup|unreleased|stale|label|scorecard|ci?fuzz|dependency-review)[\w.-]*\.ya?ml$",
    re.I,
)
HEAVY_OR_EXTERNAL_CMD_RE = re.compile(
    r"\b(?:playwright\s+install|git\s+clone\s+https?://|npm\s+publish|cargo\s+publish|"
    r"gh\s+(?:pr|issue|run|release|api)\b|semgrep\b|gitleaks\b|docker\s+push\b)",
    re.I,
)
LIVE_EXTERNAL_FETCH_RE = re.compile(
    r"\b(?:curl|wget)\b[^\n;|&]*https?://(?!(?:127\.0\.0\.1|localhost|0\.0\.0\.0|rustwasm\.github\.io/wasm-pack)\b|astral\.sh/uv/)[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}",
    re.I,
)
SUBSTANTIVE_SIBLING_JOB_RE = re.compile(
    r"\b(?:test|tests|pytest|unittest|jest|vitest|mocha|ava|cargo\s+test|go\s+test|mvn\s+test|"
    r"gradle\s+test|phpunit|rspec|ctest|build|compile|package|bundle|docker|migration|migrate|"
    r"schema|architecture|integration|e2e|codegen|proto|mypyc|typecheck|mypy|tsc)\b",
    re.I,
)
MAX_SIBLING_REGRESSION_WORKFLOWS = max(0, int(os.environ.get("HARDCI_MAX_SIBLING_WORKFLOWS", "3")))


def is_trivial_sibling_job(job_name, job_def):
    """Return True for non-failing pure lint/format/docs/spell/changelog sibling jobs."""
    if not isinstance(job_def, dict):
        return False
    display_name = str(job_def.get("name") or job_name or "")
    step_names = [str(s.get("name") or "") for s in (job_def.get("steps") or ()) if isinstance(s, dict)]
    run_cmds = [str(s.get("run") or "") for s in (job_def.get("steps") or ()) if isinstance(s, dict) and s.get("run")]
    header = f"{job_name} {display_name} {' '.join(step_names)}"
    body = f"{header} {' '.join(run_cmds)}"
    return bool(FILTERS["trivial_job"].search(header) and not SUBSTANTIVE_SIBLING_JOB_RE.search(body))


def _sibling_regression_score(path, wf_obj, jobs_inv, changed):
    """Rank non-failing sibling workflows by likelihood of catching regressions."""
    score = 0.0
    if isinstance(wf_obj, dict):
        trig = wf_obj.get("on")
        if isinstance(trig, dict):
            for ev in ("pull_request", "push"):
                ev_cfg = trig.get(ev)
                if isinstance(ev_cfg, dict) and isinstance(ev_cfg.get("paths"), list):
                    for pat in ev_cfg["paths"]:
                        if isinstance(pat, str) and any(fnmatchcase(c, pat) for c in (changed or ())):
                            score += 4.0
                            break
    wf_name = f"{Path(path).stem} {(wf_obj or {}).get('name', '') if isinstance(wf_obj, dict) else ''}"
    if re.search(r"\b(?:ci|test|tests|build|verify|integ|integration|e2e|check|matrix|regression)\b", wf_name, re.I):
        score += 3.0
    changed_tokens = set()
    for p in (changed or ()):
        parts = Path(p).parts
        if len(parts) >= 2 and len(parts[0]) >= 3:
            changed_tokens.add(parts[0].lower())
        ext = Path(p).suffix.lstrip(".").lower()
        if ext in ("py", "rs", "go", "ts", "tsx", "js", "java", "cpp", "c", "php", "sql"):
            changed_tokens.add(ext)
    job_blob = (wf_name + " " + " ".join((jobs_inv or {}).keys())).lower()
    if any(tok in job_blob for tok in changed_tokens):
        score += 2.0
    retained_jobs = sum(1 for j in (jobs_inv or {}).values() if j.get("disposition") == "retain")
    score -= 0.1 * retained_jobs
    return (score, -retained_jobs, path)


def _job_unrunnable_reason(wf, name, job):
    """Return (reason, is_non_linux_only) for a single workflow job definition."""
    if not isinstance(job, dict):
        return (None, False)
    if "container" in job:
        return (f"target failing job {name!r} requires a custom or GPU container", False)
    runs_on = str(job.get("runs-on", ""))
    if "${{" not in runs_on and runs_on and not re.fullmatch(r"ubuntu-(?:latest|\d{2}\.\d{2})(?:-\d+-cores?)?", runs_on):
        is_os = bool(re.fullmatch(r"(?:windows|macos)-(?:latest|[\w.\-]+)", runs_on, re.I))
        return (f"target failing job {name!r} requires non-Linux or specialized runner {runs_on!r}", is_os)
    try:
        variants = expand(job.get("strategy", {}).get("matrix", {}))
        runners = [resolve(job.get("runs-on", ""), v) for v in variants]
        if runners and not any(re.fullmatch(r"ubuntu-(?:latest|\d{2}\.\d{2})(?:-\d+-cores?)?", r) for r in runners):
            is_os = all(re.fullmatch(r"(?:windows|macos)-(?:latest|[\w.\-]+)", r, re.I) for r in runners)
            return (f"target failing job {name!r} has only non-Linux runners: {runners[0]!r}", is_os)
    except Exception:
        pass
    job_dump = json.dumps(job)
    has_dind_bypass = bool(FILTERS["dind_bypass"].search(job_dump))
    services = job.get("services")
    if isinstance(services, dict):
        for svc_name, svc_spec in services.items():
            svc_image = str(svc_spec.get("image", "") if isinstance(svc_spec, dict) else "")
            if not has_dind_bypass and FILTERS["dind_or_heavy_gui"].search(f"{svc_name} {svc_image}"):
                return (f"target failing job {name!r} requires nested Docker (DinD) or heavy GUI service {svc_image or svc_name!r}", False)
    for step in job.get("steps", []):
        uses = step.get("uses", "")
        if any(uses.startswith(prefix) for prefix in ("aws-actions/", "google-github-actions/", "appleboy/ssh-action")):
            return (f"target failing job {name!r} depends on external cloud/SSH action {uses}", False)
        cmd = step.get("run", "")
        if re.search(r"\bgit\s+clone\s+https?://", cmd):
            return (f"target failing job {name!r} clones external remote repository at test time", False)
        if not has_dind_bypass and FILTERS["dind_or_heavy_gui"].search(cmd):
            return (f"target failing job {name!r} requires nested Docker (DinD), Android SDK, or heavy browser GUI", False)
        if step.get("continue-on-error") != "true" and FILTERS["runtime_dep_upgrade"].search(cmd):
            return (f"target failing job {name!r} runs live runtime dependency auto-upgrade (offline drift risk)", False)
        if (step.get("continue-on-error") != "true" and not slack_report(wf, job, step)
                and LIVE_EXTERNAL_FETCH_RE.search(cmd)):
            return (f"target failing job {name!r} fetches live external URL at runtime", False)
    return (None, False)


def target_unrunnable_reason(wf, protected_ids):
    """Identify target failing jobs that inherently require non-Linux OS, GPU/custom containers, or live cloud access.

    Multi-OS workflows that include both hosted-Ubuntu Linux failing jobs and Windows/macOS peers
    are retained so the Linux failing jobs can still be replayed while non-Linux peers are omitted.
    """
    jobs = wf.get("jobs", {})
    if not isinstance(jobs, dict):
        return None
    runnable = []
    non_linux_reasons = []
    hard_reasons = []
    for name in sorted(protected_ids):
        job = jobs.get(name)
        if not isinstance(job, dict):
            continue
        reason, is_non_linux_only = _job_unrunnable_reason(wf, name, job)
        if reason is None:
            runnable.append(name)
        elif is_non_linux_only:
            non_linux_reasons.append(reason)
        else:
            hard_reasons.append(reason)
    if runnable:
        # Non-Linux peers (e.g. windows/macos jobs in a multi-OS workflow) are excluded on Linux;
        # only fail if a Linux protected job itself has a hard blocker and zero runnable jobs remain.
        return None
    if hard_reasons:
        return hard_reasons[0]
    if non_linux_reasons:
        return non_linux_reasons[0]
    return None


def auxiliary_exclusion_reason(path, wf):
    """Detect unrelated, external-interaction, or heavy-download auxiliary workflows."""
    if AUX_WORKFLOW_NAME_RE.search(path):
        return f"Auxiliary non-target workflow excluded by role ({Path(path).name})"
    trigger = wf.get("on", {})
    if isinstance(trigger, dict) and set(trigger) <= {"workflow_run", "schedule", "workflow_dispatch", "release"}:
        return "Auxiliary workflow only runs on external lifecycle/schedule triggers"
    for job in (wf.get("jobs") or {}).values():
        if not isinstance(job, dict):
            continue
        if "container" in job:
            return "Auxiliary workflow requires custom/GPU container"
        for step in job.get("steps", []):
            uses = step.get("uses", "")
            if any(uses.startswith(prefix) for prefix in EXTERNAL_STEP_ACTIONS):
                return f"Auxiliary workflow depends on external/heavy action {uses.split('@')[0]}"
            cmd = step.get("run", "")
            if HEAVY_OR_EXTERNAL_CMD_RE.search(cmd) or (not slack_report(wf, job, step) and LIVE_EXTERNAL_FETCH_RE.search(cmd)):
                return "Auxiliary workflow invokes external network interaction or heavy browser download"
            step_dump = json.dumps(step)
            if "secrets." in step_dump and not slack_report(wf, job, step):
                return "Auxiliary workflow requires repository secrets for external interaction"
    return None


def _is_eol_matrix_variant(values):
    """Identify EOL runtime matrix variants lacking modern official Debian bookworm base images."""
    if not isinstance(values, dict):
        return False
    floors = (
        (("php", "php-version", "php_version", "php-versions"), (7, 4)),
        (("node", "node-version", "node_version", "nodejs"), (14, 0)),
        (("python", "python-version", "python_version"), (3, 8)),
        (("go", "go-version", "go_version", "golang"), (1, 18)),
    )
    for k, raw in values.items():
        lk = str(k).lower()
        for names, floor in floors:
            if lk in names:
                m = re.match(r"^\s*v?(\d+)\.(\d+)", str(raw))
                if m and (int(m.group(1)), int(m.group(2))) < floor:
                    return True
    return False


def _unmapped_historical(wf, historical):
    if historical is None:
        return True
    if not historical:
        return False
    labels = {}
    for name, job in wf.get("jobs", {}).items():
        try:
            for values in expand(job.get("strategy", {}).get("matrix", {})):
                label = resolve(job.get("name", name), values)
                options = [v for v in values.values() if v]
                for actual in {label, label + " (" + ", ".join(options) + ")" if options else label}:
                    labels.setdefault(actual, set()).add(name)
        except (Unsupported, TypeError, AttributeError, KeyError):
            return True
    return any(len(labels.get(label, [])) != 1 for label in historical)


def required_needs(job, protected=False, change_gate_ids=None):
    """Dependencies a job truly consumes; pure change-detection gate jobs are optional.

    A `needs` edge whose outputs are referenced only by the job-level `if` (e.g. a dorny/paths-filter
    change-detection job) only decided whether the job runs; history proves the target ran, so the gate is optional.
    """
    if not isinstance(job, dict):
        return set()
    needs = job.get("needs", [])
    needs = [needs] if isinstance(needs, str) else list(needs or [])
    if not needs:
        return set()
    body = json.dumps({k: v for k, v in job.items() if k not in ("if", "needs")})
    if "download-artifact" in body:
        return set(needs)
    gate_set = set(change_gate_ids or ())
    kept = set()
    for n in needs:
        if protected or n in gate_set:
            if re.search(r"needs\s*(?:\.\s*" + re.escape(n) + r"\b|\[\s*['\"]" + re.escape(n) + r"['\"]\s*\])", body):
                kept.add(n)
        else:
            kept.add(n)
    return kept


def _is_aggregator_gate_job(jname, jdef):
    """True for summary/gate jobs (e.g. ci-gate, alls-green, tests-pass) that only aggregate `needs` results."""
    if not isinstance(jdef, dict) or not jdef.get("needs"):
        return False
    steps = jdef.get("steps") or []
    if not steps:
        return False
    for s in steps:
        if isinstance(s, dict) and str(s.get("uses", "")).startswith("actions/checkout"):
            # Allow sparse-checkout of `.github/` helper scripts inside an `if: always()` aggregator gate.
            sc = str((s.get("with") or {}).get("sparse-checkout", "")).strip()
            if not (sc.startswith(".github") and str(jdef.get("if", "")).strip() in ("always()", "${{ always() }}")):
                return False
    body = json.dumps(steps)
    return bool(
        re.search(r"\bneeds\s*[.\[]|\btoJson\s*\(\s*needs\s*\)|re-actors/alls-green", body, re.I)
        or re.search(r"(?:^|[-_ ])(?:gate|ci[-_ ]?result|ci[-_ ]?gate|ci[-_ ]?required|all[-_ ]?checks?|all[-_ ]?tests?[-_ ]?passed|tests?[-_ ]?pass|alls[-_ ]?green|merge[-_ ]?gate|status[-_ ]?check|summary)(?:$|[-_ ])",
                     str(jdef.get("name") or jname), re.I)
    )


def _is_change_detection_gate_job(jname, jdef):
    """True for pure path/change-detection gate jobs (e.g. dorny/paths-filter, detect-changes)."""
    if not isinstance(jdef, dict) or not jdef.get("outputs"):
        return False
    steps = jdef.get("steps") or []
    if not steps:
        return False
    has_filter = False
    for s in steps:
        if not isinstance(s, dict):
            continue
        uses = str(s.get("uses") or "").split("@", 1)[0].casefold()
        if uses == "actions/checkout":
            continue
        if uses in ("dorny/paths-filter", "tj-actions/changed-files") or "detect-changes" in uses or "paths-filter" in uses:
            has_filter = True
            continue
        return False
    return has_filter


def _is_pure_event_scope_gate_job(jname, jdef):
    """True for pure metadata/event-scope gate jobs (no checkout, outputs only, reads GITHUB_EVENT_* -> GITHUB_OUTPUT)."""
    if not isinstance(jdef, dict) or not jdef.get("outputs"):
        return False
    steps = jdef.get("steps") or []
    if not steps:
        return False
    saw_output = False
    for s in steps:
        if not isinstance(s, dict):
            continue
        if s.get("uses"):
            return False
        run_cmd = str(s.get("run") or "")
        if not run_cmd:
            return False
        if re.search(r"\b(?:pytest|unittest|go\s+test|cargo\s+test|npm\s+test|pnpm\s+test|phpunit|mvn\s+test|gradle\s+test)\b", run_cmd):
            return False
        if "GITHUB_OUTPUT" in run_cmd and ("GITHUB_EVENT" in run_cmd or "event." in run_cmd or "pull_request" in run_cmd):
            saw_output = True
        else:
            return False
    return saw_output


def _glob_to_regex(pat):
    """Convert a dorny/paths-filter glob pattern (`**`, `*`, `?`) into a compiled regex."""
    i, n = 0, len(pat)
    out = ["^"]
    while i < n:
        c = pat[i]
        if c == "*":
            if i + 1 < n and pat[i + 1] == "*":
                if i + 2 < n and pat[i + 2] == "/":
                    out.append("(?:.*/)?")
                    i += 3
                else:
                    out.append(".*")
                    i += 2
            else:
                out.append("[^/]*")
                i += 1
        elif c == "?":
            out.append("[^/]")
            i += 1
        else:
            out.append(re.escape(c))
            i += 1
    out.append("$")
    return re.compile("".join(out))


def _eval_paths_filter_outputs(jname, jdef, changed):
    """Deterministically evaluate inline `dorny/paths-filter` rules against `changed` paths."""
    if not changed:
        return {}
    steps = jdef.get("steps") or []
    filter_step = None
    for s in steps:
        if isinstance(s, dict) and str(s.get("uses", "")).split("@", 1)[0].casefold() == "dorny/paths-filter":
            filter_step = s
            break
    if not filter_step:
        return {}
    opts = filter_step.get("with") or {}
    raw_filters = opts.get("filters")
    if not isinstance(raw_filters, str) or "\n" not in raw_filters and ":" not in raw_filters:
        return {}
    try:
        parsed = yaml.safe_load(raw_filters)
    except Exception:
        return {}
    if not isinstance(parsed, dict):
        return {}
    quantifier = str(opts.get("predicate-quantifier", "some")).strip().lower()
    step_results = {}
    for fkey, rules in parsed.items():
        if isinstance(rules, str):
            rules = [rules]
        if not isinstance(rules, list) or not all(isinstance(r, str) for r in rules):
            continue
        # Skip extended glob syntax (`!(...)`) we don't parse statically to stay conservative.
        if any(re.search(r"[!@+*?]\(", r) for r in rules):
            continue
        matched_any = False
        for path in changed:
            if quantifier == "every":
                ok = True
                for r in rules:
                    neg = r.startswith("!")
                    rx = _glob_to_regex(r[1:] if neg else r)
                    hit = bool(rx.match(path))
                    if (neg and hit) or (not neg and not hit):
                        ok = False
                        break
                if ok:
                    matched_any = True
                    break
            else:
                state = False
                for r in rules:
                    neg = r.startswith("!")
                    rx = _glob_to_regex(r[1:] if neg else r)
                    if rx.match(path):
                        state = not neg
                if state:
                    matched_any = True
                    break
        step_results[str(fkey)] = matched_any
    sid = filter_step.get("id")
    out_map = {}
    for out_k, out_expr in (jdef.get("outputs") or {}).items():
        if not isinstance(out_expr, str):
            continue
        m = re.search(r"steps\.([A-Za-z0-9_-]+)\.outputs\.([A-Za-z0-9_-]+)", out_expr)
        if m and (not sid or m.group(1) == sid) and m.group(2) in step_results:
            out_map[(jname, str(out_k))] = step_results[m.group(2)]
    return out_map


def _eval_gate_condition(expr, gate_outputs, pure_gate_ids, event_scope_gate_ids, contexts):
    """Evaluate a job-level `if:` gating on pure gate jobs (`needs.<gate>.outputs.<key>`)."""
    text = str(expr or "").strip()
    if text.startswith("${{") and text.endswith("}}"):
        text = text[3:-2].strip()
    if not text or not re.search(r"\bneeds\s*[.\[]", text):
        return None
    if "&&" in text and "||" in text:
        return None
    combiner = all if "||" not in text else any
    parts = text.split("&&") if "||" not in text else text.split("||")
    events = {c["event"] for c in (contexts or ()) if c and c.get("event")}
    saw_gate = False
    terms = []
    for raw_part in parts:
        part = raw_part.strip()
        if part in ("always()", "success()", "!cancelled()", "true"):
            terms.append(True)
            continue
        if part in ("false", "cancelled()"):
            terms.append(False)
            continue
        gm = re.fullmatch(
            r"needs\.([A-Za-z0-9_-]+)\.outputs\.([A-Za-z0-9_-]+)\s*(==|!=)\s*['\"](true|false)['\"]",
            part,
        )
        if gm:
            gname, okey, op, expected = gm.groups()
            if gname not in pure_gate_ids:
                return None
            saw_gate = True
            if (gname, okey) in gate_outputs:
                val = gate_outputs[(gname, okey)]
                want = expected == "true"
                terms.append((val == want) if op == "==" else (val != want))
                continue
            if gname in event_scope_gate_ids and op == "==" and expected == "true":
                # Pure event-scope gate (e.g. validation_scope): conservatively retain sibling tests.
                terms.append(True)
                continue
            return None
        ev = re.fullmatch(r"github\.event_name\s*(==|!=)\s*'([a-z_]+)'", part)
        if ev and events:
            op, ename = ev.groups()
            outcomes = {(e == ename) == (op == "==") for e in events}
            if len(outcomes) == 1:
                terms.append(outcomes.pop())
                continue
        return None
    if not saw_gate or not terms:
        return None
    return combiner(terms)


def job_inventory(wf, historical, contexts, changed, read_blob, repository=None, path=None):
    inventory = {}
    raw_protected = fault_job_ids(wf, historical)
    gate_ids = {jn for jn, jd in wf.get("jobs", {}).items() if _is_aggregator_gate_job(jn, jd)}
    change_gate_ids = {
        jn for jn, jd in wf.get("jobs", {}).items()
        if _is_change_detection_gate_job(jn, jd) or _is_pure_event_scope_gate_job(jn, jd)
    }
    event_scope_gate_ids = {
        jn for jn, jd in wf.get("jobs", {}).items() if _is_pure_event_scope_gate_job(jn, jd)
    }
    gate_outputs = {}
    for jn in change_gate_ids:
        gate_outputs.update(_eval_paths_filter_outputs(jn, wf["jobs"][jn], changed))
    non_gate_protected = raw_protected - gate_ids
    # Drop pure aggregator/summary gate jobs whenever a real failing job is already protected in this workflow.
    protected_ids = non_gate_protected if non_gate_protected else raw_protected
    protect_all_variants = _unmapped_historical(wf, historical)
    dependents = set()
    for jname_, job in wf.get("jobs", {}).items():
        if jname_ in gate_ids and non_gate_protected:
            continue
        dependents.update(required_needs(job, jname_ in protected_ids, change_gate_ids=change_gate_ids))
    # A historically failing non-Linux job (Windows/macOS) cannot be reproduced offline; when the same
    # workflow also has a historically failing hosted-Ubuntu job variant, keep it and omit the peer.
    def _variant_protected(jname, jdef, vals):
        if jname not in protected_ids:
            return False
        if protect_all_variants or historical is None:
            return True
        try:
            label = resolve(jdef.get("name", jname), vals)
            opts = [v for v in vals.values() if v]
            return bool({label, label + " (" + ", ".join(opts) + ")" if opts else label} & set(historical))
        except Unsupported:
            return True

    has_protected_linux = False
    for _pname, _pjob in wf.get("jobs", {}).items():
        if _pname not in protected_ids or not isinstance(_pjob, dict):
            continue
        try:
            _pvariants = expand(_pjob.get("strategy", {}).get("matrix", {}))
        except (Unsupported, TypeError, AttributeError, KeyError):
            continue
        for _pv in _pvariants:
            try:
                if (re.fullmatch(r"ubuntu-[\w.\-]+", str(resolve(_pjob.get("runs-on"), _pv)))
                        and _variant_protected(_pname, _pjob, _pv)):
                    has_protected_linux = True
            except Unsupported:
                pass
    for name, job in wf.get("jobs", {}).items():
        protect = name in protected_ids
        record = {"steps": [], "protected_historical_failure": protect}
        condition = str(job.get("if","")).strip()
        if condition.startswith("${{") and condition.endswith("}}"):
            condition = condition[3:-2].strip()
        repo_condition = re.fullmatch(r"github\.repository\s*(==|!=)\s*'([\w.-]+/[\w.-]+)'",condition)
        known_condition = None
        if repository and repo_condition:
            same = repository.casefold() == repo_condition[2].casefold()
            known_condition = same if repo_condition[1] == "==" else not same
            record["repository_condition"] = dict(expression=job["if"],repository=repository,value=known_condition)
        job_event_test = re.fullmatch(r"github\.event_name\s*(==|!=)\s*'([a-z_]+)'", condition)
        known_job_event = None
        if job_event_test and contexts and all(c and c.get("event") in {"push", "pull_request"} for c in contexts):
            events = {c["event"] for c in contexts}
            outcomes = {(e == job_event_test[2]) == (job_event_test[1] == "==") for e in events}
            if len(outcomes) == 1:
                known_job_event = outcomes.pop()
                record["job_event_condition"] = dict(expression=job["if"], events=sorted(events), value=known_job_event)
        if protect and condition and not repo_condition and known_job_event is None and (
            re.search(r"\bneeds\s*[.\[]", condition)
            or re.search(r"\b(?:github\.(?:repository|repository_owner|event_name|event\.pull_request|ref|actor)|contains\(|startsWith\(|endsWith\()", condition)
        ):
            # The job failed historically, so it executed: its job-level gating condition evaluated to true.
            record["historical_ran_condition"] = dict(expression=job["if"])
        known_gate_cond = None
        if not protect and condition and change_gate_ids:
            known_gate_cond = _eval_gate_condition(condition, gate_outputs, change_gate_ids, event_scope_gate_ids, contexts)
            if known_gate_cond is not None:
                record["gate_condition"] = dict(expression=job["if"], value=known_gate_cond)
        for index, step in enumerate(job.get("steps", [])):
            entry = {"index": index, "name": step.get("name") or step.get("uses") or
                     ("Run "+str(step.get("run", "")).strip().split("\n")[0])}
            if slack_report(wf,job,step) and not protect:
                entry["external_notification"] = True
            if "if" in step:
                entry["if"] = step["if"]
                event_expr = str(step["if"]).strip()
                if event_expr.startswith("${{") and event_expr.endswith("}}"):
                    event_expr = event_expr[3:-2].strip()
                test = re.fullmatch(r"github\.event_name\s*(==|!=)\s*'([a-z_]+)'",event_expr)
                # A scheduled rebuild is outside every evidenced PR/push episode.
                # Other distinctions (PR vs push) need the same workflow's run.
                if test and contexts and all(c and c.get("event") in {"push","pull_request"} for c in contexts):
                    events = {c["event"] for c in contexts if path and c.get("workflow") == path}
                    if test[2] == "schedule":
                        events = {c["event"] for c in contexts}
                    outcomes = {(e == test[2]) == (test[1] == "==") for e in events}
                    if len(outcomes) == 1:
                        entry["event_condition"] = dict(events=sorted(events),value=outcomes.pop())
                elif (re.fullmatch(r"startsWith\(\s*github\.ref\s*,\s*'refs/tags/[^']*'\s*\)|github\.ref_type\s*==\s*'tag'", event_expr)
                      and contexts and all(c and c.get("event") == "pull_request" for c in contexts)):
                    entry["event_condition"] = dict(events=["pull_request"], value=False)
            if "continue-on-error" in step:
                entry["continue_on_error"] = step["continue-on-error"]
            if "uses" in step:
                entry["uses"] = step["uses"]
            if "run" in step:
                raw = step["run"]
                entry["run_sha256"] = digest(raw.encode())
                # Ordinary single-command program checks are immutable across adapters.
                # Rich shell programs and environment setup also have ordered receipts,
                # but can require runner interpolation or offline install translation.
                if ("${{" not in raw and "\n" not in raw.strip() and
                        re.match(r"(?:npm (?:run|test|ci)\b|npx prettier\b|pnpm (?!install\b|audit\b)[a-z]"
                                 r"|python(?:3)? -m (?:pytest|unittest)\b|pytest\b|cargo (?:fmt|clippy|test)\b"
                                 r"|php artisan test\b|vendor/bin/phpunit\b|go (?:test|build|vet|run)\b|\./mvnw\s)", raw.strip())):
                    entry["exact_program_command"] = True
            record["steps"].append(entry)
        reason = None
        if name in gate_ids and non_gate_protected:
            reason = "Aggregator summary/gate job skipped; underlying failing target job is retained directly"
        elif not protect and name not in dependents:
            if known_condition is False:
                reason = "Historical upstream repository condition evaluates to false"
            elif known_job_event is False:
                reason = "Historical event condition on job evaluates to false"
            elif known_gate_cond is False:
                reason = "Change-detection gate condition evaluates to false for the changed files"
            elif is_trivial_sibling_job(name, job):
                reason = "Non-failing trivial lint/format/docs/spell/changelog sibling job skipped"
            elif name in change_gate_ids:
                reason = "Pure change-detection/scope gate job skipped; downstream jobs evaluated directly"
            else:
                reason = job_exclusion(job, contexts, changed, read_blob, wf)
                if not reason:
                    sib_unrunnable, _ = _job_unrunnable_reason(wf or {}, name, job)
                    if sib_unrunnable:
                        reason = f"Non-failing sibling job requires online or unrunnable environment: {sib_unrunnable}"
        record["disposition"] = "exclude" if reason else "retain"
        if reason:
            record["reason"] = reason
        try:
            variants = expand(job.get("strategy", {}).get("matrix", {}))
        except (Unsupported, TypeError, AttributeError, KeyError):
            variants = None
        record["matrix"] = []
        record["matrix_resolved"] = variants is not None
        for values in variants or []:
            try:
                runner = resolve(job.get("runs-on"), values)
            except Unsupported:
                runner = None
            variant_protect = protect
            if protect and not protect_all_variants and historical is not None:
                try:
                    v_label = resolve(job.get("name", name), values)
                    v_opts = [v for v in values.values() if v]
                    v_cands = {v_label, v_label + " (" + ", ".join(v_opts) + ")" if v_opts else v_label}
                    variant_protect = bool(v_cands & set(historical))
                except Unsupported:
                    variant_protect = True
            omit = (((not variant_protect or protect_all_variants) or has_protected_linux)
                    and name not in dependents and runner and
                    re.fullmatch(r"(?:windows|macos)-(?:latest|[\w.\-]+)", runner))
            pypy_omit = (not variant_protect and name not in dependents and
                         any(str(v).startswith("pypy") for v in values.values()))
            eol_omit = (not variant_protect and name not in dependents and _is_eol_matrix_variant(values))
            # `oldstable` aliases have no historical version evidence when only another variant failed.
            alias_omit = (not variant_protect and name not in dependents and
                          any(str(v) == "oldstable" for v in values.values()))
            record["matrix"].append(dict(values=values, runner=runner,
                disposition="exclude" if reason or omit or pypy_omit or eol_omit or alias_omit else "retain",
                reason=reason or (
                    "Non-Linux runner "+runner if omit else (
                        "PyPy optional matrix variant" if pypy_omit else (
                            "EOL non-target runtime matrix variant" if eol_omit else (
                                "Non-failing oldstable alias variant without historical version" if alias_omit else None
                            )
                        )
                    )
                )))
        if record["matrix"] and all(m["disposition"] == "exclude" for m in record["matrix"]):
            record.update(disposition="exclude",reason=reason or "All historical matrix variants require non-Linux runners")
        inventory[name] = record
    return inventory


def selected_source(content, inventory):
    """Feed only the prescribed job/matrix subset to the normal workflow translator."""
    wf = load_workflow(content)
    if not isinstance(wf, dict) or not isinstance(wf.get("jobs"), dict):
        return content
    changed = False
    for name, record in inventory.items():
        if record["disposition"] == "exclude" and name in wf["jobs"]:
            del wf["jobs"][name]
            changed = True
    for name, record in inventory.items():
        if record["disposition"] == "exclude":
            continue
        elif (record.get("repository_condition") or {}).get("value") is True:
            if wf["jobs"][name].get("if") != record["repository_condition"]["expression"]:
                raise ValueError("historical repository guard changed after scope review")
            wf["jobs"][name].pop("if")
            changed = True
        elif (record.get("job_event_condition") or {}).get("value") is True:
            if wf["jobs"][name].get("if") != record["job_event_condition"]["expression"]:
                raise ValueError("historical job event guard changed after scope review")
            wf["jobs"][name].pop("if")
            changed = True
        elif record.get("historical_ran_condition") or (record.get("gate_condition") or {}).get("value") is True:
            expected_expr = (record.get("historical_ran_condition") or record.get("gate_condition"))["expression"]
            if wf["jobs"][name].get("if") != expected_expr:
                raise ValueError("historical job guard changed after scope review")
            wf["jobs"][name].pop("if")
            needs = wf["jobs"][name].get("needs")
            if needs is not None:
                kept = sorted(n for n in required_needs(wf["jobs"][name], True) if n in wf["jobs"])
                if kept:
                    wf["jobs"][name]["needs"] = kept
                else:
                    wf["jobs"][name].pop("needs")
            changed = True
        if record["disposition"] != "exclude":
            # Prune excluded pure gate jobs from `needs` even when the job had no `if:`.
            needs = wf["jobs"][name].get("needs")
            if needs is not None:
                nlist = [needs] if isinstance(needs, str) else list(needs or [])
                kept = [n for n in nlist if n in wf["jobs"]]
                if len(kept) != len(nlist):
                    if kept:
                        wf["jobs"][name]["needs"] = kept
                    else:
                        wf["jobs"][name].pop("needs")
                    changed = True
            for entry in record["steps"]:
                if "event_condition" in entry:
                    step = wf["jobs"][name]["steps"][entry["index"]]
                    if step.get("if") != entry["if"]:
                        raise ValueError("historical event condition changed after scope review")
                    step["if"] = "true" if entry["event_condition"]["value"] else "false"
                    changed = True
        if record["disposition"] != "exclude" and any(m["disposition"] == "exclude" for m in record["matrix"]):
            wf["jobs"][name]["strategy"]["matrix"] = {"include": [
                m["values"] for m in record["matrix"] if m["disposition"] == "retain"]}
            changed = True
    return yaml.safe_dump(wf, sort_keys=False).encode() if changed else content


def load_or_build(dest, row, src, candidates, cache):
    # The source and image workers may both see a new tree during the same poll.
    import fcntl
    with (dest/"workflow-scope.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        return _load_or_build_locked(dest, row, src, candidates, cache)


def apply_offline_pruning(jobs, path, pruned):
    """Exclude evidence-proven offline-broken sibling variants (never the historical failure itself)."""
    for item in pruned or ():
        if item.get("path") != path or item.get("job") not in jobs:
            continue
        rec = jobs[item["job"]]
        target = encoded(item.get("matrix") or {})
        hit = False
        for variant in rec.get("matrix", []):
            if encoded(variant.get("values") or {}) == target and variant.get("disposition") == "retain":
                variant["disposition"] = "exclude"
                variant["reason"] = "Non-target sibling passed historically but fails in the offline container (nop evidence)"
                hit = True
        if hit and rec.get("matrix") and all(v["disposition"] == "exclude" for v in rec["matrix"]):
            rec["disposition"] = "exclude"
            rec["reason"] = "Non-target sibling passed historically but fails in the offline container (nop evidence)"


def _load_or_build_locked(dest, row, src, candidates, cache):
    pass
    scope_path = dest/"workflow-scope.json"
    old = json.loads(scope_path.read_bytes()) if scope_path.is_file() else {}
    key = pair_key(row)
    prior = old if old.get("pair") == key else {}
    manual = prior.get("reviewed_exclusions", {}) if prior.get("schema") else prior.get("excluded", {})
    # Sibling job variants that historically passed on the faulty commit but fail in the offline
    # container (proved by a nop run where the target reproduced exactly) cannot carry regression signal.
    pruned_file = dest / "offline-pruned.json"
    try:
        offline_pruned = json.loads(pruned_file.read_bytes()).get("jobs", []) if pruned_file.is_file() else []
    except (OSError, ValueError):
        offline_pruned = []
    inputs = digest(encoded([key, src["trees"], sorted(src["workflows"]), manual,
                             [(wf.get("wrong_run"), wf.get("right_run"), wf.get("wrong_context"), wf.get("right_context"),
                               [(j.get("name"), j.get("conclusion")) for j in wf.get("fault_jobs", [])])
                              for c in candidates for wf in c.get("workflows", [])],
                             {"implementation": SCOPE_IMPLEMENTATION}]
                            + ([{"offline_pruned": offline_pruned}] if offline_pruned else [])))
    if old.get("inputs") == inputs:
        if all(c is not None for cs in old["context"].values() for c in cs) or (
                time.time()-scope_path.stat().st_mtime < 3600):
            return old
    changed = subprocess.check_output(["git", "-C", str(dest/"source.git"), "diff",
        "--no-renames", "--name-only", "-z", row["wrong"], row["right"]]).decode().split("\0")
    changed = [p for p in changed if p]
    initially_required, implicit = required_workflows(dest, src, changed, manual)
    context = {side:[cached_context(cache,c,wf,side) for c in candidates for wf in c["workflows"]]
               for side in SIDES}
    failures = {}
    for candidate in candidates:
        for wf in candidate["workflows"]:
            if wf.get("fault_jobs"):
                failures.setdefault(wf["workflow"],set()).update(
                    j["name"] for j in wf["fault_jobs"] if j["conclusion"] == "failure")
    records = {s:{} for s in SIDES}
    retained = set()
    exclusions = {}
    for side in SIDES:
        def read_blob(name):
            result = subprocess.run(["git","-C",str(dest/"source.git"),"show",row[side]+":"+name],
                                    capture_output=True,timeout=30)
            return result.stdout if not result.returncode else None

        for f in sorted((dest/side/".github/workflows").glob("*")):
            if f.suffix not in (".yml",".yaml"):
                continue
            path = ".github/workflows/"+f.name
            data = f.read_bytes()
            wf = load_workflow(data)
            protected = path in src["workflows"]
            hist_failures = None if path in changed else failures.get(path) if protected else set()
            jobs = job_inventory(wf, hist_failures, context[side], changed, read_blob, repository=row["repository"], path=path)
            if protected and hist_failures:
                for _pass in range(3):
                    dependents = set()
                    for jn_dep, jdef in (wf.get("jobs") or {}).items():
                        if jobs.get(jn_dep, {}).get("disposition") == "retain" and isinstance(jdef, dict):
                            dependents.update(required_needs(jdef, jobs[jn_dep].get("protected_historical_failure", False)))
                    changed_disp = False
                    for jname, rec in jobs.items():
                        if rec["disposition"] == "retain" and not rec["protected_historical_failure"] and jname not in dependents:
                            jdef = wf["jobs"].get(jname, {})
                            skip_sibling = None
                            if "container" in jdef:
                                skip_sibling = "Non-failing sibling job requires custom/GPU container"
                            else:
                                for stp in jdef.get("steps", []):
                                    u = stp.get("uses", "")
                                    if any(u.startswith(pfx) for pfx in EXTERNAL_STEP_ACTIONS):
                                        skip_sibling = f"Non-failing sibling job uses external/heavy action {u.split('@')[0]}"
                                        break
                                    if HEAVY_OR_EXTERNAL_CMD_RE.search(stp.get("run", "")):
                                        skip_sibling = "Non-failing sibling job requires external interaction or browser download"
                                        break
                            if not skip_sibling:
                                try:
                                    def _hf(n, s=side):
                                        r = subprocess.run(["git", "-C", str(dest/"source.git"), "show", row[s]+":"+n], capture_output=True, timeout=15)
                                        if r.returncode:
                                            raise Unsupported("missing " + n)
                                        return r.stdout
                                    sub_wf = {**wf, "jobs": {jname: jdef}}
                                    sub_inv = {jname: rec}
                                    sub_blocked = []
                                    plan_workflow(path, selected_source(yaml.safe_dump(sub_wf, sort_keys=False).encode(), sub_inv), _hf, blocked=sub_blocked)
                                    if sub_blocked:
                                        skip_sibling = "Non-failing sibling job skipped: " + sub_blocked[0]["reason"]
                                except Unsupported as exc:
                                    skip_sibling = "Non-failing sibling job skipped: " + str(exc)[:160]
                                except Exception:
                                    pass
                            if skip_sibling:
                                rec["disposition"] = "exclude"
                                rec["reason"] = skip_sibling
                                for m in rec["matrix"]:
                                    m["disposition"] = "exclude"
                                    m["reason"] = skip_sibling
                                changed_disp = True
                    if not changed_disp:
                        break
            apply_offline_pruning(jobs, path, offline_pruned)
            reason = implicit.get(side+"/"+path)
            if not protected and not reason and path not in changed:
                reason = ref_exclusion(wf, context[side]) or auxiliary_exclusion_reason(path, wf)
            if not protected and not reason and jobs and all(j["disposition"]=="exclude" for j in jobs.values()):
                reason = "; ".join(sorted({j["reason"] for j in jobs.values()}))
            if not protected and not reason and path not in changed:
                try:
                    def _hf_aux(n, s=side):
                        r = subprocess.run(["git", "-C", str(dest/"source.git"), "show", row[s]+":"+n], capture_output=True, timeout=15)
                        if r.returncode:
                            raise Unsupported("missing " + n)
                        return r.stdout
                    aux_blocked = []
                    plan_workflow(path, selected_source(data, jobs), _hf_aux, blocked=aux_blocked)
                    if aux_blocked:
                        reason = "Unrelated or unconvertible auxiliary workflow skipped: " + aux_blocked[0]["reason"]
                except Exception as exc:
                    reason = "Unrelated or unconvertible auxiliary workflow skipped: " + str(exc)[:160]
            if protected:
                reason = None
            if reason:
                exclusions[side+"/"+path] = reason
            elif path in initially_required:
                retained.add(path)
            records[side][path] = dict(sha256=digest(data), disposition="exclude" if reason else "retain",
                reason=reason or ("Archived failing workflow; required" if protected else "Potential program regression check"),
                jobs=jobs)
    protected_set = set(src["workflows"])
    sibling_retained = sorted(p for p in retained if p not in protected_set)
    if len(sibling_retained) > MAX_SIBLING_REGRESSION_WORKFLOWS:
        ranked_siblings = sorted(
            sibling_retained,
            key=lambda p: _sibling_regression_score(
                p,
                load_workflow((dest / "right" / p).read_bytes()) if (dest / "right" / p).is_file() else (
                    load_workflow((dest / "wrong" / p).read_bytes()) if (dest / "wrong" / p).is_file() else {}
                ),
                (records["right"].get(p) or records["wrong"].get(p) or {}).get("jobs"),
                changed,
            ),
            reverse=True,
        )
        keep_siblings = set(ranked_siblings[:MAX_SIBLING_REGRESSION_WORKFLOWS])
        drop_reason = (
            f"Exceeded sibling regression workflow cap ({MAX_SIBLING_REGRESSION_WORKFLOWS}); "
            "kept top regression-relevant workflows"
        )
        for p in sibling_retained:
            if p not in keep_siblings:
                retained.discard(p)
                for side in SIDES:
                    if p in records[side] and records[side][p].get("disposition") == "retain":
                        records[side][p]["disposition"] = "exclude"
                        records[side][p]["reason"] = drop_reason
                        exclusions[side + "/" + p] = drop_reason
    retained.update(src["workflows"])
    scope = dict(schema=SCHEMA,pair=key,inputs=inputs,reviewed_exclusions=manual,context=context,
                 required=sorted(retained),excluded=exclusions,workflows=records)
    scope["fingerprint"] = digest(encoded(scope))
    frozen = dest/"workflow-scopes"/(scope["fingerprint"]+".json")
    if not frozen.exists():
        save(frozen, scope)
    save(scope_path,scope)
    return scope

def verify_translation(scope, plan, side, skipped=()):
    """Check a compiled plan against the independently enumerated original jobs and run steps."""
    required = set(scope["required"])
    actual = {(j["path"], j["job"], encoded(j["matrix"])): j for j in plan}
    if len(actual) != len(plan):
        raise ValueError("A workflow matrix variant was translated twice")
    for path in required:
        for name, job in scope["workflows"][side][path]["jobs"].items():
            if job["disposition"] == "exclude":
                continue
            if not job["matrix_resolved"]:
                raise ValueError(f"{path}/{name}: cannot verify coverage of dynamic matrix")
            for variant in job["matrix"]:
                if variant["disposition"] != "retain":
                    continue
                instance = (path, name, encoded(variant["values"]))
                row = actual.pop(instance, None)
                if instance in skipped:
                    continue
                if row is None:
                    raise ValueError(f"{path}/{name}: retained matrix row missing from execution plan")
                if len(row["steps"]) < len(job["steps"]):
                    raise ValueError(f"{path}/{name}: retained historical steps missing")
                for old in job["steps"]:
                    current = row["steps"][old["index"]]
                    if current["kind"] == "excluded":
                        if current.get("reason") == "external Slack notification with no exported result" and not old.get("external_notification"):
                            raise ValueError(f"{path}/{name}/{old['name']}: cannot omit a protected historical step")
                        if not current.get("reason") or ("run_sha256" in old and not old.get("external_notification") and "if" not in old and
                                old.get("continue_on_error") != "true"):
                            raise ValueError(f"{path}/{name}/{old['name']}: omitted required historical step")
                    elif "run_sha256" in old and current["kind"] != "run":
                        bootstrap = current.get("uses", "")
                        if not (current["kind"] == "tool" and current.get("tool") == "uv"
                                and re.fullmatch(r"pipx install uv(?:==\d+\.\d+\.\d+)?", bootstrap)
                                and old["run_sha256"] == digest(bootstrap.encode()) and current.get("version")):
                            raise ValueError(f"{path}/{name}/{old['name']}: historical command was not translated")
                    else:
                        if old.get("exact_program_command") and digest(current.get("command", "").encode()) != old["run_sha256"]:
                            raise ValueError(f"{path}/{name}/{old['name']}: historical program command was rewritten")
                        try:
                            label = resolve(old["name"], variant["values"])
                        except Unsupported:
                            continue
                        if label != current["name"]:
                            raise ValueError(f"{path}/{name}/{old['name']}: historical step order changed")
    if actual:
        raise ValueError(f"Unexpected matrix jobs in compiled plan: {len(actual)}")


# --- [workflow_environment] ---
import hashlib
import json
from pathlib import Path
import re
import shlex
import subprocess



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


def runtime_env(job, *, multi_go=False):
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
    if "GITHUB_OUTPUT" in context:
        result.append('export GITHUB_OUTPUT="$(mktemp)"')
    if job.get("taiki_installs"):
        result.append('export PATH="/opt/eco-cache/bin:$PATH"')
    for tool,version in job["tools"].items():
        if tool == "system":
            continue
        prefix="/opt/runtime/"+tool+"-"+version
        result.append('export PATH='+prefix+'/bin:"$PATH"')
        if tool=="python":
            result.extend(['export LD_LIBRARY_PATH='+prefix+'/lib:"${LD_LIBRARY_PATH:-}"',
                           'export PRE_COMMIT_HOME=/opt/eco-cache/pre-commit-' + version])
        if tool=="go":
            gocache = f"/opt/go-build-cache/{version}" if multi_go else "/opt/go-build-cache"
            result.extend(["export GOROOT="+prefix,"export GOTOOLCHAIN=local",
                           "export GOMODCACHE=/opt/go-mod", "export GOCACHE="+gocache])
        if tool=="node":
            from cwci.config import mirror_settings
            node_env = [
                "export npm_package_config_node_gyp_nodedir=" + prefix,
                "export npm_config_cache=/opt/npm-cache",
                "export COREPACK_HOME=/opt/eco-cache/corepack",
                "export YARN_CACHE_FOLDER=/opt/npm-cache/yarn",
                "export YARN_ENABLE_GLOBAL_CACHE=true",
                "export YARN_GLOBAL_FOLDER=/opt/npm-cache/yarn",
            ]
            npm_reg = mirror_settings().get("npm_registry")
            if npm_reg:
                node_env.append("export npm_config_registry=" + shlex.quote(npm_reg))
            node_env.append('if [[ -f /opt/harbor-cgroup-cpus.cjs ]]; then export NODE_OPTIONS="${NODE_OPTIONS:+$NODE_OPTIONS }--require /opt/harbor-cgroup-cpus.cjs"; fi')
            result.extend(node_env)

        if tool=="java":
            result.append("export JAVA_HOME="+prefix)
            if job.get("maven_version"):
                result.append('export PATH=/opt/maven-'+job["maven_version"]+'/bin:"$PATH"')
    if "rust" in job["tools"] or "rust" in job.get("ecosystems", {}):
        result.append('export CARGO_TARGET_DIR="${CARGO_TARGET_DIR:-/opt/cargo-target}"')
    result.extend(_runtimes.exports(job))
    result.extend(_runtimes.runtime_lines(job))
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
            elif re.fullmatch(r"npm (?:install|i) (?:-g|--global)(?: (?:--no-audit|--no-fund|--prefer-offline|--no-progress|--silent))* [a-zA-Z0-9@._/+-]+", line):
                pkg_tok = line.split()[-1]
                result.append("(cd "+work+" && npm install -g --ignore-scripts --no-audit --no-fund "+shlex.quote(pkg_tok)+" || true)")
            elif re.match(r"npm (?:install|i)(?: |$)", line) and not re.search(r"[;|&`$()<>]", line):
                result.append("(cd "+work+" && timeout 240 " + line + " --ignore-scripts --no-audit --no-fund || true)")
            elif re.match(r"pnpm install(?: |$)", line) and not re.search(r"[;|&`$()<>]", line):
                result.append("(cd "+work+" && timeout 240 " + line + " --ignore-scripts || true)")
            elif re.match(r"yarn(?: install)?(?: |$)", line) and not re.search(r"[;|&`$()<>]", line) and not re.match(r"yarn (?:test|lint|build|check|typecheck|fmt|format)\b", line):
                result.append("(cd "+work+" && timeout 240 bash -c 'command -v corepack >/dev/null 2>&1 && corepack enable && corepack prepare --activate || true' && timeout 240 yarn install --ignore-scripts || true)")
            elif re.fullmatch(r"make [a-zA-Z0-9_.-]*(?:install|deps)[a-zA-Z0-9_.-]*", line):
                result.append("(cd "+work+" && timeout 240 " + line + " || true)")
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
    from cwci.config import mirror_settings
    mirrors = mirror_settings()
    extra_env = ""
    if any("node" in job["tools"] or "pnpm" in job.get("ecosystems", {}) for job in plan):
        if mirrors["npm_registry"]:
            extra_env += f" npm_config_registry={shlex.quote(mirrors['npm_registry'])}"
        extra_env += " npm_config_ignore_scripts=true"
    if any("go" in job["tools"] for job in plan) and mirrors["goproxy"]:
        extra_env += f" GOPROXY={shlex.quote(mirrors['goproxy'])}"
    if any("python" in job["tools"] or "uv" in job.get("ecosystems", {}) for job in plan):
        if mirrors["pip_index_url"]:
            extra_env += f" PIP_INDEX_URL={shlex.quote(mirrors['pip_index_url'])}"
            extra_env += f" UV_INDEX_URL={shlex.quote(mirrors['pip_index_url'])}"
        if mirrors["pip_extra_index_url"]:
            extra_env += f" PIP_EXTRA_INDEX_URL={shlex.quote(mirrors['pip_extra_index_url'])}"
            extra_env += f" UV_EXTRA_INDEX_URL={shlex.quote(mirrors['pip_extra_index_url'])}"
        extra_env += " PIP_DEFAULT_TIMEOUT=180 UV_HTTP_TIMEOUT=180"
    lines = ["#!/bin/bash", "set -eu",
             "export npm_config_fetch_retries=5 npm_config_fetch_retry_maxtimeout=30000 PIP_RETRIES=5 CARGO_NET_RETRY=5" + extra_env]
    has_java = any("java" in job["tools"] for job in plan)
    if has_java and mirrors["maven_mirror_url"]:
        lines.append(
            "mkdir -p /root/.m2 && cat >/root/.m2/settings.xml <<'EOF'\n"
            "<settings><mirrors><mirror><id>custommaven</id><mirrorOf>central</mirrorOf>"
            f"<name>mirror</name><url>{mirrors['maven_mirror_url']}</url></mirror></mirrors></settings>\n"
            "EOF"
        )
    multi_go = len({j["tools"]["go"] for j in plan if "go" in j.get("tools", {})}) > 1
    groups = set()
    for job in plan:
        commands = []
        if "node" in job["tools"]:
            locked_dirs = set(directories(inputs, {"package-lock.json", "npm-shrinkwrap.json"}))
            for directory in sorted(locked_dirs):
                cmd = (
                    "(cd -- " + shlex.quote(directory)
                    + " && (npm ci --ignore-scripts --no-audit --no-fund"
                    + " || npm install --ignore-scripts --no-audit --no-fund))"
                )
                if directory != ".":
                    cmd = "(" + cmd + " || true)"
                commands.append(cmd)
            yarn_dirs = set(directories(inputs, {"yarn.lock"}))
            for directory in sorted(yarn_dirs):
                commands.append(
                    "(cd -- " + shlex.quote(directory)
                    + " && (command -v corepack >/dev/null 2>&1 && (corepack enable && corepack prepare --activate) || true)"
                    + " && timeout 240 bash -c 'yarn install --immutable --ignore-scripts || yarn install --ignore-scripts' || true)"
                )
            for directory in directories(inputs, {"package.json"}):
                if directory not in locked_dirs and directory not in yarn_dirs:
                    commands.append(
                        "(cd -- " + shlex.quote(directory)
                        + " && (grep -q '\"packageManager\"' package.json 2>/dev/null && command -v corepack >/dev/null 2>&1 && (corepack enable && corepack prepare --activate) || true)"
                        + " && npm install --ignore-scripts --no-audit --no-fund || true)"
                    )
        if "python" in job["tools"]:
            for directory in directories(inputs, {"pyproject.toml"}):
                py_extras = (
                    "python -c 'import pathlib,subprocess,sys\n"
                    "try:\n import tomllib\nexcept ImportError:\n sys.exit(0)\n"
                    "p=pathlib.Path(\"pyproject.toml\")\n"
                    "if not p.is_file(): sys.exit(0)\n"
                    "d=tomllib.loads(p.read_text(errors=\"replace\"))\n"
                    "build=list((d.get(\"build-system\") or {}).get(\"requires\") or [])\n"
                    "reqs=[]\n"
                    "proj=d.get(\"project\") or {}\n"
                    "reqs+=list(proj.get(\"dependencies\") or [])\n"
                    "for v in (proj.get(\"optional-dependencies\") or {}).values():\n"
                    " if isinstance(v,list): reqs+=[x for x in v if isinstance(x,str)]\n"
                    "for v in (d.get(\"dependency-groups\") or {}).values():\n"
                    " if isinstance(v,list): reqs+=[x for x in v if isinstance(x,str)]\n"
                    "ok=lambda r: isinstance(r,str) and r.strip() and \"git+\" not in r and \"@ file:\" not in r\n"
                    "dl=lambda items: subprocess.run([sys.executable,\"-m\",\"pip\",\"download\",\"-d\",\"/opt/wheels\",*items],check=False).returncode==0\n"
                    # PEP 517 build requirements are fetched on their own so one unresolvable runtime
                    # dependency cannot drop them; on a bulk failure retry each requirement separately.
                    "for group in ([r.strip() for r in build if ok(r)], [r.strip() for r in reqs if ok(r)]):\n"
                    " if group and not dl(group):\n"
                    "  [dl([r]) for r in group]\n"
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
                gocache = f"/opt/go-build-cache/{job['tools']['go']}" if multi_go else "/opt/go-build-cache"
                commands.append("(cd -- "+shlex.quote(directory)+" && go mod download all && go mod verify)")
                commands.append("(cd -- "+shlex.quote(directory)+" && mkdir -p "+gocache+" && timeout 180 env GOCACHE="+gocache+" go test -run=^$ ./... >/dev/null 2>&1 || true)")
        commands.extend(_runtimes.dependency_commands(job, inputs))
        for tool_spec in job.get("taiki_installs", []):
            crate, _, ver = tool_spec.partition("@")
            ver_flag = f" --version {shlex.quote(ver)}" if ver else ""
            if crate == "cargo-nextest" and not ver:
                commands.append(
                    "mkdir -p /opt/eco-cache/bin && "
                    "(curl -LsSf --retry 3 https://get.nexte.st/latest/linux | tar zxf - -C /opt/eco-cache/bin "
                    "|| cargo install --locked cargo-nextest --root /opt/eco-cache)"
                )
            else:
                commands.append(
                    f"mkdir -p /opt/eco-cache/bin && cargo install --locked {shlex.quote(crate)}{ver_flag} --root /opt/eco-cache"
                )
        if "rust" in job["tools"] or "rust" in job.get("ecosystems", {}):
            rust_dirs = [
                d for d in directories(inputs, {"Cargo.lock"})
                if (Path(d) / "Cargo.toml").as_posix() in inputs.get("files", {})
            ]
            if not rust_dirs and "Cargo.toml" in inputs.get("files", {}):
                rust_dirs = ["."]
            for directory in rust_dirs:
                commands.append(
                    "(cd -- " + shlex.quote(directory)
                    + " && (timeout 240 env CARGO_TARGET_DIR=/opt/cargo-target cargo test --workspace --no-run --offline"
                    + " || timeout 240 env CARGO_TARGET_DIR=/opt/cargo-target cargo test --no-run --offline) >/dev/null 2>&1 || true)"
                )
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
                uv_online = ["export UV_PYTHON_DOWNLOADS=automatic"] if "uv" in job.get("ecosystems", {}) else []
                lines.extend(["(", runtime_env(job, multi_go=multi_go), *uv_online, command, ")"])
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
                lines.extend(["(", *_runtimes.service_startup(job), ")"])
        for command in _runtimes.preflight_commands(job):
            key = (json.dumps(job["tools"], sort_keys=True), json.dumps(job.get("ecosystems", {}), sort_keys=True), command)
            if key not in seen:
                seen.add(key)
                lines.extend(["(", runtime_env(job), *_runtimes.exports(job, offline=True), command, ")"])
        for step in job["steps"]:
            if step["kind"] != "run":
                continue
            cmd = step["command"].strip()
            if "php" in job["tools"] and _runtimes.composer_preflight(cmd):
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
    stage_helpers, copy_helpers = _runtimes.supporting_stages(plan, base, log, pins)
    stages.extend(stage_helpers)
    copies.extend(copy_helpers)
    service_stages, service_copies, service_pins = _runtimes.service_image_layers(plan, context, base, log)
    stages.extend(service_stages)
    copies.extend(service_copies)
    pins.update(service_pins)
    for i,(tool,ver) in enumerate(runtimes):
        ref,src=image_spec(tool,ver)
        if tool == "php":
            ref = _runtimes.php_image_ref(ver)
        pins[ref]=base(ref,log)
        if tool == "php":
            stages.extend(_runtimes.runtime_stages(f"runtime{i}",ver,pins[ref]))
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
    extra_stages, extra_copies, extra_pins = _runtimes.ecosystem_image_layers(plan, base, log)
    stages.extend(extra_stages)
    copies.extend(extra_copies)
    pins.update(extra_pins)
    cli_stages, cli_copies, cli_pins = _runtimes.frozen_cli_layers(plan, base, log)
    stages.extend(cli_stages)
    copies.extend(cli_copies)
    pins.update(cli_pins)
    families={tool for tool,_ in runtimes if tool != "system"}
    has_rust = ("rust" in families) or any("rust" in job.get("ecosystems", {}) for job in plan)
    if len(families)>1 and not (families.issubset({"python","node","go","rust","java"}) or families == {"php","node"}):
        raise Unsupported("mixed base images require a compatible runtime adapter")
    if "node" not in families:
        agent_node_ref = "node:20-bookworm-slim"
        pins[agent_node_ref] = base(agent_node_ref, log)
        stages.append(f"FROM {pins[agent_node_ref]} AS agent_node")
        copies.append("COPY --from=agent_node /usr/local/bin/node /opt/agent-node/bin/node")
        copies.append("COPY --from=agent_node /usr/local/lib/node_modules /opt/agent-node/lib/node_modules")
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
              "RUN mkdir -p /opt/frozen-go /opt/wheels /opt/go-mod /opt/go-build-cache /opt/cargo-target /opt/npm-cache /opt/eco-cache /root/.m2 /root/.npm"]
    if "node" not in families:
        common.append(
            "RUN ln -sf /opt/agent-node/lib/node_modules/npm/bin/npm-cli.js /opt/agent-node/bin/npm && "
            "ln -sf /opt/agent-node/lib/node_modules/npm/bin/npx-cli.js /opt/agent-node/bin/npx && "
            "chmod 755 /opt/agent-node/bin/node /opt/agent-node/bin/npm /opt/agent-node/bin/npx && "
            "([ -x /usr/local/bin/node ] || ln -sf /opt/agent-node/bin/node /usr/local/bin/node) && "
            "([ -x /usr/local/bin/npm ] || ln -sf /opt/agent-node/bin/npm /usr/local/bin/npm) && "
            "([ -x /usr/local/bin/npx ] || ln -sf /opt/agent-node/bin/npx /usr/local/bin/npx)"
        )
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
    packages.update(("jq", "bc", "zip", "unzip", "file", "procps", "curl", "git", "ca-certificates"))
    if service_stages:
        packages.update(("proot", "util-linux", "coreutils"))
    apt_mirror = _runtimes.APT_MIRROR
    apt_direct = _runtimes.APT_DIRECT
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
        dockerfile.append(_runtimes.seed_composer(context))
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
    if "go" in families:
        dockerfile.append("COPY --from=warm /opt/go-build-cache/ /opt/go-build-cache/")
    if has_rust:
        dockerfile.append("COPY --from=warm /opt/cargo-target/ /opt/cargo-target/")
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
                   "ADD fault.tar /app/",
                   "RUN cd /app && rm -rf .git && git init -q --template= . && "
                   "git -c core.hooksPath=/dev/null add -A && "
                   "git -c core.hooksPath=/dev/null -c commit.gpgSign=false "
                   "-c user.name=Baseline -c user.email=baseline@localhost commit -qm baseline --allow-empty",
                   "COPY dependency-preflight.sh /opt/dependency-preflight.sh"]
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


def verifier(plan, *, repository=None):
    lines=[
        "#!/bin/bash",
        "set -eu",
        "logs=/logs/verifier",
        'mkdir -p "$logs"',
        'echo 0 > "$logs/reward.txt"',
        "success=1",
        """_cwci_clean_runtime_artifacts() {
  # Remove untracked runtime test debris (.db/.sqlite*/.wal/.shm/.pid) left by agent self-tests
  # without touching Git-tracked files, baseline fixtures, or pre-warmed caches.
  while IFS= read -r -d '' _art; do
    _rel="${_art#./}"
    if [[ -f /opt/.cwci-initial-artifacts.txt ]] && grep -Fxq -- "$_rel" /opt/.cwci-initial-artifacts.txt 2>/dev/null; then
      continue
    fi
    if [[ -d .git ]] && command -v git >/dev/null 2>&1 && git ls-files --error-unmatch -- "$_rel" >/dev/null 2>&1; then
      continue
    fi
    rm -f -- "$_art"
  done < <(find . \\( -name node_modules -o -name target -o -name .venv -o -name venv -o -name .nuxt -o -name .next -o -name vendor -o -name .git -o -name .cargo -o -name .gradle -o -name .m2 \\) -prune -o -type f \\( -name '*.db' -o -name '*.db-wal' -o -name '*.db-shm' -o -name '*.db-journal' -o -name '*.sqlite' -o -name '*.sqlite3' -o -name '*.sqlite-wal' -o -name '*.sqlite-shm' -o -name '*.sqlite3-wal' -o -name '*.sqlite3-shm' -o -name '*.wal' -o -name '*.shm' -o -name '*.pid' \\) -print0 2>/dev/null)
}""",
    ]
    multi_go = len({j["tools"]["go"] for j in plan if "go" in j.get("tools", {})}) > 1
    repo_short = re.sub(r"[^A-Za-z0-9._-]", "_", (repository or "").rsplit("/", 1)[-1]).strip("._")
    if needs_git_snapshot(plan):
        lines.append('tracked_paths="$(dirname "$(realpath "$0")")/historical-tracked.z"')
    for i,job in enumerate(plan):
        if repo_short:
            work_setup = [
                "work_root=$(mktemp -d)",
                """trap 'rm -rf -- "$work_root"' EXIT""",
                f'work="$work_root/{repo_short}"',
                'mkdir -p "$work"',
                'cp -a /app/. "$work/"',
                'cd "$work"',
                "_cwci_clean_runtime_artifacts",
            ]
        else:
            work_setup = [
                "work=$(mktemp -d)",
                """trap 'rm -rf -- "$work"' EXIT""",
                'cp -a /app/. "$work/"',
                'cd "$work"',
                "_cwci_clean_runtime_artifacts",
            ]
        lines+=["set +e","(","set -e",*work_setup]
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
        lines += [runtime_env(job, multi_go=multi_go), *_runtimes.exports(job, offline=True),
                "export PIP_NO_INDEX=1 PIP_FIND_LINKS=/opt/wheels npm_config_offline=true "
                "GOPROXY=file:///opt/go-mod/cache/download GOSUMDB=off"]
        if "php" in job["tools"]:
            lines.extend(["export COMPOSER_DISABLE_NETWORK=1", *_runtimes.job_setup(job)])
        lines.extend(_runtimes.service_startup(job, workspace=True))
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

