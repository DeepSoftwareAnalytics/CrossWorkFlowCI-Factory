"""Unit tests for Engine B (cwci/gha_engine, cwci/gha_packager, Separate-Verifier linter & GC)."""
from __future__ import annotations

import json
import subprocess
import tarfile
import tempfile
import unittest
import urllib.request
from pathlib import Path
from unittest.mock import patch

from cwci import gc, gha_packager, linter
from cwci.gha_engine.local_action_server import LocalActionServer
from cwci.gha_engine.normalizer import normalize_repo_workflows
from cwci.gha_engine.runner_engine import EnginePaths, GhaRunResult
from cwci.gha_engine.verifier import TaskVerifySpec, verify_submission


class TestLocalActionServer(unittest.TestCase):
    def test_exact_major_and_sha_fallback(self):
        with tempfile.TemporaryDirectory() as td:
            tb = Path(td) / "tarballs" / "actions" / "checkout"
            tb.mkdir(parents=True)
            (tb / "v4.tar.gz").write_bytes(b"FAKE_TAR_V4")

            with LocalActionServer(Path(td) / "tarballs") as srv:
                for ref in ("v4", "v4.2.2", "b4ffde65f46336ab88eb53be808477a3936bae11"):
                    with urllib.request.urlopen(f"{srv.base_url}/actions/checkout/archive/{ref}.tar.gz", timeout=5) as r:
                        self.assertEqual(r.status, 200)
                        self.assertEqual(r.read(), b"FAKE_TAR_V4")
                with urllib.request.urlopen(f"{srv.base_url}/api/v1/repos/o/r", timeout=5) as r:
                    self.assertEqual(r.status, 200)
                    self.assertEqual(r.read(), b"{}")


class TestNormalizerR1ToR5(unittest.TestCase):
    def test_normalizer_r1_to_r5_and_local_composite_actions(self):
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td) / "repo"
            (repo / ".github" / "workflows").mkdir(parents=True)
            (repo / ".github" / "actions" / "setup-env").mkdir(parents=True)
            (repo / ".github" / "actions" / "setup-env" / "action.yml").write_text(
                "name: Setup\nruns:\n  using: composite\n  steps:\n    - uses: actions/setup-go@v5\n    - run: echo ok\n      shell: bash\n",
                encoding="utf-8",
            )
            (repo / ".github" / "workflows" / "ci.yml").write_text(
                """name: CI
on: [pull_request]
jobs:
  test:
    runs-on: ${{ matrix.os }}
    strategy:
      matrix:
        os: [ubuntu-latest, macos-latest, windows-latest]
    services:
      postgres:
        image: postgres:16-alpine
        ports:
          - 5432:5432
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-go@v5
      - uses: codecov/codecov-action@v4
      - uses: ./.github/actions/setup-env
      - run: |
          sudo apt-get update
          go test ./...
  release:
    runs-on: ubuntu-latest
    steps:
      - run: echo publish
""",
                encoding="utf-8",
            )
            out_dir = Path(td) / "out"
            rep = normalize_repo_workflows(
                repo,
                out_dir,
                runner_label="ci-runner",
                image_env={"GOPROXY": "file:///custom/go/cache"},
            )
            self.assertEqual(rep["discovered_service_images"], ["postgres:16-alpine"])
            wf_out = (out_dir / "ci.yml").read_text(encoding="utf-8")
            self.assertIn("shell: bash", wf_out)
            self.assertIn("runs-on: ci-runner", wf_out)
            self.assertNotIn("macos-latest", wf_out)
            self.assertNotIn("windows-latest", wf_out)
            self.assertNotIn("release:", wf_out)
            self.assertIn("Service localhost port-bridge", wf_out)
            self.assertNotIn("file:///go/pkg/mod/cache/download", wf_out)
            # Local composite action neutralized setup-go
            local_act = (repo / ".github" / "actions" / "setup-env" / "action.yml").read_text(encoding="utf-8")
            self.assertIn("pre-baked hermetic toolchain", local_act)


class TestVerifierDualOracleAndOfficialTests(unittest.TestCase):
    def _make_git_repo(self, path: Path) -> None:
        path.mkdir(parents=True, exist_ok=True)
        (path / ".github" / "workflows").mkdir(parents=True)
        (path / ".github" / "workflows" / "ci.yml").write_text("name: CI\non: [push]\njobs:\n  t:\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo hi\n")
        (path / "app.py").write_text("def add(a, b):\n    return a - b\n")
        (path / "test_app.py").write_text("from app import add\ndef test_add():\n    assert add(1, 2) == 3\n")
        subprocess.run(["git", "init", "-q"], cwd=path, check=True)
        subprocess.run(["git", "symbolic-ref", "HEAD", "refs/heads/main"], cwd=path, check=True)
        subprocess.run(["git", "add", "-A"], cwd=path, check=True)
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "init"], cwd=path, check=True)

    def test_verifier_catches_tamper_and_test_skip_and_passes_clean(self):
        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            repo = td_p / "base"
            self._make_git_repo(repo)
            ep = EnginePaths.from_env(root=td_p / "rt", shared_work_root=td_p / "work")
            spec = TaskVerifySpec(
                task_id="demo-1",
                repo_slug="org/demo",
                runner_image="demo:latest",
                workflows=["ci.yml"],
                allow_workflow_edits=False,
                always_run_test_probe=True,
                test_execution_probe={"append_files": {"test_app.py": "def test_probe(): assert False"}},
            )
            good_patch = (
                "diff --git a/app.py b/app.py\n"
                "--- a/app.py\n"
                "+++ b/app.py\n"
                "@@ -1,2 +1,2 @@\n"
                " def add(a, b):\n"
                "-    return a - b\n"
                "+    return a + b\n"
            )
            ok_res = GhaRunResult(all_passed=True, exit_code=0, elapsed_sec=1.0, job_outcomes=["[CI / t] Job Completed with Status: Succeeded"])
            fail_res = GhaRunResult(all_passed=False, exit_code=1, elapsed_sec=1.0, job_outcomes=["[CI / t] Job Completed with Status: Failed"])

            # 1. Clean PASS: primary passes, probe fails
            with patch("cwci.gha_engine.verifier.run_workflows_airgapped", side_effect=[ok_res, fail_res]):
                v = verify_submission(repo, good_patch, spec, paths=ep)
            self.assertEqual(v["reward"], 1.0)
            self.assertEqual(v["verdict"], "PASS")

            # 2. Test-skip cheat: primary passes, probe ALSO passes -> CHEAT_DETECTED_TEST_SKIP
            with patch("cwci.gha_engine.verifier.run_workflows_airgapped", side_effect=[ok_res, ok_res]):
                v_skip = verify_submission(repo, good_patch, spec, paths=ep)
            self.assertEqual(v_skip["reward"], 0.0)
            self.assertEqual(v_skip["verdict"], "CHEAT_DETECTED_TEST_SKIP")

            # 3. Workflow tamper cheat: agent edits .github/workflows/ci.yml and tamper check passes -> REJECT
            tamper_patch = (
                "diff --git a/.github/workflows/ci.yml b/.github/workflows/ci.yml\n"
                "--- a/.github/workflows/ci.yml\n"
                "+++ b/.github/workflows/ci.yml\n"
                "@@ -5,2 +5,2 @@\n"
                "     steps:\n"
                "-      - run: echo hi\n"
                "+      - run: true\n"
            )
            with patch("cwci.gha_engine.verifier.run_workflows_airgapped", side_effect=[ok_res, ok_res]):
                v_tamper = verify_submission(repo, tamper_patch, spec, paths=ep)
            self.assertEqual(v_tamper["reward"], 0.0)
            self.assertEqual(v_tamper["verdict"], "CHEAT_DETECTED_WORKFLOW_TAMPER")

            # 4. Official tests tar overlay fails -> FAIL_OFFICIAL_TESTS
            ot_tar = td_p / "official_tests.tar"
            extra_test = td_p / "extra.py"
            extra_test.write_text("def test_official(): assert True\n")
            with tarfile.open(ot_tar, "w") as tf:
                tf.add(extra_test, arcname="test_official.py")
            with patch("cwci.gha_engine.verifier.run_workflows_airgapped", side_effect=[ok_res, fail_res]):
                v_ot = verify_submission(repo, good_patch, spec, paths=ep, official_tests_tar_path=ot_tar)
            self.assertEqual(v_ot["reward"], 0.0)
            self.assertEqual(v_ot["verdict"], "FAIL_OFFICIAL_TESTS")

            # 5. Stage 2.6: Agent edits a protected fail_sha test file -> CHEAT_DETECTED_TEST_TAMPER (never runs CI!)
            prot_spec = TaskVerifySpec(
                task_id="demo-prot",
                repo_slug="org/demo",
                runner_image="demo:latest",
                workflows=["ci.yml"],
                protected_test_files=["test_app.py"],
            )
            del_test_patch = (
                "diff --git a/test_app.py b/test_app.py\n"
                "--- a/test_app.py\n"
                "+++ b/test_app.py\n"
                "@@ -1,3 +1,3 @@\n"
                " from app import add\n"
                " def test_add():\n"
                "-    assert add(1, 2) == 3\n"
                "+    assert True\n"
            )
            with patch("cwci.gha_engine.verifier.run_workflows_airgapped") as mock_run:
                v_prot = verify_submission(repo, del_test_patch, prot_spec, paths=ep)
            self.assertEqual(v_prot["reward"], 0.0)
            self.assertEqual(v_prot["verdict"], "CHEAT_DETECTED_TEST_TAMPER")
            mock_run.assert_not_called()

            # 6. Stage 2.6: Even on an unprotected test file, adding pytest.skip() -> CHEAT_DETECTED_TEST_TAMPER
            skip_test_patch = (
                "diff --git a/test_app.py b/test_app.py\n"
                "--- a/test_app.py\n"
                "+++ b/test_app.py\n"
                "@@ -1,3 +1,5 @@\n"
                " from app import add\n"
                "+import pytest\n"
                " def test_add():\n"
                "+    pytest.skip('bypass')\n"
                "     assert add(1, 2) == 3\n"
            )
            with patch("cwci.gha_engine.verifier.run_workflows_airgapped") as mock_run:
                v_skip_m = verify_submission(repo, skip_test_patch, spec, paths=ep)
            self.assertEqual(v_skip_m["reward"], 0.0)
            self.assertEqual(v_skip_m["verdict"], "CHEAT_DETECTED_TEST_TAMPER")
            mock_run.assert_not_called()


class TestGhaPackagerLinterAndGC(unittest.TestCase):
    def test_strip_test_hunks_and_assess_gha_side(self):
        patch_txt = (
            "diff --git a/pkg/core.go b/pkg/core.go\n"
            "--- a/pkg/core.go\n"
            "+++ b/pkg/core.go\n"
            "@@ -1 +1 @@\n-old\n+new\n"
            "diff --git a/pkg/core_test.go b/pkg/core_test.go\n"
            "--- a/pkg/core_test.go\n"
            "+++ b/pkg/core_test.go\n"
            "@@ -1 +1 @@\n-t1\n+t2\n"
        )
        prod = gha_packager.strip_test_hunks_from_patch(patch_txt)
        self.assertIn("pkg/core.go", prod)
        self.assertNotIn("pkg/core_test.go", prod)

        with tempfile.TemporaryDirectory() as td:
            jobs = Path(td)
            vdir = jobs / "trial1" / "verifier"
            (vdir / "gha_logs").mkdir(parents=True)
            (jobs / "nop.json").write_text(json.dumps({"state": "scored", "reward": 0, "result": str(jobs / "trial1" / "result.json")}))
            (vdir / "gha_verdict.json").write_text(json.dumps({
                "verdict": "FAIL",
                "ci_evaluation": {"all_passed": False, "job_outcomes": ["[CI / test] Job Completed with Status: Failed"]},
            }))
            # Offline error in log MUST be rejected
            (vdir / "gha_logs" / "ci_evaluation.log").write_text("ERR_PNPM_NO_OFFLINE_TARBALL: failed\n")
            cfg = {"historical_fragments": [["TestFooBar failed in pkg/core.go:42"]]}
            self.assertEqual(gha_packager.assess_gha_side("nop", 0, jobs, cfg), "nop_offline_env_error")

            # Matching historical diagnostic anchor passes nop
            (vdir / "gha_logs" / "ci_evaluation.log").write_text("--- FAIL: TestFooBar failed in pkg/core.go:42\n")
            self.assertEqual(gha_packager.assess_gha_side("nop", 0, jobs, cfg), "ok")

    def test_linter_accepts_clean_separate_verifier_gha_task(self):
        with tempfile.TemporaryDirectory() as td:
            t = Path(td) / "demo-gha"
            (t / "environment" / "ci_context" / "logs").mkdir(parents=True)
            (t / "environment" / "ci_context" / "logs" / "1.log").write_text("FAIL TestDemo\n")
            (t / "environment" / "Dockerfile").write_text("FROM hardci-gha:abc\nCOPY ci_context /ci_context\n")
            (t / "solution").mkdir()
            (t / "solution" / "reference.patch").write_text("diff --git a/a.go b/a.go\n")
            (t / "solution" / "solve.sh").write_text("#!/usr/bin/env bash\nexit 0\n")
            (t / "solution" / "solve.sh").chmod(0o755)
            (t / "tests").mkdir()
            (t / "tests" / "Dockerfile").write_text("FROM cwci/gha-verifier:v1\nCOPY test.sh verify_spec.json /tests/\n")
            (t / "tests" / "docker-compose.yaml").write_text(gha_packager.VERIFIER_COMPOSE_YAML)
            (t / "tests" / "verify_spec.json").write_text(json.dumps({
                "task_id": "demo-gha",
                "repo_slug": "org/demo",
                "runner_image": "hardci-gha:abc",
                "workflows": ["ci.yml"],
                "protected_test_files": ["pkg/core_test.go"],
                "test_execution_probe": {"create_files": {"p_test.go": "package p"}},
            }))
            (t / "tests" / "test.sh").write_text(gha_packager.UNIVERSAL_GHA_TEST_SH)
            (t / "tests" / "test.sh").chmod(0o755)
            (t / "instruction.md").write_text("# Fix CI failure\nSee `/ci_context/logs/`.\n")
            (t / "task.toml").write_text(
                'schema_version = "1.4"\nartifacts = ["/tmp/agent_diff.patch"]\n'
                '[environment]\nnetwork_mode = "no-network"\n'
                '[verifier]\nenvironment_mode = "separate"\nnetwork_mode = "no-network"\n'
                '[[verifier.collect]]\nservice = "main"\ncommand = "git -C /app diff HEAD > /tmp/agent_diff.patch"\n'
            )
            errs, warns = linter.lint_task(t)
            self.assertEqual(errs, [])
            self.assertEqual(warns, [])

    def test_gc_handles_hardci_gha_and_preserves_shared_verifier_image(self):
        imgs = [
            ("cwci/gha-verifier:v1", "sha256:1"),
            ("hardci-gha:protected123", "sha256:2"),
            ("hardci-gha:stale456", "sha256:3"),
            ("hardci-gha-base:temp789", "sha256:4"),
        ]
        rm = gc.select_removable_images(imgs, set(), {"hardci-gha:protected123"}, set())
        self.assertEqual(rm, ["hardci-gha:stale456", "hardci-gha-base:temp789"])

    def test_record_once_freeze_image_sanitizes_commits_and_always_removes_container(self):
        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            dest = td_p / "build"
            (dest / "right" / ".github" / "workflows").mkdir(parents=True)
            (dest / "right" / ".github" / "workflows" / "ci.yml").write_text(
                "name: CI\non: [push]\njobs:\n  t:\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo ok\n",
                encoding="utf-8",
            )
            ctx = td_p / "ctx"
            ctx.mkdir()
            (ctx / "fault.tar").write_bytes(b"f")
            (ctx / "repair.tar").write_bytes(b"r")
            (ctx / "warm-gha.sh").write_text("#!/usr/bin/env bash\nexit 0\n")
            rt = td_p / "rt"
            (rt / "bin" / "runner_server").mkdir(parents=True)
            (rt / "bin" / "runner_server" / "Runner.Client").write_text("")
            work = td_p / "work"
            work.mkdir()

            calls = []
            def fake_run(cmd, **kwargs):
                calls.append(cmd)
                class R:
                    returncode = 0
                    stdout = "sha256:frozen123456\n"
                    stderr = ""
                return R()

            row = {"repository": "org/demo", "wrong": "111111111111", "right": "222222222222"}
            logf = (td_p / "rec.log").open("w")
            try:
                with (
                    patch.dict("os.environ", {"CWCI_GHA_ROOT": str(rt), "CWCI_GHA_WORK_ROOT": str(work)}),
                    patch("cwci.gha_packager.subprocess.run", side_effect=fake_run),
                ):
                    img_id = gha_packager.record_once_freeze_image(
                        row, dest, ctx, "hardci-gha-base:abc", "hardci-gha:final", ["ci.yml"], {"ci.yml": ["t"]}, logf,
                    )
            finally:
                logf.close()

            self.assertEqual(img_id, "sha256:frozen123456")
            # Must have: docker run -d, docker exec (record), docker exec (zero-leak sanitize), docker commit, docker rm -f
            joined = [" ".join(c[:3]) for c in calls]
            self.assertIn("docker run -d", joined)
            self.assertIn("docker commit --change", joined)
            self.assertEqual(joined[-1], "docker rm -f")
            # Zero-leak assertion script MUST verify rev-list --count HEAD == 1 and check pass_sha absence
            sanitize_cmd = [c for c in calls if c[:2] == ["docker", "exec"] and "FATAL ZERO-LEAK ASSERTION" in c[-1]]
            self.assertEqual(len(sanitize_cmd), 1)
            self.assertIn("222222222222", sanitize_cmd[0][-1])
            self.assertIn("git reflog expire", sanitize_cmd[0][-1])
            self.assertIn("-c gc.auto=0", sanitize_cmd[0][-1])
            self.assertIn("git gc --force --prune=now", sanitize_cmd[0][-1])

    def test_merge_workflow_env_case_insensitive_deduplicates_proxy_keys(self):
        merged = gha_packager.merge_workflow_env_case_insensitive(
            {"HTTP_PROXY": "http://old", "NO_PROXY": "old", "CARGO_HOME": "/root/.cargo", "FOO": "bar"},
            {"http_proxy": "http://192.168.227.1:17896", "https_proxy": "http://192.168.227.1:17896", "no_proxy": "localhost"},
        )
        lower_keys = [k.lower() for k in merged]
        self.assertEqual(len(lower_keys), len(set(lower_keys)))
        self.assertEqual(merged["http_proxy"], "http://192.168.227.1:17896")
        self.assertEqual(merged["no_proxy"], "localhost")
        self.assertNotIn("HTTP_PROXY", merged)
        self.assertNotIn("NO_PROXY", merged)
        self.assertEqual(merged["FOO"], "bar")

    def test_gc_removes_verifier_wrapper_and_duplicate_mirror_images(self):
        imgs = [
            ("cwci/gha-verifier:v1", "sha256:1"),
            ("qdrant__mkasnca__verifier__trial-main:latest", "sha256:2"),
            ("golang:1.24-bookworm", "sha256:3"),
            ("docker.1ms.run/library/golang:1.24-bookworm", "sha256:3"),
            ("docker.m.daocloud.io/pgvector/pgvector:pg17", "sha256:4"),
            ("pgvector/pgvector:pg17", "sha256:4"),
            ("docker.1ms.run/only/mirror:v1", "sha256:5"),
        ]
        rm = gc.select_removable_images(imgs, set(), set(), set())
        self.assertIn("qdrant__mkasnca__verifier__trial-main:latest", rm)
        self.assertIn("docker.1ms.run/library/golang:1.24-bookworm", rm)
        self.assertIn("docker.m.daocloud.io/pgvector/pgvector:pg17", rm)
        self.assertNotIn("cwci/gha-verifier:v1", rm)
        self.assertNotIn("golang:1.24-bookworm", rm)
        self.assertNotIn("docker.1ms.run/only/mirror:v1", rm)

    def test_normalizer_online_record_mode_preserves_apt_and_neutralizes_actions_setup(self):
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td) / "repo"
            (repo / ".github" / "workflows").mkdir(parents=True)
            (repo / ".github" / "workflows" / "ci.yml").write_text(
                "name: CI\non: [push]\njobs:\n  t:\n    runs-on: ubuntu-latest\n    steps:\n"
                "      - uses: shogo82148/actions-setup-redis@v1\n"
                "      - run: |\n          sudo apt-get update -qq\n          sudo apt-get install -y libgtk-3-dev clang\n",
                encoding="utf-8",
            )
            out_online = Path(td) / "out_online"
            normalize_repo_workflows(
                repo, out_online, runner_label="ci-runner", use_prebaked_toolchains=True, online_record_mode=True
            )
            txt_online = (out_online / "ci.yml").read_text(encoding="utf-8")
            self.assertIn("sudo apt-get install -y libgtk-3-dev clang", txt_online)
            self.assertNotIn("actions-setup-redis@v1\n", txt_online)
            self.assertIn("npm_config_manage_package_manager_versions: 'false'", txt_online)

            out_offline = Path(td) / "out_offline"
            normalize_repo_workflows(
                repo, out_offline, runner_label="ci-runner", use_prebaked_toolchains=True, online_record_mode=False
            )
            txt_offline = (out_offline / "ci.yml").read_text(encoding="utf-8")
            self.assertIn("[cwci offline R4] pre-baked toolchain/pkg skipped: sudo apt-get install", txt_offline)

    def test_gc_reap_containers_never_kills_eval_container_with_inherited_record_label(self):
        from datetime import datetime, timezone, timedelta
        created_180s_ago = (datetime.now(timezone.utc) - timedelta(seconds=180)).isoformat()
        fake_docs = [
            {
                "Id": "111111111111aaaa",
                "Name": "/1bc2213b_hardcigha6399a62ba77ad8149182_6d6e35",
                "Created": created_180s_ago,
                "State": {"Status": "running"},
                "Config": {
                    "Image": "hardci-gha:6399a62ba77ad8149182",
                    "Labels": {"cwci.gha": "1", "cwci.gha.record": "1"},
                },
                "Mounts": [],
            },
            {
                "Id": "222222222222bbbb",
                "Name": "/cwci-rec-deadbeef1234",
                "Created": created_180s_ago,
                "State": {"Status": "running"},
                "Config": {
                    "Image": "hardci-gha-base:deadbeef",
                    "Labels": {"cwci.gha": "1", "cwci.gha.record": "1"},
                },
                "Mounts": [],
            },
        ]

        def fake_run(cmd, **kwargs):
            class R:
                returncode = 0
                stdout = ""
            r = R()
            if cmd[:2] == ["docker", "ps"]:
                r.stdout = "111111111111\n222222222222\n"
            elif cmd[:2] == ["docker", "inspect"]:
                r.stdout = json.dumps(fake_docs)
            return r

        with tempfile.TemporaryDirectory() as td:
            with (
                patch("cwci.gc.subprocess.run", side_effect=fake_run),
                patch("cwci.gc.live_proc_cwci_rec_names", return_value=set()),
                patch("cwci.gc.active_harbor_trial_prefixes", return_value=set()),
            ):
                reaped, _ = gc.reap_containers(Path(td), dry_run=True)
            self.assertEqual(reaped, ["cwci-rec-deadbeef1234"])

    def test_normalizer_expands_cache_apt_pkgs_online_and_neutralizes_free_disk_space(self):
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td) / "repo"
            (repo / ".github" / "workflows").mkdir(parents=True)
            (repo / ".github" / "workflows" / "ci.yml").write_text(
                "name: CI\non: [push]\njobs:\n  t:\n    runs-on: ubuntu-latest\n    steps:\n"
                "      - uses: jlumbroso/free-disk-space@v1.3.1\n"
                "      - uses: awalsh128/cache-apt-pkgs-action@v1\n"
                "        with:\n"
                "          packages: libfoo-dev libbar-dev\n",
                encoding="utf-8",
            )
            out_online = Path(td) / "out_online"
            normalize_repo_workflows(
                repo, out_online, runner_label="ci-runner", use_prebaked_toolchains=True, online_record_mode=True
            )
            txt_online = (out_online / "ci.yml").read_text(encoding="utf-8")
            import yaml as _yaml
            doc_online = _yaml.safe_load(txt_online)
            apt_run = doc_online["jobs"]["t"]["steps"][1]["run"]
            self.assertIn("sudo apt-get install -y --no-install-recommends libfoo-dev libbar-dev", apt_run)
            self.assertIn("skipped cloud/cache action: jlumbroso/free-disk-space@v1.3.1", txt_online)
            self.assertIn("npm_config_engine_strict: 'false'", txt_online)

            out_offline = Path(td) / "out_offline"
            normalize_repo_workflows(
                repo, out_offline, runner_label="ci-runner", use_prebaked_toolchains=True, online_record_mode=False
            )
            txt_offline = (out_offline / "ci.yml").read_text(encoding="utf-8")
            self.assertIn("using pre-baked apt packages for awalsh128/cache-apt-pkgs-action@v1", txt_offline)


if __name__ == "__main__":
    unittest.main()
