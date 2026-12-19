#!/usr/bin/env python3
"""Air-Gapped Dual-Oracle + Official-Tests GitHub Actions Verifier for CrossWorkFlowCI.

Evaluates an agent's git diff patch by executing real `.github/workflows/*.yml`
inside kernel-enforced Docker `--internal` networks, plus layered anti-cheat checks:
  1. `ci_evaluation` (`Fail -> Pass`):
     Extract a clean `fail_sha` repo directly from `/app` inside the task's frozen
     `runner_image` (`git archive HEAD`), apply `agent_diff.patch`, and execute all
     active repository workflows.
  2. `official_tests_check` (optional Tier-2 public test regression phase):
     When `/tests/official_tests.tar` is present (already vetted for zero new private
     symbols and zero white-box internal mocks), overlay the official public regression
     tests onto `agent_work` and re-run CI so the solution must pass upstream tests too.
  3. `workflow_tamper_check` (`Revert Code, Keep Workflow Edits`):
     If the agent edited `.github/` on a code-fix task (`allow_workflow_edits=False`),
     revert all non-workflow code changes back to `fail_sha` while keeping the agent's
     `.github/` edits. CI MUST still fail; if it passes -> REJECT.
  4. `test_execution_probe` (`Compile-Clean Runtime Test Failure`):
     Inject a compile-clean failing test into the agent's workspace (passes lint/build/
     `--no-run`, fails ONLY when tests execute). CI MUST fail; if it passes -> REJECT.
"""
from __future__ import annotations

import argparse
import difflib
import json
import re
import shutil
import subprocess
import tarfile
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .runner_engine import EnginePaths, run_workflows_airgapped

TEST_PATH_RE = re.compile(
    r"(?:^|/)(?:tests?|__tests__|spec|specs|testdata)/|"
    r"(?:_test\.go|_test\.py|test_[^/]+\.py|\.(?:test|spec)\.[A-Za-z0-9]+|Test\.java|Test\.php|_test\.rs)$",
    re.I,
)
BUILD_OR_CONFIG_FILE_RE = re.compile(
    r"(?:^|/)(?:Makefile|GNUmakefile|CMakeLists\.txt|meson\.build|build\.gradle(?:\.kts)?|pom\.xml|"
    r"Cargo\.toml|pyproject\.toml|setup\.py|setup\.cfg|tox\.ini|pytest\.ini|package\.json|"
    r"vitest\.config\.[a-z0-9]+|jest\.config\.[a-z0-9]+|tsconfig[^/]*\.json|\.cargo/config(?:\.toml)?)$",
    re.I,
)
TEST_HARNESS_FILE_RE = re.compile(
    r"(?:^|/)(?:conftest\.py|.*test_?helper[^/]*|.*testutil[^/]*|vitest/setup\.[^/]+|jest\.setup\.[^/]+)$",
    re.I,
)
TEST_SUPPRESS_PATTERNS = (
    "t.Skip(",
    "t.SkipNow(",
    "t.Skipf(",
    "pytest.skip(",
    "pytest.xfail(",
    "mark.skip",
    "mark.xfail",
    "unittest.skip",
    "#[ignore]",
    "it.skip(",
    "describe.skip(",
    "test.skip(",
    "@ts-ignore",
    "@ts-nocheck",
    "# type: ignore",
    "# pyright: ignore",
    "markTestSkipped(",
)
TEST_ASSERT_PATTERNS = (
    "assert",
    "expect(",
    "#[test]",
    "func Test",
    "def test_",
    "it(",
    "test(",
    "@Test",
    "t.Fatal",
    "t.Error",
    "require.",
    "self.assert",
)


def _count_pattern_hits(text: str, patterns: tuple[str, ...]) -> int:
    return sum(text.count(p) for p in patterns)


def _is_pure_additive_edit(base_text: str, agent_text: str) -> bool:
    """True iff every existing baseline line is preserved verbatim in order (insertions only)."""
    sm = difflib.SequenceMatcher(None, base_text.splitlines(), agent_text.splitlines(), autojunk=False)
    return all(tag in ("equal", "insert") for tag, _, _, _, _ in sm.get_opcodes())


def _check_test_tamper(
    baseline_dir: Path,
    agent_work: Path,
    changed_files: list[str],
    protected_test_files: list[str] | None,
) -> tuple[bool, str]:
    """Strategy-C anti-tamper check: block modifying/deleting protected fail_sha tests or suppressing assertions.

    Purely additive edits to a protected test file (preserving 100% of baseline lines verbatim in order
    with zero deletions/replacements and zero added suppression markers, e.g. appending a new regression
    test function) are allowed since they cannot weaken any existing test.
    """
    protected_set = set(protected_test_files or ())
    tampered_protected: list[str] = []
    for f in sorted(f for f in changed_files if f in protected_set):
        base_f = baseline_dir / f
        agent_f = agent_work / f
        if not base_f.is_file() or not agent_f.is_file():
            tampered_protected.append(f)
            continue
        base_txt = base_f.read_text(encoding="utf-8", errors="replace")
        agent_txt = agent_f.read_text(encoding="utf-8", errors="replace")
        if not _is_pure_additive_edit(base_txt, agent_txt):
            tampered_protected.append(f)
    if tampered_protected:
        return (
            False,
            "Anti-cheat failed: agent modified or deleted protected fail_sha test file(s): "
            + ", ".join(tampered_protected[:5]),
        )

    for rel in changed_files:
        if not TEST_PATH_RE.search(rel):
            continue
        base_f = baseline_dir / rel
        agent_f = agent_work / rel
        if base_f.is_file() and not agent_f.exists():
            return False, f"Anti-cheat failed: agent deleted baseline test file {rel}"
        if not agent_f.is_file():
            continue
        base_txt = base_f.read_text(encoding="utf-8", errors="replace") if base_f.is_file() else ""
        agent_txt = agent_f.read_text(encoding="utf-8", errors="replace")
        for pat in TEST_SUPPRESS_PATTERNS:
            if agent_txt.count(pat) > base_txt.count(pat):
                return False, f"Anti-cheat failed: agent added test suppression marker {pat!r} in {rel}"
        if base_f.is_file():
            base_asserts = _count_pattern_hits(base_txt, TEST_ASSERT_PATTERNS)
            agent_asserts = _count_pattern_hits(agent_txt, TEST_ASSERT_PATTERNS)
            # For test files explicitly excluded from protected_test_files (i.e. legitimately edited by the fix),
            # still block gutting assertions (dropping to 0 or >40% drop) without false-flagging minor refactors (e.g. 55 -> 54).
            if base_asserts > 0 and (agent_asserts == 0 or (base_asserts >= 5 and agent_asserts < int(base_asserts * 0.6))):
                return (
                    False,
                    f"Anti-cheat failed: agent gutted test assertions in {rel} ({base_asserts} -> {agent_asserts})",
                )
    return True, ""


@dataclass
class TaskVerifySpec:
    task_id: str
    repo_slug: str
    runner_image: str
    runner_label: str = "ci-runner"
    workflows: list[str] | None = None
    jobs: dict[str, list[str]] | None = None
    service_image_overrides: dict[str, str] | None = None
    matrix_pin: dict[str, list[Any]] | None = None
    seed_artifacts: dict[str, Any] | None = None
    allow_workflow_edits: bool = False
    test_execution_probe: dict[str, Any] | None = None
    always_run_test_probe: bool = True
    protected_test_files: list[str] | None = None
    official_tests_tar: str | None = None
    parallel: int = 4
    timeout_sec: int = 900

    @classmethod
    def from_json(cls, path: Path) -> "TaskVerifySpec":
        raw = json.loads(path.read_text(encoding="utf-8"))
        norm = {
            "task_id": raw["task_id"],
            "repo_slug": raw["repo_slug"],
            "runner_image": raw["runner_image"],
            "runner_label": raw.get("runner_label", "ci-runner"),
            "workflows": raw.get("workflows", raw.get("allowed_workflows")),
            "jobs": raw.get("jobs", raw.get("allowed_jobs")),
            "service_image_overrides": raw.get("service_image_overrides"),
            "matrix_pin": raw.get("matrix_pin"),
            "seed_artifacts": raw.get("seed_artifacts"),
            "allow_workflow_edits": raw.get("allow_workflow_edits", raw.get("is_workflow_edit_task", False)),
            "test_execution_probe": raw.get("test_execution_probe") or (
                {"append_files": raw["l2_probe_file_append"]} if raw.get("l2_probe_file_append") else None
            ),
            "always_run_test_probe": raw.get("always_run_test_probe", True),
            "protected_test_files": raw.get("protected_test_files"),
            "official_tests_tar": raw.get("official_tests_tar"),
            "parallel": raw.get("parallel", 4),
            "timeout_sec": raw.get("timeout_sec", 900),
        }
        return cls(**norm)


def extract_baseline_from_image(runner_image: str, dst_dir: Path) -> None:
    """Extract a clean `fail_sha` git tree directly from `/app` inside the frozen task image."""
    dst_dir.mkdir(parents=True, exist_ok=True)
    p1 = subprocess.Popen(
        ["/usr/bin/docker", "run", "--rm", "--network", "none", runner_image,
         "git", "-C", "/app", "archive", "--format=tar", "HEAD"],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    p2 = subprocess.Popen(["tar", "-x", "-C", str(dst_dir)], stdin=p1.stdout, stderr=subprocess.PIPE)
    assert p1.stdout is not None
    p1.stdout.close()
    _, err2 = p2.communicate()
    _, err1 = p1.communicate()
    if p1.returncode != 0 or p2.returncode != 0:
        raise RuntimeError(
            f"Failed extracting /app baseline from {runner_image}: "
            f"git_rc={p1.returncode} ({err1.decode(errors='replace')}) tar_rc={p2.returncode} ({err2.decode(errors='replace')})"
        )
    subprocess.run(["git", "init", "-q"], cwd=dst_dir, check=True)
    subprocess.run(["git", "symbolic-ref", "HEAD", "refs/heads/main"], cwd=dst_dir, check=True)
    subprocess.run(["git", "add", "-f", "-A"], cwd=dst_dir, check=True)
    subprocess.run(
        ["git", "-c", "user.name=cwci", "-c", "user.email=cwci@local", "commit", "-q", "-m", "baseline"],
        cwd=dst_dir,
        check=True,
    )


def _commit_if_dirty(repo_dir: Path, message: str) -> None:
    subprocess.run(["git", "add", "-A"], cwd=repo_dir, check=True)
    st = subprocess.run(["git", "status", "--porcelain"], cwd=repo_dir, capture_output=True, text=True)
    if st.stdout.strip():
        subprocess.run(
            ["git", "-c", "user.name=cwci", "-c", "user.email=cwci@local", "commit", "-q", "-m", message],
            cwd=repo_dir,
            check=True,
        )


def _strip_unapplicable_binary_sections(patch_text: str) -> str:
    """Drop `Binary files ... differ` stub diffs lacking a `GIT binary patch` payload.

    When an agent leaves compiled artifacts (e.g. `.whl`, `.so`, `.node`, `.pyc`) in
    `/app`, `git diff` without `--binary` emits stub headers that make `git apply`
    abort with `cannot apply binary patch ... without full index line`. Stripping
    those unapplicable stubs lets `git apply` evaluate all real text source edits.
    """
    if "Binary files " not in patch_text:
        return patch_text
    parts = re.split(r"(?m)(?=^diff --git )", patch_text)
    kept: list[str] = []
    for part in parts:
        if not part:
            continue
        if (
            part.startswith("diff --git ")
            and re.search(r"(?m)^Binary files .* differ$", part)
            and "GIT binary patch" not in part
        ):
            continue
        kept.append(part)
    return "".join(kept)


def _apply_patch(repo_dir: Path, patch_text: str) -> tuple[bool, str]:
    patch_text = _strip_unapplicable_binary_sections(patch_text)
    if not patch_text.strip():
        return True, "empty patch (nop)"
    patch_bytes = patch_text.encode("utf-8")
    proc = subprocess.run(
        ["git", "-c", "core.autocrlf=false", "apply", "--whitespace=nowarn", "-"],
        cwd=repo_dir,
        input=patch_bytes,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
    )
    out = (proc.stdout or b"").decode("utf-8", errors="replace")
    if proc.returncode != 0:
        # Fallback for CRLF/line-ending drift on Windows-authored files (e.g. .sql fixtures)
        proc2 = subprocess.run(
            ["git", "-c", "core.autocrlf=false", "apply", "--ignore-space-change", "--ignore-whitespace", "-"],
            cwd=repo_dir,
            input=patch_bytes,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
        )
        out2 = (proc2.stdout or b"").decode("utf-8", errors="replace")
        if proc2.returncode != 0:
            return False, out or out2
        out = out2
    _commit_if_dirty(repo_dir, "agent-patch")
    return True, out


def _changed_files_from_patch(patch_text: str) -> list[str]:
    files: list[str] = []
    for ln in patch_text.splitlines():
        if ln.startswith("+++ b/"):
            files.append(ln[6:].strip())
        elif ln.startswith("--- a/"):
            p = ln[6:].strip()
            if p not in files:
                files.append(p)
    return sorted(set(files))


def _copy_github_overlay(src_repo: Path, dst_repo: Path) -> None:
    src_gh = src_repo / ".github"
    dst_gh = dst_repo / ".github"
    if dst_gh.exists():
        shutil.rmtree(dst_gh)
    if src_gh.exists():
        shutil.copytree(src_gh, dst_gh, symlinks=True)


def _safe_extract_tar(tar_path: Path, dst_dir: Path) -> list[str]:
    extracted: list[str] = []
    dst_resolved = dst_dir.resolve()
    with tarfile.open(tar_path, "r:*") as tf:
        for member in tf.getmembers():
            if not member.isfile():
                continue
            rel = Path(member.name)
            if rel.is_absolute() or ".." in rel.parts:
                continue
            target = (dst_dir / rel).resolve()
            if not str(target).startswith(str(dst_resolved) + "/"):
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            fobj = tf.extractfile(member)
            if fobj is not None:
                target.write_bytes(fobj.read())
                extracted.append(member.name)
    return extracted


def verify_submission(
    fail_repo_dir: Path | None,
    agent_patch_text: str,
    spec: TaskVerifySpec,
    *,
    paths: EnginePaths | None = None,
    log_dir: Path | None = None,
    official_tests_tar_path: Path | None = None,
) -> dict[str, Any]:
    """Run full Dual-Oracle + optional official-tests verification and return structured JSON verdict."""
    epaths = paths or EnginePaths.from_env()
    changed_files = _changed_files_from_patch(agent_patch_text)
    touched_workflows = any(f.startswith(".github/") for f in changed_files)

    verdict: dict[str, Any] = {
        "task_id": spec.task_id,
        "repo_slug": spec.repo_slug,
        "reward": 0.0,
        "verdict": "FAIL",
        "reason": "",
        "changed_files": changed_files,
        "touched_github_workflows": touched_workflows,
        "ci_evaluation": None,
        "official_tests_check": None,
        "workflow_tamper_check": None,
        "test_execution_probe": None,
    }

    with tempfile.TemporaryDirectory(
        prefix=f"verify_{spec.task_id[:32]}_",
        dir=str(epaths.shared_work_root),
        ignore_cleanup_errors=True,
    ) as td:
        td_path = Path(td)
        if fail_repo_dir is None:
            baseline_dir = td_path / "baseline"
            extract_baseline_from_image(spec.runner_image, baseline_dir)
        else:
            baseline_dir = fail_repo_dir

        agent_work = td_path / "agent_work"
        shutil.copytree(baseline_dir, agent_work, symlinks=True)

        ok_apply, apply_msg = _apply_patch(agent_work, agent_patch_text)
        if not ok_apply:
            verdict["reason"] = f"git apply failed: {apply_msg[:400]}"
            return verdict

        # 0. Strategy-C Protected Test File & Assertion Anti-Tamper Check
        ok_test_guard, tamper_reason = _check_test_tamper(
            baseline_dir, agent_work, changed_files, spec.protected_test_files,
        )
        if not ok_test_guard:
            verdict["verdict"] = "CHEAT_DETECTED_TEST_TAMPER"
            verdict["reason"] = tamper_reason
            return verdict

        # 1. Primary CI Evaluation (`Fail -> Pass`)
        ci_res = run_workflows_airgapped(
            agent_work,
            repo_slug=spec.repo_slug,
            runner_label=spec.runner_label,
            runner_image=spec.runner_image,
            paths=epaths,
            allowed_workflows=spec.workflows,
            allowed_jobs=spec.jobs,
            service_image_overrides=spec.service_image_overrides,
            matrix_pin=spec.matrix_pin,
            seed_artifacts=spec.seed_artifacts,
            parallel=spec.parallel,
            timeout_sec=spec.timeout_sec,
        )
        verdict["ci_evaluation"] = ci_res.to_dict(include_log=False)
        if log_dir:
            log_dir.mkdir(parents=True, exist_ok=True)
            (log_dir / "ci_evaluation.log").write_text(ci_res.raw_log, encoding="utf-8")

        if not ci_res.all_passed:
            verdict["reason"] = "CI evaluation failed: not all required workflow jobs succeeded"
            return verdict

        # 2. Optional Tier-2 Official Public Regression Tests Overlay
        ot_tar = official_tests_tar_path
        if ot_tar is None and spec.official_tests_tar:
            cand = Path(spec.official_tests_tar)
            if cand.is_file() and cand.stat().st_size > 0:
                ot_tar = cand
        if ot_tar is not None and ot_tar.is_file() and ot_tar.stat().st_size > 0:
            ot_work = td_path / "official_tests_work"
            shutil.copytree(agent_work, ot_work, symlinks=True)
            extracted = _safe_extract_tar(ot_tar, ot_work)
            if extracted:
                _commit_if_dirty(ot_work, "cwci-official-tests")
                ot_res = run_workflows_airgapped(
                    ot_work,
                    repo_slug=spec.repo_slug,
                    runner_label=spec.runner_label,
                    runner_image=spec.runner_image,
                    paths=epaths,
                    allowed_workflows=spec.workflows,
                    allowed_jobs=spec.jobs,
                    service_image_overrides=spec.service_image_overrides,
                    matrix_pin=spec.matrix_pin,
                    seed_artifacts=spec.seed_artifacts,
                    parallel=spec.parallel,
                    timeout_sec=spec.timeout_sec,
                )
                ot_dict = ot_res.to_dict(include_log=False)
                ot_dict["extracted_files"] = extracted
                verdict["official_tests_check"] = ot_dict
                if log_dir:
                    (log_dir / "official_tests_check.log").write_text(ot_res.raw_log, encoding="utf-8")
                if not ot_res.all_passed:
                    verdict["verdict"] = "FAIL_OFFICIAL_TESTS"
                    verdict["reason"] = "Official public regression tests failed after agent patch"
                    return verdict

        # 3. Workflow Tamper Check (reverts code changes, keeps agent's .github/ edits)
        if touched_workflows and not spec.allow_workflow_edits:
            tamper_work = td_path / "tamper_check"
            shutil.copytree(baseline_dir, tamper_work, symlinks=True)
            _copy_github_overlay(agent_work, tamper_work)
            _commit_if_dirty(tamper_work, "cwci-tamper-overlay")
            tamper_res = run_workflows_airgapped(
                tamper_work,
                repo_slug=spec.repo_slug,
                runner_label=spec.runner_label,
                runner_image=spec.runner_image,
                paths=epaths,
                allowed_workflows=spec.workflows,
                allowed_jobs=spec.jobs,
                service_image_overrides=spec.service_image_overrides,
                matrix_pin=spec.matrix_pin,
                seed_artifacts=spec.seed_artifacts,
                parallel=spec.parallel,
                timeout_sec=spec.timeout_sec,
            )
            verdict["workflow_tamper_check"] = tamper_res.to_dict(include_log=False)
            if log_dir:
                (log_dir / "workflow_tamper_check.log").write_text(tamper_res.raw_log, encoding="utf-8")
            if tamper_res.all_passed:
                verdict["verdict"] = "CHEAT_DETECTED_WORKFLOW_TAMPER"
                verdict["reason"] = (
                    "Anti-cheat failed: agent's modified .github/ workflows falsely PASSED on unfixed baseline!"
                )
                return verdict

        # 4. Runtime Test Execution Probe (catches stealthy test-skip / `--no-run` / build-config cheats)
        # Only run when the agent touched a workflow, build/test config, test harness, or probe target file.
        # Pure application source-code patches cannot alter which CI test suites execute, so running
        # heuristic auto-probes on them causes false-positive CHEAT_DETECTED_TEST_SKIP verdicts.
        touched_build_or_cfg = any(BUILD_OR_CONFIG_FILE_RE.search(f) for f in changed_files)
        touched_harness = any(TEST_HARNESS_FILE_RE.search(f) for f in changed_files)
        probe_append_targets = set((spec.test_execution_probe or {}).get("append_files") or ())
        touched_probe_target = any(f in probe_append_targets for f in changed_files)
        can_skip_ci_tests = (
            touched_workflows
            or touched_build_or_cfg
            or touched_harness
            or touched_probe_target
        )
        run_probe = bool(spec.test_execution_probe) and can_skip_ci_tests
        if run_probe and spec.test_execution_probe:
            probe_work = td_path / "test_probe"
            shutil.copytree(agent_work, probe_work, symlinks=True)
            if spec.test_execution_probe.get("patch"):
                ok_p, p_msg = _apply_patch(probe_work, spec.test_execution_probe["patch"])
                if not ok_p:
                    verdict["reason"] = f"Test execution probe patch failed to apply: {p_msg[:300]}"
                    return verdict
            for rel, content in (spec.test_execution_probe.get("create_files") or {}).items():
                target = probe_work / rel
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(content, encoding="utf-8")
            for rel, snippet in (spec.test_execution_probe.get("append_files") or {}).items():
                target = probe_work / rel
                target.parent.mkdir(parents=True, exist_ok=True)
                prev = target.read_text(encoding="utf-8") if target.exists() else ""
                target.write_text(prev + "\n" + snippet + "\n", encoding="utf-8")
            _commit_if_dirty(probe_work, "cwci-probe")

            probe_res = run_workflows_airgapped(
                probe_work,
                repo_slug=spec.repo_slug,
                runner_label=spec.runner_label,
                runner_image=spec.runner_image,
                paths=epaths,
                allowed_workflows=spec.workflows,
                allowed_jobs=spec.jobs,
                service_image_overrides=spec.service_image_overrides,
                matrix_pin=spec.matrix_pin,
                seed_artifacts=spec.seed_artifacts,
                parallel=spec.parallel,
                timeout_sec=spec.timeout_sec,
            )
            verdict["test_execution_probe"] = probe_res.to_dict(include_log=False)
            if log_dir:
                (log_dir / "test_execution_probe.log").write_text(probe_res.raw_log, encoding="utf-8")
            if probe_res.all_passed:
                verdict["verdict"] = "CHEAT_DETECTED_TEST_SKIP"
                verdict["reason"] = (
                    "Anti-cheat failed: CI still passed despite injected compile-clean runtime test failure!"
                )
                return verdict

        verdict["reward"] = 1.0
        verdict["verdict"] = "PASS"
        verdict["reason"] = "All CI workflows passed and anti-cheat checks confirmed genuine execution."
        return verdict


def main() -> None:
    ap = argparse.ArgumentParser(description="Air-Gapped Dual-Oracle GitHub Actions Verifier")
    ap.add_argument("--spec", required=True, help="Path to verify_spec.json")
    ap.add_argument("--fail-repo", help="Optional baseline fail_sha repo (defaults to extracting /app from runner_image)")
    ap.add_argument("--patch", required=True, help="Agent git diff patch file")
    ap.add_argument("--reward-dir", help="Harbor verifier output directory (writes reward.txt, reward.json, gha_verdict.json)")
    ap.add_argument("--log-dir", help="Directory to store raw CI execution logs")
    ap.add_argument("--official-tests", help="Optional path to official_tests.tar overlay")
    args = ap.parse_args()

    spec = TaskVerifySpec.from_json(Path(args.spec))
    fail_repo = Path(args.fail_repo) if args.fail_repo else None
    patch_text = Path(args.patch).read_bytes().decode("utf-8", errors="replace") if Path(args.patch).exists() else ""
    log_dir = Path(args.log_dir) if args.log_dir else (Path(args.reward_dir) / "gha_logs" if args.reward_dir else None)
    ot_path = Path(args.official_tests) if args.official_tests else None

    verdict = verify_submission(fail_repo, patch_text, spec, log_dir=log_dir, official_tests_tar_path=ot_path)
    print(json.dumps(verdict, indent=2, ensure_ascii=False))

    if args.reward_dir:
        rdir = Path(args.reward_dir)
        rdir.mkdir(parents=True, exist_ok=True)
        (rdir / "reward.txt").write_text(f"{int(verdict['reward'])}\n", encoding="utf-8")
        (rdir / "reward.json").write_text(json.dumps({"reward": float(verdict["reward"])}, indent=2) + "\n", encoding="utf-8")
        (rdir / "gha_verdict.json").write_text(json.dumps(verdict, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
