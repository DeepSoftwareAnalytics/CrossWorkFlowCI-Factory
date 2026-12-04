#!/usr/bin/env python3
"""Deterministic Offline GitHub Actions Workflow Normalizer (Rules R1-R5).

Applies ONLY universal, declarative, auditable rules (R1-R5) — NEVER cherry-picks
individual test functions or rewrites `run:` test assertions:
  R1 (Event Normalization): Select push/pull_request CI workflows and pin `push` trigger.
  R2 (Pure-Linux x86_64 Filter): Drop macOS/Windows/ARM jobs and non-Linux matrix entries.
  R3 (Cloud/Secret Strip): Drop jobs requiring external non-GITHUB_TOKEN secrets or cloud
      publish/release/deploy/comment side effects; neutralize cloud-only telemetry steps.
  R4 (Container Parity & Offline Toolchains): Inject `defaults.run.shell: bash`, offline
      toolchain cache env vars (respecting baked image ENV), pin core local-mirrored actions,
      neutralize pre-baked setup actions & online apt/rustup installers, and normalize local
      `.github/actions/**/action.yml` composite actions in place.
  R5 (Service Container Port Bridge): Override/record `services:` images, drop host port
      publishing, and inject a TCP_NODELAY loopback port-forwarder (`127.0.0.1:H -> svc:C`).
"""
from __future__ import annotations

import copy
import json
import re
import shutil
from pathlib import Path
from typing import Any

import yaml

NON_LINUX_RE = re.compile(r"(macos|darwin|osx|windows|win32|win64|msvc|openbsd|freebsd)", re.I)
NON_X64_RE = re.compile(r"(aarch64|arm64|ubuntu-[0-9.]+-arm|armv7|i686|riscv64|s390x|ppc64)", re.I)
CLOUD_JOB_NAME_RE = re.compile(
    r"(^publish$|^release|deploy|gh-pages|pages|codecov|coveralls|labeler|stale|cla|"
    r"welcome|triage|comment|sponsor|dependabot|renovate|sbom|attest|cloud-test|staging|"
    r"pr-title|ai-review|copilot|audit-pr)",
    re.I,
)
EXTERNAL_SECRET_RE = re.compile(r"secrets\.([A-Za-z0-9_]+)")

CLOUD_ONLY_ACTIONS = {
    "codecov/codecov-action",
    "coverallsapp/github-action",
    "Swatinem/rust-cache",
    "rust-cache",
    "extractions/setup-crate",
    "step-security/harden-runner",
    "github/codeql-action",
    "dorny/test-reporter",
    "mikepenz/action-junit-report",
    "EnricoMi/publish-unit-test-result-action",
    "peter-evans/create-pull-request",
    "marocchino/sticky-pull-request-comment",
    "actions/stale",
    "actions/dependency-review-action",
    "docker/login-action",
    "docker/metadata-action",
    "docker/setup-buildx-action",
    "docker/setup-qemu-action",
    "jlumbroso/free-disk-space",
}

LOCAL_MIRRORED_ACTIONS = {
    "actions/checkout": "actions/checkout@v4",
    "actions/upload-artifact": "actions/upload-artifact@v4",
    "actions/download-artifact": "actions/download-artifact@v4",
    "actions/cache": "actions/cache@v4",
    "actions/cache/restore": "actions/cache/restore@v4",
    "actions/cache/save": "actions/cache/save@v4",
    "dorny/paths-filter": "dorny/paths-filter@v3",
    "actions/github-script": "actions/github-script@v7",
}

PREBAKED_SETUP_ACTIONS = {
    "actions/setup-go",
    "actions/setup-node",
    "actions/setup-python",
    "actions/setup-java",
    "actions/setup-dotnet",
    "actions/setup-ruby",
    "dtolnay/rust-toolchain",
    "actions-rust-lang/setup-rust-toolchain",
    "actions-rs/toolchain",
    "taiki-e/install-action",
    "btaiki/install-action",
    "rui314/setup-mold",
    "Vampire/setup-wsl",
    "msys2/setup-msys2",
    "ilammy/msvc-dev-cmd",
    "DeterminateSystems/nix-installer-action",
    "cachix/install-nix-action",
    "gabrielfalcao/pyenv-action",
    "astral-sh/setup-uv",
    "snok/install-poetry",
    "deadsnakes/action",
    "pnpm/action-setup",
    "oven-sh/setup-bun",
    "shivammathur/setup-php",
    "ruby/setup-ruby",
    "gradle/actions/setup-gradle",
    "gradle/gradle-build-action",
    "jdx/mise-action",
    "mozilla-actions/sccache-action",
    "golangci/golangci-lint-action",
    "EmbarkStudios/cargo-deny-action",
    "EmbarkStudios/cargo-about",
}


def _yaml_load(text: str) -> dict[str, Any]:
    data = yaml.safe_load(text)
    if not isinstance(data, dict):
        return {}
    if True in data and "on" not in data:
        data["on"] = data.pop(True)
    return data


class _LiteralStr(str):
    pass


def _literal_representer(dumper, data):
    return dumper.represent_scalar("tag:yaml.org,2002:str", data, style="|")


class _CleanDumper(yaml.SafeDumper):
    pass


_CleanDumper.add_representer(_LiteralStr, _literal_representer)


def _wrap_multiline(obj: Any) -> Any:
    if isinstance(obj, dict):
        return {k: _wrap_multiline(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_wrap_multiline(v) for v in obj]
    if isinstance(obj, str) and "\n" in obj:
        return _LiteralStr(obj)
    return obj


def _yaml_dump(data: dict[str, Any]) -> str:
    return yaml.dump(_wrap_multiline(data), Dumper=_CleanDumper, sort_keys=False, allow_unicode=True, width=120)


def _triggers_on_code_change(on_block: Any) -> bool:
    if isinstance(on_block, str):
        return on_block in ("push", "pull_request", "pull_request_target")
    if isinstance(on_block, list):
        return any(x in ("push", "pull_request", "pull_request_target") for x in on_block)
    if isinstance(on_block, dict):
        return any(k in on_block for k in ("push", "pull_request", "pull_request_target"))
    return False


def _job_uses_external_secrets(job_obj: Any) -> list[str]:
    blob = yaml.safe_dump(job_obj)
    found = set(EXTERNAL_SECRET_RE.findall(blob))
    found.discard("GITHUB_TOKEN")
    return sorted(found)


def _is_non_linux_runner(runs_on: Any) -> bool:
    if isinstance(runs_on, str):
        if "${{" in runs_on:
            return False
        return bool(NON_LINUX_RE.search(runs_on))
    if isinstance(runs_on, list):
        joined = " ".join(str(x) for x in runs_on)
        if "${{" in joined:
            return False
        return bool(NON_LINUX_RE.search(joined))
    return False


def _filter_matrix_non_linux(
    strategy: dict[str, Any],
    *,
    service_image_overrides: dict[str, str] | None = None,
    matrix_pin: dict[str, list[Any]] | None = None,
) -> tuple[dict[str, Any], bool]:
    """Filter non-Linux/non-x86_64 OS entries from strategy.matrix and apply optional version pins."""
    st = copy.deepcopy(strategy)
    matrix = st.get("matrix")
    if not isinstance(matrix, dict):
        return st, False

    for key in list(matrix.keys()):
        if key in ("os", "platform", "runner", "runs-on", "runs_on") and isinstance(matrix[key], list):
            kept = [v for v in matrix[key] if not NON_LINUX_RE.search(str(v)) and not NON_X64_RE.search(str(v))]
            if not kept:
                return st, True
            matrix[key] = kept
        elif key in ("include", "settings") and isinstance(matrix[key], list):
            kept = []
            for entry in matrix[key]:
                if isinstance(entry, dict):
                    os_vals = " ".join(
                        str(entry.get(k, ""))
                        for k in ("os", "platform", "runner", "runs-on", "runs_on", "host", "target", "package")
                    )
                    if NON_LINUX_RE.search(os_vals) or NON_X64_RE.search(os_vals):
                        continue
                kept.append(entry)
            if not kept and key == "settings":
                return st, True
            matrix[key] = kept
        elif key == "dbversion" and isinstance(matrix[key], list) and service_image_overrides:
            mapped = []
            for v in matrix[key]:
                sv = str(v)
                for pat, repl in service_image_overrides.items():
                    if re.search(pat, sv):
                        sv = repl
                        break
                if sv not in mapped:
                    mapped.append(sv)
            matrix[key] = mapped

    if matrix_pin:
        for pk, pv in matrix_pin.items():
            if pk in matrix:
                if pk != "include" and isinstance(matrix[pk], list) and isinstance(pv, list):
                    inter = [v for v in matrix[pk] if v in pv]
                    matrix[pk] = inter if inter else copy.deepcopy(pv)
                else:
                    matrix[pk] = copy.deepcopy(pv)
        if "include" in matrix and "include" not in matrix_pin and isinstance(matrix["include"], list):
            kept_inc = []
            for entry in matrix["include"]:
                if isinstance(entry, dict):
                    conflict = any(
                        pk in entry and isinstance(pv, list) and entry[pk] not in pv
                        for pk, pv in matrix_pin.items()
                        if pk != "include"
                    )
                    if conflict:
                        continue
                kept_inc.append(entry)
            if kept_inc:
                matrix["include"] = kept_inc
            else:
                matrix.pop("include", None)

    return st, False


def _normalize_steps(
    steps: list[Any],
    action_mirror_mode: str,
    forgejo_mirror_base: str,
    use_prebaked_toolchains: bool,
    discovered_actions: set[str],
    rule_notes: list[str],
    online_record_mode: bool = False,
) -> list[Any]:
    out_steps = []
    for step in steps:
        if not isinstance(step, dict):
            out_steps.append(step)
            continue
        uses = step.get("uses")
        if not isinstance(uses, str):
            if use_prebaked_toolchains and isinstance(step.get("run"), str):
                new_step = copy.deepcopy(step)
                rtxt = new_step["run"]
                lines = []
                changed = False
                skip_continuation = False
                for ln in rtxt.splitlines():
                    s = ln.strip()
                    if not online_record_mode and skip_continuation:
                        lines.append(f"# [cwci offline R4] skipped continuation: {s}")
                        skip_continuation = s.endswith("\\")
                        changed = True
                        continue
                    if not online_record_mode and re.match(
                        r"^(rustup\s+(show active-toolchain \|\||toolchain install|component add|override|update)"
                        r"|cargo \+beta\b"
                        r"|sudo\s+apt-get\s+(update|install)\b|apt-get\s+(update|install)\b"
                        r"|sudo\s+apt-add-repository\b|apt-add-repository\b"
                        r"|sudo\s+dpkg\s+--add-architecture\b|dpkg\s+--add-architecture\b"
                        r"|pip\s+install\s+tox\b|python3?\s+-m\s+pip\s+install\s+--upgrade\s+pip\b"
                        r"|tox\s+run\s+.*--notest\b"
                        r"|npm\s+install\s+-g\s+npm@"
                        r"|corepack\s+enable\b)",
                        s,
                    ):
                        lines.append(f"echo '[cwci offline R4] pre-baked toolchain/pkg skipped: {s.replace(chr(39), '')}'")
                        skip_continuation = s.endswith("\\")
                        changed = True
                    else:
                        if re.search(r"\$\{\{\s*runner\.workspace\s*\}\}", ln):
                            ln = re.sub(r"\$\{\{\s*runner\.workspace\s*\}\}", "${GITHUB_WORKSPACE}/..", ln)
                            changed = True
                        lines.append(ln)
                if changed:
                    new_step["run"] = "\n".join(lines) + "\n"
                    rule_notes.append("R4: neutralized online installer lines (pre-baked in hermetic image)")
                out_steps.append(new_step)
            else:
                out_steps.append(step)
            continue
        if uses.startswith("./") or uses.startswith("docker://"):
            out_steps.append(step)
            continue

        base = uses.split("@")[0]
        if base == "awalsh128/cache-apt-pkgs-action":
            pkgs = str(((step.get("with") or {}).get("packages") or "")).strip()
            if online_record_mode and pkgs:
                rule_notes.append(f"R4-online: expanded `{uses}` into real apt-get install during Record-Once")
                out_steps.append({
                    "name": step.get("name") or f"[record-once-apt] {base}",
                    "run": f"sudo apt-get -o Acquire::Retries=5 update -qq && DEBIAN_FRONTEND=noninteractive sudo apt-get install -y --no-install-recommends {pkgs}",
                })
            else:
                rule_notes.append(f"R4: pre-baked apt packages step `{uses}`")
                out_steps.append({
                    "name": step.get("name") or f"[hermetic-apt] {base}",
                    "run": f"echo '[cwci offline normalizer R4] using pre-baked apt packages for {uses}'",
                })
            continue
        if base in CLOUD_ONLY_ACTIONS or any(base.startswith(p + "/") for p in CLOUD_ONLY_ACTIONS):
            rule_notes.append(f"R3: neutralized offline cloud/cache step `{uses}`")
            out_steps.append({
                "name": step.get("name") or f"[offline-noop] {base}",
                "run": f"echo '[cwci offline normalizer R3] skipped cloud/cache action: {uses}'",
            })
            continue

        if use_prebaked_toolchains and (
            base in PREBAKED_SETUP_ACTIONS
            or any(base.startswith(p + "/") for p in PREBAKED_SETUP_ACTIONS)
            or (base not in LOCAL_MIRRORED_ACTIONS and re.search(r"/(?:actions-)?(?:setup|install)-", base, re.I))
        ):
            rule_notes.append(f"R4: pre-baked toolchain step `{uses}` (using frozen runner image toolchain)")
            out_steps.append({
                "name": step.get("name") or f"[hermetic-toolchain] {base}",
                "run": f"echo '[cwci offline normalizer R4] using pre-baked hermetic toolchain for {uses}'",
            })
            continue

        discovered_actions.add(uses)
        new_step = copy.deepcopy(step)
        if base in LOCAL_MIRRORED_ACTIONS:
            pinned = LOCAL_MIRRORED_ACTIONS[base]
            if new_step["uses"] != pinned:
                rule_notes.append(f"R4: pinned core action `{uses}` -> `{pinned}` (local mirror)")
                new_step["uses"] = pinned
        if action_mirror_mode == "forgejo":
            owner_repo = base.replace("/", "__")
            ref = uses.split("@", 1)[1] if "@" in uses else "main"
            new_step["uses"] = f"{forgejo_mirror_base}/{owner_repo}@{ref}"
            rule_notes.append(f"R4: rewrote `{uses}` -> `{new_step['uses']}`")
        out_steps.append(new_step)
    return out_steps


def normalize_repo_workflows(
    repo_dir: Path,
    out_wf_dir: Path,
    *,
    action_mirror_mode: str = "passthrough",
    forgejo_mirror_base: str = "http://forgejo:3000/actions-mirror",
    runner_label: str = "ubuntu-latest",
    use_prebaked_toolchains: bool = True,
    allowed_workflows: list[str] | None = None,
    allowed_jobs: dict[str, list[str]] | None = None,
    service_image_overrides: dict[str, str] | None = None,
    matrix_pin: dict[str, list[Any]] | None = None,
    normalize_local_actions_in_place: bool = True,
    image_env: dict[str, str] | None = None,
    online_record_mode: bool = False,
) -> dict[str, Any]:
    """Deterministically normalize all CI workflows in repo_dir into out_wf_dir."""
    src_wf_dir = repo_dir / ".github" / "workflows"
    if out_wf_dir.exists():
        shutil.rmtree(out_wf_dir)
    out_wf_dir.mkdir(parents=True, exist_ok=True)

    report: dict[str, Any] = {
        "repo_dir": str(repo_dir),
        "action_mirror_mode": action_mirror_mode,
        "runner_label": runner_label,
        "workflows": [],
        "discovered_external_actions": [],
        "discovered_service_images": [],
    }
    discovered_actions: set[str] = set()
    discovered_services: set[str] = set()

    if not src_wf_dir.exists():
        return report

    wf_files = sorted(list(src_wf_dir.glob("*.yml")) + list(src_wf_dir.glob("*.yaml")))
    for wf_path in wf_files:
        wf_name = wf_path.name
        raw = wf_path.read_text(encoding="utf-8", errors="replace")
        doc = _yaml_load(raw)
        wf_entry: dict[str, Any] = {
            "file": wf_name,
            "status": "kept",
            "reason": "",
            "jobs": [],
        }

        if allowed_workflows is not None and wf_name not in allowed_workflows:
            wf_entry["status"] = "skipped_by_scope"
            wf_entry["reason"] = "Not in allowed_workflows scope"
            report["workflows"].append(wf_entry)
            continue

        if not _triggers_on_code_change(doc.get("on")):
            wf_entry["status"] = "dropped"
            wf_entry["reason"] = "R1: workflow does not trigger on push/pull_request"
            report["workflows"].append(wf_entry)
            continue

        if CLOUD_JOB_NAME_RE.search(wf_path.stem) and (allowed_workflows is None or wf_name not in allowed_workflows):
            wf_entry["status"] = "dropped"
            wf_entry["reason"] = f"R3: cloud/meta workflow name ({wf_name})"
            report["workflows"].append(wf_entry)
            continue

        jobs = doc.get("jobs")
        if not isinstance(jobs, dict) or not jobs:
            wf_entry["status"] = "dropped"
            wf_entry["reason"] = "R1: no jobs defined"
            report["workflows"].append(wf_entry)
            continue

        new_doc: dict[str, Any] = {}
        if "name" in doc:
            new_doc["name"] = doc["name"]
        new_doc["on"] = {"push": {}}
        for k, v in doc.items():
            if k not in ("name", "on", "jobs"):
                new_doc[k] = copy.deepcopy(v)

        # R4: VM-to-Container shell parity (`ubuntu-latest` defaults to bash)
        wf_defaults = copy.deepcopy(new_doc.get("defaults") or {})
        wf_run_defaults = dict(wf_defaults.get("run") or {})
        wf_run_defaults.setdefault("shell", "bash")
        wf_defaults["run"] = wf_run_defaults
        new_doc["defaults"] = wf_defaults

        # R4: Offline language & package-manager cache env (respecting baked image ENV)
        img_env = image_env or {}
        wf_env = dict(new_doc.get("env") or {})
        wf_env.setdefault("CARGO_NET_OFFLINE", "true")
        if "CARGO_HOME" not in img_env:
            wf_env.setdefault("CARGO_HOME", "/root/.cargo")
        if "RUSTUP_HOME" not in img_env:
            wf_env.setdefault("RUSTUP_HOME", "/root/.rustup")
        if "GOPROXY" not in img_env:
            wf_env.setdefault("GOPROXY", "file:///go/pkg/mod/cache/download")
        wf_env.setdefault("GOSUMDB", "off")
        wf_env.setdefault("NPM_CONFIG_OFFLINE", "true")
        if "NPM_CONFIG_CACHE" not in img_env:
            wf_env.setdefault("NPM_CONFIG_CACHE", "/root/.npm")
        if "npm_config_store_dir" not in img_env:
            wf_env.setdefault("npm_config_store_dir", "/opt/npm-cache/pnpm-store")
        if "PNPM_STORE_DIR" not in img_env:
            wf_env.setdefault("PNPM_STORE_DIR", "/opt/npm-cache/pnpm-store")
        wf_env.setdefault("npm_config_manage_package_manager_versions", "false")
        wf_env.setdefault("PNPM_MANAGE_PACKAGE_MANAGER_VERSIONS", "false")
        wf_env.setdefault("npm_config_engine_strict", "false")
        wf_env.setdefault("COREPACK_ENABLE_STRICT", "0")
        wf_env.setdefault("NPM_CONFIG_AUDIT", "false")
        wf_env.setdefault("NPM_CONFIG_FUND", "false")
        wf_env.setdefault("NPM_CONFIG_UPDATE_NOTIFIER", "false")
        wf_env.setdefault("NPM_CONFIG_FETCH_RETRIES", "0")
        wf_env.setdefault("NPM_CONFIG_FETCH_TIMEOUT", "3000")
        wf_env.setdefault("YARN_ENABLE_GLOBAL_CACHE", "true")
        if "YARN_CACHE_FOLDER" not in img_env:
            wf_env.setdefault("YARN_CACHE_FOLDER", "/opt/npm-cache/yarn")
        if "YARN_GLOBAL_FOLDER" not in img_env:
            wf_env.setdefault("YARN_GLOBAL_FOLDER", "/opt/npm-cache/yarn")
        if "COREPACK_HOME" not in img_env:
            wf_env.setdefault("COREPACK_HOME", "/opt/eco-cache/corepack")
        wf_env.setdefault("UV_OFFLINE", "1")
        if "UV_PYTHON_INSTALL_DIR" not in img_env:
            wf_env.setdefault("UV_PYTHON_INSTALL_DIR", "/opt/eco-cache/uv-python")
        wf_env.setdefault("PIP_NO_INDEX", "1")
        new_doc["env"] = wf_env
        new_jobs: dict[str, Any] = {}

        for jid, job in jobs.items():
            if not isinstance(job, dict):
                continue
            jrep: dict[str, Any] = {"job_id": jid, "status": "kept", "notes": []}

            explicitly_allowed = bool(allowed_jobs and wf_name in allowed_jobs and jid in allowed_jobs[wf_name])
            if allowed_jobs and wf_name in allowed_jobs and not explicitly_allowed:
                jrep["status"] = "skipped_by_scope"
                jrep["notes"].append("Excluded by job scope")
                wf_entry["jobs"].append(jrep)
                continue

            if CLOUD_JOB_NAME_RE.search(jid) and not explicitly_allowed:
                jrep["status"] = "dropped"
                jrep["notes"].append("R3: cloud/publish/meta job")
                wf_entry["jobs"].append(jrep)
                continue

            ext_secrets = _job_uses_external_secrets(job)
            if ext_secrets and not explicitly_allowed:
                jrep["status"] = "dropped"
                jrep["notes"].append(f"R3: requires external secrets {ext_secrets}")
                wf_entry["jobs"].append(jrep)
                continue

            if isinstance(job.get("uses"), str) and not job["uses"].startswith("./"):
                jrep["status"] = "dropped"
                jrep["notes"].append(f"R3: external reusable workflow `{job['uses']}`")
                wf_entry["jobs"].append(jrep)
                continue

            if _is_non_linux_runner(job.get("runs-on")):
                jrep["status"] = "dropped"
                jrep["notes"].append(f"R2: non-Linux runner `{job.get('runs-on')}`")
                wf_entry["jobs"].append(jrep)
                continue

            new_job = copy.deepcopy(job)
            if isinstance(new_job.get("strategy"), dict):
                st, empty = _filter_matrix_non_linux(
                    new_job["strategy"],
                    service_image_overrides=service_image_overrides,
                    matrix_pin=matrix_pin,
                )
                if empty:
                    jrep["status"] = "dropped"
                    jrep["notes"].append("R2: matrix became empty after filtering non-Linux OS")
                    wf_entry["jobs"].append(jrep)
                    continue
                new_job["strategy"] = st

            new_job["runs-on"] = runner_label
            jrep["notes"].append(f"R4: mapped runs-on -> {runner_label}")

            services = new_job.get("services")
            service_port_forwards: list[tuple[str, int, int]] = []
            if isinstance(services, dict):
                for sname, sbody in services.items():
                    if isinstance(sbody, dict) and sbody.get("image"):
                        img = str(sbody["image"])
                        if service_image_overrides:
                            for pat, repl in service_image_overrides.items():
                                if re.search(pat, img):
                                    sbody["image"] = repl
                                    jrep["notes"].append(f"R5: pinned service {sname} image `{img}` -> `{repl}`")
                                    img = repl
                                    break
                        discovered_services.add(img)
                    if isinstance(sbody, dict) and isinstance(sbody.get("ports"), list):
                        for pspec in sbody["ports"]:
                            ps = str(pspec).split("/")[0].strip()
                            if ":" in ps:
                                hp, cp = ps.split(":", 1)
                                if hp.isdigit() and cp.isdigit():
                                    service_port_forwards.append((sname, int(hp), int(cp)))
                            elif ps.isdigit():
                                service_port_forwards.append((sname, int(ps), int(ps)))
                        sbody.pop("ports", None)

            if isinstance(new_job.get("steps"), list):
                norm_steps = _normalize_steps(
                    new_job["steps"],
                    action_mirror_mode=action_mirror_mode,
                    forgejo_mirror_base=forgejo_mirror_base,
                    use_prebaked_toolchains=use_prebaked_toolchains,
                    discovered_actions=discovered_actions,
                    rule_notes=jrep["notes"],
                    online_record_mode=online_record_mode,
                )
                if service_port_forwards:
                    fw_json = json.dumps(service_port_forwards)
                    shim_script = (
                        "NODE_BIN=$(command -v node || echo /__e/node20/bin/node)\n"
                        "cat <<'NODE_EOF' > /tmp/_cwci_svc_bridge.js\n"
                        "const net = require('net');\n"
                        f"const forwards = {fw_json};\n"
                        "for (const [host, hport, cport] of forwards) {\n"
                        "  const srv = net.createServer({ noDelay: true }, (client) => {\n"
                        "    client.setNoDelay(true);\n"
                        "    const remote = net.connect({ port: cport, host, noDelay: true });\n"
                        "    remote.setNoDelay(true);\n"
                        "    client.pipe(remote);\n"
                        "    remote.pipe(client);\n"
                        "    client.on('error', () => remote.destroy());\n"
                        "    remote.on('error', () => client.destroy());\n"
                        "  });\n"
                        "  srv.listen(hport, '127.0.0.1');\n"
                        "}\n"
                        "NODE_EOF\n"
                        "nohup \"$NODE_BIN\" /tmp/_cwci_svc_bridge.js >/tmp/_cwci_svc_bridge.log 2>&1 &\n"
                        "\"$NODE_BIN\" -e '\n"
                        "const net = require(\"net\");\n"
                        f"const forwards = {fw_json};\n"
                        "async function waitOne(host, port) {\n"
                        "  for (let i = 0; i < 60; i++) {\n"
                        "    const ok = await new Promise((res) => {\n"
                        "      const s = net.connect(port, host);\n"
                        "      s.once(\"connect\", () => { s.destroy(); res(true); });\n"
                        "      s.once(\"error\", () => { s.destroy(); res(false); });\n"
                        "      s.setTimeout(1000, () => { s.destroy(); res(false); });\n"
                        "    });\n"
                        "    if (ok) return;\n"
                        "    await new Promise(r => setTimeout(r, 1000));\n"
                        "  }\n"
                        "  throw new Error(\"Timed out waiting for service \" + host + \":\" + port);\n"
                        "}\n"
                        "(async () => {\n"
                        "  for (const [h, hp, cp] of forwards) {\n"
                        "    await waitOne(h, cp);\n"
                        "    await waitOne(\"127.0.0.1\", hp);\n"
                        "    console.log(\"[cwci R5] Bridged 127.0.0.1:\" + hp + \" -> \" + h + \":\" + cp);\n"
                        "  }\n"
                        "})().catch(e => { console.error(e); process.exit(1); });\n"
                        "'\n"
                    )
                    norm_steps.insert(0, {
                        "name": "[cwci R5] Service localhost port-bridge",
                        "run": shim_script,
                    })
                    jrep["notes"].append(f"R5: injected localhost service port-bridge for {service_port_forwards}")
                new_job["steps"] = norm_steps

            new_jobs[jid] = new_job
            wf_entry["jobs"].append(jrep)

        kept_ids = set(new_jobs.keys())
        for jid, nj in new_jobs.items():
            needs = nj.get("needs")
            if isinstance(needs, str) and needs not in kept_ids:
                del nj["needs"]
            elif isinstance(needs, list):
                filtered = [n for n in needs if n in kept_ids]
                if filtered:
                    nj["needs"] = filtered
                else:
                    del nj["needs"]

        if not new_jobs:
            wf_entry["status"] = "dropped"
            wf_entry["reason"] = "All jobs filtered out by R2/R3"
        else:
            new_doc["jobs"] = new_jobs
            (out_wf_dir / wf_name).write_text(_yaml_dump(new_doc), encoding="utf-8")

        report["workflows"].append(wf_entry)

    local_actions_dir = repo_dir / ".github" / "actions"
    if normalize_local_actions_in_place and local_actions_dir.exists():
        for act_file in sorted(list(local_actions_dir.rglob("action.yml")) + list(local_actions_dir.rglob("action.yaml"))):
            adoc = _yaml_load(act_file.read_text(encoding="utf-8", errors="replace"))
            runs = adoc.get("runs")
            if isinstance(runs, dict) and isinstance(runs.get("steps"), list):
                anotes: list[str] = []
                runs["steps"] = _normalize_steps(
                    runs["steps"],
                    action_mirror_mode=action_mirror_mode,
                    forgejo_mirror_base=forgejo_mirror_base,
                    use_prebaked_toolchains=use_prebaked_toolchains,
                    discovered_actions=discovered_actions,
                    rule_notes=anotes,
                    online_record_mode=online_record_mode,
                )
                act_file.write_text(_yaml_dump(adoc), encoding="utf-8")
                report.setdefault("local_composite_actions", []).append({
                    "file": str(act_file.relative_to(repo_dir)),
                    "notes": anotes,
                })

    report["discovered_external_actions"] = sorted(discovered_actions)
    report["discovered_service_images"] = sorted(discovered_services)
    (out_wf_dir / "_normalization_report.json").write_text(
        json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    return report
