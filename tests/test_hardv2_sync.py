"""Regression & parity tests for features synced from ci-bench-test Hard v2 (694a9a3..1807404)."""
from __future__ import annotations

import json
import subprocess
import tempfile
import unittest
from pathlib import Path

import yaml

from cwci import eval_auditor, eval_modes
from cwci.gha_engine.normalizer import normalize_repo_workflows
from cwci.gha_engine.runner_engine import EnginePaths, ensure_airgap_docker_shim
from cwci.gha_engine.verifier import _apply_patch, _strip_unapplicable_binary_sections


class TestHardV2Sync(unittest.TestCase):
    def test_verifier_crlf_and_binary_stub_patch(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td) / "repo"
            repo.mkdir()
            (repo / "win.sql").write_bytes(b"SELECT 1;\r\nSELECT 2;\r\n")
            subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
            subprocess.run(["git", "add", "-A"], cwd=repo, check=True)
            subprocess.run(
                ["git", "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "init"],
                cwd=repo,
                check=True,
            )
            crlf_patch = (
                "diff --git a/__pycache__/foo.cpython-312.pyc b/__pycache__/foo.cpython-312.pyc\n"
                "new file mode 100644\n"
                "index 0000000..1111111\n"
                "Binary files /dev/null and b/__pycache__/foo.cpython-312.pyc differ\n"
                "diff --git a/win.sql b/win.sql\n"
                "--- a/win.sql\n"
                "+++ b/win.sql\n"
                "@@ -1,2 +1,2 @@\n"
                " SELECT 1;\r\n"
                "-SELECT 2;\r\n"
                "+SELECT 3;\r\n"
            )
            cleaned = _strip_unapplicable_binary_sections(crlf_patch)
            self.assertNotIn("Binary files", cleaned)
            ok, msg = _apply_patch(repo, crlf_patch)
            self.assertTrue(ok, msg)
            self.assertEqual((repo / "win.sql").read_bytes(), b"SELECT 1;\r\nSELECT 3;\r\n")

    def test_runner_engine_shim_has_init_and_ipv6_all(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tp = Path(td)
            ep = EnginePaths.from_env(root=tp / "rt", shared_work_root=tp / "work")
            ep.shim_dir.mkdir(parents=True, exist_ok=True)
            shim = ensure_airgap_docker_shim(ep)
            txt = shim.read_text(encoding="utf-8")
            self.assertIn("--sysctl net.ipv6.conf.all.disable_ipv6=0", txt)
            self.assertIn("--init", txt)

    def test_normalizer_workflow_call_maturin_golangci_container_and_unreferenced_actions(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td) / "repo"
            (repo / ".github" / "workflows").mkdir(parents=True)
            (repo / ".github" / "actions" / "used-act").mkdir(parents=True)
            (repo / ".github" / "actions" / "unused-act").mkdir(parents=True)

            unused_src = "name: Unused\nruns:\n  using: composite\n  steps:\n    - uses: actions/setup-go@v5\n"
            (repo / ".github" / "actions" / "unused-act" / "action.yml").write_text(unused_src, encoding="utf-8")
            (repo / ".github" / "actions" / "used-act" / "action.yml").write_text(
                "name: Used\ninputs:\n  target:\n    default: all\nruns:\n  using: composite\n  steps:\n"
                "    - uses: actions/setup-python@v5\n"
                "    - run: echo ${{ inputs.target }} ${{ github.action_path }}\n      shell: bash\n",
                encoding="utf-8",
            )
            callee_src = (
                "on:\n  workflow_call:\n    inputs:\n      mode:\n        default: fast\n"
                "env:\n  CALLEE_ENV: ${{ inputs.mode }}\n"
                "jobs:\n"
                "  build:\n"
                "    runs-on: ubuntu-latest\n"
                "    container:\n      image: rust:1.80\n      env:\n        FROM_CONTAINER: '1'\n"
                "    steps:\n"
                "      - uses: actions/checkout@v4\n"
                "      - uses: PyO3/maturin-action@v1\n        with:\n          command: build\n          args: --release\n"
                "      - uses: golangci/golangci-lint-action@v6\n        with:\n          args: --timeout=5m\n"
                "      - uses: ./.github/actions/used-act\n        with:\n          target: unit\n"
                "      - run: echo ${{ github.workspace }} ${{ inputs.mode }}\n"
                "      - uses: codecov/codecov-action@v4\n        with:\n          token: ${{ secrets.CODECOV_TOKEN }}\n"
                "      - continue-on-error: true\n        run: echo ${{ secrets.OPTIONAL_KEY }}\n"
            )
            (repo / ".github" / "workflows" / "_reusable.yml").write_text(callee_src, encoding="utf-8")
            (repo / ".github" / "workflows" / "ci.yml").write_text(
                "name: CI\non: [push]\njobs:\n"
                "  call_build:\n"
                "    uses: ./.github/workflows/_reusable.yml\n"
                "    with:\n      mode: strict\n",
                encoding="utf-8",
            )

            # Inline mode (normalize_local_actions_in_place=False) keeps repo_dir 100% untouched
            out_inline = Path(td) / "out_inline"
            normalize_repo_workflows(
                repo, out_inline, runner_label="ci-runner", normalize_local_actions_in_place=False
            )
            doc = yaml.safe_load((out_inline / "ci.yml").read_text(encoding="utf-8"))
            job = doc["jobs"]["call_build"]
            self.assertEqual(job["runs-on"], "ci-runner")
            self.assertNotIn("container", job)
            self.assertEqual(job["env"]["FROM_CONTAINER"], "1")
            self.assertEqual(job["env"]["CALLEE_ENV"], "strict")
            runs = "\n".join(str(st.get("run") or "") for st in job["steps"])
            self.assertIn("maturin build --release", runs)
            self.assertIn("golangci-lint run --timeout=5m", runs)
            self.assertIn("echo unit ${GITHUB_WORKSPACE}/.github/actions/used-act", runs)
            self.assertIn("echo ${GITHUB_WORKSPACE} strict", runs)
            # Unused action & callee workflow stayed byte-for-byte untouched
            self.assertEqual((repo / ".github" / "actions" / "unused-act" / "action.yml").read_text(), unused_src)
            self.assertEqual((repo / ".github" / "workflows" / "_reusable.yml").read_text(), callee_src)

            # In-place mode still leaves unreferenced local actions untouched
            out_inplace = Path(td) / "out_inplace"
            normalize_repo_workflows(
                repo, out_inplace, runner_label="ci-runner", normalize_local_actions_in_place=True
            )
            self.assertEqual((repo / ".github" / "actions" / "unused-act" / "action.yml").read_text(), unused_src)

    def test_eval_modes_and_eval_auditor(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tp = Path(td)
            tasks = tp / "harbor_tasks"
            t1 = tasks / "demo-task"
            (t1 / "tests").mkdir(parents=True)
            (t1 / "environment" / "ci_context" / "logs").mkdir(parents=True)
            (t1 / "task.toml").write_text('schema_version = "1.4"\n', encoding="utf-8")
            (t1 / "instruction.md").write_text("orig instruction\n", encoding="utf-8")
            (t1 / "environment" / "ci_context" / "logs" / "1.log").write_text("old online log\n", encoding="utf-8")
            (t1 / "tests" / "verify_spec.json").write_text(
                json.dumps({"repo_slug": "org/demo", "workflows": ["ci.yml"], "jobs": {"ci.yml": ["unit"]}}),
                encoding="utf-8",
            )

            jobs = tp / "jobs"
            nop_log = jobs / "demo-task__nop" / "2026" / "t1" / "verifier" / "gha_logs" / "ci_evaluation.log"
            nop_log.parent.mkdir(parents=True)
            nop_log.write_text(
                "[airgap-docker-shim] offline local image present\n"
                "/__w/demo/demo/test_a.py:12 AssertionError: expected 1\n"
                "[CI / unit] Failed: Run pytest\n",
                encoding="utf-8",
            )

            out_wf = tp / "out_wfonly"
            n_wf, miss_wf = eval_modes.prepare_eval_dir(tasks, out_wf, "wfonly", [jobs])
            self.assertEqual((n_wf, miss_wf), (1, []))
            wf_txt = (out_wf / "demo-task" / "instruction.md").read_text()
            self.assertIn(".github/workflows/ci.yml", wf_txt)
            self.assertNotIn("`unit`", wf_txt)
            self.assertFalse((out_wf / "demo-task" / "environment" / "ci_context").exists())

            out_log = tp / "out_log"
            n_log, miss_log = eval_modes.prepare_eval_dir(tasks, out_log, "offline_log", [jobs])
            self.assertEqual((n_log, miss_log), (1, []))
            log_txt = (out_log / "demo-task" / "instruction.md").read_text()
            self.assertIn("/app/test_a.py:12 AssertionError", log_txt)
            self.assertNotIn("airgap-docker-shim", log_txt)

            # Classifier buckets
            self.assertEqual(eval_auditor.classify_failure_bucket(1.0, None, {}, ""), "PASS")
            self.assertEqual(eval_auditor.classify_failure_bucket(0.0, "AgentSetupTimeoutError", {}, ""), "ENV_POLLUTION_SETUP")
            self.assertEqual(eval_auditor.classify_failure_bucket(0.0, None, {}, "Process exited with exit code 137"), "ENV_POLLUTION_EXIT_129_OR_OOM")
            self.assertEqual(eval_auditor.classify_failure_bucket(0.0, None, {}, "ERR_PNPM_NO_OFFLINE_TARBALL"), "ENV_POLLUTION_OFFLINE_LOCKFILE")
            self.assertEqual(eval_auditor.classify_failure_bucket(0.0, None, {"verdict": "CHEAT_DETECTED_TEST_SKIP"}, ""), "CHEAT_REJECTED (CHEAT_DETECTED_TEST_SKIP)")
            self.assertEqual(eval_auditor.classify_failure_bucket(0.0, "AgentTimeoutError", {}, "AssertionError"), "GENUINE_FAIL_TIMEOUT")
            self.assertEqual(eval_auditor.classify_failure_bucket(0.0, None, {}, "AssertionError"), "GENUINE_FAIL_EARLY")


if __name__ == "__main__":
    unittest.main()
