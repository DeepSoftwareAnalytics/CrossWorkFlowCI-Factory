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

NON_LINUX_RE = re.compile(r"(macos|darwin|osx|xcode|windows|win32|win64|msvc|openbsd|freebsd)", re.I)
NON_X64_RE = re.compile(r"(aarch64|arm64|ubuntu-[0-9.]+-arm|armv7|i686|riscv64|s390x|ppc64)", re.I)
CLOUD_WORKFLOW_FILE_RE = re.compile(
    r"(^(?:security|codeql|scorecard|trivy|snyk|osv|dependabot|release|deploy|publish|stale|labeler|cla|"
    r"auto[-_]?assign|greet|welcome|triage|lock[-_]?threads|sponsor|issue[-_]?triage|pr[-_]?label|"
    r"preview[-_]?regression|visual[-_]?regression|lighthouse|chromatic|percy)(?:[-_.]|\.ya?ml$)"
    r"|[-_.](?:security|codeql|scorecard|trivy|snyk|osv|release|deploy|publish|auto[-_]?assign|labeler|stale|"
    r"preview[-_]?regression|visual[-_]?regression|lighthouse|chromatic|percy)\.ya?ml$)",
    re.I,
)
CLOUD_JOB_NAME_RE = re.compile(
    r"((?:^|[-_ ])(?:publish|release|create[-_ ]?release)(?:$|[-_ ])|deploy|gh-pages|pages|codecov|coveralls|labeler|stale|cla|"
    r"welcome|triage|comment|sponsor|dependabot|renovate|sbom|attest|cloud-test|staging|"
    r"pr-title|ai-review|copilot|audit-pr|osv-scanner|dependency-scan|vulnerability|"
    r"trivy|snyk|codeql|scorecard|cargo-deny)",
    re.I,
)
EXTERNAL_SECRET_RE = re.compile(r"secrets\.([A-Za-z0-9_]+)")

HARD_INFEASIBLE_REPO_RE = re.compile(
    r"(^isaac-sim/|/isaaclab$|^derv82/wifit|^eka2l1/|android-emulator)",
    re.I,
)
HARD_INFEASIBLE_GPU_HW_RE = re.compile(
    r"(\bnvidia-smi\b|--gpus\b|\bcuda[-_a-z0-9]*\b|\brocm\b|\bvulkan-sdk\b|/dev/kvm\b"
    r"|\bavdmanager\b|\bemulator\s+-avd\b|\baircrack-ng\b|\bwifite\b)",
    re.I,
)
HARD_INFEASIBLE_KERNEL_RE = re.compile(
    r"(\bbpftool\b|\bbpftrace\b|\bCAP_SYS_ADMIN\b|\bCAP_SYS_NICE\b|\bCAP_BPF\b"
    r"|--privileged\b|privileged:\s*true\b|\bmodprobe\s+[a-z0-9_-]+"
    r"|\binsmod\s+|\bkind\s+create\s+cluster\b|\bminikube\s+start\b|\bk3d\s+cluster\s+create\b"
    r"|\bgenerate-obi-tests\b)",
    re.I,
)
HARD_INFEASIBLE_GUI_RE = re.compile(
    r"(\bBundle\s+CEF\b|\btauri-apps/tauri-action\b"
    r"|\b(?:npx|pnpm|yarn|bunx)\s+(?:playwright|cypress)\s+(?:test|run|install)\b"
    r"|\bplaywright\s+(?:test|install)\b|\bcypress\s+run\b|\bcypress-io/github-action\b"
    r"|\bvitest\b[^\n]*--browser\b|@vitest/browser\b|\btest-storybook\b"
    r"|\bremotion\s+(?:render|still|benchmark)\b|\blighthouse(?:-ci|\s+https?://)\b"
    r"|\b(?:sky\s+(?:launch|exec|spot|jobs)|wrangler\s+(?:deploy|publish|d1|r2|kv|queues|vectorize|hyperdrive|pages\s+deploy))\b"
    r"|\b(?:terraform|pulumi)\s+(?:apply|up|destroy|refresh)\b|\bkubectl\s+(?:apply|rollout|port-forward|cp|exec)\b)",
    re.I,
)
PAID_CLOUD_SECRET_RE = re.compile(
    r"secrets\.(OPENAI_API_KEY|ANTHROPIC_API_KEY|GEMINI_API_KEY|COHERE_API_KEY|"
    r"DEEPSEEK_API_KEY|GROQ_API_KEY|MISTRAL_API_KEY|DASHSCOPE_API_KEY|MODELSCOPE_API_TOKEN|"
    r"HF_TOKEN|HUGGINGFACE_TOKEN|WANDB_API_KEY|"
    r"AWS_ACCESS_KEY_ID|AWS_SECRET_ACCESS_KEY|AWS_ROLE_TO_ASSUME|"
    r"GOOGLE_APPLICATION_CREDENTIALS|GCP_SA_KEY|AZURE_CREDENTIALS|AZURE_CLIENT_SECRET|"
    r"CLOUDFLARE_API_TOKEN|CLOUDFLARE_ACCOUNT_ID|VERCEL_TOKEN|NETLIFY_AUTH_TOKEN|"
    r"SUPABASE_KEY|SUPABASE_SERVICE_ROLE_KEY|FIREBASE_TOKEN|TITILER_ENDPOINT|MAPBOX_ACCESS_TOKEN|"
    r"FMP_API_KEY|ALPHAVANTAGE_API_KEY|POLYGON_API_KEY|TIINGO_API_KEY|FINNHUB_API_KEY|"
    r"E2B_API_KEY|MODAL_TOKEN|BROWSERBASE_API_KEY|STRIPE_SECRET_KEY)\b"
)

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
    "google/osv-scanner-action",
    "aquasecurity/trivy-action",
    "snyk/actions",
    "ossf/scorecard-action",
    "anchore/scan-action",
    "returntocorp/semgrep-action",
    "pypa/gh-action-pypi-publish",
    "softprops/action-gh-release",
    "changesets/action",
    "release-drafter/release-drafter",
    "crate-ci/typos",
    "j178/prek-action",
    "pre-commit/action",
    "rtCamp/action-slack-notify",
    "8398a7/action-slack",
    "slackapi/slack-github-action",
    "Ilshidur/action-discord",
    "sigstore/cosign-installer",
    "goreleaser/goreleaser-action",
    "helm/chart-releaser-action",
    "docker/build-push-action",
    "gradle/actions/wrapper-validation",
    "gradle/wrapper-validation-action",
    "ScalableCapital/action-surefire-report",
    "tsickert/discord-webhook",
    "qltysh/qlty-action",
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

CORE_PREBAKED_SETUP_ACTIONS = {
    "actions/setup-go",
    "actions/setup-node",
    "actions/setup-python",
    "actions/setup-java",
    "dtolnay/rust-toolchain",
    "actions-rust-lang/setup-rust-toolchain",
    "actions-rs/toolchain",
    "Vampire/setup-wsl",
    "msys2/setup-msys2",
    "ilammy/msvc-dev-cmd",
    "DeterminateSystems/nix-installer-action",
    "cachix/install-nix-action",
    "gabrielfalcao/pyenv-action",
    "astral-sh/setup-uv",
    "deadsnakes/action",
    "pnpm/action-setup",
    "pnpm/setup",
    "oven-sh/setup-bun",
    "shivammathur/setup-php",
    "mozilla-actions/sccache-action",
    "golangci/golangci-lint-action",
    "EmbarkStudios/cargo-deny-action",
    "EmbarkStudios/cargo-about",
    "gradle/actions/setup-gradle",
    "gradle/gradle-build-action",
}

OFFLINE_ONLY_SETUP_ACTIONS = {
    "actions/setup-dotnet",
    "actions/setup-ruby",
    "taiki-e/install-action",
    "btaiki/install-action",
    "taiki-e/cargo-binstall",
    "foundry-rs/foundry-toolchain",
    "rui314/setup-mold",
    "snok/install-poetry",
    "oven-sh/setup-bun",
    "ruby/setup-ruby",
    "jdx/mise-action",
    "hecrj/setup-rust-action",
    "taiki-e/cache-cargo-install-action",
    "taiki-e/setup-cross-toolchain-action",
    "baptiste0928/cargo-install",
    "arduino/setup-protoc",
    "bahmutov/npm-install",
    "denoland/setup-deno",
    "erlef/setup-beam",
    "lukka/get-cmake",
    "jwlawson/actions-setup-cmake",
    "goto-bus-stop/setup-zig",
    "mlugg/setup-zig",
    "vercel-labs/setup-zig",
    "drawmeanelephant/zig-zouave",
    "prefix-dev/setup-pixi",
    "bytecodealliance/actions/wasmtime/setup",
}

PREBAKED_SETUP_ACTIONS = CORE_PREBAKED_SETUP_ACTIONS | OFFLINE_ONLY_SETUP_ACTIONS


class _Yaml12SafeLoader(yaml.SafeLoader):
    """Allow YAML 1.2 anchor redefinition used in real GitHub Actions workflows."""

    def compose_node(self, parent, index):
        if not self.check_event(yaml.AliasEvent):
            anchor = getattr(self.peek_event(), "anchor", None)
            if anchor is not None and anchor in self.anchors:
                del self.anchors[anchor]
        return super().compose_node(parent, index)


def _yaml_load(text: str) -> dict[str, Any]:
    try:
        data = yaml.load(text, Loader=_Yaml12SafeLoader)
    except yaml.YAMLError:
        return {}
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


def _is_non_blocking_or_pr_only_step(step: Any) -> bool:
    if not isinstance(step, dict):
        return False
    if step.get("continue-on-error") is True:
        return True
    cond = step.get("if")
    if isinstance(cond, str) and re.search(
        r"github\.event_name\s*==\s*['\"]pull_request(?:_target)?['\"]", cond
    ):
        return True
    return False


def _job_uses_external_secrets(job_obj: Any) -> list[str]:
    cleaned = copy.deepcopy(job_obj)
    if isinstance(cleaned, dict) and isinstance(cleaned.get("steps"), list):
        kept_steps = []
        for s in cleaned["steps"]:
            if isinstance(s, dict) and isinstance(s.get("uses"), str):
                base = s["uses"].split("@")[0]
                if base in CLOUD_ONLY_ACTIONS or any(base.startswith(p + "/") for p in CLOUD_ONLY_ACTIONS):
                    continue
            if _is_non_blocking_or_pr_only_step(s):
                continue
            kept_steps.append(s)
        cleaned["steps"] = kept_steps
    blob = yaml.safe_dump(cleaned)
    found = set(EXTERNAL_SECRET_RE.findall(blob))
    found.discard("GITHUB_TOKEN")
    return sorted(found)


def check_workflow_offline_infeasible(
    wf_text: str,
    *,
    repo_slug: str = "",
    target_job_names: list[str] | None = None,
) -> str | None:
    """Fast static pre-filter rejecting GPU/emulator, eBPF/kernel-priv, paid-API, or heavy-GUI workflows."""
    if repo_slug and HARD_INFEASIBLE_REPO_RE.search(repo_slug):
        return f"infeasible_repo:{repo_slug}"
    try:
        doc = _yaml_load(wf_text)
    except Exception:
        return "invalid_workflow_yaml"
    jobs = doc.get("jobs") if isinstance(doc, dict) else None
    if not isinstance(jobs, dict) or not jobs:
        return None

    target_lows = [t.lower().strip() for t in (target_job_names or ()) if t and t.strip()]
    inspected_blobs: list[tuple[str, str]] = []
    if target_lows:
        # Also include transitive `needs:` dependencies of matched target jobs (ignore unrelated siblings!)
        matched_jids: set[str] = set()
        for jid, jdef in jobs.items():
            if not isinstance(jdef, dict):
                continue
            jdisp = str(jdef.get("name") or jid).lower()
            jprefix = re.split(r"\$\{\{", jdisp, 1)[0].strip()
            if any(
                tl == jid.lower()
                or tl == jdisp
                or tl.startswith(jdisp + " (")
                or tl.startswith(jid.lower() + " (")
                or (len(jprefix) >= 5 and tl.startswith(jprefix))
                for tl in target_lows
            ):
                matched_jids.add(str(jid))
        stack = list(matched_jids)
        while stack:
            cur = stack.pop()
            cdef = jobs.get(cur)
            if not isinstance(cdef, dict):
                continue
            needs = cdef.get("needs")
            nlist = [needs] if isinstance(needs, str) else (list(needs) if isinstance(needs, list) else [])
            for dep in nlist:
                dstr = str(dep)
                if dstr in jobs and dstr not in matched_jids:
                    matched_jids.add(dstr)
                    stack.append(dstr)
        for jid in sorted(matched_jids):
            jdef = jobs.get(jid)
            if isinstance(jdef, dict) and not _is_non_linux_runner(jdef.get("runs-on")):
                inspected_blobs.append((jid, yaml.safe_dump(jdef, sort_keys=False)))
    else:
        for jid, jdef in jobs.items():
            if not isinstance(jdef, dict):
                continue
            if _is_non_linux_runner(jdef.get("runs-on")) or CLOUD_JOB_NAME_RE.search(str(jid)):
                continue
            inspected_blobs.append((str(jid), yaml.safe_dump(jdef, sort_keys=False)))

    if not inspected_blobs and not target_lows:
        return None

    reasons: list[str] = []
    for jid, blob in inspected_blobs:
        runs_on = str((jobs.get(jid) or {}).get("runs-on") or "")
        if re.search(r"\b(gpu|cuda|rocm|nvidia|dgx|jetson|self-hosted)\b", runs_on, re.I) and "ubuntu" not in runs_on.lower():
            reasons.append(f"gpu_or_hw_runner:{jid}")
            continue
        m_gpu = HARD_INFEASIBLE_GPU_HW_RE.search(blob)
        if m_gpu:
            reasons.append(f"gpu_or_emulator:{jid}:{m_gpu.group(0)}")
            continue
        m_kern = HARD_INFEASIBLE_KERNEL_RE.search(blob)
        if m_kern:
            reasons.append(f"kernel_priv_or_ebpf:{jid}:{m_kern.group(0)}")
            continue
        m_gui = HARD_INFEASIBLE_GUI_RE.search(blob)
        if m_gui:
            reasons.append(f"heavy_gui_bundler:{jid}:{m_gui.group(0)}")
            continue
        m_sec = PAID_CLOUD_SECRET_RE.search(blob)
        if m_sec:
            reasons.append(f"live_paid_cloud_secret:{jid}:{m_sec.group(1)}")
            continue
        m_upd = re.search(r"\b(?:conda|mamba|micromamba|poetry)\s+update\b|\buv\s+lock\s+--upgrade\b", blob, re.I)
        if m_upd:
            reasons.append(f"online_floating_dep_update:{jid}:{m_upd.group(0)}")
            continue
        m_browser = re.search(
            r"\b(?:npx\s+playwright\s+(?:install|test)|playwright\s+install\b|cypress\s+run\b|cypress-io/github-action|puppeteer\s+browsers\s+install)\b",
            blob,
            re.I,
        )
        if m_browser:
            reasons.append(f"heavy_browser_e2e:{jid}:{m_browser.group(0)}")
            continue
        m_weights = re.search(
            r"\b(?:huggingface-cli\s+download|hf_hub_download|snapshot_download\s*\(|torch\.hub\.load)\b",
            blob,
            re.I,
        )
        if m_weights:
            reasons.append(f"runtime_model_weight_download:{jid}:{m_weights.group(0)}")
            continue
        if re.search(r"docker/build-push-action@", blob, re.I) and re.search(r"(?m)^\s*push:\s*(?:true|'true'|\"true\")\b", blob, re.I):
            reasons.append(f"remote_registry_push:{jid}:build-push-action")
            continue
    if inspected_blobs and len(reasons) == len(inspected_blobs):
        return reasons[0]
    if target_lows and reasons:
        return reasons[0]
    return None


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
        if key in ("os", "platform", "runner", "runs-on", "runs_on") and isinstance(matrix[key], str) and "${{" in matrix[key]:
            # Dynamic OS matrix expression (e.g. `os: ${{ fromJSON(needs.plan.outputs.os) }}`) would fan out
            # macOS/Windows jobs inside our pure-Linux container; pin deterministically to ubuntu-latest.
            matrix[key] = ["ubuntu-latest"]
        elif key in ("os", "platform", "runner", "runs-on", "runs_on", "target", "arch") and isinstance(matrix[key], list):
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
                        for k in (
                            "os", "platform", "runner", "runs-on", "runs_on",
                            "host", "target", "package", "name", "toolset",
                            "compiler", "msvc_arch", "osx_arch", "xcode", "arch",
                        )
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
        elif key.lower() in ("php", "php-version", "php_version", "php-versions", "php_versions") and isinstance(matrix[key], list) and matrix[key]:
            php83 = [v for v in matrix[key] if str(v).strip().startswith("8.3")]
            php84 = [v for v in matrix[key] if str(v).strip().startswith("8.4")]
            if php83 and len(matrix[key]) > 1:
                matrix[key] = [php83[0]]
            elif php84 and len(matrix[key]) > 1:
                matrix[key] = [php84[0]]
            elif all(re.match(r"^8\.[5-9]\b", str(v).strip()) for v in matrix[key]):
                matrix[key] = ["8.4"]
        elif (
            key.lower() in ("rust", "rust-version", "toolchain", "version")
            and isinstance(matrix[key], list)
            and len(matrix[key]) > 1
            and any(str(v).strip().lower() == "stable" for v in matrix[key])
            and any(re.fullmatch(r"1\.\d+(?:\.\d+)?", str(v).strip()) for v in matrix[key])
        ):
            matrix[key] = [next(v for v in matrix[key] if str(v).strip().lower() == "stable")]

    if matrix_pin:
        for pk, pv in matrix_pin.items():
            if pk in matrix:
                if pk != "include" and isinstance(matrix[pk], list) and isinstance(pv, list):
                    inter = [v for v in matrix[pk] if v in pv]
                    if inter:
                        matrix[pk] = inter
                    elif len(matrix[pk]) > 1:
                        # Disjoint axis across sibling jobs (e.g. mariadb/tidb vs mysql/postgres `dbversion`):
                        # NEVER inject foreign job values; pin to this job's own first value instead.
                        matrix[pk] = [matrix[pk][0]]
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

    if isinstance(matrix.get("include"), list):
        php_keys = ("php", "php-version", "php_version", "php-versions", "php_versions")
        dedup_inc = []
        seen_inc = set()
        for entry in matrix["include"]:
            if isinstance(entry, dict):
                e2 = copy.deepcopy(entry)
                for ek in list(e2.keys()):
                    if ek.lower() in php_keys and re.match(r"^8\.[5-9]\b", str(e2[ek]).strip()):
                        e2[ek] = "8.4"
                sig = json.dumps(e2, sort_keys=True, default=str)
                if sig not in seen_inc:
                    seen_inc.add(sig)
                    dedup_inc.append(e2)
            else:
                dedup_inc.append(entry)
        matrix["include"] = dedup_inc

    return st, False


def _normalize_ci_if_expr(raw_if: Any, *, is_job_level: bool = False) -> tuple[Any, bool]:
    """Normalize PR-only and orphan-baseline change-gate `if:` guards so `push` replay executes target CI."""
    if not isinstance(raw_if, str) or not raw_if.strip():
        return raw_if, False
    had_wrap = raw_if.strip().startswith("${{") and raw_if.strip().endswith("}}")
    expr = raw_if.strip()[3:-2].strip() if had_wrap else raw_if
    orig = expr

    # 1. Widen `github.event_name == 'pull_request'` / `'pull_request_target'` to include `'push'`
    expr = re.sub(
        r"github\.event_name\s*==\s*(['\"])(?:pull_request|pull_request_target)\1",
        "(github.event_name == 'pull_request' || github.event_name == 'push')",
        expr,
    )
    # 2. Prevent null-deref skip on `github.event.pull_request.draft == false` / `.merged == false` during `push`
    expr = re.sub(
        r"github\.event\.pull_request\.(draft|merged)\s*==\s*false\b",
        r"(github.event.pull_request == null || github.event.pull_request.\1 == false)",
        expr,
    )
    # 3. On job-level `if:`, prevent change-detection / commit-message gates from skipping everything on 1-commit orphan baseline
    if is_job_level and "needs." in expr:
        expr = re.sub(
            r"needs\.([A-Za-z0-9_-]*(?:change|filter|path|commit_message)[A-Za-z0-9_-]*)\.outputs\.([A-Za-z0-9_-]+)\s*==\s*(['\"]?(?:true|1)['\"]?)",
            r"(needs.\1.outputs.\2 == \3 || github.event_name == 'push')",
            expr,
            flags=re.I,
        )

    if expr == orig:
        return raw_if, False
    return (f"${{{{ {expr} }}}}" if had_wrap else expr), True


_CHANGE_GATE_JOB_RE = re.compile(r"(?:^|[\W_])(?:change|changes|filter|path[-_ ]?filter)(?:$|[\W_])", re.I)
_CHANGE_FILTER_ACTION_RE = re.compile(r"(?:dorny/paths-filter|tj-actions/changed-files)(?:@|$)", re.I)


def _is_change_gate_job(jid: str, job: Any) -> bool:
    if not isinstance(job, dict):
        return False
    names = (str(jid), str(job.get("name") or ""))
    if any(_CHANGE_GATE_JOB_RE.search(name) for name in names):
        return True
    for step in job.get("steps") or ():
        if not isinstance(step, dict):
            continue
        action = str(step.get("uses") or "")
        if _CHANGE_FILTER_ACTION_RE.search(action):
            return True
        if action.lower().startswith("actions/github-script@"):
            script = str((step.get("with") or {}).get("script") or "")
            if "context.payload.pull_request" in script or "github.rest.pulls." in script:
                return True
    return False


_NEGATIVE_CHANGE_OUTPUT_RE = re.compile(
    r"^(?:docs[-_]?only|only[-_]?docs|skip(?:[-_a-z0-9]*)?|no[-_][a-z0-9_-]+|queue[-_]?tree[-_]?tested|unchanged|ignore(?:[-_a-z0-9]*)?)$",
    re.I,
)


def _stub_skipped_change_gates(
    new_jobs: dict, jobs: dict, skipped_jids: set[str], job_reports: list[dict],
) -> None:
    gates = {
        jid for jid in skipped_jids
        if jid not in new_jobs and _is_change_gate_job(jid, jobs.get(jid))
    }
    if not gates:
        return

    def _out_repl(m: re.Match) -> str:
        out_key = m.group("key")
        return "'false'" if _NEGATIVE_CHANGE_OUTPUT_RE.match(out_key) else "'true'"

    def replace_expr(value: Any) -> Any:
        if isinstance(value, str):
            for gate in gates:
                eg = re.escape(gate)
                gate_ref = rf"(?:\bneeds\.{eg}|\bneeds\[\s*['\"]{eg}['\"]\s*\])"
                out_ref = rf"(?:\.outputs\.(?P<key>[A-Za-z0-9_-]+)|(?:\.outputs|\[\s*['\"]outputs['\"]\s*\])\[\s*['\"](?P<bkey>[A-Za-z0-9_-]+)['\"]\s*\])"
                value = re.sub(
                    gate_ref + out_ref,
                    lambda m: "'false'" if _NEGATIVE_CHANGE_OUTPUT_RE.match(m.group("key") or m.group("bkey") or "") else "'true'",
                    value,
                )
                value = re.sub(
                    gate_ref + r"(?:\.result|\[\s*['\"]result['\"]\s*\])",
                    "'success'",
                    value,
                )
            return value
        if isinstance(value, list):
            return [replace_expr(item) for item in value]
        if isinstance(value, dict):
            return {key: replace_expr(item) for key, item in value.items()}
        return value

    for jid, job in list(new_jobs.items()):
        if not isinstance(job, dict):
            continue
        needs = job.get("needs")
        needs_list = [needs] if isinstance(needs, str) else list(needs or ())
        kept_needs = [dep for dep in needs_list if dep not in gates]
        if kept_needs:
            job["needs"] = kept_needs[0] if len(kept_needs) == 1 else kept_needs
        else:
            job.pop("needs", None)
        for field in ("if", "steps", "env"):
            if field in job:
                job[field] = replace_expr(job[field])
        for report in job_reports:
            if report.get("job_id") == jid:
                report["notes"].append(f"R4: stubbed skipped change-gate outputs {sorted(gates)}")


def _make_golangci_pin(makefile: str) -> str:
    """Recognize a Make installer that checks its local binary before downloading."""
    if not all(token in makefile for token in (
        "$(ROOT_PATH)/.tools/bin", "$(GO_TOOLS_BIN_PATH)/golangci-lint version",
        "golangci-lint.run/install.sh", "$(GOLANGCI_LINT_VERSION)",
    )):
        return ""
    pin = re.search(r"^GOLANGCI_LINT_VERSION\s*:?=\s*v?(\d+\.\d+\.\d+)\s*$", makefile, re.M)
    return pin.group(1) if pin else ""


def _offline_installer(line: str) -> str | None:
    """Replace a recognized installer with checks against the frozen toolchain."""
    # An unsupported argument must keep its ordinary behavior. In particular,
    # don't let the generic installer rule discard a chained lint/test command.
    if re.match(r"rustup\s+(?:update\b|toolchain\s+install\b)", line):
        tool = r'(?:[A-Za-z0-9_.-]+|"?(?:\$[A-Za-z_]\w*|\$\{\{\s*matrix\.\w+\s*\}\})"?)'
        m = re.fullmatch(
            rf"rustup\s+(?:update|toolchain\s+install)(?:\s+({tool}))?"
            r"(?:\s+--component\s+([a-z0-9-]+))?(\s*(?:(?:&&|\|\||;)\s*.*)?)", line,
        )
        if not m:
            return line
        channel, component, tail = m.groups()
        command = "rustc --version"
        if channel:
            channel = '"' + channel.strip('"') + '"'
            command = f"rustup run {channel} rustc --version"
        if component and channel:
            command += f" && rustup component list --installed --toolchain {channel} | grep -Eq '^{component}(-|$)'"
        elif component:
            return line
        return f"( {command} ){tail}"
    if line.startswith("curl ") and "golangci-lint" in line:
        # Only the official install script and known install locations. A pin
        # must match the baked version before materializing the requested binary.
        m = re.fullmatch(
            r"curl\s+(?:-[A-Za-z]+\s+)*https://(?:raw\.githubusercontent\.com/golangci/golangci-lint/[\w./-]+/install\.sh|golangci-lint\.run/install\.sh)"
            r"\s*\|\s*(?:ba)?sh(?:\s+-s(?:\s+--)?)?"
            r'(?:\s+-b\s+("?(?:\$\(go env GOPATH\)/bin|\$GOPATH/bin|/go/bin|/usr/local/bin|\./bin|bin)"?))?'
            r"(?:\s+v(\d+\.\d+\.\d+))?(\s*(?:(?:&&|\|\||;)\s*.*)?)", line,
        )
        if not m:
            return line
        dest, version, tail = m.groups()
        dest = (dest or "./bin").strip('"')
        cmd = 'src=$(command -v golangci-lint) && "$src" --version'
        if version:
            cmd += f" | grep -Eq '(^|[[:space:]])v?{re.escape(version)}([[:space:]]|$)'"
        cmd += f' && dest="{dest}/golangci-lint" && {{ [ "$src" -ef "$dest" ] || install -D "$src" "$dest"; }}'
        return f"( {cmd} ){tail}"
    return None


_OFFLINE_APT_CMD_RE = re.compile(
    r"(?:^|[;&|]\s*)((?:(?:[A-Za-z_][A-Za-z0-9_]*=\S+\s+)*)(?:sudo(?:\s+-[A-Za-z]+)*\s+)?(?:(?:[A-Za-z_][A-Za-z0-9_]*=\S+\s+)*)apt(?:-get)?\s+(?:update|install)\b[^\n;&|]*)",
    re.I,
)
_OFFLINE_GIT_CMD_RE = re.compile(
    r"(?:^|[;&|]\s*)((?:sudo\s+)?git\s+(?:-C\s+\S+\s+)?(?:fetch|pull|ls-remote)\b[^\n;&|]*"
    r"|(?:sudo\s+)?git\s+(?:-C\s+\S+\s+)?submodule\s+update\b[^\n;&|]*)",
    re.I,
)


def _neutralize_offline_commands(line: str) -> tuple[str, bool]:
    """Neutralize only online package/git command segments in offline replay."""
    changed = False
    if _OFFLINE_APT_CMD_RE.search(line) and not (".deb" in line and "install" in line.lower()):
        def apt_repl(match: re.Match[str]) -> str:
            command = match.group(1).replace("'", "")
            return f"echo '[cwci offline R4] pre-baked toolchain/pkg skipped: {command}'"

        line = _OFFLINE_APT_CMD_RE.sub(apt_repl, line)
        changed = True

    if _OFFLINE_GIT_CMD_RE.search(line):
        def git_repl(match: re.Match[str]) -> str:
            command = match.group(1).replace("'", "")
            return f"echo '[cwci offline R4] local git repository used: {command}'"

        line = _OFFLINE_GIT_CMD_RE.sub(git_repl, line)
        changed = True
    return line, changed


def _substitute_action_inputs(obj: Any, inputs_map: dict[str, str], action_rel: str) -> Any:
    """Substitute `${{ inputs.<k> }}` and `${{ github.action_path }}` inside an inlined composite step."""
    if isinstance(obj, str):
        def _repl_input(m: re.Match[str]) -> str:
            return inputs_map.get(m.group(1), "")
        s = re.sub(r"\$\{\{\s*inputs\.([A-Za-z0-9_-]+)\s*\}\}", _repl_input, obj)
        s = re.sub(r"\$\{\{\s*github\.action_path\s*\}\}", f"${{GITHUB_WORKSPACE}}/{action_rel}", s)
        return s
    if isinstance(obj, list):
        return [_substitute_action_inputs(x, inputs_map, action_rel) for x in obj]
    if isinstance(obj, dict):
        return {k: _substitute_action_inputs(v, inputs_map, action_rel) for k, v in obj.items()}
    return obj


def _try_inline_local_composite(
    step: dict[str, Any],
    uses: str,
    repo_dir: Path,
    *,
    action_mirror_mode: str,
    forgejo_mirror_base: str,
    use_prebaked_toolchains: bool,
    discovered_actions: set[str],
    rule_notes: list[str],
    online_record_mode: bool,
    has_artifact_consumer: bool,
    inline_depth: int,
) -> list[Any] | None:
    """Inline a local composite action into the normalized workflow YAML so repo_dir stays 100% untouched."""
    if inline_depth >= 5:
        return None
    rel = uses[2:].split("@", 1)[0].strip("/")
    if not rel:
        return None
    act_dir = (repo_dir / rel).resolve()
    try:
        act_dir.relative_to(repo_dir.resolve())
    except ValueError:
        return None
    act_file = None
    for fname in ("action.yml", "action.yaml"):
        cand = act_dir / fname
        if cand.exists():
            act_file = cand
            break
    if act_file is None:
        return None
    adoc = _yaml_load(act_file.read_text(encoding="utf-8", errors="replace"))
    if not isinstance(adoc, dict):
        return None
    runs = adoc.get("runs")
    if not isinstance(runs, dict) or runs.get("using") != "composite" or not isinstance(runs.get("steps"), list):
        return None
    if adoc.get("outputs"):
        return None
    inputs_map: dict[str, str] = {}
    raw_inputs = adoc.get("inputs")
    if isinstance(raw_inputs, dict):
        for k, meta in raw_inputs.items():
            if isinstance(meta, dict) and meta.get("default") is not None:
                inputs_map[str(k)] = str(meta["default"])
            else:
                inputs_map[str(k)] = ""
    caller_with = step.get("with")
    if isinstance(caller_with, dict):
        for k, v in caller_with.items():
            if v is not None:
                inputs_map[str(k)] = str(v)

    raw_steps = copy.deepcopy(runs["steps"])
    sub_steps = _substitute_action_inputs(raw_steps, inputs_map, rel)
    if re.search(r"\binputs\.[A-Za-z0-9_-]+", yaml.safe_dump(sub_steps)):
        return None
    if any(
        isinstance(st, dict) and isinstance(st.get("shell"), str) and "${{" in st["shell"]
        for st in sub_steps
    ):
        return None

    parent_env = step.get("env") if isinstance(step.get("env"), dict) else None
    parent_if = step.get("if") if isinstance(step.get("if"), str) else None
    for st in sub_steps:
        if not isinstance(st, dict):
            continue
        if parent_env:
            merged_env = dict(parent_env)
            if isinstance(st.get("env"), dict):
                merged_env.update(st["env"])
            st["env"] = merged_env
        if parent_if:
            if isinstance(st.get("if"), str):
                st["if"] = f"({parent_if}) && ({st['if']})"
            else:
                st["if"] = parent_if

    inlined_notes: list[str] = []
    inlined_discovered: set[str] = set()
    norm_sub = _normalize_steps(
        sub_steps,
        action_mirror_mode=action_mirror_mode,
        forgejo_mirror_base=forgejo_mirror_base,
        use_prebaked_toolchains=use_prebaked_toolchains,
        discovered_actions=inlined_discovered,
        rule_notes=inlined_notes,
        online_record_mode=online_record_mode,
        has_artifact_consumer=has_artifact_consumer,
        is_composite_action=True,
        repo_dir=repo_dir,
        inline_local_composites=True,
        inline_depth=inline_depth + 1,
    )
    if not inlined_notes and not uses.startswith("$/"):
        return None
    discovered_actions |= inlined_discovered
    rule_notes.append(f"R4: inlined local composite action `{uses}` into workflow YAML (preserving untouched repo_dir)")
    rule_notes.extend(inlined_notes)
    return norm_sub


def _substitute_workflow_call_inputs(obj: Any, inputs_map: dict[str, Any]) -> Any:
    """Substitute `${{ inputs.<k> }}` and `inputs.<k>` expressions in an expanded local workflow_call."""
    if isinstance(obj, str):
        def _repl_braced(m: re.Match[str]) -> str:
            val = inputs_map.get(m.group(1), "")
            if isinstance(val, bool):
                return "true" if val else "false"
            return "" if val is None else str(val)

        m_exact = re.fullmatch(r"\$\{\{\s*inputs\.([A-Za-z0-9_-]+)\s*\}\}", obj.strip())
        if m_exact:
            val = inputs_map.get(m_exact.group(1), "")
            return "" if val is None else val

        s = re.sub(r"\$\{\{\s*inputs\.([A-Za-z0-9_-]+)\s*\}\}", _repl_braced, obj)

        def _repl_expr_token(m: re.Match[str]) -> str:
            key = m.group(1)
            if key not in inputs_map:
                return "''"
            val = inputs_map[key]
            if isinstance(val, bool):
                return "true" if val else "false"
            if isinstance(val, (int, float)):
                return str(val)
            if isinstance(val, str):
                m_expr = re.fullmatch(r"\$\{\{\s*(.+?)\s*\}\}", val.strip())
                if m_expr:
                    return f"({m_expr.group(1)})"
            escaped = str(val).replace("'", "''")
            return f"'{escaped}'"

        if "inputs." in s:
            s = re.sub(r"\binputs\.([A-Za-z0-9_-]+)\b", _repl_expr_token, s)
        return s
    if isinstance(obj, list):
        return [_substitute_workflow_call_inputs(x, inputs_map) for x in obj]
    if isinstance(obj, dict):
        return {k: _substitute_workflow_call_inputs(v, inputs_map) for k, v in obj.items()}
    return obj


def _expand_local_reusable_jobs(
    jobs: dict[str, Any],
    repo_dir: Path,
    allowed_jobs: dict[str, list[str]] | dict[str, set[str]] | None,
    wf_name: str,
) -> tuple[dict[str, Any], dict[str, list[str]]]:
    """Expand local `uses: ./.github/workflows/*.yml` reusable workflow_call jobs in-memory.

    Skips expansion for caller jobs whose outputs are referenced via `needs.<caller>.outputs.*`
    (e.g. path/change-filter workflows handled by `_stub_skipped_change_gates`).
    """
    jobs_blob = yaml.safe_dump(jobs)
    expanded: dict[str, Any] = {}
    caller_map: dict[str, list[str]] = {}
    for jid, job in jobs.items():
        if not isinstance(job, dict):
            expanded[jid] = job
            continue
        uses = job.get("uses")
        if not (isinstance(uses, str) and uses.startswith("./.github/workflows/")):
            expanded[jid] = job
            continue
        if allowed_jobs and wf_name in allowed_jobs and jid not in allowed_jobs[wf_name]:
            expanded[jid] = job
            continue
        if re.search(rf"\bneeds(?:\.{re.escape(jid)}|\[\s*['\"]{re.escape(jid)}['\"]\s*\])\.outputs\b", jobs_blob):
            expanded[jid] = job
            continue
        rel = uses[2:].split("@", 1)[0].strip("/")
        callee_path = (repo_dir / rel).resolve()
        try:
            callee_path.relative_to(repo_dir.resolve())
        except ValueError:
            expanded[jid] = job
            continue
        if not callee_path.exists():
            expanded[jid] = job
            continue
        cdoc = _yaml_load(callee_path.read_text(encoding="utf-8", errors="replace"))
        cjobs = cdoc.get("jobs") if isinstance(cdoc, dict) else None
        if not isinstance(cjobs, dict) or not cjobs:
            expanded[jid] = job
            continue

        inputs_map: dict[str, Any] = {}
        on_blk = cdoc.get("on")
        if isinstance(on_blk, dict) and isinstance(on_blk.get("workflow_call"), dict):
            raw_in = on_blk["workflow_call"].get("inputs")
            if isinstance(raw_in, dict):
                for k, meta in raw_in.items():
                    if isinstance(meta, dict) and "default" in meta:
                        inputs_map[str(k)] = meta["default"]
                    else:
                        inputs_map[str(k)] = ""
        if isinstance(job.get("with"), dict):
            for k, v in job["with"].items():
                inputs_map[str(k)] = v

        callee_top_env = cdoc.get("env") if isinstance(cdoc.get("env"), dict) else {}
        caller_needs = job.get("needs")
        caller_if = job.get("if")
        caller_strategy = job.get("strategy")
        single_callee = len(cjobs) == 1
        sub_id_map: dict[str, str] = {}
        for sub_jid in cjobs:
            sub_id_map[sub_jid] = jid if single_callee else f"{jid}__{sub_jid}"

        exp_ids: list[str] = []
        for sub_jid, sub_job in cjobs.items():
            if not isinstance(sub_job, dict):
                continue
            target_id = sub_id_map[sub_jid]
            nj = _substitute_workflow_call_inputs(copy.deepcopy(sub_job), inputs_map)
            if callee_top_env:
                merged_env = _substitute_workflow_call_inputs(copy.deepcopy(callee_top_env), inputs_map)
                if isinstance(nj.get("env"), dict):
                    merged_env.update(nj["env"])
                nj["env"] = merged_env
            sub_needs = nj.get("needs")
            remapped_needs: list[str] = []
            if isinstance(sub_needs, str):
                remapped_needs = [sub_id_map.get(sub_needs, sub_needs)]
            elif isinstance(sub_needs, list):
                remapped_needs = [sub_id_map.get(str(n), str(n)) for n in sub_needs]
            if not remapped_needs and caller_needs:
                if isinstance(caller_needs, str):
                    remapped_needs = [caller_needs]
                elif isinstance(caller_needs, list):
                    remapped_needs = [str(n) for n in caller_needs]
            if remapped_needs:
                nj["needs"] = remapped_needs if len(remapped_needs) > 1 else remapped_needs[0]
            if caller_if and not nj.get("if"):
                nj["if"] = caller_if
            if caller_strategy and not nj.get("strategy"):
                nj["strategy"] = copy.deepcopy(caller_strategy)
            expanded[target_id] = nj
            exp_ids.append(target_id)
        caller_map[jid] = exp_ids

    if caller_map:
        for _, nj in expanded.items():
            if not isinstance(nj, dict) or "needs" not in nj:
                continue
            raw_n = nj["needs"]
            nlist = [raw_n] if isinstance(raw_n, str) else (list(raw_n) if isinstance(raw_n, list) else [])
            new_n: list[str] = []
            for n in nlist:
                if str(n) in caller_map:
                    new_n.extend(caller_map[str(n)])
                else:
                    new_n.append(str(n))
            if new_n:
                nj["needs"] = new_n if len(new_n) > 1 else new_n[0]
    return expanded, caller_map


def _normalize_steps(
    steps: list[Any],
    action_mirror_mode: str,
    forgejo_mirror_base: str,
    use_prebaked_toolchains: bool,
    discovered_actions: set[str],
    rule_notes: list[str],
    online_record_mode: bool = False,
    has_artifact_consumer: bool = True,
    is_composite_action: bool = False,
    repo_dir: Path | None = None,
    inline_local_composites: bool = False,
    inline_depth: int = 0,
) -> list[Any]:
    out_steps = []
    seen_checkout = False
    has_nextest_archive = any("--archive-file" in str(st.get("run") or "") for st in steps if isinstance(st, dict))
    for step in steps:
        if not isinstance(step, dict):
            out_steps.append(step)
            continue
        if "if" in step:
            new_sif, sif_changed = _normalize_ci_if_expr(step.get("if"), is_job_level=False)
            if sif_changed:
                step = copy.deepcopy(step)
                step["if"] = new_sif
                rule_notes.append("R1: widened PR-event step if-guard for push replay")
        if isinstance(step.get("env"), dict):
            cleaned_senv = {
                k: v
                for k, v in step["env"].items()
                if str(k).upper() != "SCCACHE_GHA_ENABLED"
                and not (str(k).upper() == "RUSTC_WRAPPER" and "sccache" in str(v).lower())
            }
            if len(cleaned_senv) != len(step["env"]):
                step = copy.deepcopy(step)
                step["env"] = cleaned_senv
                rule_notes.append("R4: stripped sccache wrapper env from step")
        uses = step.get("uses")
        if isinstance(uses, str) and uses.split("@")[0] in ("nick-fields/retry", "wandalen/wretry.action"):
            w = step.get("with") or {}
            rcmd = str(w.get("command") or "").strip()
            if rcmd:
                base_r = uses.split("@")[0]
                rule_notes.append(f"R4: unwrapped retry action `{uses}` to direct command")
                rewritten = {k: copy.deepcopy(v) for k, v in step.items() if k not in ("uses", "with")}
                rewritten["name"] = step.get("name") or f"[direct] {base_r}"
                rewritten["run"] = rcmd
                step = rewritten
                uses = None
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
                        if not skip_continuation and re.search(r"(?:&&|;)\s*break\b", s):
                            lines.append("break")
                        changed = True
                        continue
                    if re.match(
                        r"^(?:gh\s+cache\s+(?:delete|list)\b|gh\s+api\s+[^\n]*/actions/caches\b)",
                        s,
                    ):
                        lines.append(f"echo '[cwci offline R3] skipped GitHub cloud cache API command: {s.replace(chr(39), '')}'")
                        skip_continuation = s.endswith("\\")
                        changed = True
                        continue
                    if not online_record_mode:
                        installer = _offline_installer(s)
                        if installer is not None:
                            lines.append(ln.replace(s, installer, 1))
                            changed |= installer != s
                            continue
                    if not online_record_mode:
                        ln, command_changed = _neutralize_offline_commands(ln)
                        changed |= command_changed
                    local_deb_install = ".deb" in s and bool(re.search(r"apt(?:-get)?\s+install\b", s, re.I))
                    if not online_record_mode and not local_deb_install and re.match(
                        r"^(rustup\s+(show active-toolchain \|\||toolchain install|component add|target add|override|update)"
                        r"|cargo \+beta\b"
                        r"|sudo\s+apt(?:-get)?\s+(update|install|remove|purge)\b|apt(?:-get)?\s+(update|install|remove|purge)\b"
                        r"|sudo\s+apt-add-repository\b|apt-add-repository\b"
                        r"|sudo\s+dpkg\s+--add-architecture\b|dpkg\s+--add-architecture\b"
                        r"|pip3?\s+install\s+(?:tox\b|--upgrade\s+pip\b|pip\s+--upgrade\b)|python3?\s+-m\s+pip\s+install\s+--upgrade\s+pip\b"
                        r"|tox\s+run\s+.*--notest\b"
                        r"|curl\s+[^\n|]*\|\s*(?:sudo\s+)?(?:ba)?sh\b"
                        r"|npm\s+install\s+(?:-g|--global)\s+(?:npm|corepack|pnpm|yarn|bun)(?:@\S+)?\b"
                        r"|go\s+install\s+\S+@\S+"
                        r"|go\s+run\s+\S*modernize@\S+"
                        r"|corepack\s+(?:enable|prepare)\b"
                        r"|(?:pnpm\s+(?:dlx\s+pnpm@\S+\s+[^\n]*\b)?audit|npm\s+audit|yarn\s+(?:npm\s+)?audit)\b"
                        r"|(?:osv-scanner|govulncheck|cargo\s+audit|cargo\s+deny\s+check\s+advisories)\b"
                        r"|(?:cargo\s+publish\b[^\n]*--dry-run|make\s+check-publish)\b"
                        r"|(?:sudo\s+)?(?:\./)?\.github/workflows/[A-Za-z0-9_.-]*deps-apt[A-Za-z0-9_.-]*\.sh\b"
                        r"|(?:(?:ba)?sh\s+)?(?:\./)?(?:tools|scripts|ci)/[A-Za-z0-9_.-]*(?:get|install|download)[-_](?:z3|protoc|mold|buf|nextest)(?:\.sh)?\b)",
                        s,
                    ):
                        repl = f"echo '[cwci offline R4] pre-baked toolchain/pkg skipped: {s.replace(chr(39), '')}'"
                        if not s.endswith("\\") and re.search(r"(?:&&|;)\s*break\b", s):
                            repl += " && break"
                        lines.append(repl)
                        skip_continuation = s.endswith("\\")
                        changed = True
                    else:
                        if re.search(r"(?:^|[;&|]\s*)\./python\s+-m\s+test\b", s):
                            ln = "unset PYTHON_CPU_COUNT; " + ln
                            changed = True
                        if "pytest" in rtxt and re.match(r'^TIMEOUT=["\']?[1-9]["\']?$', s):
                            ln = re.sub(r'^(.*TIMEOUT=)["\']?[1-9]["\']?$', r'\g<1>"30"', ln)
                            changed = True
                        if re.search(r"\$\{\{\s*runner\.workspace\s*\}\}", ln):
                            ln = re.sub(r"\$\{\{\s*runner\.workspace\s*\}\}", "${GITHUB_WORKSPACE}/..", ln)
                            changed = True
                        if re.search(r"\$\{\{\s*github\.workspace\s*\}\}", ln):
                            ln = re.sub(r"\$\{\{\s*github\.workspace\s*\}\}", "${GITHUB_WORKSPACE}", ln)
                            changed = True
                        if not online_record_mode:
                            if re.match(r"^(?:\./)?mvnw?\s+(?!.*(?:\s-o\b|\s--offline\b))", s):
                                ln = re.sub(r"^(\s*(?:\./)?mvnw?)\s+", r"\1 -o ", ln, count=1)
                                changed = True
                            elif re.match(r"^(?:\./)?gradlew?\s+(?!.*\s--offline\b)", s):
                                ln = re.sub(r"^(\s*(?:\./)?gradlew?)\s+", r"\1 --offline ", ln, count=1)
                                changed = True
                            if re.search(r"\bcargo(?:-nextest|\s+nextest)\b[^\n]*\b(?:archive|run)\b[^\n]*--archive-file", ln):
                                ln = "unset CARGO_TARGET_DIR; [ -L target ] && rm -f target; " + ln
                                changed = True
                            if re.search(r"\bpnpm\s+(?:install|i)\b", ln) and "--offline" not in ln:
                                ln = re.sub(r"\s+--registry(?:=|\s+)(?:['\"]?\$\{\{[^}]*\}\}['\"]?|\S+)", "", ln)
                                store_flag = "" if "--store-dir" in ln else " --store-dir=/opt/npm-cache/pnpm-store"
                                if "--frozen-lockfile" in ln:
                                    ln = re.sub(r"\bpnpm\s+(install|i)\b", r"pnpm \1 --offline", ln, count=1)
                                    ln = re.sub(
                                        r"--frozen-lockfile\b",
                                        f"--frozen-lockfile --config.minimum-release-age=0 --config.trust-policy=off{store_flag}",
                                        ln,
                                        count=1,
                                    )
                                else:
                                    ln = re.sub(
                                        r"\bpnpm\s+(install|i)\b",
                                        rf"pnpm \1 --offline --frozen-lockfile --config.minimum-release-age=0 --config.trust-policy=off{store_flag}",
                                        ln,
                                        count=1,
                                    )
                                changed = True
                            if re.search(r"\bbun\s+(?:install|i)\b", ln) and "--offline" not in ln:
                                ln = re.sub(r"\bbun\s+(install|i)\b", r"bun \1 --offline", ln, count=1)
                                changed = True
                            if re.search(r"\bnpm\s+ci\b", ln) and "--ignore-scripts" not in ln:
                                ln = re.sub(r"\bnpm\s+(ci)\b", r"npm \1 --ignore-scripts", ln, count=1)
                                changed = True
                            if re.match(r"^make\s+(?:test-system|test-integration|test-e2e|bin/)", s) and "/opt/cwci-make-bin" not in ln:
                                ln = "([ -d /opt/cwci-make-bin ] && mkdir -p bin && cp -n /opt/cwci-make-bin/* bin/ 2>/dev/null || true); " + ln
                                changed = True
                        lines.append(ln)
                if changed:
                    new_step["run"] = "\n".join(lines) + "\n"
                    rule_notes.append("R4: neutralized online installer lines (pre-baked in hermetic image)")
                out_steps.append(new_step)
            else:
                out_steps.append(step)
            continue
        if uses.startswith("./") or uses.startswith("$/"):
            if not online_record_mode and re.match(
                r"^(?:\./|\$/)\.github/actions/(?:setup|install|download)[-_](?:protoc|protobuf|z3|mold|buf|cmake|ninja|just|nextest|sqlx|diesel|grpcurl|helm)(?:/|$)",
                uses,
                re.I,
            ):
                safe_uses = uses.replace("'", "")
                out_steps.append({
                    "name": step.get("name") or f"Pre-baked {uses}",
                    "run": f"echo '[cwci offline R4] using pre-baked tool from container (skipped local downloader action: {safe_uses})'\n",
                })
                rule_notes.append(f"R4: neutralized local composite tool downloader {uses}")
                continue
            if inline_local_composites and repo_dir is not None:
                inlined = _try_inline_local_composite(
                    step,
                    uses,
                    repo_dir,
                    action_mirror_mode=action_mirror_mode,
                    forgejo_mirror_base=forgejo_mirror_base,
                    use_prebaked_toolchains=use_prebaked_toolchains,
                    discovered_actions=discovered_actions,
                    rule_notes=rule_notes,
                    online_record_mode=online_record_mode,
                    has_artifact_consumer=has_artifact_consumer,
                    inline_depth=inline_depth,
                )
                if inlined is not None:
                    for ist in inlined:
                        if isinstance(ist, dict) and isinstance(ist.get("uses"), str) and "checkout" in ist["uses"]:
                            seen_checkout = True
                    out_steps.extend(inlined)
                    continue
            if uses.startswith("$/"):
                if not is_composite_action and not seen_checkout:
                    checkout_uses = LOCAL_MIRRORED_ACTIONS.get("actions/checkout", "actions/checkout@v4")
                    discovered_actions.add(checkout_uses)
                    if action_mirror_mode == "forgejo":
                        ref = checkout_uses.split("@", 1)[1] if "@" in checkout_uses else "v4"
                        checkout_uses = f"{forgejo_mirror_base}/actions__checkout@{ref}"
                    out_steps.append({
                        "name": "[cwci R4] Bootstrap checkout for root-relative local action",
                        "uses": checkout_uses,
                    })
                    seen_checkout = True
                    rule_notes.append(f"R4: prepended bootstrap checkout before server-resolved `{uses}`")
                new_step = copy.deepcopy(step)
                new_step["uses"] = "./" + uses[2:]
                out_steps.append(new_step)
                rule_notes.append(f"R4: normalized root-relative local action `{uses}` -> `{new_step['uses']}`")
                continue
            out_steps.append(step)
            continue
        if uses.startswith("docker://"):
            out_steps.append(step)
            continue

        base = uses.split("@")[0]
        if base == "actions/checkout":
            seen_checkout = True
        if base in ("dorny/paths-filter", "tj-actions/changed-files"):
            w = step.get("with") or {}
            filter_keys: list[str] = []
            raw_filters = w.get("filters")
            if isinstance(raw_filters, str):
                try:
                    parsed_f = yaml.safe_load(raw_filters)
                    if isinstance(parsed_f, dict):
                        filter_keys = [str(k) for k in parsed_f.keys()]
                except Exception:
                    filter_keys = re.findall(r"^([A-Za-z0-9_-]+)\s*:", raw_filters, re.M)
            elif isinstance(raw_filters, dict):
                filter_keys = [str(k) for k in raw_filters.keys()]
            out_lines = [f"echo '{fk}=true' >> \"$GITHUB_OUTPUT\"" for fk in filter_keys if re.fullmatch(r"[A-Za-z0-9_.-]+", fk)]
            out_lines.append("echo 'any_changed=true' >> \"$GITHUB_OUTPUT\"")
            out_lines.append(f"echo 'changes={json.dumps(filter_keys)}' >> \"$GITHUB_OUTPUT\"")
            rule_notes.append(f"R4: neutralized offline change-filter action `{uses}` (all filters=true)")
            rewritten = {k: copy.deepcopy(v) for k, v in step.items() if k not in ("uses", "with")}
            rewritten["name"] = step.get("name") or f"[offline-paths-filter] {base}"
            rewritten["run"] = "\n".join(out_lines) + "\n"
            out_steps.append(rewritten)
            continue
        if base == "actions-rs/cargo":
            w = step.get("with") or {}
            subcmd = str(w.get("command") or "test").strip()
            cargs = str(w.get("args") or "").strip()
            rule_notes.append(f"R4: rewrote `{uses}` to direct `cargo {subcmd}` invocation")
            rewritten = {k: copy.deepcopy(v) for k, v in step.items() if k not in ("uses", "with")}
            rewritten["name"] = step.get("name") or f"cargo {subcmd}"
            rewritten["run"] = f"cargo {subcmd}" + (f" {cargs}" if cargs else "")
            out_steps.append(rewritten)
            continue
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
        if not online_record_mode and base in ("actions/cache/save", "actions/cache/restore"):
            w = step.get("with") or {}
            c_key = str(w.get("key") or "default")
            rewritten = {k: copy.deepcopy(v) for k, v in step.items() if k not in ("uses", "with")}
            s_env = dict(rewritten.get("env") or {})
            s_env["CWCI_CACHE_KEY"] = c_key
            if base == "actions/cache/save":
                s_env["CWCI_CACHE_PATHS"] = str(w.get("path") or "")
                rewritten["name"] = step.get("name") or "[hermetic-cache-save] actions/cache/save"
                rewritten["run"] = (
                    '_cwci_cdir="/_cwci_job_cache"\n'
                    '[ -d "$_cwci_cdir" ] || _cwci_cdir="/tmp/_cwci_job_cache"\n'
                    'mkdir -p "$_cwci_cdir"\n'
                    '_cwci_key="${CWCI_CACHE_KEY:-default}"\n'
                    "_cwci_h=$(printf '%s' \"$_cwci_key\" | sha256sum | cut -c1-24)\n"
                    "_cwci_list=$(mktemp)\n"
                    'shopt -s globstar nullglob 2>/dev/null || true\n'
                    'while IFS= read -r _cwci_pat; do\n'
                    "  _cwci_pat=$(printf '%s' \"$_cwci_pat\" | sed 's/^[[:space:]]*//;s/[[:space:]]*$//')\n"
                    '  [ -z "$_cwci_pat" ] && continue\n'
                    '  case "$_cwci_pat" in "!"*) continue ;; esac\n'
                    '  for _cwci_m in $_cwci_pat; do\n'
                    '    [ -e "$_cwci_m" ] && printf "%s\\n" "$_cwci_m" >> "$_cwci_list"\n'
                    "  done\n"
                    'done <<< "${CWCI_CACHE_PATHS:-}"\n'
                    'shopt -u globstar nullglob 2>/dev/null || true\n'
                    'if [ -s "$_cwci_list" ]; then\n'
                    '  sort -u "$_cwci_list" | tar -cf "$_cwci_cdir/$_cwci_h.tar.tmp.$$" -T - && mv -f "$_cwci_cdir/$_cwci_h.tar.tmp.$$" "$_cwci_cdir/$_cwci_h.tar"\n'
                    '  echo "[cwci-local-cache] saved cache for key=$_cwci_key"\n'
                    "fi\n"
                    'rm -f "$_cwci_list"\n'
                )
            else:
                s_env["CWCI_CACHE_FAIL_MISS"] = str(w.get("fail-on-cache-miss") or "false")
                s_env["CWCI_CACHE_LOOKUP_ONLY"] = str(w.get("lookup-only") or "false")
                rewritten["name"] = step.get("name") or "[hermetic-cache-restore] actions/cache/restore"
                rewritten["run"] = (
                    '_cwci_cdir="/_cwci_job_cache"\n'
                    '[ -d "$_cwci_cdir" ] || _cwci_cdir="/tmp/_cwci_job_cache"\n'
                    '_cwci_key="${CWCI_CACHE_KEY:-default}"\n'
                    "_cwci_h=$(printf '%s' \"$_cwci_key\" | sha256sum | cut -c1-24)\n"
                    '_cwci_tar="$_cwci_cdir/$_cwci_h.tar"\n'
                    'if [ -f "$_cwci_tar" ]; then\n'
                    '  if [ "${CWCI_CACHE_LOOKUP_ONLY:-false}" != "true" ]; then\n'
                    '    tar -xf "$_cwci_tar"\n'
                    '    echo "[cwci-local-cache] restored key=$_cwci_key"\n'
                    "  fi\n"
                    '  [ -n "${GITHUB_OUTPUT:-}" ] && { echo "cache-hit=true"; echo "cache-matched-key=$_cwci_key"; } >> "$GITHUB_OUTPUT"\n'
                    "else\n"
                    '  [ -n "${GITHUB_OUTPUT:-}" ] && echo "cache-hit=false" >> "$GITHUB_OUTPUT"\n'
                    '  if [ "${CWCI_CACHE_FAIL_MISS:-false}" = "true" ]; then\n'
                    '    echo "Failed to restore cache entry for key=$_cwci_key" >&2\n'
                    "    exit 1\n"
                    "  fi\n"
                    "fi\n"
                )
            rewritten["env"] = s_env
            rule_notes.append(f"R4: rewrote `{uses}` to hermetic shared-volume tar cache")
            out_steps.append(rewritten)
            continue
        if base == "actions/upload-artifact" and not has_artifact_consumer:
            rule_notes.append(f"R3: skipped terminal artifact upload `{uses}` (no downstream download-artifact consumer)")
            out_steps.append({
                "name": step.get("name") or f"[skip-terminal-artifact] {base}",
                "run": f"echo '[cwci normalizer R3] skipped terminal artifact upload: {uses}'",
            })
            continue
        if base in CLOUD_ONLY_ACTIONS or any(base.startswith(p + "/") for p in CLOUD_ONLY_ACTIONS):
            rule_notes.append(f"R3: neutralized offline cloud/cache step `{uses}`")
            out_steps.append({
                "name": step.get("name") or f"[offline-noop] {base}",
                "run": f"echo '[cwci offline normalizer R3] skipped cloud/cache action: {uses}'",
            })
            continue

        if use_prebaked_toolchains and not online_record_mode and base == "PyO3/maturin-action":
            step_with = step.get("with") if isinstance(step.get("with"), dict) else {}
            m_cmd = str(step_with.get("command") or "build").strip()
            m_args = str(step_with.get("args") or "").strip()
            m_wd = step.get("working-directory") or step_with.get("working-directory")
            run_step_m: dict[str, Any] = {
                "name": step.get("name") or "[hermetic-maturin] PyO3/maturin-action",
                "shell": "bash",
                "run": f"maturin {m_cmd} {m_args}".strip(),
            }
            if m_wd:
                run_step_m["working-directory"] = m_wd
            if step.get("env"):
                run_step_m["env"] = copy.deepcopy(step["env"])
            if step.get("if"):
                run_step_m["if"] = step["if"]
            rule_notes.append(f"R4: rewrote `{uses}` -> `maturin {m_cmd} {m_args}` (using pre-baked maturin)")
            out_steps.append(run_step_m)
            continue

        if use_prebaked_toolchains and not online_record_mode and base == "golangci/golangci-lint-action":
            step_with = step.get("with") if isinstance(step.get("with"), dict) else {}
            g_args = str(step_with.get("args") or "").strip()
            g_wd = step.get("working-directory") or step_with.get("working-directory")
            run_cmd_gl = f"golangci-lint run {g_args}".strip()
            run_step_gl: dict[str, Any] = {
                "name": step.get("name") or "[hermetic-golangci-lint] golangci/golangci-lint-action",
                "shell": "bash",
                "run": (
                    "if command -v golangci-lint >/dev/null 2>&1; then\n"
                    f"  {run_cmd_gl}\n"
                    "else\n"
                    f"  echo '[cwci offline normalizer R4] golangci-lint not pre-baked, skipping {uses}'\n"
                    "fi"
                ),
            }
            if g_wd:
                run_step_gl["working-directory"] = g_wd
            if step.get("env"):
                run_step_gl["env"] = copy.deepcopy(step["env"])
            if step.get("if"):
                run_step_gl["if"] = step["if"]
            rule_notes.append(f"R4: rewrote `{uses}` -> `{run_cmd_gl}` (using pre-baked golangci-lint when available)")
            out_steps.append(run_step_gl)
            continue

        is_core_prebaked = (
            base in CORE_PREBAKED_SETUP_ACTIONS
            or any(base.startswith(p + "/") for p in CORE_PREBAKED_SETUP_ACTIONS)
            or bool(re.search(r"/(?:actions-setup-(?:redis|mysql|mongo|postgres|memcached|elastic)|redis-github-action)", base, re.I))
        )
        is_offline_only_setup = (
            base in OFFLINE_ONLY_SETUP_ACTIONS
            or any(base.startswith(p + "/") for p in OFFLINE_ONLY_SETUP_ACTIONS)
            or (base not in LOCAL_MIRRORED_ACTIONS and re.search(r"/(?:actions-)?(?:setup|install)-", base, re.I))
        )
        if use_prebaked_toolchains and (is_core_prebaked or (not online_record_mode and is_offline_only_setup)):
            if re.search(r"/(?:actions-setup-redis|redis-github-action)", base, re.I):
                rule_notes.append(f"R4: started local pre-baked redis-server for `{uses}`")
                out_steps.append({
                    "name": step.get("name") or f"[hermetic-redis] {base}",
                    "run": "if command -v redis-server >/dev/null 2>&1; then redis-server --daemonize yes && (redis-cli ping || true); else echo '[cwci offline normalizer R4] redis-server not installed'; fi",
                })
                continue
            uv_py_lines = ""
            if base == "astral-sh/setup-uv":
                raw_uv_py = str(((step.get("with") or {}).get("python-version") or "")).strip()
                if raw_uv_py and "\n" not in raw_uv_py and '"' not in raw_uv_py and "`" not in raw_uv_py:
                    if online_record_mode:
                        uv_py_lines = (
                            f'_cwci_uv_py="{raw_uv_py}"\n'
                            'if [ -n "$_cwci_uv_py" ]; then\n'
                            '  UV_OFFLINE=0 UV_PYTHON_INSTALL_DIR="${UV_PYTHON_INSTALL_DIR:-/opt/eco-cache/uv-python}" uv python install "$_cwci_uv_py" || true\n'
                            '  if UV_PYTHON_INSTALL_DIR="${UV_PYTHON_INSTALL_DIR:-/opt/eco-cache/uv-python}" uv python find "$_cwci_uv_py" >/dev/null 2>&1; then\n'
                            '    [ -n "${GITHUB_ENV:-}" ] && echo "UV_PYTHON=$_cwci_uv_py" >> "$GITHUB_ENV"\n'
                            "  fi\n"
                            "fi\n"
                        )
                    else:
                        uv_py_lines = (
                            f'_cwci_uv_py="{raw_uv_py}"\n'
                            'if [ -n "$_cwci_uv_py" ] && UV_PYTHON_INSTALL_DIR="${UV_PYTHON_INSTALL_DIR:-/opt/eco-cache/uv-python}" uv python find "$_cwci_uv_py" >/dev/null 2>&1; then\n'
                            '  [ -n "${GITHUB_ENV:-}" ] && echo "UV_PYTHON=$_cwci_uv_py" >> "$GITHUB_ENV"\n'
                            "fi\n"
                        )
            gradle_offline_lines = ""
            if not online_record_mode and base in ("gradle/actions/setup-gradle", "gradle/gradle-build-action"):
                gradle_offline_lines = (
                    'mkdir -p "${GRADLE_USER_HOME:-/root/.gradle}/init.d"\n'
                    "printf 'gradle.startParameter.offline = true\\n' > \"${GRADLE_USER_HOME:-/root/.gradle}/init.d/cwci-offline.gradle\"\n"
                )
            rust_nightly_lines = ""
            if base in ("dtolnay/rust-toolchain", "actions-rs/toolchain", "actions-rust-lang/setup-rust-toolchain"):
                step_with = step.get("with") if isinstance(step.get("with"), dict) else {}
                req_tc = str(step_with.get("toolchain") or "").strip().lower()
                if "@nightly" in uses.lower() or req_tc == "nightly" or req_tc.startswith("nightly-"):
                    rust_nightly_lines = (
                        'if [ -n "${GITHUB_ENV:-}" ] && ls -d /usr/local/rustup/toolchains/nightly* >/dev/null 2>&1; then\n'
                        '  echo "RUSTUP_TOOLCHAIN=nightly" >> "$GITHUB_ENV"\n'
                        "fi\n"
                    )
            rule_notes.append(f"R4: pre-baked toolchain step `{uses}` (using frozen runner image toolchain)")
            out_steps.append({
                "name": step.get("name") or f"[hermetic-toolchain] {base}",
                "run": (
                    "for _cwci_d in /root/.install-action/bin /root/.cargo-binstall/bin /root/.foundry/bin "
                    "/root/.bun/bin /root/.local/bin /root/.mise/shims /root/.local/share/mise/shims "
                    "/root/.cargo/bin /go/bin; do "
                    '[ -d "$_cwci_d" ] && [ -n "${GITHUB_PATH:-}" ] && echo "$_cwci_d" >> "$GITHUB_PATH"; '
                    "done\n"
                    'if [ -n "${HOME:-}" ] && [ "$HOME" != "/root" ]; then '
                    'mkdir -p "$HOME" 2>/dev/null || true; '
                    '[ -d /root/.gradle ] && [ ! -e "$HOME/.gradle" ] && ln -sfn /root/.gradle "$HOME/.gradle" || true; '
                    '[ -d /root/.m2 ] && [ ! -e "$HOME/.m2" ] && ln -sfn /root/.m2 "$HOME/.m2" || true; '
                    "fi\n"
                    '[ -d .mvn/wrapper ] && [ ! -f .mvn/wrapper/maven-wrapper.jar ] && [ -f /opt/cwci_maven_wrapper/maven-wrapper.jar ] && cp -f /opt/cwci_maven_wrapper/maven-wrapper.jar .mvn/wrapper/maven-wrapper.jar || true\n'
                    + (
                        ""
                        if has_nextest_archive
                        else (
                            '[ -d /opt/cargo-target ] && [ ! -f /opt/cargo-target/CACHEDIR.TAG ] && printf "Signature: 8a477f597d28d172789f06886806bc55\\n" > /opt/cargo-target/CACHEDIR.TAG || true\n'
                            'if [ -d /opt/cargo-target ]; then '
                            '[ -f Cargo.toml ] && [ ! -e target ] && ln -sfn /opt/cargo-target target || true; '
                            'for _ct in $(find . -maxdepth 3 -name Cargo.toml -not -path "./target/*" -not -path "./.git/*" 2>/dev/null); do '
                            '_cd=$(dirname "$_ct"); [ "$_cd" = "." ] && continue; [ -e "$_cd/target" ] || ln -sfn /opt/cargo-target "$_cd/target"; '
                            'done; fi\n'
                        )
                    )
                    + uv_py_lines
                    + gradle_offline_lines
                    + rust_nightly_lines
                    + f"echo '[cwci offline normalizer R4] using pre-baked hermetic toolchain for {uses}'"
                ),
            })
            continue

        discovered_actions.add(uses)
        new_step = copy.deepcopy(step)
        if base in ("dtolnay/rust-toolchain", "actions-rs/toolchain", "actions-rust-lang/setup-rust-toolchain") and "@" in uses:
            _tc_ref = uses.split("@", 1)[1].strip()
            if _tc_ref and (
                _tc_ref in ("stable", "nightly", "beta")
                or re.match(r"^(?:stable|nightly|beta)-\d{4}-\d{2}-\d{2}$", _tc_ref)
                or re.match(r"^\d+\.\d+(?:\.\d+)?$", _tc_ref)
            ):
                _cur_w = dict(new_step.get("with")) if isinstance(new_step.get("with"), dict) else {}
                if not str(_cur_w.get("toolchain") or "").strip():
                    _cur_w["toolchain"] = _tc_ref
                    new_step["with"] = _cur_w
                    rule_notes.append(f"R4: populated default with.toolchain={_tc_ref} from `{uses}`")
        if not online_record_mode and base == "actions/checkout" and isinstance(new_step.get("with"), dict):
            checkout_with = dict(new_step["with"])
            subm = checkout_with.get("submodules")
            stripped = []
            if subm is True or str(subm).strip().lower() in ("true", "recursive"):
                checkout_with.pop("submodules", None)
                stripped.append("submodules")
            if str(checkout_with.get("fetch-depth", "")).strip() == "0":
                checkout_with.pop("fetch-depth", None)
                stripped.append("fetch-depth=0")
            if stripped:
                new_step["with"] = checkout_with
                rule_notes.append(f"R4: stripped online checkout options ({','.join(stripped)}) from actions/checkout")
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
        if (
            not online_record_mode
            and not has_nextest_archive
            and base == "actions/checkout"
            and any(
                isinstance(st, dict) and (
                    "cargo" in str(st.get("run") or "").lower()
                    or "rust" in str(st.get("uses") or "").lower()
                )
                for st in steps
            )
        ):
            out_steps.append({
                "name": "[cwci-post-checkout-links]",
                "run": (
                    'if [ -d /opt/cargo-target ]; then '
                    '[ ! -f /opt/cargo-target/CACHEDIR.TAG ] && printf "Signature: 8a477f597d28d172789f06886806bc55\\n" > /opt/cargo-target/CACHEDIR.TAG || true; '
                    'for _ct in $(find . -maxdepth 3 -name Cargo.toml -not -path "./target/*" -not -path "./.git/*" 2>/dev/null); do '
                    '_cd=$(dirname "$_ct"); [ -e "$_cd/target" ] || ln -sfn /opt/cargo-target "$_cd/target"; '
                    'done; fi\n'
                ),
            })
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
    local_actions_out_dir: Path | None = None,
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
    any_download_artifact = False
    for _wfp in wf_files:
        if allowed_workflows is not None and _wfp.name not in allowed_workflows:
            continue
        if "download-artifact" in _wfp.read_text(encoding="utf-8", errors="replace"):
            any_download_artifact = True
            break
    makefile = repo_dir / "Makefile"
    make_pin = ""
    if use_prebaked_toolchains and not online_record_mode and makefile.is_file() and not makefile.is_symlink():
        make_pin = _make_golangci_pin(makefile.read_text(encoding="utf-8", errors="replace"))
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

        if (CLOUD_JOB_NAME_RE.search(wf_path.stem) or CLOUD_WORKFLOW_FILE_RE.search(wf_name)) and (
            allowed_workflows is None or wf_name not in allowed_workflows
        ):
            wf_entry["status"] = "dropped"
            wf_entry["reason"] = f"R3: cloud/security/meta workflow name ({wf_name})"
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

        # R4: Offline language & package-manager cache env (case-insensitively deduplicated)
        img_env = image_env or {}
        raw_wf_env = {}
        existing_low = set()
        for key, value in dict(new_doc.get("env") or {}).items():
            if str(key).upper() == "SCCACHE_GHA_ENABLED":
                continue
            if str(key).upper() == "RUSTC_WRAPPER" and "sccache" in str(value).lower():
                continue
            key_low = str(key).lower()
            if key_low in existing_low:
                continue
            raw_wf_env[key] = value
            existing_low.add(key_low)

        def _put_env(key: str, val: str) -> None:
            if key.lower() not in existing_low:
                raw_wf_env[key] = val
                existing_low.add(key.lower())

        _put_env("CARGO_NET_OFFLINE", "true")
        _put_env("CARGO_HOME", img_env.get("CARGO_HOME") or "/root/.cargo")
        _put_env("RUSTUP_HOME", img_env.get("RUSTUP_HOME") or "/root/.rustup")
        _put_env("GOPROXY", img_env.get("GOPROXY") or "file:///go/pkg/mod/cache/download")
        _put_env("GOSUMDB", "off")
        _put_env("npm_config_offline", "true")
        _put_env("npm_config_prefer_offline", "true")
        _put_env("NPM_CONFIG_CACHE", img_env.get("NPM_CONFIG_CACHE") or img_env.get("npm_config_cache") or "/opt/npm-cache")
        npm_registry = img_env.get("npm_config_registry") or img_env.get("NPM_CONFIG_REGISTRY")
        if npm_registry:
            _put_env("NPM_CONFIG_REGISTRY", npm_registry)
        _put_env("npm_config_store_dir", img_env.get("npm_config_store_dir") or "/opt/npm-cache/pnpm-store")
        _put_env("pnpm_config_store_dir", img_env.get("npm_config_store_dir") or "/opt/npm-cache/pnpm-store")
        _put_env("PNPM_CONFIG_STORE_DIR", img_env.get("npm_config_store_dir") or "/opt/npm-cache/pnpm-store")
        _put_env("PNPM_STORE_DIR", img_env.get("PNPM_STORE_DIR") or "/opt/npm-cache/pnpm-store")
        _put_env("XDG_CACHE_HOME", img_env.get("XDG_CACHE_HOME") or "/root/.cache")
        _put_env("XDG_CONFIG_HOME", img_env.get("XDG_CONFIG_HOME") or "/etc/cwci-xdg")
        _put_env("npm_config_minimum_release_age", "0")
        _put_env("pnpm_config_minimum_release_age", "0")
        _put_env("PNPM_CONFIG_MINIMUM_RELEASE_AGE", "0")
        _put_env("npm_config_trust_policy", "off")
        _put_env("pnpm_config_trust_policy", "off")
        _put_env("PNPM_TRUST_POLICY", "off")
        _put_env("npm_config_verify_deps_before_run", "false")
        _put_env("pnpm_config_verify_deps_before_run", "false")
        _put_env("npm_config_manage_package_manager_versions", "false")
        _put_env("pnpm_config_manage_package_manager_versions", "false")
        _put_env("PNPM_CONFIG_MANAGE_PACKAGE_MANAGER_VERSIONS", "false")
        _put_env("PNPM_MANAGE_PACKAGE_MANAGER_VERSIONS", "false")
        _put_env("npm_config_engine_strict", "false")
        _put_env("COREPACK_ENABLE_STRICT", "0")
        _put_env("NPM_CONFIG_AUDIT", "false")
        _put_env("NPM_CONFIG_FUND", "false")
        _put_env("NPM_CONFIG_UPDATE_NOTIFIER", "false")
        _put_env("npm_config_fetch_retries", "0")
        _put_env("PNPM_FETCH_RETRIES", "0")
        _put_env("npm_config_fetch_timeout", "3000")
        _put_env("YARN_ENABLE_GLOBAL_CACHE", "true")
        _put_env("YARN_ENABLE_NETWORK", "false")
        _put_env("YARN_CACHE_FOLDER", img_env.get("YARN_CACHE_FOLDER") or "/opt/npm-cache/yarn")
        _put_env("YARN_GLOBAL_FOLDER", img_env.get("YARN_GLOBAL_FOLDER") or "/opt/npm-cache/yarn")
        _put_env("BUN_INSTALL_CACHE_DIR", img_env.get("BUN_INSTALL_CACHE_DIR") or "/opt/npm-cache/bun")
        _put_env("COREPACK_HOME", img_env.get("COREPACK_HOME") or "/opt/eco-cache/corepack")
        _put_env("UV_OFFLINE", "1")
        if img_env.get("UV_CACHE_DIR"):
            _put_env("UV_CACHE_DIR", img_env["UV_CACHE_DIR"])
        _put_env("UV_PYTHON_INSTALL_DIR", img_env.get("UV_PYTHON_INSTALL_DIR") or "/opt/eco-cache/uv-python")
        _put_env("PIP_NO_INDEX", "1")
        _put_env("PIP_FIND_LINKS", img_env.get("PIP_FIND_LINKS") or "/opt/wheels")
        _put_env("GRADLE_USER_HOME", img_env.get("GRADLE_USER_HOME") or "/root/.gradle")
        _put_env("MAVEN_USER_HOME", img_env.get("MAVEN_USER_HOME") or "/root/.m2")
        _put_env("MAVEN_OPTS", img_env.get("MAVEN_OPTS") or "-Dmaven.repo.local=/root/.m2/repository")
        _put_env("COMPOSER_HOME", img_env.get("COMPOSER_HOME") or "/root/.composer")
        _put_env("COMPOSER_CACHE_DIR", img_env.get("COMPOSER_CACHE_DIR") or "/root/.cache/composer")
        _put_env("GIT_DISCOVERY_ACROSS_FILESYSTEM", "1")
        _put_env("LANG", "C.UTF-8")
        _put_env("LC_ALL", "C.UTF-8")
        _put_env("PYTHONUTF8", "1")
        _put_env("npm_config_manage_package_manager_versions", "false")
        _put_env("PNPM_MANAGE_PACKAGE_MANAGER_VERSIONS", "false")
        new_doc["env"] = raw_wf_env
        # Expand local `uses: ./.github/workflows/*.yml` reusable workflow_call jobs in-memory
        # (preserves repo_dir untouched; skips change-gate callers referenced via needs.*.outputs)
        effective_allowed_map = allowed_jobs
        if not online_record_mode:
            jobs, caller_exp_map = _expand_local_reusable_jobs(jobs, repo_dir, effective_allowed_map, wf_name)
            if effective_allowed_map and wf_name in effective_allowed_map and caller_exp_map:
                ext_allowed = list(effective_allowed_map[wf_name])
                for orig_id, exp_ids in caller_exp_map.items():
                    if orig_id in ext_allowed:
                        for eid in exp_ids:
                            if eid not in ext_allowed:
                                ext_allowed.append(eid)
                effective_allowed_map = {**effective_allowed_map, wf_name: ext_allowed}

        new_jobs: dict[str, Any] = {}
        dropped_non_linux_jids: set[str] = set()
        skipped_scope_jids: set[str] = set()

        effective_allowed_jids: set[str] | None = None
        if effective_allowed_map and wf_name in effective_allowed_map:
            effective_allowed_jids = {str(x) for x in effective_allowed_map[wf_name]}
            # Include transitive Linux build/artifact `needs:` dependencies of real test/build jobs
            # (e.g. `test` needing `build-tests`), while NEVER reviving excluded change-gates
            # (handled by `_stub_skipped_change_gates`) or deps of pure result-aggregator gates.
            stack = list(effective_allowed_jids)
            while stack:
                cur_jid = stack.pop()
                cur_job = jobs.get(cur_jid)
                if not isinstance(cur_job, dict):
                    continue
                cur_steps_blob = json.dumps(cur_job.get("steps") or [], ensure_ascii=False)
                cur_needs = cur_job.get("needs")
                nlist = [cur_needs] if isinstance(cur_needs, str) else (list(cur_needs) if isinstance(cur_needs, list) else [])
                is_cur_pure_gate = (
                    len(nlist) >= 2
                    and bool(re.search(r"needs\.[A-Za-z0-9_-]+\.result", cur_steps_blob))
                    and not re.search(r"\b(?:pytest|cargo|go test|npm |pnpm |yarn |gradle|mvn|phpunit|ctest|unittest)\b", cur_steps_blob, re.I)
                )
                if is_cur_pure_gate:
                    continue
                cur_if = str(cur_job.get("if") or "")
                for dep in nlist:
                    dstr = str(dep)
                    djob = jobs.get(dstr)
                    if not isinstance(djob, dict) or dstr in effective_allowed_jids:
                        continue
                    if _is_non_linux_runner(djob.get("runs-on")):
                        continue
                    if isinstance(djob.get("uses"), str) and not djob["uses"].startswith("./"):
                        continue
                    if CLOUD_JOB_NAME_RE.search(dstr) or _job_uses_external_secrets(djob):
                        continue
                    d_blob = json.dumps(djob.get("steps") or [], ensure_ascii=False)
                    # Skip change-detection / path-filter gates (stubbed later by `_stub_skipped_change_gates`)
                    if re.search(r"(?:change|filter|path)", dstr, re.I) or "paths-filter" in d_blob or "actions/github-script@" in d_blob:
                        continue
                    # Only pull in genuine upstream build/artifact/prerequisite producers referenced by `cur_job`
                    is_producer = (
                        "upload-artifact" in d_blob
                        or bool(re.search(rf"needs\.{re.escape(dstr)}\.result", cur_if))
                        or bool(re.search(r"\b(?:build|compile|prepare|setup)\b", dstr, re.I))
                    )
                    if not is_producer:
                        continue
                    effective_allowed_jids.add(dstr)
                    stack.append(dstr)

        for jid, job in jobs.items():
            if not isinstance(job, dict):
                continue
            jrep: dict[str, Any] = {"job_id": jid, "status": "kept", "notes": []}

            explicitly_allowed = bool(effective_allowed_jids is not None and jid in effective_allowed_jids)
            if effective_allowed_jids is not None and not explicitly_allowed:
                skipped_scope_jids.add(jid)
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
                dropped_non_linux_jids.add(jid)
                jrep["status"] = "dropped"
                jrep["notes"].append(f"R2: non-Linux runner `{job.get('runs-on')}`")
                wf_entry["jobs"].append(jrep)
                continue

            new_job = copy.deepcopy(job)
            if isinstance(new_job.get("env"), dict):
                cleaned_jenv = {}
                cleaned_jenv_low = set()
                for key, value in new_job["env"].items():
                    if str(key).upper() == "SCCACHE_GHA_ENABLED":
                        continue
                    if str(key).upper() == "RUSTC_WRAPPER" and "sccache" in str(value).lower():
                        continue
                    key_low = str(key).lower()
                    if key_low in cleaned_jenv_low:
                        continue
                    cleaned_jenv[key] = value
                    cleaned_jenv_low.add(key_low)
                if len(cleaned_jenv) != len(new_job["env"]):
                    new_job["env"] = cleaned_jenv
                    jrep["notes"].append("R4: deduplicated or stripped job env")
            job_if = new_job.get("if")
            if isinstance(job_if, str):
                if (
                    not explicitly_allowed
                    and "github.event_name" in job_if
                    and re.search(r"github\.event_name\s*==\s*['\"](?:schedule|workflow_dispatch|release|repository_dispatch)['\"]", job_if)
                    and not re.search(r"['\"](?:push|pull_request|pull_request_target)['\"]", job_if)
                    and not re.search(r"\|\|\s*(?:needs\.|always\(|!|contains\()", job_if)
                ):
                    jrep["status"] = "dropped"
                    jrep["notes"].append(f"R1: job gated on non-CI event ({job_if})")
                    wf_entry["jobs"].append(jrep)
                    continue
                rewritten_if, jif_changed = _normalize_ci_if_expr(job_if, is_job_level=True)
                if jif_changed:
                    new_job["if"] = rewritten_if
                    jrep["notes"].append("R1: normalized PR/change-gate job if-guard for push replay")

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

            if isinstance(new_job.get("uses"), str):
                # Reusable workflow caller jobs MUST NOT carry `runs-on:` (GitHub Actions schema error!)
                new_job.pop("runs-on", None)
                jrep["notes"].append("R4: preserved reusable workflow caller job without runs-on")
            else:
                new_job["runs-on"] = runner_label
                jrep["notes"].append(f"R4: mapped runs-on -> {runner_label}")

            # When using a pre-baked hermetic runner_image offline, strip job-level `container:`
            # so Official actions/runner runs directly inside the Warm-Snapshot image instead of
            # trying `docker pull` of an upstream stock image.
            if use_prebaked_toolchains and not online_record_mode and "container" in new_job:
                cval = new_job.pop("container")
                if isinstance(cval, dict) and isinstance(cval.get("env"), dict):
                    jenv = dict(new_job.get("env") or {})
                    for ek, ev in cval["env"].items():
                        jenv.setdefault(ek, ev)
                    new_job["env"] = jenv
                jrep["notes"].append("R4: stripped job.container (using pre-baked hermetic runner_image)")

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
                        if "${{" in img:
                            # v7.27: expand ${{ matrix.<var> }} expressions in service image tags
                            # (e.g., `image: ${{ matrix.db-types }}` or `mysql:${{ matrix.mysql }}`)
                            # so offline pre-pull downloads every concrete DB/cache service image.
                            _mat = (new_job.get("strategy") or {}).get("matrix") if isinstance(new_job.get("strategy"), dict) else None
                            _expanded = [img]
                            if isinstance(_mat, dict):
                                _vars = re.findall(r"\$\{\{\s*matrix\.([A-Za-z0-9_.-]+)\s*\}\}", img)
                                for _vk in dict.fromkeys(_vars):
                                    _vals: list[str] = []
                                    _raw_v = _mat.get(_vk)
                                    if isinstance(_raw_v, list):
                                        _vals.extend(str(x) for x in _raw_v if x is not None and "${{" not in str(x))
                                    elif _raw_v is not None and not isinstance(_raw_v, dict) and "${{" not in str(_raw_v):
                                        _vals.append(str(_raw_v))
                                    if isinstance(_mat.get("include"), list):
                                        for _inc in _mat["include"]:
                                            if isinstance(_inc, dict) and _vk in _inc and _inc[_vk] is not None:
                                                _sv = str(_inc[_vk])
                                                if "${{" not in _sv and _sv not in _vals:
                                                    _vals.append(_sv)
                                    if _vals:
                                        _next: list[str] = []
                                        _pat = re.compile(rf"\$\{{\{{\s*matrix\.{re.escape(_vk)}\s*\}}\}}")
                                        for _cand in _expanded:
                                            for _v in _vals:
                                                _next.append(_pat.sub(lambda _m, _rep=_v: _rep, _cand))
                                        _expanded = _next
                            for _cand in _expanded:
                                if _cand and "${{" not in _cand:
                                    discovered_services.add(_cand)
                        else:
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

            if service_port_forwards:
                def _sub_svc_ports(obj: Any) -> Any:
                    if isinstance(obj, str):
                        out_s = obj
                        for _sn, _hp, _cp in service_port_forwards:
                            out_s = re.sub(
                                rf"\$\{{\{{\s*job\.services\.{re.escape(_sn)}\.ports(?:\[['\"]?{_cp}['\"]?\]|\.{_cp})\s*\}}\}}",
                                str(_hp),
                                out_s,
                                flags=re.I,
                            )
                            out_s = re.sub(
                                rf"\bjob\.services\.{re.escape(_sn)}\.ports(?:\[['\"]?{_cp}['\"]?\]|\.{_cp})\b",
                                f"'{_hp}'",
                                out_s,
                                flags=re.I,
                            )
                        return out_s
                    if isinstance(obj, list):
                        return [_sub_svc_ports(x) for x in obj]
                    if isinstance(obj, dict):
                        return {k: _sub_svc_ports(v) for k, v in obj.items()}
                    return obj

                for _jk in ("env", "steps", "container"):
                    if _jk in new_job:
                        new_job[_jk] = _sub_svc_ports(new_job[_jk])
                jrep["notes"].append(f"R5: resolved job.services.*.ports expressions for {len(service_port_forwards)} forwarded port(s)")

            if isinstance(new_job.get("steps"), list):
                norm_steps = _normalize_steps(
                    new_job["steps"],
                    action_mirror_mode=action_mirror_mode,
                    forgejo_mirror_base=forgejo_mirror_base,
                    use_prebaked_toolchains=use_prebaked_toolchains,
                    discovered_actions=discovered_actions,
                    rule_notes=jrep["notes"],
                    online_record_mode=online_record_mode,
                    has_artifact_consumer=any_download_artifact,
                    repo_dir=repo_dir,
                    inline_local_composites=(not normalize_local_actions_in_place and local_actions_out_dir is None),
                )
                if make_pin:
                    # Populate only the ignored tool path in the checked-out workspace.
                    # Make still verifies the exact version and runs the original target.
                    for index, normalized in enumerate(norm_steps):
                        if not isinstance(normalized, dict) or not str(normalized.get("uses", "")).startswith("actions/checkout@"):
                            continue
                        if (normalized.get("with") or {}).get("path"):
                            continue
                        norm_steps.insert(index + 1, {
                            "name": "Locate preinstalled golangci-lint for Make",
                            "run": "dest=.tools/bin/golangci-lint\n"
                                   "if git check-ignore -q -- \"$dest\" && [ ! -e \"$dest\" ] && [ ! -L \"$dest\" ] "
                                   "&& [ \"$(realpath -m \"$dest\")\" = \"$(pwd -P)/$dest\" ] "
                                   f"&& golangci-lint version 2>/dev/null | grep -Fq 'version {make_pin} '; then\n"
                                   "  install -D \"$(command -v golangci-lint)\" \"$dest\"\nfi",
                        })
                        break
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
                        "env -u RUNNER_TRACKING_ID setsid nohup \"$NODE_BIN\" /tmp/_cwci_svc_bridge.js </dev/null >/tmp/_cwci_svc_bridge.log 2>&1 &\n"
                        "\"$NODE_BIN\" -e '\n"
                        "const net = require(\"net\");\n"
                        f"const forwards = {fw_json};\n"
                        "function probeOnce(host, port) {\n"
                        "  return new Promise((res) => {\n"
                        "    const s = net.connect(port, host);\n"
                        "    let done = false;\n"
                        "    const fin = (v) => { if (!done) { done = true; s.destroy(); res(v); } };\n"
                        "    if (port === 3306) {\n"
                        "      s.once(\"data\", (buf) => fin(buf && buf.length >= 4));\n"
                        "    } else {\n"
                        "      s.once(\"connect\", () => fin(true));\n"
                        "    }\n"
                        "    s.once(\"error\", () => fin(false));\n"
                        "    s.setTimeout(1500, () => fin(false));\n"
                        "  });\n"
                        "}\n"
                        "async function waitOne(host, port, stable) {\n"
                        "  for (let i = 0; i < 75; i++) {\n"
                        "    if (await probeOnce(host, port)) {\n"
                        "      if (!stable) return;\n"
                        "      await new Promise(r => setTimeout(r, 2500));\n"
                        "      if (await probeOnce(host, port)) return;\n"
                        "    }\n"
                        "    await new Promise(r => setTimeout(r, 1000));\n"
                        "  }\n"
                        "  throw new Error(\"Timed out waiting for service \" + host + \":\" + port);\n"
                        "}\n"
                        "(async () => {\n"
                        "  for (const [h, hp, cp] of forwards) {\n"
                        "    await waitOne(h, cp, cp === 3306 || cp === 5432);\n"
                        "    await waitOne(\"127.0.0.1\", hp, false);\n"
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

        _stub_skipped_change_gates(new_jobs, jobs, skipped_scope_jids, wf_entry["jobs"])

        # R2/Scope follow-up: drop ubuntu-hosted summary/aggregator jobs & orphaned artifact-consumer jobs
        # whose upstream artifact producer was dropped/skipped by R2/scope (fixed-point cascade, never emptying workflow).
        dropped_any_jids = set(dropped_non_linux_jids | skipped_scope_jids)
        if dropped_any_jids:
            changed_drop = True
            while changed_drop and len(new_jobs) > 1:
                changed_drop = False
                for jid in list(new_jobs.keys()):
                    if len(new_jobs) <= 1:
                        break
                    nj = new_jobs[jid]
                    needs_raw = nj.get("needs")
                    needs_list = [needs_raw] if isinstance(needs_raw, str) else (list(needs_raw) if isinstance(needs_raw, list) else [])
                    dep_non_linux = [n for n in needs_list if n in dropped_non_linux_jids]
                    dep_dropped = [n for n in needs_list if n in dropped_any_jids]
                    if not dep_dropped:
                        continue
                    jlabel = f"{jid} {nj.get('name') or ''}"
                    steps_blob = json.dumps(nj.get("steps") or [], ensure_ascii=False)
                    is_non_linux_agg = bool(dep_non_linux and re.search(r"\b(?:windows|win32|win64|macos|darwin|osx)\b", jlabel, re.I))
                    is_pure_result_gate = (
                        len(needs_list) >= 2
                        and bool(re.search(r"needs\.[A-Za-z0-9_-]+\.result", steps_blob))
                        and not re.search(r"\b(?:pytest|cargo|go test|npm |pnpm |yarn |gradle|mvn|phpunit|ctest|unittest)\b", steps_blob, re.I)
                    )
                    is_orphaned_artifact_consumer = bool(
                        "download-artifact" in steps_blob
                        and re.search(r"(?:assemble|pack|package|bundle|dist|wheel|binary|binaries|artifact)", jlabel, re.I)
                    )
                    if is_non_linux_agg or is_pure_result_gate or is_orphaned_artifact_consumer:
                        new_jobs.pop(jid, None)
                        dropped_any_jids.add(jid)
                        changed_drop = True
                        for je in wf_entry["jobs"]:
                            if je.get("job_id") == jid:
                                je["status"] = "dropped"
                                je["notes"].append(f"R2/scope: aggregator/artifact-consumer depending on dropped/skipped job(s) {dep_dropped}")

        kept_ids = set(new_jobs.keys())
        for jid, nj in new_jobs.items():
            dropped_deps: list[str] = []
            needs = nj.get("needs")
            if isinstance(needs, str) and needs not in kept_ids:
                dropped_deps.append(needs)
                del nj["needs"]
            elif isinstance(needs, list):
                dropped_deps.extend(n for n in needs if n not in kept_ids)
                filtered = [n for n in needs if n in kept_ids]
                if filtered:
                    nj["needs"] = filtered
                else:
                    del nj["needs"]
            if dropped_deps and isinstance(nj.get("if"), str):
                expr = nj["if"]
                for dep in dropped_deps:
                    dep_re = re.escape(str(dep))
                    expr = re.sub(
                        rf"needs\.{dep_re}\.result\s*==\s*['\"]success['\"]",
                        "true",
                        expr,
                    )
                    expr = re.sub(
                        rf"needs\.{dep_re}\.result\s*!=\s*['\"]failure['\"]",
                        "true",
                        expr,
                    )
                if any(f"needs.{dep}." in expr or f"needs['{dep}']" in expr for dep in dropped_deps):
                    del nj["if"]
                else:
                    nj["if"] = expr

        if not new_jobs:
            wf_entry["status"] = "dropped"
            wf_entry["reason"] = "All jobs filtered out by R2/R3"
        else:
            new_doc["jobs"] = new_jobs
            (out_wf_dir / wf_name).write_text(_yaml_dump(new_doc), encoding="utf-8")
            # Normalize any local reusable workflows (`uses: ./.github/workflows/foo.yml`) referenced by kept jobs
            for nj in new_jobs.values():
                j_uses = nj.get("uses")
                if isinstance(j_uses, str) and j_uses.startswith("./.github/workflows/"):
                    called_rel = j_uses.removeprefix("./")
                    called_src = repo_dir / called_rel
                    if called_src.is_file():
                        cdoc = _yaml_load(called_src.read_text(encoding="utf-8", errors="replace"))
                        cjobs = cdoc.get("jobs")
                        if isinstance(cjobs, dict) and cjobs:
                            for cjid, cj in list(cjobs.items()):
                                if not isinstance(cj, dict) or _is_non_linux_runner(cj.get("runs-on")):
                                    cjobs.pop(cjid, None)
                                    continue
                                cj["runs-on"] = runner_label
                                if isinstance(cj.get("steps"), list):
                                    cnotes: list[str] = []
                                    cj["steps"] = _normalize_steps(
                                        cj["steps"],
                                        action_mirror_mode=action_mirror_mode,
                                        forgejo_mirror_base=forgejo_mirror_base,
                                        use_prebaked_toolchains=use_prebaked_toolchains,
                                        discovered_actions=discovered_actions,
                                        rule_notes=cnotes,
                                        online_record_mode=online_record_mode,
                                        has_artifact_consumer=any_download_artifact,
                                    )
                            if cjobs and normalize_local_actions_in_place:
                                called_src.write_text(_yaml_dump(cdoc), encoding="utf-8")

        report["workflows"].append(wf_entry)

    local_actions_dir = repo_dir / ".github" / "actions"
    if (normalize_local_actions_in_place or local_actions_out_dir is not None) and local_actions_dir.exists():
        if local_actions_out_dir is not None:
            if local_actions_out_dir.exists():
                shutil.rmtree(local_actions_out_dir)
            shutil.copytree(local_actions_dir, local_actions_out_dir, symlinks=True)

        def _collect_local_uses(steps_list: Any) -> set[Path]:
            refs: set[Path] = set()
            if not isinstance(steps_list, list):
                return refs
            for st in steps_list:
                if not isinstance(st, dict):
                    continue
                u = st.get("uses")
                if isinstance(u, str) and (u.startswith("./") or u.startswith("$/")):
                    rel = u[2:].split("@", 1)[0].strip("/")
                    if rel:
                        refs.add((repo_dir / rel).resolve())
            return refs

        referenced_local_dirs: set[Path] = set()
        for out_wf in sorted(out_wf_dir.glob("*.yml")) + sorted(out_wf_dir.glob("*.yaml")):
            wdoc = _yaml_load(out_wf.read_text(encoding="utf-8", errors="replace"))
            jobs_map_out = wdoc.get("jobs") if isinstance(wdoc, dict) else None
            if isinstance(jobs_map_out, dict):
                for jv in jobs_map_out.values():
                    if isinstance(jv, dict):
                        referenced_local_dirs |= _collect_local_uses(jv.get("steps"))

        expanded_refs = True
        while expanded_refs:
            expanded_refs = False
            for d in list(referenced_local_dirs):
                for fname in ("action.yml", "action.yaml"):
                    af = d / fname
                    if af.exists():
                        adoc_r = _yaml_load(af.read_text(encoding="utf-8", errors="replace"))
                        runs_r = adoc_r.get("runs") if isinstance(adoc_r, dict) else None
                        if isinstance(runs_r, dict):
                            sub = _collect_local_uses(runs_r.get("steps"))
                            if not sub.issubset(referenced_local_dirs):
                                referenced_local_dirs |= sub
                                expanded_refs = True

        for act_file in sorted(list(local_actions_dir.rglob("action.yml")) + list(local_actions_dir.rglob("action.yaml"))):
            if act_file.parent.resolve() not in referenced_local_dirs:
                continue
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
                    has_artifact_consumer=any_download_artifact,
                    is_composite_action=True,
                )
                for _st in runs["steps"]:
                    if isinstance(_st, dict) and "run" in _st and not _st.get("shell"):
                        _st["shell"] = "bash"
                if anotes:
                    rel_act = act_file.relative_to(local_actions_dir)
                    dumped_act = _yaml_dump(adoc)
                    if normalize_local_actions_in_place:
                        act_file.write_text(dumped_act, encoding="utf-8")
                    if local_actions_out_dir is not None:
                        dst_act = local_actions_out_dir / rel_act
                        dst_act.parent.mkdir(parents=True, exist_ok=True)
                        dst_act.write_text(dumped_act, encoding="utf-8")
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
