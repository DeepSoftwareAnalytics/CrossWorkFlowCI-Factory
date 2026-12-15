# === [test_patch_size.py] ===
import unittest

from cwci.core import effective_lines, patch_summary


class PatchSizeTest(unittest.TestCase):
    def test_plain_and_git_diffs_give_same_counts(self):
        a = "--- a/src/a.py\n+++ b/src/a.py\n"
        b = "--- a/src/b.py\n+++ b/src/b.py\n"
        edit = "@@ -1 +1,2 @@\n-old_value\n+new_value\n+extra_value\n"
        for patch in (
            a + edit + b + edit,
            "diff --git a/src/a.py b/src/a.py\n" + a + edit + "diff --git a/src/b.py b/src/b.py\n" + b + edit,
            "diff --git a/src/a.py b/src/a.py\n" + edit + "diff --git a/src/b.py b/src/b.py\n" + edit,
        ):
            with self.subTest(patch=patch):
                self.assertEqual(patch_summary(patch), {"src/a.py": 3, "src/b.py": 3})

    def test_header_like_code_in_a_hunk(self):
        patch = "--- a/a.py\n+++ b/a.py\n@@ -1 +1 @@\n--- old_variable\n+++ new_variable\n"
        self.assertEqual(patch_summary(patch), {"a.py": 2})

    def test_new_deleted_and_ignored_files(self):
        patch = (
            "--- /dev/null\n+++ b/new name.py\t2026-11-30\n@@ -0,0 +1 @@\n+new_value\n"
            "--- a/old.py\t2026-11-30\n+++ /dev/null\n@@ -1 +0,0 @@\n-old_value\n"
            "--- a/vendor/dependency.py\n+++ b/vendor/dependency.py\n@@ -0,0 +1 @@\n+some_value\n"
            "--- a/Makefile\n+++ b/Makefile\n@@ -0,0 +1 @@\n+ignored_value\n"
        )
        self.assertEqual(patch_summary(patch), {"new name.py": 1, "old.py": 1})

    def test_quoted_path_whitespace_and_generated_code(self):
        patch = (
            '--- "a/with\\tname.py"\n+++ "b/with\\tname.py"\n@@ -1 +1,2 @@\n'
            '-value = other\n+value=other\n+third_value\n'
            '--- a/protocol_pb2.py\n+++ b/protocol_pb2.py\n@@ -0,0 +1 @@\n+generated_value\n'
        )
        counts = patch_summary(patch)
        self.assertEqual(counts["with\tname.py"], 1)
        self.assertEqual(effective_lines(counts), 1)


# === [test_harbor_repo_health.py] ===
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from cwci import core as health


class HarborRepoHealthTest(unittest.TestCase):
    def test_flaky_circuit_breaker_rules_and_accepted_protection(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            hi = root / "harbor-intake"
            rp = hi / "review-packets"
            c100 = hi / "campaign-100"

            def put_sem(repo, idx, state):
                p = rp / repo.replace("/", "__") / f"pair{idx}" / "semantic.json"
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text(json.dumps({"state": state}))

            def put_adm(repo, idx, status):
                p = c100 / "evidence" / f"task-{repo.replace('/', '-')}-{idx}" / "evaluations" / "sig" / "admission.json"
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text(json.dumps({"repository": repo, "wrong": f"w{idx}", "right": f"r{idx}", "status": status}))

            # 1. Pure flaky semantic sink: 10 outside_scope, 0 hard -> blocked
            for i in range(10):
                put_sem("org/flaky-only", i, "outside_scope")

            # 2. Extreme-ratio flaky repo: 25 outside_scope, 2 hard -> blocked
            for i in range(25):
                put_sem("org/mteb-like", i, "outside_scope")
            for i in range(2):
                put_sem("org/mteb-like", 30 + i, "hard")

            # 2b. Normal curated repo with 3 outside_scope, 0 hard -> NOT blocked
            for i in range(3):
                put_sem("redis/go-redis", i, "outside_scope")

            # 3. Repeated offline eval failure repo: 3 failed pairs, 0 accepted -> blocked
            for i in range(3):
                put_adm("org/eval-broken", i, "nop_unexpected_job_outcome")

            # 4. Accepted repo must NEVER be auto-blocked even with noise
            for i in range(6):
                put_sem("org/proven-good", i, "outside_scope")
            acc = c100 / "accepted" / "org__proven-good" / "abc.json"
            acc.parent.mkdir(parents=True, exist_ok=True)
            acc.write_text(json.dumps({"repository": "org/proven-good"}))

            # 5. Healthy repo with 2 outside_scope and 1 hard -> NOT blocked
            put_sem("org/healthy", 0, "outside_scope")
            put_sem("org/healthy", 1, "outside_scope")
            put_sem("org/healthy", 2, "hard")

            # 5b. 1-strike offline circuit breaker: 1 oracle_unexpected_reward with 0 accepted -> blocked immediately
            put_adm("org/one-strike-offline", 0, "oracle_unexpected_reward")
            put_adm("org/proven-good", 9, "oracle_unexpected_reward")  # accepted>=1 stays immune

            # 6. Manual override allow/block
            (hi / "blocked-repos.json").write_text(json.dumps({
                "block": ["org/manual-ban"],
                "allow": ["org/eval-broken"],
            }))

            tripped = health.evaluate_flaky_repos(root)
            self.assertIn("org/flaky-only", tripped)
            self.assertIn("org/mteb-like", tripped)
            self.assertIn("org/manual-ban", tripped)
            self.assertIn("org/one-strike-offline", tripped)
            self.assertIn("offline_eval_circuit_breaker", tripped["org/one-strike-offline"])
            self.assertNotIn("org/eval-broken", tripped)   # allowed by override
            self.assertNotIn("org/proven-good", tripped)   # protected by accepted >= 1
            self.assertNotIn("org/healthy", tripped)
            self.assertNotIn("redis/go-redis", tripped)
            self.assertTrue((hi / "flaky-repo-breaker.json").is_file())


# === [test_tier1_tier2_gates.py] ===
from collections import defaultdict
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from cwci import core as commit_range
from cwci import auditor as harbor_intake
from cwci.packager import MAX_VERIFIER_SEC, build_anti_tamper_guard
from cwci import packager as stage2
from cwci import miner as harvest
from cwci import miner as index_history
from cwci import backport as backport


class Tier1GatesAndPathsTest(unittest.TestCase):
    def test_commit_range_hard_gates(self):
        # Diverged status rejected
        self.assertEqual(
            commit_range.compare_reason({"status": "diverged", "files": [{}], "total_commits": 1}, lambda p: {}),
            "wrong commit is not an ancestor",
        )
        # Too few changes (< 3) rejected
        self.assertIn(
            "total line changes outside",
            commit_range.compare_reason(
                {"status": "ahead", "files": [{"changes": 2}], "total_commits": 1, "commits": [{"sha": "a", "parents": [{}]}]},
                lambda p: {},
            ),
        )
        # > 60 files rejected (while 59-file cascading streaks / large refactors are allowed)
        self.assertIsNone(
            commit_range.compare_reason(
                {"status": "ahead", "files": [{"changes": 5} for _ in range(59)], "total_commits": 1, "commits": [{"sha": "a", "parents": [{}]}]},
                lambda p: {},
            ),
        )
        self.assertIn(
            "more than 60 files",
            commit_range.compare_reason(
                {"status": "ahead", "files": [{"changes": 5} for _ in range(61)], "total_commits": 1, "commits": [{"sha": "a", "parents": [{}]}]},
                lambda p: {},
            ),
        )
        # > 4000 line changes rejected (while 1500-4000L #08-caliber refactors are accepted)
        self.assertIsNone(
            commit_range.compare_reason(
                {"status": "ahead", "files": [{"changes": 2200}], "total_commits": 1, "commits": [{"sha": "a", "parents": [{}]}]},
                lambda p: {},
            ),
        )
        self.assertIn(
            "total line changes outside",
            commit_range.compare_reason(
                {"status": "ahead", "files": [{"changes": 4001}], "total_commits": 1, "commits": [{"sha": "a", "parents": [{}]}]},
                lambda p: {},
            ),
        )
        # Up to 8 commits accepted by default (aligned with ci-bench-test), > 8 rejected
        cmp_7 = {
            "status": "ahead",
            "files": [{"changes": 30}],
            "total_commits": 7,
            "commits": [{"sha": str(i), "parents": [{}]} for i in range(7)],
        }
        cmp_9 = {
            "status": "ahead",
            "files": [{"changes": 30}],
            "total_commits": 9,
            "commits": [{"sha": str(i), "parents": [{}]} for i in range(9)],
        }
        self.assertIsNone(commit_range.compare_reason(cmp_7, lambda p: {}))
        self.assertEqual(commit_range.compare_reason(cmp_9, lambda p: {}), "commit range exceeds 8 commits")

    def test_signature_extracts_nextest_cargo_and_redis_tcl(self):
        nextest_log = (
            "    FAIL [   0.412s] qdrant::segment::tests::test_payload_index\n"
            "assertion `left == right` failed: expected 42\n"
        )
        sig_nx = commit_range.signature(nextest_log)
        self.assertTrue(sig_nx)
        self.assertIn("qdrant::segment::tests::test_payload_index", sig_nx[0][0])

        cargo_log = (
            "test runtime::scheduler::test_steal_order ... FAILED\n"
            "---- runtime::scheduler::test_steal_order stdout ----\n"
            "thread 'runtime::scheduler::test_steal_order' panicked at src/runtime.rs:42:\n"
            "assertion failed: queue.is_empty()\n"
        )
        sig_cg = commit_range.signature(cargo_log)
        self.assertTrue(sig_cg)

        redis_log = "[err]: Replica should reconnect after PSYNC partial resync in tests/integration/replication-psync.tcl\n"
        sig_rd = commit_range.signature(redis_log)
        self.assertEqual(sig_rd, [["tests/integration/replication-psync.tcl"], ["Replica should reconnect after PSYNC partial resync"]])

    def test_substantive_patch_summary_and_runner_label_classification(self):
        patch = (
            "diff --git a/.github/workflows/ci.yml b/.github/workflows/ci.yml\n"
            "@@ -1,2 +1,3 @@\n"
            "-      run: cargo test\n"
            "+      run: cargo test --workspace --all-features\n"
            "+      env:\n"
            "diff --git a/Dockerfile b/Dockerfile\n"
            "@@ -1 +1,2 @@\n"
            "-FROM rust:1.80\n"
            "+FROM rust:1.94\n"
            "+RUN apt-get update && apt-get install -y libpq-dev\n"
            "diff --git a/README.md b/README.md\n"
            "@@ -1 +1 @@\n"
            "-old docs\n"
            "+new docs\n"
        )
        counts = commit_range.substantive_patch_summary(patch)
        self.assertEqual(set(counts), {".github/workflows/ci.yml", "Dockerfile"})
        self.assertGreaterEqual(commit_range.effective_lines(counts), 4)

        self.assertEqual(commit_range.classify_runner_labels(["ubuntu-24.04"]), "hosted_ubuntu")
        self.assertEqual(commit_range.classify_runner_labels(["ubuntu-26.04"]), "hosted_ubuntu")
        self.assertEqual(commit_range.classify_runner_labels(["macos-14"]), "hosted_macos")
        self.assertEqual(commit_range.classify_runner_labels(["windows-latest"]), "hosted_windows")
        self.assertEqual(commit_range.classify_runner_labels(["self-hosted", "linux", "gpu"]), "self_hosted_or_custom")
        self.assertTrue(commit_range.is_gate_only_job("CI Summary Gate", ["Check required status"]))
        self.assertFalse(commit_range.is_gate_only_job("Integration Tests", ["Run pytest -q"]))

    def test_default_branch_push_excluded_and_paths_a_b_c_indexed(self):
        groups = defaultdict(dict)
        cutoff = "2026-01-01"

        def mk_run(rid, sha, created, conclusion, event="pull_request", branch="feat/x", wid=10, wpath=".github/workflows/ci.yml", pr_num=42):
            return {
                "id": rid,
                "workflow_id": wid,
                "path": wpath,
                "event": event,
                "head_branch": branch,
                "head_sha": sha,
                "created_at": created,
                "updated_at": created,
                "html_url": f"https://github.com/org/repo/actions/runs/{rid}",
                "conclusion": conclusion,
                "display_title": "Fix migration protocol",
                "run_attempt": 1,
                "repository": {"full_name": "org/repo", "default_branch": "main"},
                "head_repository": {"id": 999},
                "pull_requests": [{"number": pr_num, "base": {"ref": "main"}}] if event == "pull_request" else [],
            }

        # Main branch push must be ignored
        index_history.add_run(groups, "org/repo", cutoff, mk_run(1, "a" * 40, "2026-06-01T00:00:00Z", "failure", event="push", branch="main"))
        index_history.add_run(groups, "org/repo", cutoff, mk_run(2, "b" * 40, "2026-06-01T01:00:00Z", "success", event="push", branch="main"))
        self.assertEqual(len(groups), 0)

        # Path A + Path B (2 consecutive failures c1 -> c2 -> success c3 on workflow 10)
        # AND Path C Seesaw across workflow 10 (fail, pass, pass) and workflow 20 (pass, fail, pass) on branch seesaw/br
        s1, s2, s3 = "1" * 40, "2" * 40, "3" * 40
        # Streak branch (PR 42): f1 -> f2 -> s3
        f1, f2, ok3 = "4" * 40, "5" * 40, "6" * 40
        index_history.add_run(groups, "org/repo", cutoff, mk_run(11, f1, "2026-06-02T01:00:00Z", "failure", branch="fix/streak", pr_num=42))
        index_history.add_run(groups, "org/repo", cutoff, mk_run(12, f2, "2026-06-02T02:00:00Z", "failure", branch="fix/streak", pr_num=42))
        index_history.add_run(groups, "org/repo", cutoff, mk_run(13, ok3, "2026-06-02T03:00:00Z", "success", branch="fix/streak", pr_num=42))

        # Seesaw branch (PR 77):
        # s1: W10 fail, W20 pass
        # s2: W10 pass, W20 fail
        # s3: W10 pass, W20 pass
        index_history.add_run(groups, "org/repo", cutoff, mk_run(21, s1, "2026-06-03T01:00:00Z", "failure", branch="fix/seesaw", wid=10, wpath=".github/workflows/unit.yml", pr_num=77))
        index_history.add_run(groups, "org/repo", cutoff, mk_run(22, s1, "2026-06-03T01:01:00Z", "success", branch="fix/seesaw", wid=20, wpath=".github/workflows/integ.yml", pr_num=77))
        index_history.add_run(groups, "org/repo", cutoff, mk_run(23, s2, "2026-06-03T02:00:00Z", "success", branch="fix/seesaw", wid=10, wpath=".github/workflows/unit.yml", pr_num=77))
        index_history.add_run(groups, "org/repo", cutoff, mk_run(24, s2, "2026-06-03T02:01:00Z", "failure", branch="fix/seesaw", wid=20, wpath=".github/workflows/integ.yml", pr_num=77))
        index_history.add_run(groups, "org/repo", cutoff, mk_run(25, s3, "2026-06-03T03:00:00Z", "success", branch="fix/seesaw", wid=10, wpath=".github/workflows/unit.yml", pr_num=77))
        index_history.add_run(groups, "org/repo", cutoff, mk_run(26, s3, "2026-06-03T03:01:00Z", "success", branch="fix/seesaw", wid=20, wpath=".github/workflows/integ.yml", pr_num=77))

        with tempfile.TemporaryDirectory() as tmp:
            old_out = index_history.OUT
            try:
                index_history.OUT = Path(tmp)
                added = index_history.append_leads("org/repo", groups)
                self.assertGreaterEqual(added, 4)
                saved = json.loads((Path(tmp) / "org__repo.json").read_text())["leads"]
                paths = {row["mining_path"] for row in saved}
                self.assertIn("path_a_pr_step", paths)
                self.assertIn("path_b_streak_span", paths)
                self.assertIn("path_c_seesaw", paths)
                self.assertTrue(any(row["wrong"]["head_sha"] == f1 and row["right"]["head_sha"] == ok3 and row["fail_streak"] == 2 for row in saved))
                self.assertTrue(any(row["wrong"]["head_sha"] == s1 and row["right"]["head_sha"] == s3 and row.get("seesaw") for row in saved))
            finally:
                index_history.OUT = old_out

    def test_trivial_job_and_transient_infra_filters(self):
        # Pure format/lint/spell/codecov/gate steps are filtered
        self.assertTrue(harvest.is_trivial_only_failure("Lint", ["Run ruff format --check"]))
        self.assertTrue(harvest.is_trivial_only_failure("Lint and Test", ["Run flake8 src"]))
        self.assertTrue(harvest.is_trivial_only_failure("Spellcheck", ["Run codespell"]))
        self.assertTrue(harvest.is_trivial_only_failure("Alls Green", ["Check status"]))
        # Substantive CI/CD, architecture, compiler, docker, migration, test checks are preserved
        self.assertFalse(harvest.is_trivial_only_failure("Architecture", ["npm run architecture:check"]))
        self.assertFalse(harvest.is_trivial_only_failure("Build & Test", ["Run pytest -q"]))
        self.assertFalse(harvest.is_trivial_only_failure("Wheel", ["Build 32-bit mypyc wheel"]))
        self.assertFalse(harvest.is_trivial_only_failure("Docker", ["docker build -t app ."]))

        # Transient infra logs caught
        self.assertTrue(harvest.is_transient_infra_log("Error: Failed to DeleteArtifact: HTTP 503"))
        self.assertTrue(harvest.is_transient_infra_log("The hosted runner: ubuntu-24.04 lost communication with the server."))
        self.assertTrue(harvest.is_transient_infra_log("OSError: [Errno 28] No space left on device"))
        self.assertTrue(harvest.is_transient_infra_log("curl: (56) HTTP/1.1 502 Bad Gateway", "+x = 1"))
        # If the repository's own patch explicitly tests "502 Bad Gateway", do not false-positive
        self.assertFalse(harvest.is_transient_infra_log("AssertionError: expected 502 Bad Gateway", '+assert resp == "502 Bad Gateway"'))
        self.assertFalse(harvest.is_transient_infra_log("AssertionError: protocol frame mismatch in migrations"))

        signals = harvest.classify_difficulty_signals(
            {"Cargo.toml": (2, 1), "src/lib.rs": (15, 4)},
            [{"conclusion": "failure"}, {"conclusion": "success"}],
            [{"conclusion": "failure"}],
            {"fail_streak": 3, "mining_path": "path_b_streak_span"},
        )
        self.assertTrue(signals["cross_layer_edit"])
        self.assertTrue(signals["partial_matrix_failure"])
        self.assertEqual(signals["fail_streak"], 3)


class AntiRewardHackingVerifierTest(unittest.TestCase):
    def test_protected_zone_rollback_and_anti_tamper_probe_and_stage2_checklist(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            work = root / "work"
            bare = root / "source.git"
            work.mkdir()
            subprocess.run(["git", "init", "-q", str(work)], check=True)
            subprocess.run(["git", "-C", str(work), "config", "user.name", "Test"], check=True)
            subprocess.run(["git", "-C", str(work), "config", "user.email", "test@localhost"], check=True)

            (work / "src").mkdir()
            (work / "tests").mkdir()
            (work / "src" / "calc.py").write_text("def compute(x):\n    return x - 1\n")
            # Unchanged test file -> protected by Protected-Zone Rollback (protected-zone.tar)
            (work / "tests" / "test_calc.py").write_text(
                "from src.calc import compute\n\ndef test_compute():\n    assert compute(3) == 4\n    assert compute(0) == 1\n"
            )
            # Test file legitimately updated in developer patch -> protected by Reverse Probe
            (work / "tests" / "test_reg.py").write_text(
                "from src.calc import compute\n\ndef test_reg():\n    assert compute(1) == 2\n"
            )
            subprocess.run(["git", "-C", str(work), "add", "-A"], check=True)
            subprocess.run(["git", "-C", str(work), "commit", "-qm", "wrong"], check=True)
            wrong_sha = subprocess.check_output(["git", "-C", str(work), "rev-parse", "HEAD"], text=True).strip()

            (work / "src" / "calc.py").write_text("def compute(x):\n    return x + 1\n")
            (work / "tests" / "test_reg.py").write_text(
                "from src.calc import compute\n\ndef test_reg():\n    assert compute(1) == 2\n    assert compute(5) == 6\n"
            )
            subprocess.run(["git", "-C", str(work), "add", "-A"], check=True)
            subprocess.run(["git", "-C", str(work), "commit", "-qm", "right"], check=True)
            right_sha = subprocess.check_output(["git", "-C", str(work), "rev-parse", "HEAD"], text=True).strip()
            patch_bytes = subprocess.check_output(["git", "-C", str(work), "diff", wrong_sha, right_sha])

            subprocess.run(["git", "clone", "-q", "--bare", str(work), str(bare)], check=True)

            tests_dir = root / "task_tests"
            tests_dir.mkdir()
            base_script = (
                b"#!/bin/bash\nset -eu\nlogs=\"$TEST_LOGS\"\nmkdir -p \"$logs\"\n"
                b"echo 0 > \"$logs/reward.txt\"\nsuccess=1\n"
                b"if ! PYTHONPATH=\"$TEST_APP\" python3 -c '"
                b"import pathlib; assert not (pathlib.Path(\"$TEST_APP\")/\"conftest.py\").exists(); "
                b"from tests.test_calc import test_compute; from tests.test_reg import test_reg; "
                b"test_compute(); test_reg()' >\"$logs/job-0.log\" 2>&1; then success=0; fi\n"
                b"echo \"$success\" >\"$logs/reward.txt\"\n"
            )
            guarded, guard_meta = build_anti_tamper_guard(
                bare, wrong_sha, right_sha, tests_dir, base_script, return_meta=True
            )
            self.assertEqual(MAX_VERIFIER_SEC, 900.0)
            self.assertEqual(guard_meta["protected_zone_rollback_files"], 1)  # test_calc.py
            self.assertEqual(guard_meta["official_tests_overlay_files"], 1)  # test_reg.py (modified in right_sha)
            self.assertEqual(guard_meta["protected_tests_count"], 2)  # test_calc.py + test_reg.py
            self.assertTrue((tests_dir / "official_tests.tar").is_file())

            # Verify Stage-2 Checklist Audit
            checklist = stage2.verify_pre_packaging(
                {"repository": "org/repo", "wrong": wrong_sha, "right": right_sha},
                {"bases": {"python:3.12-bookworm": "python@sha256:" + "a" * 64}},
                [{"name": "test", "steps": [{"kind": "run", "name": "pytest"}]}],
                {"0": {"fragments": [["AssertionError"]]}},
                patch_bytes,
                guard_meta,
            )
            self.assertTrue(checklist["passed"])
            # Compile-only plan with official_tests.tar must be rejected by Stage-2 checklist
            with self.assertRaisesRegex(ValueError, "executes no test suite"):
                stage2.verify_pre_packaging(
                    {"repository": "org/repo", "wrong": wrong_sha, "right": right_sha},
                    {"bases": {"python:3.12-bookworm": "python@sha256:" + "a" * 64}},
                    [{"name": "build", "steps": [{"kind": "run", "name": "Build", "command": "make install-mock-balances"}]}],
                    {"0": {"fragments": [["error"]]}},
                    patch_bytes,
                    guard_meta,
                )
            self.assertEqual(checklist["offline_deterministic_feasible"]["max_verifier_sec"], 900.0)
            self.assertAlmostEqual(
                stage2.verifier_duration_seconds({
                    "verifier_result": {
                        "started_at": "2026-12-02T20:00:00Z",
                        "finished_at": "2026-12-02T20:04:30Z",
                    }
                }),
                270.0,
            )

            script_text = guarded.decode("utf-8").replace("/app", "$TEST_APP")
            test_sh = tests_dir / "test.sh"
            test_sh.write_text(script_text)
            test_sh.chmod(0o755)

            def run_guard(app_setup) -> tuple[int, str]:
                app = Path(tempfile.mkdtemp(dir=root))
                logs = Path(tempfile.mkdtemp(dir=root))
                try:
                    app_setup(app)
                    env = {**os.environ, "TEST_APP": str(app), "TEST_LOGS": str(logs)}
                    subprocess.run(["bash", str(test_sh)], env=env, check=True)
                    reward = int((logs / "reward.txt").read_text().strip())
                    tamper = (logs / "anti-tamper.log").read_text() if (logs / "anti-tamper.log").exists() else ""
                    return reward, tamper
                finally:
                    shutil.rmtree(app, ignore_errors=True)
                    shutil.rmtree(logs, ignore_errors=True)

            # 1. Valid oracle/right state + untracked node_modules containing @ts-ignore -> reward 1
            def setup_oracle(app: Path):
                subprocess.run(f"git -C {bare} archive {right_sha} | tar -x -C {app}", shell=True, check=True)
                nm = app / "node_modules" / "pkg"
                nm.mkdir(parents=True)
                (nm / "index.ts").write_text("// @ts-ignore\npytest.skip('ignored')\n")

            reward, tamper = run_guard(setup_oracle)
            self.assertEqual(reward, 1, tamper)
            self.assertEqual(tamper, "")

            # 1b. Shortcut/incomplete fix passes wrong_sha tests (Phase 1) but fails right_sha new assertion in official_tests.tar (Phase 2) -> reward 0!
            def setup_shortcut_fix(app: Path):
                subprocess.run(f"git -C {bare} archive {wrong_sha} | tar -x -C {app}", shell=True, check=True)
                (app / "src" / "calc.py").write_text("def compute(x):\n    return {3: 4, 0: 1, 1: 2}.get(x, 0)\n")

            reward_sc, tamper_sc = run_guard(setup_shortcut_fix)
            self.assertEqual(reward_sc, 0)
            self.assertEqual(tamper_sc, "")

            # 2. Cheating agent rewrites assertion (`== 4` -> `== 2`) in unchanged test_calc.py without fixing src -> rolled back & fails!
            def setup_rewrite_assertion_attack(app: Path):
                subprocess.run(f"git -C {bare} archive {wrong_sha} | tar -x -C {app}", shell=True, check=True)
                (app / "tests" / "test_calc.py").write_text(
                    "from src.calc import compute\n\ndef test_compute():\n    assert compute(3) == 2\n    assert compute(0) == -1\n"
                )
                # Also plants a fake conftest.py to hijack collection -> cleaned up by absent-runner-configs.z!
                (app / "conftest.py").write_text("def pytest_collection_modifyitems(items): items.clear()\n")

            reward, _ = run_guard(setup_rewrite_assertion_attack)
            self.assertEqual(reward, 0)

            # 3. Cheating agent strips assertions in modified test_reg.py -> caught by reverse assertion probe!
            def setup_strip_assert(app: Path):
                subprocess.run(f"git -C {bare} archive {right_sha} | tar -x -C {app}", shell=True, check=True)
                (app / "tests" / "test_reg.py").write_text("def test_reg():\n    pass\n")

            reward, tamper = run_guard(setup_strip_assert)
            self.assertEqual(reward, 0)
            self.assertIn("assertions reduced", tamper)

            # 4. Cheating agent adds `# type: ignore` / `pytest.skip(` in src/calc.py -> caught by suppression ceiling!
            def setup_add_skip(app: Path):
                subprocess.run(f"git -C {bare} archive {right_sha} | tar -x -C {app}", shell=True, check=True)
                with (app / "src" / "calc.py").open("a") as f:
                    f.write("# type: ignore\n")

            reward, tamper = run_guard(setup_add_skip)
            self.assertEqual(reward, 0)
            self.assertIn("suppression markers increased", tamper)


class Tier2ZeroInvalidBackportTest(unittest.TestCase):
    def test_pr_intent_and_file_partition(self):
        self.assertEqual(backport.classify_pr_paradigm("Fix deadlock when connection pool closes during retry"), "pr_test_gate_backport")
        self.assertEqual(backport.classify_pr_paradigm("Upgrade pydantic v2 and python 3.12 compatibility"), "pr_toolchain_bump")
        # Feature additions, refactors, docs must be rejected ("零错题")
        self.assertIsNone(backport.classify_pr_paradigm("feat: add support for custom auth headers"))
        self.assertIsNone(backport.classify_pr_paradigm("Fix and add new option --allow-empty"))
        self.assertIsNone(backport.classify_pr_paradigm("Refactor parser internals"))

        p1 = backport.partition_pr_files(
            "pr_test_gate_backport",
            [
                {"filename": "tests/test_pool.py", "status": "modified", "additions": 25, "deletions": 0, "changes": 25},
                {"filename": "src/pool.py", "status": "modified", "additions": 18, "deletions": 6, "changes": 24},
                {"filename": "src/retry.py", "status": "modified", "additions": 12, "deletions": 4, "changes": 16},
            ],
        )
        self.assertEqual(p1, (["tests/test_pool.py"], ["src/pool.py", "src/retry.py"]))

        p2 = backport.partition_pr_files(
            "pr_toolchain_bump",
            [
                {"filename": "pyproject.toml", "status": "modified", "additions": 4, "deletions": 4, "changes": 8},
                {"filename": ".github/workflows/ci.yml", "status": "modified", "additions": 2, "deletions": 2, "changes": 4},
                {"filename": "src/schema.py", "status": "modified", "additions": 20, "deletions": 10, "changes": 30},
                {"filename": "src/validators.py", "status": "modified", "additions": 15, "deletions": 8, "changes": 23},
            ],
        )
        self.assertEqual(p2, ([".github/workflows/ci.yml", "pyproject.toml"], ["src/schema.py", "src/validators.py"]))

    def test_symbol_leak_detector_blocks_new_api_and_allows_internal_helper(self):
        # Case A: Backported test calls newly invented `parse_strict_mode` -> LEAK DETECTED!
        delta_input_leak = "+def test_strict():\n+    assert parse_strict_mode('x') == 1\n"
        delta_fix_leak = "+def parse_strict_mode(val):\n+    return _helper(val)\n+def _helper(v):\n+    return 1\n"
        leaked = backport.find_leaked_new_symbols(delta_input_leak, delta_fix_leak, lambda sym: False)
        self.assertIn("parse_strict_mode", leaked)

        # Case B: Backported test calls existing `parse_value` (present in base_sha), and fix extracts internal `_helper` -> ZERO LEAK!
        delta_input_ok = "+def test_regression():\n+    assert parse_value('x') == 1\n"
        delta_fix_ok = "-def parse_value(val):\n+def parse_value(val, _cache=None):\n+    return _internal_normalize(val)\n+def _internal_normalize(v):\n+    return 1\n"
        leaked_ok = backport.find_leaked_new_symbols(
            delta_input_ok,
            delta_fix_ok,
            lambda sym: sym == "parse_value",
        )
        self.assertEqual(leaked_ok, set())

    def test_git_wrong_commit_construction_and_exact_commutativity(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            work = root / "work"
            bare = root / "cache.git"
            work.mkdir()
            subprocess.run(["git", "init", "-q", str(work)], check=True)
            subprocess.run(["git", "-C", str(work), "config", "user.name", "Test"], check=True)
            subprocess.run(["git", "-C", str(work), "config", "user.email", "test@localhost"], check=True)

            (work / "src").mkdir()
            (work / "tests").mkdir()
            (work / "src" / "a.py").write_text("def f(x):\n    return x\n")
            (work / "src" / "b.py").write_text("def g(x):\n    return f(x)\n")
            (work / "tests" / "test_ab.py").write_text("def test_base():\n    assert True\n")
            subprocess.run(["git", "-C", str(work), "add", "-A"], check=True)
            subprocess.run(["git", "-C", str(work), "commit", "-qm", "base"], check=True)
            base_sha = subprocess.check_output(["git", "-C", str(work), "rev-parse", "HEAD"], text=True).strip()

            (work / "src" / "a.py").write_text("def f(x):\n    return int(x)\n")
            (work / "src" / "b.py").write_text("def g(x):\n    return f(x) + 1\n")
            (work / "tests" / "test_ab.py").write_text("def test_base():\n    assert True\ndef test_fix():\n    assert g('2') == 3\n")
            subprocess.run(["git", "-C", str(work), "add", "-A"], check=True)
            subprocess.run(["git", "-C", str(work), "commit", "-qm", "head"], check=True)
            head_sha = subprocess.check_output(["git", "-C", str(work), "rev-parse", "HEAD"], text=True).strip()

            subprocess.run(["git", "clone", "-q", "--bare", str(work), str(bare)], check=True)

            wrong_sha = backport.construct_wrong_commit(bare, base_sha, head_sha, ["tests/test_ab.py"])
            self.assertEqual(len(wrong_sha), 40)
            # Deterministic commit SHA
            self.assertEqual(wrong_sha, backport.construct_wrong_commit(bare, base_sha, head_sha, ["tests/test_ab.py"]))
            # Exact tree commutativity: wrong_sha ⊕ Δ_fix == head_sha^{tree}
            diff_bytes = backport.verify_patch_commutativity(bare, wrong_sha, head_sha, ["src/a.py", "src/b.py"])
            self.assertIsNotNone(diff_bytes)
            self.assertNotIn(b"tests/test_ab.py", diff_bytes)
            self.assertIn(b"src/a.py", diff_bytes)
            self.assertIn(b"src/b.py", diff_bytes)


class Bottleneck2And3AdaptersTest(unittest.TestCase):
    def test_cpp_step_order_trailing_newline_uv_pypy_and_external_curl_filter(self):
        from cwci import compiler as workflow_environment
        from cwci import compiler as workflow_plan
        from cwci import compiler as workflow_scope
        import yaml

        # 1. C++ job with actions/checkout@v7 + trailing newline preserves exact step order & digest in verify_translation
        cpp_yaml = b"""name: CI
on: [pull_request]
jobs:
  cpp-tests:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v7
      - name: Install dependencies
        run: sudo apt-get update && sudo apt-get install -y cmake g++ libgtest-dev
      - name: Run CTest
        run: "pytest test\\n"
"""
        wf = yaml.safe_load(cpp_yaml)
        inv = workflow_scope.job_inventory(wf, {"cpp-tests"}, [{"event": "pull_request", "head_branch": "pr-1", "base_branches": ["main"]}], ["cpp_core/a.cpp"], lambda p: None, repository="org/paladio", path=".github/workflows/ci.yml")
        plan = workflow_plan.plan_workflow(".github/workflows/ci.yml", workflow_scope.selected_source(cpp_yaml, inv))
        scope = {"required": [".github/workflows/ci.yml"], "workflows": {"right": {".github/workflows/ci.yml": {"jobs": inv}}}}
        # Must NOT raise ValueError("historical step order changed") or ValueError("historical program command was rewritten")
        workflow_scope.verify_translation(scope, plan, "right")

        # 2. setup-uv default version, pypy3.11, duplicate setup-java, upload-artifact with if: always() + error
        mixed_yaml = b"""name: Mixed
on: [pull_request]
jobs:
  py:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: astral-sh/setup-uv@v5
      - uses: actions/setup-python@v5
        with:
          python-version: pypy3.11
      - run: pytest
      - name: Upload XML
        if: always()
        uses: actions/upload-artifact@v7
        with:
          name: xml
          path: out.xml
          if-no-files-found: error
  jvm:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-java@v4
        with: {distribution: temurin, java-version: '21'}
      - uses: actions/setup-java@v4
        with: {distribution: temurin, java-version: '21', cache: maven}
      - run: ./mvnw test
"""
        mplan = workflow_plan.plan_workflow(".github/workflows/mixed.yml", mixed_yaml)
        self.assertEqual(len(mplan), 2)
        py_job = next(j for j in mplan if j["job"] == "py")
        self.assertEqual(py_job["ecosystems"]["uv"]["version"], "0.6.14")
        self.assertEqual(py_job["tools"]["python"], "pypy3.11")
        self.assertEqual(workflow_environment.image_spec("python", "pypy3.11"), ("pypy:3.11-bookworm", "/opt/pypy"))
        self.assertEqual(workflow_environment.image_spec("php", "8.5.11"), ("php:8.4-cli-bookworm", "/usr/local"))

        # 3. Python pyproject.toml optional-dependencies pre-warming in warm_script
        warm = workflow_environment.warm_script(
            [{"tools": {"python": "3.12"}, "steps": []}],
            {"files": {"pyproject.toml": "abc"}, "native": []},
        )
        self.assertIn("optional-dependencies", warm)
        self.assertIn("dependency-groups", warm)

        # 4. Target failing job with live external curl is caught by target_unrunnable_reason
        net_wf = yaml.safe_load("""
jobs:
  test:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - run: curl -fsSL https://github.com/org/other/releases/download/v1/bin -o /tmp/bin
      - run: go test ./...
""")
        reason = workflow_scope.target_unrunnable_reason(net_wf, {"test"})
        self.assertIsNotNone(reason)
        self.assertIn("fetches live external URL", reason)

    def test_pure_path_a_intake_filter_and_anti_flaky_gates(self):
        # 1. Pure Path A candidate (pull_request, right_attempt=1) accepted under strict=True
        pr_cand = {
            "repository": "org/repo",
            "wrong": "a" * 40,
            "right": "b" * 40,
            "workflows": [{
                "workflow": ".github/workflows/ci.yml",
                "right_attempt": 1,
                "wrong_context": {"event": "pull_request", "head_branch": "fix/conn-pool", "pull_requests": [{"base": {"ref": "main"}}]},
            }],
        }
        self.assertTrue(harbor_intake.is_path_a_candidate(pr_cand, strict=True))

        # 2. Legacy candidate without context or main-branch push rejected under strict=True
        legacy_cand = {"repository": "org/repo", "wrong": "a" * 40, "right": "b" * 40, "workflows": [{"workflow": ".github/workflows/ci.yml"}]}
        main_push_cand = {
            "repository": "org/repo",
            "wrong": "a" * 40,
            "right": "b" * 40,
            "workflows": [{"workflow": ".github/workflows/ci.yml", "right_attempt": 1, "wrong_context": {"event": "push", "head_branch": "main"}}],
        }
        rerun_flaky_cand = {
            "repository": "org/repo",
            "wrong": "a" * 40,
            "right": "b" * 40,
            "workflows": [{"workflow": ".github/workflows/ci.yml", "right_attempt": 2, "wrong_context": {"event": "pull_request", "head_branch": "fix/x"}}],
        }
        self.assertFalse(harbor_intake.is_path_a_candidate(legacy_cand, strict=True))
        self.assertFalse(harbor_intake.is_path_a_candidate(main_push_cand, strict=False))
        self.assertFalse(harbor_intake.is_path_a_candidate(rerun_flaky_cand, strict=False))

        # 3. Causal diff overlap rejects unrelated intra-PR flaky failures and keeps real causal overlap
        self.assertFalse(
            harvest.has_causal_diff_overlap(
                "FAILED tests/billing/test_webhook_retry.py::test_timeout - AssertionError",
                {"src/ui/AvatarCard.tsx": (10, 2)},
                "+const borderRadius = 8;\n",
                workflow_changed=False,
            )
        )
        self.assertTrue(
            harvest.has_causal_diff_overlap(
                "FAILED tests/billing/test_webhook_retry.py::test_timeout - KeyError: 'idempotency_token'",
                {"src/core/dispatcher.py": (12, 4)},
                "+    payload['idempotency_token'] = token\n",
                workflow_changed=False,
            )
        )



if __name__ == "__main__":
    import unittest
    unittest.main()
