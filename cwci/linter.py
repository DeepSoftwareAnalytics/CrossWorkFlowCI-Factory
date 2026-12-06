"""Post-packaging static compliance, zero-spoiler, secret-hygiene, and anti-cheat linter for Harbor 1.4 tasks."""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import shlex
import tomllib
from typing import Any

from cwci import core


SECRET_OR_LOCAL_RE = re.compile(
    r"(?:(?<![A-Za-z0-9._/-])(?:/home/[A-Za-z0-9._-]+/|/mnt/sda/home/|/data00/home/|/Users/(?!(?:Api|Admin|Auth|App|Public|Shared|Test|Tests)\b)[a-z][a-z0-9._-]*/)|"
    r"ghp_[A-Za-z0-9]{20,}|gho_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|"
    r"sk-[A-Za-z0-9]{24,}|ANTHROPIC_AUTH_TOKEN\s*=\s*\S+|AWS_SECRET_ACCESS_KEY\s*=\s*\S+)"
)

GENERIC_FILENAMES = {
    "Cargo.toml", "Cargo.lock", "package.json", "package-lock.json", "pnpm-lock.yaml",
    "tsconfig.json", "Makefile", "Dockerfile", "docker-compose.yml", "docker-compose.yaml",
    "go.mod", "go.sum", "pyproject.toml", "setup.py", "setup.cfg", "README.md", "pom.xml",
    "build.gradle", "build.gradle.kts", "CMakeLists.txt",
}


def extract_patch_filenames(patch_text: str) -> list[str]:
    files: list[str] = []
    for ln in patch_text.splitlines():
        if ln.startswith("diff --git a/"):
            rhs = ln.partition(" b/")[2].strip()
            if rhs:
                files.append(rhs)
    return list(dict.fromkeys(files))


def _dockerfile_local_sources(dockerfile_path: Path) -> list[str]:
    """Return local build-context source paths referenced by ADD/COPY instructions in a Dockerfile."""
    sources: list[str] = []
    if not dockerfile_path.is_file():
        return sources
    raw_lines = dockerfile_path.read_text(encoding="utf-8", errors="replace").splitlines()
    joined: list[str] = []
    buf = ""
    for ln in raw_lines:
        stripped = ln.strip()
        if not stripped or stripped.startswith("#"):
            if buf:
                joined.append(buf)
                buf = ""
            continue
        if stripped.endswith("\\"):
            buf += stripped[:-1] + " "
        else:
            joined.append(buf + stripped)
            buf = ""
    if buf:
        joined.append(buf)
    for stmt in joined:
        m = re.match(r"^(ADD|COPY)\s+(.+)$", stmt, re.I)
        if not m:
            continue
        rest = m.group(2).strip()
        if rest.startswith("["):
            try:
                toks = json.loads(rest)
                if isinstance(toks, list) and len(toks) >= 2:
                    args = [str(t) for t in toks[:-1]]
                else:
                    continue
            except Exception:
                continue
            flags = []
        else:
            try:
                parts = shlex.split(rest)
            except ValueError:
                parts = rest.split()
            flags = [p for p in parts if p.startswith("--")]
            pos = [p for p in parts if not p.startswith("--")]
            if len(pos) < 2:
                continue
            args = pos[:-1]
        if any(f.startswith("--from=") for f in flags):
            continue
        for src in args:
            if src.startswith(("http://", "https://")):
                continue
            sources.append(src)
    return sources


def _lint_behavioral_requirements_block(instr_txt: str) -> list[str]:
    """Validate any ## Behavioral Requirements block in instruction.md against the Tier-3 zero-spoiler rule."""
    m = re.search(r"^##\s+Behavioral Requirements\s*\n(.*?)(?=^##\s+|\Z)", instr_txt, re.M | re.S)
    if not m:
        return []
    reqs: list[str] = []
    idents: list[str] = []
    for ln in m.group(1).splitlines():
        s = ln.strip()
        if not s:
            continue
        s = re.sub(r"^[-*]\s+", "", s).strip()
        m_id = re.fullmatch(r"Expected exported identifier:\s*`([^`]+)`", s)
        if m_id:
            idents.append(m_id.group(1).strip())
        else:
            reqs.append(s)
    return core.validate_behavioral_requirements(reqs, idents)


def lint_task(task_dir: Path) -> tuple[list[str], list[str]]:
    """Lint one Harbor 1.4 task directory. Returns (errors, warnings)."""
    errors: list[str] = []
    warnings: list[str] = []
    task_dir = Path(task_dir)

    required = [
        "task.toml",
        "instruction.md",
        "environment/Dockerfile",
        "solution/solve.sh",
        "tests/test.sh",
    ]
    for rel in required:
        if not (task_dir / rel).is_file():
            errors.append(f"Missing required file: {rel}")

    patch_path = task_dir / "solution/reference.patch"
    if not patch_path.is_file():
        patch_path = task_dir / "solution/fix.patch"
    if not patch_path.is_file():
        errors.append("Missing solution patch (solution/reference.patch or solution/fix.patch)")

    for exe_rel in ("solution/solve.sh", "tests/test.sh"):
        p = task_dir / exe_rel
        if p.is_file() and not os.access(p, os.X_OK):
            errors.append(f"Script not executable (+x): {exe_rel}")

    # No raw git history directories leaked into task packaging
    for leak in (".git", "environment/.git", "solution/.git", "tests/.git"):
        if (task_dir / leak).exists():
            errors.append(f"Git metadata leaked into task package: {leak}")

    # 1. Validate task.toml schema & offline network isolation
    toml_path = task_dir / "task.toml"
    pass_sha = ""
    if toml_path.is_file():
        try:
            cfg = tomllib.loads(toml_path.read_text(encoding="utf-8"))
        except Exception as exc:
            errors.append(f"Invalid TOML in task.toml: {exc}")
            cfg = {}
        if cfg.get("schema_version") != "1.4":
            errors.append(f"schema_version must be '1.4', got {cfg.get('schema_version')!r}")
        env_cfg = cfg.get("environment") or {}
        ver_cfg = cfg.get("verifier") or {}
        agent_cfg = cfg.get("agent") or {}
        if env_cfg.get("network_mode") != "no-network" and ver_cfg.get("network_mode") != "no-network":
            errors.append(
                "Offline isolation missing: neither [environment].network_mode nor [verifier].network_mode is 'no-network'"
            )
        if agent_cfg.get("network_mode") == "allowlist" and not agent_cfg.get("allowed_hosts"):
            errors.append("[agent].network_mode='allowlist' requires non-empty allowed_hosts")
        meta = cfg.get("metadata") or {}
        pass_sha = str(meta.get("pass_sha") or "")

    # Extract right/pass SHA from stage2-checklist.json if present
    checklist_path = task_dir / "stage2-checklist.json"
    if checklist_path.is_file() and not pass_sha:
        try:
            ck = json.loads(checklist_path.read_text(encoding="utf-8"))
            pair_str = str(ck.get("pair") or "")
            if ".." in pair_str:
                pass_sha = pair_str.rsplit("..", 1)[1]
        except Exception:
            pass

    # 2. Historical log presence check
    ci_logs_dir = task_dir / "environment/ci_context/logs"
    has_ci_logs = (ci_logs_dir.is_dir() and any(ci_logs_dir.iterdir())) or (task_dir / "environment/failed_ci.log").is_file()
    if not has_ci_logs:
        warnings.append("No archived historical CI failure logs found under environment/ci_context/logs/ or environment/failed_ci.log")

    # 3. Zero-spoiler audit on instruction.md
    instr_path = task_dir / "instruction.md"
    if instr_path.is_file():
        instr_txt = instr_path.read_text(encoding="utf-8", errors="replace")
        if pass_sha and len(pass_sha) >= 8 and pass_sha[:8] in instr_txt:
            errors.append(f"SPOILER: instruction.md mentions pass/right SHA prefix '{pass_sha[:8]}'")
        if "diff --git a/" in instr_txt or "solution/reference.patch" in instr_txt:
            errors.append("SPOILER: instruction.md leaks raw patch diff or solution path")
        for br_err in _lint_behavioral_requirements_block(instr_txt):
            errors.append(f"SPOILER: {br_err}")
        if patch_path.is_file():
            changed = extract_patch_filenames(patch_path.read_text(encoding="utf-8", errors="replace"))
            for fn in changed:
                base = Path(fn).name
                if len(base) >= 7 and base not in GENERIC_FILENAMES:
                    if fn in instr_txt or base in instr_txt:
                        warnings.append(
                            f"SPOILER_CHECK: instruction.md mentions patched file '{fn}' — verify it is only from raw failure context"
                        )

    # 4. Secret & host-path hygiene scan (exclude raw upstream CI logs)
    scan_files = (
        "task.toml",
        "instruction.md",
        "environment/Dockerfile",
        "environment/docker-compose.yaml",
        "solution/solve.sh",
        "tests/test.sh",
        "tests/Dockerfile",
        "tests/docker-compose.yaml",
        "tests/verify_spec.json",
        "workflow-plan.json",
    )
    for rel in scan_files:
        p = task_dir / rel
        if not p.is_file():
            continue
        txt = p.read_text(encoding="utf-8", errors="replace")
        m = SECRET_OR_LOCAL_RE.search(txt)
        if m:
            errors.append(f"Host path or secret leaked in {rel}: {m.group(0)!r}")

    # 5. Anti-cheat guard, historical-tracked.z, and Dockerfile context self-containment checks
    env_dir = task_dir / "environment"
    dockerfile = env_dir / "Dockerfile"
    for src in _dockerfile_local_sources(dockerfile):
        # Support glob patterns like *.sh or direct file/dir paths
        if any(ch in src for ch in "*?["):
            if not list(env_dir.glob(src)):
                errors.append(f"environment/Dockerfile references missing context glob: {src}")
        elif not (env_dir / src).exists():
            errors.append(f"environment/Dockerfile references missing context path: {src}")

    test_sh = task_dir / "tests/test.sh"
    is_separate_gha = (
        isinstance(cfg if toml_path.is_file() else None, dict)
        and ((cfg.get("verifier") or {}).get("environment_mode") == "separate")
        and (task_dir / "tests/verify_spec.json").is_file()
    )
    if is_separate_gha:
        for req_gha in ("tests/Dockerfile", "tests/docker-compose.yaml", "tests/verify_spec.json"):
            if not (task_dir / req_gha).is_file():
                errors.append(f"Separate-Verifier GHA task missing required file: {req_gha}")
        try:
            vs = json.loads((task_dir / "tests/verify_spec.json").read_text(encoding="utf-8"))
            if not vs.get("runner_image") or not vs.get("workflows"):
                errors.append("tests/verify_spec.json missing required 'runner_image' or 'workflows'")
            if not vs.get("test_execution_probe"):
                warnings.append("tests/verify_spec.json lacks runtime test_execution_probe")
            if "protected_test_files" not in vs:
                warnings.append("tests/verify_spec.json lacks protected_test_files anti-tamper guard")
        except Exception as exc:
            errors.append(f"Invalid JSON in tests/verify_spec.json: {exc}")
        if test_sh.is_file():
            t_txt = test_sh.read_text(encoding="utf-8", errors="replace")
            if "cwci.gha_engine.verifier" not in t_txt and "reward.txt" not in t_txt:
                errors.append("Separate-Verifier tests/test.sh must invoke cwci.gha_engine.verifier or emit reward.txt")
        if toml_path.is_file():
            if not (cfg.get("verifier") or {}).get("collect"):
                errors.append("Separate-Verifier task.toml missing [[verifier.collect]]")
            if not cfg.get("artifacts"):
                errors.append("Separate-Verifier task.toml missing top-level artifacts = [...]")
    elif test_sh.is_file():
        t_txt = test_sh.read_text(encoding="utf-8", errors="replace")
        if "reward.txt" not in t_txt:
            errors.append("tests/test.sh does not emit reward.txt")
        if "historical-tracked.z" in t_txt:
            ht_path = task_dir / "tests/historical-tracked.z"
            if not ht_path.is_file() or ht_path.stat().st_size == 0:
                errors.append("tests/test.sh references historical-tracked.z but tests/historical-tracked.z is missing or empty")
        if "anti-tamper.log" not in t_txt and "protected-zone.tar" not in t_txt:
            warnings.append("tests/test.sh lacks anti-tamper protected-zone or assertion guard")
        if "zero-test execution" not in t_txt:
            warnings.append("tests/test.sh lacks zero-test execution probe (vacuous 0-test pass protection)")

    return errors, warnings


def lint_tasks(target: Path, *, strict: bool = False) -> dict[str, Any]:
    """Lint a single task directory or a parent directory of Harbor tasks."""
    target = Path(target)
    if (target / "task.toml").is_file():
        task_dirs = [target]
    elif target.is_dir():
        task_dirs = sorted(p for p in target.iterdir() if p.is_dir() and not p.name.startswith("."))
    else:
        return {"ok": False, "tasks": 0, "failed": 1, "results": {str(target): {"errors": ["Path does not exist"], "warnings": []}}}

    results: dict[str, dict[str, list[str]]] = {}
    failed = 0
    for td in task_dirs:
        errs, warns = lint_task(td)
        results[td.name] = {"errors": errs, "warnings": warns}
        if errs or (strict and warns):
            failed += 1
    return {
        "ok": failed == 0,
        "tasks": len(task_dirs),
        "failed": failed,
        "results": results,
    }
