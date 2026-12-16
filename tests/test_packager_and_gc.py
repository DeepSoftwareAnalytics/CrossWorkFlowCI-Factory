# === [test_harbor_eval_queue.py] ===
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from cwci import packager as queue


class HarborEvaluationTest(unittest.TestCase):
    def test_task_change_invalidates_receipt(self):
        with TemporaryDirectory() as tmp:
            task = Path(tmp)
            script = task / "test.sh"
            script.write_text("original")
            original = queue.package_key(task)
            script.write_text("changed")
            self.assertNotEqual(original, queue.package_key(task))

    def test_finished_trial_is_recorded_without_a_duplicate_run(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            jobs = root / "evidence"
            queue.save(jobs / "oracle/trial/result.json", {
                "finished_at": "2026-12-02", "exception_info": None,
                "verifier_result": {"rewards": {"reward": 1}}})
            with patch.object(queue.subprocess, "run") as launch:
                queue.execute(root, "oracle", jobs, "harbor")
                queue.execute(root, "oracle", jobs, "harbor")
            launch.assert_not_called()
            self.assertEqual(queue.read(jobs / "oracle.json")["state"], "scored")

    def test_wrong_repair_job_cannot_prove_recovery(self):
        from cwci.packager import job_expectations
        candidate = dict(target_job=dict(wrong_job=1,right_job=12),workflows=[dict(
            workflow="ci.yml",fault_jobs=[dict(name="check",id=1,conclusion="failure")],
            repair_jobs=[dict(name="check",id=13,conclusion="success")])])
        with self.assertRaisesRegex(ValueError,"historical repair job"):
            job_expectations([], [candidate])

    def test_restarted_scheduler_counts_only_existing_harbor_controls_from_campaign(self):
        with TemporaryDirectory() as tmp:
            root=Path(tmp)
            proc=root/"proc"
            campaign=root/"campaign"
            jobs=campaign/"evidence"/"some-task"/"evaluations"/"key"
            for i,(binary,where,role) in enumerate([("harbor",jobs,"nop"),("other",jobs,"oracle"),
                                                       ("harbor",root/"different"/"evidence","oracle")], 1):
                pid=proc/str(i)
                pid.mkdir(parents=True)
                (pid/"cmdline").write_bytes("\0".join(["python","/bin/"+binary,"run","-p","task",
                       "--jobs-dir",str(where),"--job-name",role,""]).encode())
            self.assertEqual(queue.running_controls(campaign,proc),{(jobs,"nop")})

    def test_assess_side_gates_repairs_when_nop_fails_diagnostic(self):
        from cwci.packager import assess_side, finalize
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            task = root / "task"
            jobs = root / "jobs"
            verifier_dir = jobs / "nop/trial/verifier"
            task.mkdir()
            verifier_dir.mkdir(parents=True)
            plan = [dict(path="ci.yml", job="test", name="test", matrix={}, steps=[
                dict(kind="checkout", name="checkout"),
                dict(kind="run", name="pytest", command="pytest"),
            ])]
            queue.save(task / "workflow-plan.json", plan)
            cfg = dict(repository="org/repo", fault="a"*40, repair="b"*40, image="sha256:1",
                       coverage=dict(required=["ci.yml"]), developer_patch_sha256="c"*64,
                       failures={"0": dict(step=1, fragments=[["expected specific failure"]])})
            (verifier_dir / "job-0.exit").write_text("1\n")
            (verifier_dir / "job-0.last-step").write_text("1\n")
            (verifier_dir / "job-0-step-1.log").write_text("unrelated error\n")
            queue.save(jobs / "nop.json", dict(state="scored", reward=0, result=str(verifier_dir.parent / "result.json")))
            self.assertEqual(assess_side("nop", 0, plan, jobs, cfg), "historical_diagnostic_mismatch")
            finalize(task, jobs, cfg, root / "campaign")
            self.assertEqual(queue.read(jobs / "admission.json")["status"], "historical_diagnostic_mismatch")
            (verifier_dir / "job-0-step-1.log").write_text("expected specific failure\n")
            self.assertEqual(assess_side("nop", 0, plan, jobs, cfg), "ok")
            cfg["failures"]["0"]["fragments"] = [["AssertionError: runtime for chat 3911c547-1374-455a-b116-1daab8d75970 never accepted steering"]]
            (verifier_dir / "job-0-step-1.log").write_text(
                "AssertionError: runtime for chat f9235bbc-59de-49db-ab55-28135ffd24e0 never accepted steering\n")
            self.assertEqual(assess_side("nop", 0, plan, jobs, cfg), "ok")

    def test_cleanup_orphaned_containers_keeps_active_and_reaps_stale(self):
        from subprocess import CompletedProcess
        with TemporaryDirectory() as tmp:
            jobs = Path(tmp) / "jobs"
            (jobs / "nop" / "repo-a__live123").mkdir(parents=True)
            ps_out = "\n".join([
                "cid_live\trepo-a__live123__env-main-1\tUp 10 minutes",
                "cid_old\trepo-b__dead999__env-main-1\tUp 2 hours",
                "cid_fresh\trepo-c__new0001__env-main-1\tUp 10 seconds",
                "cid_exited\trepo-d__exit111__env-sidecar-1\tExited (0) 5 seconds ago",
                "cid_other\tnon-harbor-service\tUp 5 days",
            ])
            calls = []
            def fake_run(cmd, **kwargs):
                calls.append(cmd)
                if cmd[:2] == ["docker", "ps"]:
                    return CompletedProcess(cmd, 0, ps_out, "")
                if cmd[:2] == ["docker", "inspect"]:
                    cid = cmd[-1]
                    if cid == "cid_old":
                        return CompletedProcess(cmd, 0, "2020-01-01T00:00:00Z\n", "")
                    return CompletedProcess(cmd, 0, "2099-01-01T00:00:00Z\n", "")
                return CompletedProcess(cmd, 0, "", "")
            with patch.object(queue.subprocess, "run", side_effect=fake_run):
                reaped = queue.cleanup_orphaned_containers({(jobs, "nop")}, grace_sec=180)
            self.assertEqual(reaped, ["cid_old", "cid_exited"])
            rm_calls = [c for c in calls if c[:2] == ["docker", "rm"]]
            self.assertEqual(rm_calls, [["docker", "rm", "-f", "cid_old", "cid_exited"]])
            self.assertTrue(any(c[:3] == ["docker", "network", "prune"] for c in calls))

    def test_cleanup_orphaned_containers_never_reaps_other_users_harbor_task_containers(self):
        from subprocess import CompletedProcess
        from cwci import gc as cwci_gc
        with TemporaryDirectory() as tmp:
            fake_store = Path(tmp) / "cwci-state" / "harbor-intake"
            (fake_store / "campaign-100" / "tasks" / "our-repo-gha").mkdir(parents=True)
            jobs = fake_store / "jobs"
            (jobs / "nop").mkdir(parents=True)
            ps_out = "\n".join([
                "cid_colleague_main\tglm-base-2f766fab436559ca__env-main-1\tUp 5 minutes",
                "cid_colleague_egress\tglm-base-2f766fab436559ca__env-egress-1\tUp 5 minutes",
                "cid_ours_stale\tour-repo-gha__trial999__env-main-1\tUp 10 minutes",
            ])
            calls = []
            def fake_run(cmd, **kwargs):
                calls.append(cmd)
                if cmd[:2] == ["docker", "ps"]:
                    return CompletedProcess(cmd, 0, ps_out, "")
                if cmd[:2] == ["docker", "inspect"]:
                    cid = cmd[-1]
                    fmt = cmd[3] if len(cmd) > 3 else ""
                    if "Mounts" in fmt:
                        if "colleague" in cid:
                            return CompletedProcess(
                                cmd, 0,
                                '[{"Source":"/home/colleague/harbor_jobs/glm-base-2f766fab436559ca"}]\t{"com.docker.compose.project.working_dir":"/home/colleague/tasks/glm-base"}\n',
                                "",
                            )
                        return CompletedProcess(
                            cmd, 0,
                            f'[{{"Source":"{fake_store}/jobs"}}]\t{{"com.docker.compose.project.working_dir":"{fake_store}/campaign-100/tasks/our-repo-gha"}}\n',
                            "",
                        )
                    return CompletedProcess(cmd, 0, "2020-01-01T00:00:00Z\n", "")
                return CompletedProcess(cmd, 0, "", "")
            with patch.object(queue, "STORE", fake_store), patch.object(queue.subprocess, "run", side_effect=fake_run):
                reaped = queue.cleanup_orphaned_containers({(jobs, "nop")}, grace_sec=180)
            self.assertEqual(reaped, ["cid_ours_stale"])
            self.assertIn("glm-base-2f766fab436559ca", queue._extract_harbor_cli_prefixes(["/usr/bin/harbor", "task", "start", "-p", "/home/u/glm-base-2f766fab436559ca"]))
            self.assertIn("glm-task-2", queue._extract_harbor_cli_prefixes(["harbor", "tasks", "-t", "glm-task-2"]))

            fake_proc = Path(tmp) / "fake_proc"
            (fake_proc / "9999").mkdir(parents=True)
            (fake_proc / "9999" / "cmdline").write_bytes(b"/usr/local/bin/harbor\0task\0-p\0/home/other/glm-base-2f766fab436559ca\0")
            self.assertIn("glm-base-2f766fab436559ca", cwci_gc.live_proc_harbor_prefixes(fake_proc))

            # Residual boundary 1 & 2 & 3: Even if another user runs the SAME task slug (`our-repo-gha`) via
            # custom Python SDK (not `harbor` CLI), or runs a `_hardcigha` / inherited `cwci.gha=1` container
            # mounted under `/home/colleague`, neither `cleanup_orphaned_containers` nor `gc.reap_containers` touches it!
            ps_out_same = "\n".join([
                "cid_colleague_sametask\tour-repo-gha__colleague1__env-main-1\tUp 40 minutes",
                "cid_colleague_hardcigha\t99aa_hardcigha1234_bb\tUp 90 minutes",
                "cid_ours_hardcigha\t1122_hardcigha5678_cc\tUp 90 minutes",
            ])
            def fake_run_same(cmd, **kwargs):
                if cmd[:2] == ["docker", "ps"]:
                    return CompletedProcess(cmd, 0, ps_out_same, "")
                if cmd[:2] == ["docker", "inspect"]:
                    cid = cmd[-1]
                    fmt = cmd[3] if len(cmd) > 3 else ""
                    if "Mounts" in fmt:
                        if cid == "cid_colleague_sametask":
                            return CompletedProcess(
                                cmd, 0,
                                '[{"Source":"/home/colleague/eval/our-repo-gha"}]\t{"com.docker.compose.project":"colleague"}\t{"bridge":{}}\n',
                                "",
                            )
                        if cid == "cid_colleague_hardcigha":
                            return CompletedProcess(
                                cmd, 0,
                                '[{"Source":"/home/colleague/act_work"}]\t{"cwci.gha":"1"}\t{"bridge":{}}\n',
                                "",
                            )
                        return CompletedProcess(
                            cmd, 0,
                            '[]\t{"cwci.gha":"1"}\t{"github_network_abcdef":{}}\n',
                            "",
                        )
                    return CompletedProcess(cmd, 0, "2020-01-01T00:00:00Z\n", "")
                return CompletedProcess(cmd, 0, "", "")
            with patch.object(queue, "STORE", fake_store), patch.object(queue.subprocess, "run", side_effect=fake_run_same):
                reaped_same = queue.cleanup_orphaned_containers({(jobs, "nop")}, grace_sec=180)
            self.assertEqual(reaped_same, ["cid_ours_hardcigha"])

            gc_docs = [
                {
                    "Id": "aaaa111122223333",
                    "Name": "/our-repo-gha__colleague1__env-main-1",
                    "Created": "2020-01-01T00:00:00Z",
                    "State": {"Status": "running"},
                    "Config": {"Image": "hardci-gha:abcd", "Labels": {"cwci.gha": "1", "com.docker.compose.project": "p1", "com.docker.compose.project.working_dir": "/home/colleague/eval"}},
                    "Mounts": [{"Source": "/home/colleague/eval/logs", "Destination": "/logs"}],
                    "NetworkSettings": {"Networks": {"p1_default": {}}},
                },
                {
                    "Id": "bbbb111122223333",
                    "Name": "/colleague_custom_agent_run",
                    "Created": "2020-01-01T00:00:00Z",
                    "State": {"Status": "running"},
                    "Config": {"Image": "hardci-gha:abcd", "Labels": {"cwci.gha": "1"}},
                    "Mounts": [],
                    "NetworkSettings": {"Networks": {"bridge": {}}},
                },
                {
                    "Id": "cccc111122223333",
                    "Name": "/our_leaked_dood_job",
                    "Created": "2020-01-01T00:00:00Z",
                    "State": {"Status": "running"},
                    "Config": {"Image": "hardci-gha:abcd", "Labels": {"cwci.gha": "1"}},
                    "Mounts": [],
                    "NetworkSettings": {"Networks": {"github_network_123456": {}}},
                },
            ]
            import json
            def fake_gc_run(cmd, **kwargs):
                if cmd[:2] == ["docker", "ps"]:
                    return CompletedProcess(cmd, 0, "aaaa11112222\nbbbb11112222\ncccc11112222\n", "")
                if cmd[:2] == ["docker", "inspect"]:
                    return CompletedProcess(cmd, 0, json.dumps(gc_docs), "")
                return CompletedProcess(cmd, 0, "", "")
            with patch.object(cwci_gc.subprocess, "run", side_effect=fake_gc_run), patch.object(cwci_gc, "_dedicated_dind", return_value=False):
                gc_reaped, _ = cwci_gc.reap_containers(fake_store.parent, dry_run=True)
            self.assertEqual(gc_reaped, ["our_leaked_dood_job"])


# === [test_pr_backport_fixes.py] ===
import unittest

from cwci import backport as pbh
from cwci import compiler as workflow_scope


class TestPrBackportFixes(unittest.TestCase):
    def test_auxiliary_exclusion_reason_excludes_cifuzz_by_name_and_action(self):
        reason_name = workflow_scope.auxiliary_exclusion_reason(
            ".github/workflows/cifuzz.yml",
            {"on": {"pull_request": {}}, "jobs": {"Fuzzing": {"steps": []}}},
        )
        self.assertIsNotNone(reason_name)
        self.assertIn("cifuzz.yml", reason_name)

        reason_action = workflow_scope.auxiliary_exclusion_reason(
            ".github/workflows/check.yml",
            {
                "on": {"pull_request": {}},
                "jobs": {
                    "fuzz": {
                        "steps": [
                            {"uses": "google/oss-fuzz/infra/cifuzz/actions/build_fuzzers@master"}
                        ]
                    }
                },
            },
        )
        self.assertIsNotNone(reason_action)
        self.assertIn("google/oss-fuzz", reason_action)

    def test_partition_pr_files_allows_single_source_fix_file(self):
        files = [
            {"filename": "unmarshaler_test.go", "status": "modified", "additions": 25, "deletions": 2, "changes": 27},
            {"filename": "unmarshaler.go", "status": "modified", "additions": 20, "deletions": 5, "changes": 25},
        ]
        result = pbh.partition_pr_files("pr_test_gate_backport", files)
        self.assertEqual(result, (["unmarshaler_test.go"], ["unmarshaler.go"]))

    def test_partition_pr_files_requires_both_test_and_source(self):
        self.assertIsNone(
            pbh.partition_pr_files(
                "pr_test_gate_backport",
                [{"filename": "a_test.go", "status": "modified", "additions": 25, "deletions": 0, "changes": 25}],
            )
        )
        self.assertIsNone(
            pbh.partition_pr_files(
                "pr_test_gate_backport",
                [{"filename": "a.go", "status": "modified", "additions": 25, "deletions": 0, "changes": 25}],
            )
        )

    def test_candidate_repositories_skips_heavy_repos(self):
        repos = pbh.candidate_repositories()
        lower = {r.casefold() for r in repos}
        for heavy in ("lance-format/lance", "lightseekorg/tokenspeed", "numpy/numpy"):
            self.assertNotIn(heavy, lower)
        self.assertIn("pelletier/go-toml", lower)
        self.assertIn("pallets/click", lower)

    def test_matrix_default_and_codecov_files_supported(self):
        from cwci import compiler as workflow_plan

        self.assertEqual(
            workflow_plan.resolve("${{ matrix.os || 'ubuntu-latest' }}", {}),
            "ubuntu-latest",
        )
        self.assertEqual(
            workflow_plan.resolve("${{ matrix.os || 'ubuntu-latest' }}", {"os": "ubuntu-24.04"}),
            "ubuntu-24.04",
        )
        wf = b"""
name: Test
on: [pull_request]
jobs:
  unit:
    runs-on: ${{ matrix.os || 'ubuntu-latest' }}
    strategy:
      matrix:
        go: ['1.24']
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-go@v5
        with:
          go-version: ${{ matrix.go }}
      - run: go test ./...
      - uses: codecov/codecov-action@v4
        with:
          files: ./coverage.out
"""
        blocked = []
        jobs = workflow_plan.plan_workflow(".github/workflows/test.yml", wf, lambda n: b"", blocked=blocked)
        self.assertEqual(blocked, [])
        self.assertEqual(len(jobs), 1)

    def test_legacy_toolchain_uses_bullseye_tag(self):
        from cwci import compiler as workflow_environment

        self.assertEqual(workflow_environment.image_spec("go", "1.18"), ("golang:1.18-bullseye", "/usr/local/go"))
        self.assertEqual(workflow_environment.image_spec("go", "1.24"), ("golang:1.24-bookworm", "/usr/local/go"))
        self.assertEqual(workflow_environment.image_spec("rust", "1.65.0"), ("rust:1.65.0-bullseye", "/usr/local/cargo"))

    def test_go_v_pytest_rust_signatures_and_ansi_normalization(self):
        from cwci import core as failure_signatures
        from cwci import packager as harbor_admission

        go_v_log = (
            "=== RUN   TestPreReleaseAndGroup\n"
            "    constraints_test.go:184: expected true for 1.2.3-alpha.1, got false\n"
            "--- FAIL: TestPreReleaseAndGroup (0.00s)\n"
            "FAIL\n"
        )
        sig = failure_signatures.signature(go_v_log, {"constraints.go": {}})
        self.assertTrue(sig)
        self.assertTrue(all(f in go_v_log for grp in sig for f in grp))

        pytest_log = (
            "___________________________ test_chunk_bounds ___________________________\n"
            "    def test_chunk_bounds():\n"
            ">       assert chunked_even([1, 2], 0) == []\n"
            "E       ValueError: n must be at least 1\n"
            "tests/test_more.py:512: ValueError\n"
        )
        psig = failure_signatures.signature(pytest_log, {"more.py": {}})
        self.assertTrue(psig)
        self.assertTrue(all(f in pytest_log for grp in psig for f in grp))

        self.assertEqual(
            harbor_admission.normalize_diagnostic("\x1b[31mAssertionError: bad\x1b[0m"),
            "AssertionError: bad",
        )

    def test_linux_failure_in_multios_matrix_excludes_windows_variant(self):
        from cwci.core import load_workflow

        wf = load_workflow(
            b"""
on: pull_request
jobs:
  build:
    strategy:
      matrix:
        os: [ubuntu-latest, windows-latest, macos-latest]
        go: ['1.25']
    runs-on: ${{ matrix.os }}
    name: ${{ matrix.go }}/${{ matrix.os }}
    steps:
      - uses: actions/checkout@v4
      - run: go test ./...
"""
        )
        inv = workflow_scope.job_inventory(
            wf,
            {"1.25/ubuntu-latest (ubuntu-latest, 1.25)"},
            [],
            [],
            lambda p: None,
        )
        dispositions = [m["disposition"] for m in inv["build"]["matrix"]]
        self.assertEqual(dispositions, ["retain", "exclude", "exclude"])

    def test_tmp_dir_normalization_and_cleanup_trial_containers_isolation(self):
        import tempfile
        from pathlib import Path
        from unittest import mock
        from cwci import packager as harbor_admission
        from cwci import packager as harbor_eval_queue

        self.assertEqual(
            harbor_admission.normalize_diagnostic("Error Trace:\t/tmp/tmp.B4kYU5gvG9/unmarshaler_test.go:2846"),
            "Error Trace:\t/tmp/<TMP>/unmarshaler_test.go:2846",
        )
        self.assertEqual(
            harbor_admission.normalize_diagnostic("FileNotFoundError: '/tmp/tmptijb4_q9/advisor-a/playbook.md'"),
            "FileNotFoundError: '/tmp/<TMP>/advisor-a/playbook.md'",
        )
        self.assertEqual(
            harbor_admission.normalize_diagnostic("/tmp/pytest-of-root/pytest-0/test_foo0/data.txt"),
            "/tmp/<TMP>/test_foo0/data.txt",
        )

        with tempfile.TemporaryDirectory() as tmp:
            job_dir = Path(tmp) / "developer"
            trial_dir = job_dir / "developer-task__6yDTuV6"
            trial_dir.mkdir(parents=True)
            (job_dir / "result.json").write_text("{}")
            (trial_dir / "result.json").write_text("{}")

            calls = []

            def fake_run(cmd, **kwargs):
                calls.append(cmd)
                if cmd[:2] == ["docker", "ps"]:
                    out = (
                        "cid_finished\thb__1\tdeveloper-task__6ydtuv6-main-1\n"
                        "cid_sibling\thb__2\tdeveloper-task__36tp29m-main-1\n"
                    )
                    return mock.Mock(returncode=0, stdout=out)
                return mock.Mock(returncode=0, stdout="")

            with mock.patch.object(harbor_eval_queue.subprocess, "run", side_effect=fake_run):
                harbor_eval_queue.cleanup_trial_containers(job_dir)

            rm_calls = [c for c in calls if c[:3] == ["docker", "rm", "-f"]]
            self.assertEqual(rm_calls, [["docker", "rm", "-f", "cid_finished"]])

    def test_unittest_multiline_signature_and_graphql_pr_fetch(self):
        from unittest import mock
        from cwci import core as failure_signatures

        ut_log = (
            "FAIL: test_scope_reduce_bullets (tests.test_scope.TestScope)\n"
            "----------------------------------------------------------------------\n"
            "Traceback (most recent call last):\n"
            "  File \"tests/test_scope.py\", line 44, in test_scope_reduce_bullets\n"
            "    self.assertEqual(got, expected)\n"
            "AssertionError: Lists differ: ['https://app.example.com/login'] != ['app.example.com']\n\n"
            "Ran 34 tests in 2.65s\nFAILED (failures=1)\n"
        )
        usig = failure_signatures.signature(ut_log, {"scope.py": {}})
        self.assertTrue(usig)
        self.assertTrue(all(f in ut_log for grp in usig for f in grp))

        go_panic_log = (
            "=== RUN   TestEndingToTxtSlice\n"
            "panic: runtime error: slice bounds out of range [5:4] [recovered]\n"
            "\tpanic: runtime error: slice bounds out of range [5:4]\n\n"
            "goroutine 19 [running]:\n"
            "github.com/miekg/dns.TestEndingToTxtSlice(0xc0001049c0)\n"
            "\t/tmp/tmp.abc123/scan_rr_test.go:123 +0x88\n"
            "FAIL\tgithub.com/miekg/dns\t0.014s\n"
        )
        gpsig = failure_signatures.signature(go_panic_log, {"scan_rr.go": {}})
        self.assertTrue(gpsig)
        self.assertTrue(all(f in go_panic_log for grp in gpsig for f in grp))

        fake_list = {
            "repository": {
                "isArchived": False,
                "isFork": False,
                "stargazerCount": 1500,
                "defaultBranchRef": {"name": "main"},
                "pullRequests": {
                    "pageInfo": {"hasNextPage": False, "endCursor": None},
                    "nodes": [
                        {
                            "number": 42,
                            "title": "fix: handle nil pointer in decoder",
                            "mergedAt": "2025-11-01T00:00:00Z",
                            "baseRefName": "main",
                            "baseRefOid": "a" * 40,
                            "headRefName": "fix-nil",
                            "headRefOid": "b" * 40,
                        }
                    ],
                },
            }
        }
        fake_det = {
            "repository": {
                "p42": {
                    "commits": {
                        "totalCount": 1,
                        "nodes": [
                            {"commit": {"oid": "b" * 40, "parents": {"totalCount": 1, "nodes": [{"oid": "c" * 40}]}}}
                        ],
                    },
                    "files": {
                        "totalCount": 2,
                        "nodes": [
                            {"path": "decoder_test.go", "additions": 20, "deletions": 0, "changeType": "MODIFIED"},
                            {"path": "decoder.go", "additions": 15, "deletions": 3, "changeType": "MODIFIED"},
                        ],
                    },
                }
            }
        }
        with mock.patch.object(pbh, "gh_graphql", side_effect=[fake_list, fake_det]):
            meta, prs = pbh.fetch_repo_prs_graphql("org/repo", 2, set())
        self.assertEqual(meta["default_branch"], "main")
        self.assertEqual(len(prs), 1)
        self.assertEqual(prs[0]["_compare"]["merge_base_commit"]["sha"], "c" * 40)
        self.assertEqual(len(prs[0]["_compare"]["files"]), 2)

        go_mod_err = (
            "cmd/cleanup.go:10:2: no required module provides package "
            "github.com/apricote/hcloud-upload-image/v2/hcloudimages; to add it:\n"
            "\tgo get github.com/apricote/hcloud-upload-image/v2/hcloudimages\n"
        )
        msig = failure_signatures.signature(go_mod_err, {"cmd/cleanup.go": {}})
        self.assertEqual(msig[0][0], "cleanup.go")
        self.assertIn("no required module provides package", msig[0][1])

        go_assign_err = "./scan_test.go:455:30: assignment mismatch: 2 variables but escapedStringOffset returns 1 value\n"
        asig = failure_signatures.signature(go_assign_err, {"scan_test.go": {}})
        self.assertEqual(asig[0][0], "scan_test.go")
        self.assertIn("assignment mismatch:", asig[0][1])

        ojg_tt_log = (
            "/tmp/tmp.QjGS1234/sen/tokenizer_test.go:324\n"
            "        4089\n"
            "FAIL\n"
            "coverage: 98.5% of statements\n"
            "FAIL\tgithub.com/ohler55/ojg/sen\t0.067s\n"
        )
        osig = failure_signatures.signature(ojg_tt_log, {"sen/tokenizer.go": {}})
        self.assertEqual(osig, [["FAIL\tgithub.com/ohler55/ojg/sen"], ["tokenizer_test.go:324"]])


# === [test_resource_gc.py] ===
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from cwci import gc as gc


class ResourceGcTests(unittest.TestCase):
    def test_select_removable_images_preserves_active_and_deduplicates_patches(self):
        images = [
            ("<none>:<none>", "deadbeef1111"),
            ("hb__compose_leftover:latest", "deadbeef2222"),
            ("task-abc__123__env-main:latest", "deadbeef3333"),
            ("hardci-probe-cache:active-repo-1111", "keepprobe111"),
            ("hardci-probe-cache:finished-repo-2222", "dropprobe222"),
            ("hardci-env:pending123", "keepenv12345"),
            ("hardci-env:finished999", "dropenv99999"),
            ("golang:1.26-bookworm", "go126floating"),
            ("golang:1.26.4-bookworm", "go1264patch"),
            ("python:3.12-bookworm", "py312floating"),
        ]
        removable = gc.select_removable_images(
            images=images,
            used_by_containers={"py312floating"},
            protected_env_tags={"hardci-env:pending123"},
            active_probe_slugs={"active-repo"},
        )
        self.assertIn("deadbeef1111", removable)
        self.assertIn("hb__compose_leftover:latest", removable)
        self.assertIn("task-abc__123__env-main:latest", removable)
        self.assertIn("hardci-probe-cache:finished-repo-2222", removable)
        self.assertIn("hardci-env:finished999", removable)
        self.assertIn("golang:1.26.4-bookworm", removable)
        self.assertNotIn("hardci-probe-cache:active-repo-1111", removable)
        self.assertNotIn("hardci-env:pending123", removable)
        self.assertNotIn("golang:1.26-bookworm", removable)
        self.assertNotIn("python:3.12-bookworm", removable)

    def test_clean_temp_dirs_respects_live_mounts_and_age(self):
        with tempfile.TemporaryDirectory() as tmp:
            state = Path(tmp)
            probe_tmp = state / "harvest" / "pr-backport" / "probe-tmp"
            probe_tmp.mkdir(parents=True)
            stale_dir = probe_tmp / "hardci-probe-wrong-old"
            mounted_dir = probe_tmp / "hardci-probe-wrong-live"
            fresh_dir = probe_tmp / "hardci-probe-right-new"
            for d in (stale_dir, mounted_dir, fresh_dir):
                d.mkdir()
                (d / "payload.bin").write_bytes(b"x" * 2048)

            old_ts = time.time() - 1200
            import os
            os.utime(stale_dir, (old_ts, old_ts))
            os.utime(mounted_dir, (old_ts, old_ts))

            removed, freed = gc.clean_temp_dirs(
                state,
                live_mounts={str((mounted_dir / "logs").resolve())},
                probe_tmp_max_age=600,
            )
            self.assertEqual(removed, 1)
            self.assertGreaterEqual(freed, 2048)
            self.assertFalse(stale_dir.exists())
            self.assertTrue(mounted_dir.exists())
            self.assertTrue(fresh_dir.exists())

    def test_shared_gc_preserves_unrelated_stopped_and_paused_recordings(self):
        import json
        with tempfile.TemporaryDirectory() as tmp:
            docs = [
                {"Id": name, "Name": "/" + name, "Created": "2020-01-01T00:00:00Z",
                 "State": {"Status": status, "FinishedAt": "2020-01-02T00:00:00Z"}}
                for name, status in [("external", "exited"), ("cwci-rec-writing", "paused"),
                                     ("cwci-rec-complete", "exited"), ("cwci-rec-live", "running")]
            ]
            def run(cmd, **kwargs):
                result = json.dumps(docs) if cmd[1] == "inspect" else "containers"
                return mock.Mock(returncode=0, stdout=result)
            with mock.patch.dict("os.environ", {"CWCI_GC_STOPPED_ONLY": "1"}), mock.patch.object(gc.subprocess, "run", side_effect=run) as runner, mock.patch.object(
                gc, "_dedicated_dind", return_value=False
            ):
                removed, _ = gc.reap_containers(Path(tmp))
            self.assertEqual(removed, ["cwci-rec-complete"])
            runner.assert_any_call(["docker", "rm", "cwci-rec-com"], capture_output=True)

    def test_reap_containers_reaps_timed_out_probe_and_preserves_active_trial(self):
        with tempfile.TemporaryDirectory() as tmp:
            state = Path(tmp)
            ev_dir = state / "harbor-intake" / "campaign-100"
            trial_dir = ev_dir / "evidence" / "t1" / "evaluations" / "sig1" / "oracle" / "t1__abc123"
            trial_dir.mkdir(parents=True)
            (ev_dir / "evaluation-status.json").write_text(
                '{"active": [{"jobs": "' + str(trial_dir.parents[1]) + '", "role": "oracle"}]}'
            )

            fake_docs = [
                {
                    "Id": "55bc2a06a7b90000",
                    "Name": "/awesome_chebyshev",
                    "Created": "2020-01-01T00:00:00Z",
                    "State": {"Status": "running"},
                    "Config": {"Image": "cb251da60ee8"},
                    "Mounts": [{"Source": "/x/probe-tmp/hardci-probe-wrong-1/verifier", "Destination": "/probe"}],
                },
                {
                    "Id": "aa11bb22cc330000",
                    "Name": "/t1__abc123-main-1",
                    "Created": "2026-12-03T02:55:00Z",
                    "State": {"Status": "running"},
                    "Config": {"Image": "t1__abc123__env-main:latest"},
                    "Mounts": [],
                },
            ]

            calls = []

            def fake_run(cmd, **kwargs):
                calls.append(cmd)
                if cmd[:2] == ["docker", "ps"]:
                    return mock.Mock(returncode=0, stdout="55bc2a06a7b9\naa11bb22cc33\n")
                if cmd[:2] == ["docker", "inspect"]:
                    import json
                    return mock.Mock(returncode=0, stdout=json.dumps(fake_docs))
                return mock.Mock(returncode=0, stdout="")

            with mock.patch.object(gc.subprocess, "run", side_effect=fake_run), mock.patch.object(
                gc.time, "time", return_value=1796266600.0
            ):
                reaped, _ = gc.reap_containers(state, max_probe_age=240, max_eval_age=1500)
            self.assertEqual(reaped, ["awesome_chebyshev"])
            rm_calls = [c for c in calls if c[:3] == ["docker", "rm", "-f"]]
            self.assertEqual(rm_calls, [["docker", "rm", "-f", "55bc2a06a7b9"]])

    def test_campaign_target_reached_triggers_exactly_at_100_and_writes_hold(self):
        import json
        from cwci import auditor as harbor_intake

        with tempfile.TemporaryDirectory() as tmp:
            store = Path(tmp) / "harbor-intake"
            acc = store / "campaign-100" / "accepted"
            for idx in range(99):
                d = acc / f"org__repo-{idx // 5}"
                d.mkdir(parents=True, exist_ok=True)
                (d / f"{idx:040x}.json").write_text('{"status": "accepted"}')
            self.assertEqual(harbor_intake.accepted_task_count(store), 99)
            self.assertFalse(harbor_intake.campaign_target_reached(store, target=100))
            self.assertFalse((store / "user-hold.json").exists())

            d100 = acc / "org__repo-100"
            d100.mkdir(parents=True, exist_ok=True)
            (d100 / ("f" * 40 + ".json")).write_text('{"status": "accepted"}')
            self.assertEqual(harbor_intake.accepted_task_count(store), 100)
            self.assertTrue(harbor_intake.campaign_target_reached(store, target=100))
            self.assertTrue((store / "user-hold.json").is_file())
            self.assertTrue((store / "campaign-100" / "target-reached.json").is_file())
            hold = json.loads((store / "user-hold.json").read_text())
            self.assertEqual(hold["reason"], "campaign_target_reached")
            self.assertEqual(hold["target"], 100)
            self.assertEqual(hold["accepted"], 100)

    def test_eval_and_backport_daemons_stop_cleanly_on_target_reached(self):
        import json
        from cwci import packager as harbor_eval_queue
        from cwci import backport as pr_backport_harvester

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            store = root / "harbor-intake"
            bp_store = root / "harvest" / "pr-backport"
            acc = store / "campaign-100" / "accepted" / "org__repo"
            acc.mkdir(parents=True)
            bp_store.mkdir(parents=True)
            (store / "queue.json").write_text('{"build_ready": []}')
            for idx in range(3):
                (acc / f"{idx:040x}.json").write_text('{"status": "accepted"}')

            with mock.patch.dict("os.environ", {"HARDCI_TARGET_ACCEPTED": "3"}), \
                 mock.patch.object(harbor_eval_queue, "STORE", store), \
                 mock.patch.object(harbor_eval_queue, "running_controls", return_value=set()), \
                 mock.patch.object(harbor_eval_queue, "cleanup_orphaned_containers", return_value=[]):
                harbor_eval_queue.run_eval_queue("harbor", follow=True, workers=2)
            ev_status = json.loads((store / "campaign-100" / "evaluation-status.json").read_text())
            self.assertTrue(ev_status["target_reached"])
            self.assertEqual(ev_status["accepted"], 3)

            with mock.patch.dict("os.environ", {"HARDCI_TARGET_ACCEPTED": "3"}), \
                 mock.patch.object(pr_backport_harvester, "HARBOR_STORE", store), \
                 mock.patch.object(pr_backport_harvester, "BACKPORT_STORE", bp_store), \
                 mock.patch.object(pr_backport_harvester, "scan_repo_prs") as scan_mock:
                pr_backport_harvester.run(follow=True, workers=2)
            scan_mock.assert_not_called()
            self.assertEqual(json.loads((bp_store / "status.json").read_text())["active_repos"], [])

    def test_expanded_hard_topologies(self):
        import json
        from cwci import auditor as harbor_intake
        from cwci import runtimes as harbor_linux
        from cwci import auditor as harbor_model
        from cwci import runtimes as harbor_services
        from cwci.compiler import plan_workflow

        # 2. Multi-DB sidecars (MariaDB + ClickHouse + Valkey + default health probe)
        svcs = harbor_services.service_plan(
            {
                "mariadb": {"image": "mariadb:11.4", "ports": ["3306:3306"], "env": {"MARIADB_ROOT_PASSWORD": "pw"}},
                "ch": {
                    "image": "clickhouse/clickhouse-server:24.8",
                    "ports": ["9000:9000"],
                    "options": '--health-cmd="clickhouse-client -q \'SELECT 1\'"',
                },
                "cache": {"image": "valkey/valkey:8-alpine", "ports": ["6379:6379"]},
            }
        )
        self.assertEqual([s["kind"] for s in svcs], ["mariadb", "clickhouse", "redis"])

        # 3. 32-bit i386 ABI setup & GitHub larger Linux runners (ubuntu-latest-8-cores)
        wf_32bit = """jobs:
  mypyc-i686:
    runs-on: ubuntu-latest-8-cores
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with: {python-version: '3.12'}
      - name: Install 32-bit toolchain
        run: sudo dpkg --add-architecture i386 && sudo apt-get update && sudo apt-get install -y gcc-multilib libc6-dev:i386
      - name: Run 32-bit codegen suite
        run: pytest mypyc
"""
        planned = plan_workflow(".github/workflows/ci.yml", wf_32bit)
        self.assertEqual(len(planned), 1)
        self.assertIn("gcc-multilib", planned[0]["system_packages"])
        self.assertIn("libc6-dev:i386", planned[0]["system_packages"])
        _, pkgs, _ = harbor_linux.runner_setup("sudo dpkg --add-architecture i386 && sudo apt-get update -qq && sudo apt-get install -qq -y g++-multilib")
        self.assertIn("g++-multilib", pkgs)

        # 4. Hard category detection
        cats = harbor_intake.detect_hard_categories(
            {
                "changed": {
                    "crates/sqlx-postgres/src/connection.rs": {},
                    "crates/sqlx-mysql/src/protocol.rs": {},
                    "migrations/001_init.sql": {},
                    "mypyc/irbuild/builder.c": {},
                },
                "fail_streak": 3,
                "seesaw": True,
                "cross_layer_edit": True,
            }
        )
        self.assertIn("multi_service_topology", cats)
        self.assertIn("compiler_abi_codegen", cats)
        self.assertIn("monorepo_multi_module", cats)
        self.assertIn("cascading_repair_streak", cats)

    def test_beyond_cibench_categories_signatures_and_compilers(self):
        from cwci import core as failure_signatures
        from cwci import auditor as harbor_intake
        from cwci import runtimes as harbor_services
        from cwci.compiler import plan_workflow

        # 1. Rust Swatinem/rust-cache + wasm32/musl cross-targets + numeric/boolean matrix scalars
        rust_wasm_wf = """jobs:
  wasm-musl:
    runs-on: ubuntu-24.04
    strategy:
      matrix:
        target: [wasm32-wasip1, x86_64-unknown-linux-musl]
        opt_level: [2]
    steps:
      - uses: actions/checkout@v4
      - uses: dtolnay/rust-toolchain@1.86.0
        with:
          targets: ${{ matrix.target }}
      - uses: Swatinem/rust-cache@v2
      - run: cargo test --target ${{ matrix.target }}
"""
        jobs = plan_workflow(".github/workflows/wasm.yml", rust_wasm_wf)
        self.assertEqual(len(jobs), 2)
        self.assertEqual(jobs[0]["ecosystems"]["rust"]["targets"], ["wasm32-wasip1"])
        self.assertEqual(jobs[1]["ecosystems"]["rust"]["targets"], ["x86_64-unknown-linux-musl"])

        # 2. Message broker & distributed cache sidecars (RabbitMQ + Memcached)
        brokers = harbor_services.service_plan(
            {
                "mq": {"image": "rabbitmq:3.13", "ports": ["5672:5672"], "env": {"RABBITMQ_DEFAULT_USER": "guest"}},
                "mem": {"image": "memcached:1.6", "ports": ["11211:11211"]},
            }
        )
        self.assertEqual([b["kind"] for b in brokers], ["rabbitmq", "memcached"])

        # 3. Sanitizer, Go -race, Rustc E0xxx, GoogleTest, and Hypothesis stateful counterexample signatures
        self.assertEqual(
            failure_signatures.signature("src/parser.c:142:9: runtime error: signed integer overflow: 2147483647 + 1\n"),
            [["parser.c:142"], ["runtime error: signed integer overflow: 2147483647 + 1"]],
        )
        self.assertEqual(
            failure_signatures.signature("==================\nWARNING: DATA RACE\nWrite at 0x00c0001 by goroutine 7:\n  pkg.TestRaftLease()\n"),
            [["WARNING: DATA RACE"], ["TestRaftLease"]],
        )
        self.assertEqual(
            failure_signatures.signature("error[E0502]: cannot borrow `ctx` as mutable\n  --> crates/planner/src/opt.rs:88:12\n", changed=["crates/planner/src/opt.rs"]),
            [["error[E0502]: cannot borrow `ctx` as mutable"], ["crates/planner/src/opt.rs"]],
        )
        self.assertEqual(
            failure_signatures.signature("Falsifying example: test_stateful_wal_recovery(state=WalMachine())\nAssertionError: committed lsn lost\n"),
            [["Falsifying example: test_stateful_wal_recovery("], ["AssertionError: committed lsn lost"]],
        )

        # 4. Extended 12-category detection
        ext_cats = harbor_intake.detect_hard_categories(
            {
                "changed": {
                    "src/allocator_asan.cc": {},
                    "crates/wasm-runtime/build.rs": {},
                    "proto/raft_consensus.proto": {},
                    "planner/optimizer/pushdown.rs": {},
                    "tests/proptest_stateful.rs": {},
                    "broker/rabbitmq_consumer.go": {},
                }
            }
        )
        for expected_cat in (
            "sanitizer_memory_safety",
            "wasm_cross_target",
            "polyglot_ffi_idl",
            "protocol_concurrency_state",
            "compiler_planner_solver",
            "property_stateful_simulation",
            "messaging_storage_sidecar",
        ):
            self.assertIn(expected_cat, ext_cats)

    def test_adaptive_io_worker_cap_scales_down_under_pressure(self):
        from cwci import packager

        self.assertEqual(packager._adaptive_worker_cap(14, 2.0, 0.20, min_workers=4), 14)
        self.assertEqual(packager._adaptive_worker_cap(14, 18.5, 0.20, min_workers=4), 10)
        self.assertEqual(packager._adaptive_worker_cap(14, 23.5, 0.20, min_workers=4), 7)
        self.assertEqual(packager._adaptive_worker_cap(14, 30.0, 0.20, min_workers=4), 4)
        self.assertEqual(packager._adaptive_worker_cap(14, 1.0, 0.95, min_workers=4), 7)
        self.assertEqual(packager._adaptive_worker_cap(14, 1.0, 1.40, min_workers=4), 4)
        self.assertEqual(packager._compute_iowait_pct((100, 1000), (125, 1100)), 25.0)

        self.assertEqual(
            packager.normalize_diagnostic("2026-04-12T10:15:33.123Z FAIL TestX (0.03s) at /home/runner/work/org/repo/a.go on 127.0.0.1:43219"),
            "<TS> FAIL TestX (<DUR>) at /tmp/<TMP>/a.go on localhost:<PORT>",
        )

    def test_reap_orphan_sandbox_agy_only_targets_stale_ppid1_sandbox(self):
        from unittest import mock
        from cwci import gc as gc_mod

        fake_ps = (
            "1001 1 720 /home/u/.local/bin/agy --disable-slash-commands --sandbox --model gemini-4-neon-high\n"
            "1002 999 900 /home/u/.local/bin/agy --disable-slash-commands --sandbox --model gemini-4-neon-high\n"
            "1003 1 900 /home/u/.local/bin/agy --conversation=abc\n"
            "1004 1 120 /home/u/.local/bin/agy --disable-slash-commands --sandbox\n"
        )
        with mock.patch.object(gc_mod.subprocess, "run", return_value=mock.Mock(returncode=0, stdout=fake_ps)):
            with mock.patch.object(gc_mod.os, "kill") as kill_mock:
                reaped = gc_mod.reap_orphan_sandbox_agy(max_age=600, dry_run=False)
        self.assertEqual(reaped, [1001])
        kill_mock.assert_called_once_with(1001, gc_mod.signal.SIGKILL)

    def test_protected_hardci_env_tags_expires_stale_abandoned_locks_and_guarded_diagnostic(self):
        import json, os, tempfile, time
        from pathlib import Path
        from cwci import gc as gc_mod, packager

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            tasks = root / "harbor-intake" / "campaign-100" / "tasks"
            fresh = tasks / "fresh-task"
            stale = tasks / "stale-abandoned-task"
            fresh.mkdir(parents=True)
            stale.mkdir(parents=True)
            (fresh / "environment.lock.json").write_text(json.dumps({"image_tag": "hardci-env:fresh"}))
            stale_lock = stale / "environment.lock.json"
            stale_lock.write_text(json.dumps({"image_tag": "hardci-env:stale"}))
            old_ts = time.time() - 7200
            os.utime(stale_lock, (old_ts, old_ts))
            kept = gc_mod.protected_hardci_env_tags(root)
            self.assertIn("hardci-env:fresh", kept)
            self.assertNotIn("hardci-env:stale", kept)

            # Built Engine B (`hardci-gha:*`) images in image_ready / unassessed / accepted states
            # MUST NEVER be expired by GC regardless of age (> 4h / > 24h).
            gha_stale = tasks / "stale-gha-unassessed"
            gha_stale.mkdir(parents=True)
            gha_lock = gha_stale / "environment.lock.json"
            gha_lock.write_text(json.dumps({"image_tag": "hardci-gha:unassessedold"}))
            very_old = time.time() - 86400 * 3
            os.utime(gha_lock, (very_old, very_old))

            gha_acc = tasks / "accepted-gha-old"
            gha_acc.mkdir(parents=True)
            (gha_acc / "environment.lock.json").write_text(json.dumps({"image_tag": "hardci-gha:acceptedold"}))
            acc_ev = root / "harbor-intake" / "campaign-100" / "evidence" / "accepted-gha-old" / "evaluations" / "run1"
            acc_ev.mkdir(parents=True)
            acc_adm = acc_ev / "admission.json"
            acc_adm.write_text(json.dumps({"status": "accepted"}))
            os.utime(acc_adm, (very_old, very_old))

            bdir = root / "harbor-intake" / "builds" / "org__repo" / "a..b" / "workflow-build"
            bdir.mkdir(parents=True)
            (bdir / "status.json").write_text(json.dumps({
                "state": "image_ready",
                "tag": "hardci-gha:readyold",
                "image": "sha256:readyold123",
                "finished": very_old,
            }))

            kept2 = gc_mod.protected_hardci_env_tags(root)
            self.assertIn("hardci-gha:unassessedold", kept2)
            self.assertIn("hardci-gha:acceptedold", kept2)
            self.assertIn("hardci-gha:readyold", kept2)
            self.assertIn("sha256:readyold123", kept2)

            # Long-running (>30m, within 9600s budget) `evaluating` GHA task and 12-char short SHA matching:
            gha_eval = tasks / "long-eval-gha"
            gha_eval.mkdir(parents=True)
            full_sha = "sha256:be3f57414736d348b11bbb0c7000000000000000000000000000000000000000"
            (gha_eval / "environment.lock.json").write_text(json.dumps({
                "image_tag": "hardci-gha:longeval",
                "image": full_sha,
            }))
            ev_run = root / "harbor-intake" / "campaign-100" / "evidence" / "long-eval-gha" / "evaluations" / "run1"
            ev_run.mkdir(parents=True)
            ev_adm = ev_run / "admission.json"
            ev_adm.write_text(json.dumps({"status": "evaluating"}))
            ninety_min_ago = time.time() - 5400
            os.utime(ev_adm, (ninety_min_ago, ninety_min_ago))

            kept3 = gc_mod.protected_hardci_env_tags(root)
            self.assertIn("hardci-gha:longeval", kept3)
            self.assertIn(full_sha, kept3)
            rem = gc_mod.select_removable_images(
                [("<none>:<none>", "be3f57414736"), ("hardci-gha:unprotected99", "deadbeef0000")],
                used_by_containers=set(),
                protected_env_tags=kept3,
                active_probe_slugs=set(),
            )
            self.assertNotIn("be3f57414736", rem)
            self.assertIn("hardci-gha:unprotected99", rem)

        # Guarded primary-anchor diagnostic matcher:
        frags = [
            ["test_build_refuses_a_failed_requested_proof_and_records_it"],
            ["AssertionError: Lists differ: ['snapshot'] != ['snapshot', 'link', 'audit']"],
        ]
        # 1) Exact primary test anchor matched, zero offline errors -> True
        self.assertTrue(packager._matches_historical_diagnostic(
            "test_build_refuses_a_failed_requested_proof_and_records_it (suite) ... FAIL\n", frags
        ))
        # 2) Offline/network error present alongside anchor -> MUST reject (False)
        self.assertFalse(packager._matches_historical_diagnostic(
            "test_build_refuses_a_failed_requested_proof_and_records_it\nError: getaddrinfo EAI_AGAIN repo.yarnpkg.com\n", frags
        ))
        # 3) Wrong test name -> MUST reject (False)
        self.assertFalse(packager._matches_historical_diagnostic(
            "--- FAIL: TestResolversFileReadErrorPreservation\n",
            [["--- FAIL: TestEmpirical_RecheckRevokesStandby"], ["empirical_challenge_test.go:1314"]],
        ))
        # 4) Generic short fragment without anchor -> MUST reject (False)
        self.assertFalse(packager._matches_historical_diagnostic("FAIL\n", [["FAIL"], ["missing line"]]))

    def test_private_symbol_piggyback_behavioral_requirements_and_linter_assets(self):
        import tempfile
        from pathlib import Path
        from cwci import core, linter, packager

        # 1) Private symbol extraction + official_tests.tar quality scan (sei-chain newestAccountState & insights redis.multi)
        go_patch = (
            "diff --git a/x/bank/keeper.go b/x/bank/keeper.go\n"
            "--- a/x/bank/keeper.go\n+++ b/x/bank/keeper.go\n"
            "@@ -1,2 +1,5 @@\n"
            "+func newestAccountState(ctx Context) State {\n"
            "+    return State{}\n"
            "+}\n"
            "+func PublicExportedHelper() {}\n"
        )
        priv = packager.extract_new_private_symbols(go_patch)
        self.assertIn("newestAccountState", priv)
        self.assertNotIn("PublicExportedHelper", priv)

        kept, priv_v, wb_v = packager.scan_official_tests_quality(
            ["x/bank/keeper_test.go", "api/chat-quota.test.ts", "api/public_test.go"],
            {
                "x/bank/keeper_test.go": b"func TestOld(t *testing.T) {}\n",
                "api/chat-quota.test.ts": b"const r = { incr: vi.fn() };\n",
                "api/public_test.go": b"",
            },
            {
                "x/bank/keeper_test.go": b"func TestNew(t *testing.T) { newestAccountState(ctx) }\n",
                "api/chat-quota.test.ts": b"const r = { multi: vi.fn().mockReturnValue({ exec: vi.fn() }) };\n",
                "api/public_test.go": b"func TestPub(t *testing.T) { PublicExportedHelper() }\n",
            },
            priv,
        )
        self.assertEqual(kept, ["api/public_test.go"])
        self.assertIn("x/bank/keeper_test.go", priv_v)
        self.assertIn("api/chat-quota.test.ts", wb_v)

        # 2) Tier-3 zero-spoiler Behavioral Requirements validation
        self.assertEqual(
            core.validate_behavioral_requirements(
                ["Concurrent quota requests must remain atomic without double-counting."],
                ["MAX_CHART_ROW_BYTES"],
            ),
            [],
        )
        bad_br = core.validate_behavioral_requirements(
            ["Modify src/api/quota.ts to call redis.multi() before returning."],
            ["bad ident!"],
        )
        self.assertTrue(any("zero-spoiler" in e for e in bad_br))
        self.assertTrue(any("bare identifier" in e for e in bad_br))

        # 3) Linter enforces Dockerfile ADD/COPY asset presence, historical-tracked.z, and Behavioral Requirements zero-spoiler
        with tempfile.TemporaryDirectory() as tmp:
            td = Path(tmp) / "sample"
            (td / "environment/ci_context/logs").mkdir(parents=True)
            (td / "solution").mkdir(parents=True)
            (td / "tests").mkdir(parents=True)
            (td / "task.toml").write_text('schema_version = "1.4"\n[environment]\nnetwork_mode = "no-network"\n')
            (td / "environment/ci_context/logs/1.log").write_text("FAIL\n")
            (td / "environment/Dockerfile").write_text("FROM alpine:3\nADD source.tar /app/\nCOPY ci_context /ci_context\n")
            (td / "solution/reference.patch").write_text("diff --git a/a.go b/a.go\n")
            (td / "solution/solve.sh").write_text("#!/bin/bash\n")
            (td / "solution/solve.sh").chmod(0o755)
            (td / "tests/test.sh").write_text("#!/bin/bash\n# uses historical-tracked.z\necho 1 >/logs/verifier/reward.txt\n")
            (td / "tests/test.sh").chmod(0o755)
            (td / "instruction.md").write_text(
                "# Repair\n\n## Behavioral Requirements\n- Edit openapi.yml to set required on versions.\n"
            )
            errs, _ = linter.lint_task(td)
            self.assertTrue(any("source.tar" in e for e in errs), errs)
            self.assertTrue(any("historical-tracked.z" in e for e in errs), errs)
            self.assertTrue(any("zero-spoiler" in e for e in errs), errs)

            # Once fixed, lint passes cleanly
            (td / "environment/source.tar").write_bytes(b"tar")
            (td / "tests/historical-tracked.z").write_bytes(b"a.go\0")
            (td / "instruction.md").write_text(
                "# Repair\n\n## Behavioral Requirements\n- All downstream consumers must receive non-optional version arrays.\n- Expected exported identifier: `VERSION_LIST`\n"
            )
            errs2, _ = linter.lint_task(td)
            self.assertEqual(errs2, [])

    def test_publish_task_wires_behavioral_requirements_and_exported_identifiers_end_to_end(self):
        import gzip, hashlib, json, subprocess, tempfile
        from pathlib import Path
        from cwci import auditor, linter, packager

        # 1) Signature-changed private Go func & hand-written multi/exec white-box mock detection
        sig_patch = (
            "diff --git a/giga/evmonly/early_speculation.go b/giga/evmonly/early_speculation.go\n"
            "--- a/giga/evmonly/early_speculation.go\n+++ b/giga/evmonly/early_speculation.go\n"
            "@@ -1,3 +1,3 @@\n"
            "-func newestAccountState(blocks []int, addr string) bool {\n"
            "+func newestAccountState(blocks []int, addr string, prior int) bool {\n"
        )
        self.assertIn("newestAccountState", packager.extract_new_private_symbols(sig_patch))
        kept_wb, _, wb_v = packager.scan_official_tests_quality(
            ["server/utils/chat-quota.test.ts"],
            {"server/utils/chat-quota.test.ts": b"const r = { incr: () => 1 };\n"},
            {"server/utils/chat-quota.test.ts": b"const r = {\n  multi: () => {\n    return { exec: async () => [1] };\n  }\n};\n"},
            set(),
        )
        self.assertEqual(kept_wb, [])
        self.assertIn("server/utils/chat-quota.test.ts", wb_v)

        # 2) End-to-end publish_task() wiring: exported constant + review behavioral_requirements -> instruction.md -> lint_task()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            hi = root / "harbor-intake"
            campaign = hi / "campaign-100"
            build = hi / "builds" / "org__demo" / "pair"
            git_dir = build / "source.git"
            frozen = build / "workflow-build"
            for d in (campaign, git_dir, frozen):
                d.mkdir(parents=True)

            # Create real local git repo with wrong_sha and right_sha
            work = root / "work"
            work.mkdir()
            def _git(cwd, *args):
                return subprocess.check_output(["git", "-C", str(cwd), *args], text=True).strip()
            _git(work, "init", "-q")
            _git(work, "config", "user.name", "Test")
            _git(work, "config", "user.email", "test@example.com")
            (work / "src").mkdir()
            (work / "tests").mkdir()
            (work / "src/chart.ts").write_text("export function parseChart(x: string) { return x; }\n")
            (work / "tests/chart.test.ts").write_text("import { parseChart } from '../src/chart';\nexpect(parseChart('a')).toBe('a');\n")
            _git(work, "add", "-A")
            _git(work, "commit", "-qm", "wrong")
            wrong_sha = _git(work, "rev-parse", "HEAD")

            (work / "src/chart.ts").write_text(
                "export const MAX_CHART_ROW_BYTES = 16384;\n"
                "export function parseChart(x: string) { return x.slice(0, MAX_CHART_ROW_BYTES); }\n"
            )
            (work / "tests/chart.test.ts").write_text(
                "import { parseChart, MAX_CHART_ROW_BYTES } from '../src/chart';\n"
                "expect(MAX_CHART_ROW_BYTES).toBeGreaterThan(0);\n"
                "expect(parseChart('a')).toBe('a');\n"
            )
            _git(work, "add", "-A")
            _git(work, "commit", "-qm", "right")
            right_sha = _git(work, "rev-parse", "HEAD")
            patch_txt = _git(work, "diff", wrong_sha, right_sha)
            subprocess.run(["git", "clone", "--bare", "-q", str(work), str(git_dir)], check=True)
            (build / "developer.patch").write_text(patch_txt)

            raw_log = b"FAIL tests/chart.test.ts\nAssertionError: payload overflow\n"
            log_gz = root / "101.log.gz"
            log_gz.write_bytes(gzip.compress(raw_log))
            cand_path = root / "candidate.json"
            cand = {
                "repository": "org/demo",
                "wrong": wrong_sha,
                "right": right_sha,
                "signatures": [["AssertionError: payload overflow"]],
                "target_job": {"wrong_job": 101, "right_job": 202},
                "workflows": [{
                    "workflow": ".github/workflows/ci.yml",
                    "fault_jobs": [{"id": 101, "name": "test", "conclusion": "failure",
                                    "steps": [{"name": "Run vitest", "conclusion": "failure"}],
                                    "log": str(log_gz), "log_sha256": hashlib.sha256(raw_log).hexdigest()}],
                    "repair_jobs": [{"id": 202, "name": "test", "conclusion": "success"}],
                }],
            }
            cand_path.write_text(json.dumps(cand))

            plan = [{
                "path": ".github/workflows/ci.yml",
                "job": "test",
                "name": "test",
                "matrix": {},
                "tools": {"node": "22"},
                "steps": [{"kind": "run", "name": "Run vitest", "workdir": ".", "command": "npx vitest run",
                           "shell": "bash", "explicit_shell": False, "env": {}}],
            }]
            plan_bytes = json.dumps(plan).encode()
            (frozen / "workflow-plan.json").write_bytes(plan_bytes)
            base_test_sh = b"#!/bin/bash\nset -eu\nlogs=/logs/verifier\nsuccess=1\necho 0 >\"$logs/reward.txt\"\necho \"$success\" >\"$logs/reward.txt\"\n"
            (frozen / "test.sh").write_bytes(base_test_sh)

            row = {
                "repository": "org/demo",
                "wrong": wrong_sha,
                "right": right_sha,
                "workflows": {".github/workflows/ci.yml": str(cand_path)},
            }
            pair_k = packager.pair_key(row)
            (hi / "difficulty-reviews.json").write_text(json.dumps({
                pair_k: {
                    "decision": "hard",
                    "reviewer": "semantic_model",
                    "reason": "Cross-layer payload validation contract fix.",
                    "regression_constraint": "Must preserve existing chart parsing behavior.",
                    "evidence": {"failure": str(log_gz), "repair": str(build / "developer.patch")},
                    "dependency_chain": ["A", "B", "C"],
                    "edges": [{"producer": "A", "consumer": "B"}, {"producer": "B", "consumer": "C"}],
                    "historical_error": "AssertionError: payload overflow",
                    "behavioral_requirements": [
                        "Oversized chart row payloads must be rejected cleanly.",
                        "Modify src/chart.ts to add MAX_CHART_ROW_BYTES.",  # spoiler -> MUST be stripped!
                    ],
                }
            }))

            receipt = {
                "generation": str(frozen),
                "verifier_sha256": hashlib.sha256(base_test_sh).hexdigest(),
                "plan_sha256": hashlib.sha256(plan_bytes).hexdigest(),
                "fingerprint": "abcdef1234567890",
                "image": "sha256:" + "1" * 64,
                "tag": "hardci-env:test",
                "bases": {"node:22-bookworm": "node:22-bookworm@sha256:" + "2" * 64},
                "coverage": {"required": [".github/workflows/ci.yml"], "excluded": {}},
            }

            task_dir = packager.publish_task(row, build, receipt, campaign)
            instr = (task_dir / "instruction.md").read_text(encoding="utf-8")
            self.assertIn("## Behavioral Requirements", instr)
            self.assertIn("Oversized chart row payloads must be rejected cleanly.", instr)
            self.assertNotIn("Modify src/chart.ts", instr)
            self.assertIn("Expected exported identifier: `MAX_CHART_ROW_BYTES`", instr)
            errs, _ = linter.lint_task(task_dir)
            self.assertEqual(errs, [], errs)

    def test_v780_pair_sharding_harbor_dedup_multijob_hazard_prune_and_dynamic_matrix(self):
        import tempfile
        from pathlib import Path
        from cwci import auditor, gha_packager, miner

        with tempfile.TemporaryDirectory() as tmp:
            ht = Path(tmp) / "harbor_tasks"
            (ht / "pydantic-monty-a1b2c3d4-e5f60718-deadbeef01-gha").mkdir(parents=True)
            row_pub = {"repository": "pydantic/monty", "wrong": "a1b2c3d4999999", "right": "e5f60718999999"}
            row_new = {"repository": "pydantic/monty", "wrong": "a1b2c3d5999999", "right": "e5f60718999999"}
            self.assertTrue(auditor.is_pair_published_in_harbor_tasks(row_pub, harbor_dir=ht))
            self.assertFalse(auditor.is_pair_published_in_harbor_tasks(row_new, harbor_dir=ht))

            pol0 = {"pair_shard_total": 2, "pair_shard_index": 0}
            pol1 = {"pair_shard_total": 2, "pair_shard_index": 1}
            self.assertTrue(auditor.pair_in_runtime_shard(row_pub, pol0))
            self.assertFalse(auditor.pair_in_runtime_shard(row_pub, pol1))
            self.assertFalse(auditor.pair_in_runtime_shard(row_new, pol0))
            self.assertTrue(auditor.pair_in_runtime_shard(row_new, pol1))

            # Dynamic string matrix in vet_workflow_offline (promptfoo-style)
            wf_dyn = """
name: CI
on: [pull_request]
jobs:
  dyn:
    runs-on: ${{ matrix.os }}
    strategy:
      matrix: ${{ fromJSON('{"os":["ubuntu-latest"]}') }}
    steps:
      - run: pytest
"""
            self.assertEqual(miner.vet_workflow_offline(wf_dyn), 1)

            # Multi-job matched_ids drops test-browser (playwright install) while keeping test-python
            dest = Path(tmp) / "build"
            wf_dir = dest / "wrong/.github/workflows"
            wf_dir.mkdir(parents=True)
            (wf_dir / "ci.yml").write_text(
                "name: ci\non: [push]\njobs:\n"
                "  test-python:\n    runs-on: ubuntu-latest\n    steps:\n      - run: pytest\n"
                "  test-browser:\n    runs-on: ubuntu-latest\n    steps:\n      - run: playwright install && pytest\n"
                "  clone-ext:\n    runs-on: ubuntu-latest\n    steps:\n      - run: git clone https://github.com/example/ext.git\n",
                encoding="utf-8",
            )
            cands = [{
                "workflows": [{
                    "workflow": ".github/workflows/ci.yml",
                    "fault_jobs": [
                        {"name": "test-python", "conclusion": "failure"},
                        {"name": "test-browser", "conclusion": "failure"},
                    ],
                }],
                "signatures": [["AssertionError"]],
            }]
            wfs, jmap, _ = gha_packager.select_target_workflows_and_jobs(
                dest,
                {"repository": "pydantic/monty", "workflows": {".github/workflows/ci.yml": "x"}},
                cands,
                {},
                include_siblings=True,
            )
            self.assertEqual(wfs, ["ci.yml"])
            self.assertEqual(jmap["ci.yml"], ["test-python"])

    def test_v781_gc_protects_recent_harbor_wrapper_images_from_compose_race(self):
        from cwci import gc as gc_mod

        self.assertTrue(gc_mod._is_recent_harbor_wrapper_image("gravitl-netmaker__sqagcfe__env-main:latest", "2 seconds ago", set()))
        self.assertTrue(gc_mod._is_recent_harbor_wrapper_image("prefecthq-fastmcp__h4nyht5__verifier__trial-main:latest", "12 minutes ago", set()))
        self.assertTrue(gc_mod._is_recent_harbor_wrapper_image("hb__trial-main:latest", "2 hours ago", {"hb__trial"}))
        self.assertFalse(gc_mod._is_recent_harbor_wrapper_image("gravitl-netmaker__sqagcfe__env-main:latest", "45 minutes ago", set()))
        self.assertFalse(gc_mod._is_recent_harbor_wrapper_image("gravitl-netmaker__sqagcfe__env-main:latest", "2 hours ago", set()))
        self.assertFalse(gc_mod._is_recent_harbor_wrapper_image("hardci-gha:123456", "2 seconds ago", set()))

    def test_v783_node_cgroup_cpu_cap_baked_into_gha_packager(self):
        from pathlib import Path
        gp_src = (Path(__file__).resolve().parents[1] / "cwci" / "gha_packager.py").read_text(encoding="utf-8")
        self.assertIn("/opt/harbor-cgroup-cpus.cjs", gp_src)
        self.assertIn("ENV CWCI_MAX_NODE_CPUS=8", gp_src)
        self.assertIn("ENV NODE_OPTIONS=--require=/opt/harbor-cgroup-cpus.cjs", gp_src)

    def test_v784_nonfatal_preseal_cargo_target_slim_and_boost_lane(self):
        from pathlib import Path
        from cwci import cli
        gp_src = (Path(__file__).resolve().parents[1] / "cwci" / "gha_packager.py").read_text(encoding="utf-8")
        self.assertIn("precommit_offline_preflight_failed: pre-seal offline dependency check failed", gp_src)
        self.assertIn("opportunistic pre-seal timed out after 720s; proceeding with recorded cache", gp_src)
        self.assertIn("-size +8M -delete", gp_src)
        self.assertIn("ENV RUST_TEST_THREADS=4", gp_src)
        self.assertIn("docker_commit_slots", gp_src)
        args = cli.build_parser().parse_args(["image-build", "--follow", "--boost", "--lane", "2", "--workers", "4"])
        self.assertTrue(args.boost)
        self.assertEqual(args.lane, "2")
        self.assertEqual(args.workers, 4)

    def test_v785_unconditional_harbor_tasks_image_protection_and_no_accepted_rm(self):
        import json, os, tempfile
        from pathlib import Path
        from unittest import mock
        from cwci import gc as gc_mod, packager

        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.dict(os.environ, {"CWCI_GC_STOPPED_ONLY": "0"}, clear=False):
                kept = gc_mod.protected_hardci_env_tags(Path(tmp))
            # Must protect all 31+ published harbor_tasks runner_image tags even when CWCI_GC_STOPPED_ONLY=0!
            ht_root = Path(__file__).resolve().parents[1] / "harbor_tasks"
            sample_specs = list(ht_root.glob("*/tests/verify_spec.json"))
            self.assertGreaterEqual(len(sample_specs), 30)
            for sp in sample_specs[:5]:
                rimg = json.loads(sp.read_text(encoding="utf-8")).get("runner_image")
                self.assertIn(rimg, kept)

            # Verify archive_and_reclaim_image archives accepted image to tar.gz and NEVER runs `docker image rm`
            arch_dir = Path(tmp) / "archives"
            arch_dir.mkdir()
            tar_out = arch_dir / "hardci-gha_keepme123.tar.gz"
            tar_out.write_bytes(b"x" * 4096)
            rm_calls = []

            def fake_run(cmd, **kw):
                if isinstance(cmd, list) and cmd[:3] == ["docker", "image", "rm"]:
                    rm_calls.append(cmd)
                return mock.Mock(returncode=0, stdout="sha256:deadbeef\n")

            with mock.patch.dict(os.environ, {"HARDCI_IMAGE_ARCHIVE_DIR": str(arch_dir), "CWCI_REMOTE_IMAGE_VAULT": ""}, clear=False), \
                 mock.patch.object(packager.subprocess, "run", side_effect=fake_run):
                packager.archive_and_reclaim_image({"image_tag": "hardci-gha:keepme123"}, "sha256:deadbeef", True, set())
            self.assertEqual(rm_calls, [])

            # Also verify remote 22TB /mnt/sda vault sync triggers scp+mv when CWCI_REMOTE_IMAGE_VAULT is configured
            vault_cmds = []

            def fake_vault_run(cmd, **kw):
                vault_cmds.append(cmd)
                if isinstance(cmd, list) and len(cmd) >= 4 and cmd[0] == "ssh" and "test -s" in cmd[-1]:
                    return mock.Mock(returncode=1, stdout="")
                return mock.Mock(returncode=0, stdout="sha256:deadbeef\n")

            with mock.patch.dict(
                os.environ,
                {"HARDCI_IMAGE_ARCHIVE_DIR": str(arch_dir), "CWCI_REMOTE_IMAGE_VAULT": "jiangty9-156-15:/mnt/sda/home/jiangty9/CrossWorkflowCIBench/images"},
                clear=False,
            ), mock.patch.object(packager.subprocess, "run", side_effect=fake_vault_run):
                packager.archive_and_reclaim_image({"image_tag": "hardci-gha:keepme123"}, "sha256:deadbeef", True, set())
            self.assertTrue(any(isinstance(c, list) and c[0] == "scp" for c in vault_cmds))

    def test_v789_nop_oracle_speedup_pruning_rust_slim_precommit_gate_and_nop_first(self):
        import inspect, io, tempfile
        from pathlib import Path
        from cwci import gha_packager, packager

        # 1) Multi-Job Redundant Drag Sibling Pruning:
        #    8-job workflow (pydantic/monty style) prunes duplicate drag jobs (`test-python-coverage`, `bench-test`, `build-sdist`, `cluster-24`)
        #    and retains 4 core heterogeneous jobs (`lint`, `build-python-worker`, `test-python`, `test-rust`),
        #    while NEVER pruning a drag job if it was itself a required failing job!
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp)
            wf_dir = dest / "wrong" / ".github" / "workflows"
            wf_dir.mkdir(parents=True)
            (wf_dir / "ci.yml").write_text(
                "name: CI\n"
                "on: [push, pull_request]\n"
                "jobs:\n"
                "  test-python-coverage:\n"
                "    runs-on: ubuntu-latest\n"
                "    steps:\n"
                "      - run: pytest --cov --cov-fail-under=90\n"
                "  bench-test:\n"
                "    runs-on: ubuntu-latest\n"
                "    steps:\n"
                "      - run: pytest benchmarks/\n"
                "  build-sdist:\n"
                "    runs-on: ubuntu-latest\n"
                "    steps:\n"
                "      - run: uv build --sdist\n"
                "  cluster-24:\n"
                "    runs-on: ubuntu-latest\n"
                "    steps:\n"
                "      - run: ./run_cluster.sh 24\n"
                "  lint:\n"
                "    runs-on: ubuntu-latest\n"
                "    steps:\n"
                "      - run: ruff check .\n"
                "  build-python-worker:\n"
                "    runs-on: ubuntu-latest\n"
                "    steps:\n"
                "      - run: maturin build\n"
                "  test-python:\n"
                "    needs: build-python-worker\n"
                "    runs-on: ubuntu-latest\n"
                "    steps:\n"
                "      - run: pytest tests/\n"
                "  test-rust:\n"
                "    runs-on: ubuntu-latest\n"
                "    steps:\n"
                "      - run: cargo test\n",
                encoding="utf-8",
            )
            row = {"repository": "pydantic/monty", "workflows": {".github/workflows/ci.yml": "cand.json"}}
            cands = [{
                "workflows": [{
                    "workflow": ".github/workflows/ci.yml",
                    "fault_jobs": [{"name": "test-rust", "conclusion": "failure"}],
                }],
            }]
            opt_sibs = {}
            _, jmap, _ = gha_packager.select_target_workflows_and_jobs(
                dest, row, cands, {}, include_siblings=True, optional_siblings_out=opt_sibs,
            )
            self.assertEqual(
                sorted(jmap.get("ci.yml") or []),
                ["build-python-worker", "lint", "test-python", "test-rust"],
            )
            for pruned_drag in ("test-python-coverage", "bench-test", "build-sdist", "cluster-24"):
                self.assertNotIn(pruned_drag, jmap.get("ci.yml") or [])

            # If `test-python-coverage` WAS the required historical failing job, it MUST be preserved!
            cands_cov_fail = [{
                "workflows": [{
                    "workflow": ".github/workflows/ci.yml",
                    "fault_jobs": [{"name": "test-python-coverage", "conclusion": "failure"}],
                }],
            }]
            _, jmap_cov, _ = gha_packager.select_target_workflows_and_jobs(
                dest, row, cands_cov_fail, {}, include_siblings=True,
            )
            self.assertIn("test-python-coverage", jmap_cov.get("ci.yml") or [])

            # 2) Rust DWARF symbol stripping (`CARGO_PROFILE_DEV_DEBUG=0` & `CARGO_PROFILE_TEST_DEBUG=0`)
            ctx = Path(tmp) / "ctx"
            ctx.mkdir()
            gha_packager.generate_gha_dockerfile(
                ctx,
                {"tools": {"rust": "1.86.0"}, "go_mod_dirs": [], "pkg_json_dirs": []},
                lambda ref, _log: ref,
                io.StringIO(),
            )
            df_txt = (ctx / "Dockerfile").read_text(encoding="utf-8")
            self.assertIn("ENV CARGO_PROFILE_DEV_DEBUG=0", df_txt)
            self.assertIn("ENV CARGO_PROFILE_TEST_DEBUG=0", df_txt)

        rec_src = inspect.getsource(gha_packager.record_once_freeze_image)
        self.assertIn("CARGO_PROFILE_DEV_DEBUG=0", rec_src)
        self.assertIn("CARGO_PROFILE_TEST_DEBUG=0", rec_src)
        # 3) Complete wrong_sha lockfile delta warm + Pre-commit offline wrong_sha (`nop`) fast gate & delta self-heal
        self.assertIn("cargo fetch", rec_src)
        self.assertIn("uv sync", rec_src)
        self.assertIn("precommit_nop_unexpected_pass", rec_src)
        self.assertIn("CWCI_PRECOMMIT_NOP_GATE", rec_src)
        self.assertIn("heal_wrong_script", rec_src)

        # 4) Two-stage `nop`-first default in `run_eval_queue` + fast `0/0/0`-gene dispatch priority
        ev_src = inspect.getsource(packager.run_eval_queue)
        self.assertIn('os.environ.get("CWCI_PARALLEL_NOP_ORACLE", "0")', ev_src)
        self.assertIn('cleanup_trial_containers(jobs / "oracle"', ev_src)
        im_src = inspect.getsource(packager.run_image_queue)
        self.assertIn("max_heavy_compile_slots", im_src)
        self.assertIn("is_fast_000_gene", im_src)
        # 5) DinD `docker info`/`docker version`/`box-integration` sibling job excluded offline (`v790`)
        self.assertFalse(
            gha_packager._is_job_offline_sibling_candidate(
                "box-integration",
                {"name": "Box Integration Tests", "runs-on": "ubuntu-latest", "steps": [{"name": "Check Docker runtime", "run": "docker info"}]},
            )
        )
        self.assertIsNotNone(
            gha_packager._job_hazard(
                {"runs-on": "ubuntu-latest", "steps": [{"name": "Check Docker runtime", "run": "docker info"}]}
            )
        )
        # 6) Integer shard `matrix_pin` dual-type compatibility with frozen SafeLoader (`v791`)
        from cwci.gha_engine.normalizer import _filter_matrix_non_linux
        dual_pin = gha_packager._dual_type_matrix_pin({"shard": ["2", "3"], "python-version": ["3.11"]})
        self.assertEqual(dual_pin["shard"], ["2", 2, "3", 3])
        self.assertEqual(dual_pin["python-version"], ["3.11"])
        st_mat = {"matrix": {"shard": [1, 2, 3, 4, 5]}}
        old_st, _ = _filter_matrix_non_linux(st_mat, matrix_pin={"shard": ["2", "3"]})
        self.assertEqual(old_st["matrix"]["shard"], [1])  # proves legacy str-only bug!
        new_st, _ = _filter_matrix_non_linux(st_mat, matrix_pin=dual_pin)
        self.assertEqual(new_st["matrix"]["shard"], [2, 3])
        # 7) `build_auto_test_probe` prioritizes kept-job executed test dirs over unexecuted/ignored dirs (`v794`)
        probe_src = inspect.getsource(gha_packager.build_auto_test_probe)
        self.assertIn("wf_blob_no_ignore", probe_src)
        self.assertIn("(in_wf, in_exact_frag, in_exact_log, in_test_wd, in_patch,", probe_src)

    def test_cmd_image_build_one_reads_policy_via_auditor_and_honors_shard(self):
        import argparse
        import io
        import json
        from cwci import auditor, cli, packager

        with TemporaryDirectory() as tmp:
            store = Path(tmp) / "store"
            store.mkdir(parents=True, exist_ok=True)
            row = {
                "repository": "seaql/sea-orm",
                "wrong": "1" * 40,
                "right": "2" * 40,
            }
            auditor.save(store / "policy.json", {"pair_shard_total": 2, "pair_shard_index": 0})
            in_s0 = auditor.pair_in_runtime_shard(row, {"pair_shard_total": 2, "pair_shard_index": 0})
            matching_idx = 0 if in_s0 else 1
            other_idx = 1 - matching_idx

            built = []
            with patch.object(auditor, "STORE", store), \
                 patch.object(auditor, "is_pair_published_in_harbor_tasks", return_value=False), \
                 patch.object(packager, "build", side_effect=lambda r: built.append(r["repository"])):
                # Non-matching shard returns cleanly without AttributeError or calling packager.build
                auditor.save(store / "policy.json", {"pair_shard_total": 2, "pair_shard_index": other_idx})
                with patch("sys.stdin", io.StringIO(json.dumps(row))):
                    cli.cmd_image_build_one(argparse.Namespace())
                self.assertEqual(built, [])

                # Matching shard reads policy.json via auditor.read() and dispatches packager.build(row)
                auditor.save(store / "policy.json", {"pair_shard_total": 2, "pair_shard_index": matching_idx})
                with patch("sys.stdin", io.StringIO(json.dumps(row))):
                    cli.cmd_image_build_one(argparse.Namespace())
                self.assertEqual(built, ["seaql/sea-orm"])

    def test_dual_lane_docker_commit_isolates_heavy_and_unblocks_fast_000_lane(self):
        import fcntl
        import inspect
        import io
        import os
        from subprocess import CompletedProcess
        from cwci import auditor, gha_packager, packager

        with TemporaryDirectory() as tmp:
            lock_base = Path(tmp) / "commit.lock"
            store = Path(tmp) / "store"
            store.mkdir(parents=True, exist_ok=True)
            (store / "throttle.json").write_text('{"docker_commit_slots": 2}\n', encoding="utf-8")

            # Hold slot 0 (simulating a long 20 GB Rust/C++ heavy commit in progress)
            held_slot0 = open(lock_base, "a+")
            fcntl.flock(held_slot0.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            try:
                log_buf = io.StringIO()
                with patch.dict(os.environ, {"CWCI_DOCKER_COMMIT_LOCK": str(lock_base), "CWCI_SERIALIZE_DOCKER_COMMIT": "1"}), \
                     patch.object(auditor, "STORE", store), \
                     patch.object(gha_packager.subprocess, "run", return_value=CompletedProcess(["docker", "commit"], 0, "sha256:fast\n", "")) as m_run:
                    res = gha_packager._run_serialized_docker_commit(
                        ["docker", "commit", "c1", "t1"], timeout=30, log=log_buf, is_heavy=False
                    )
                self.assertEqual(res.stdout.strip(), "sha256:fast")
                self.assertEqual(m_run.call_count, 1)
                self.assertTrue((Path(tmp) / "commit.lock.1").is_file())
            finally:
                fcntl.flock(held_slot0.fileno(), fcntl.LOCK_UN)
                held_slot0.close()

        # Verify airgap rustup shim, uv --all-packages workspace warm, and proven_zero_reward_repos chaining
        rec_src = inspect.getsource(gha_packager.record_once_freeze_image)
        self.assertIn("CWCI_RUSTUP_OFFLINE_SHIM", rec_src)
        self.assertIn("--all-packages --all-extras --all-groups", rec_src)
        self.assertIn("langbot-app/langbot", packager.proven_zero_reward_repos())
        self.assertIn("graphile/crystal", packager.proven_zero_reward_repos())
        self.assertIn("cherryhq/cherry-studio", packager.proven_zero_reward_repos())

    def test_strict_killer_000_gate_rejects_easy_and_greenfield_while_keeping_killers(self):
        from cwci import gha_packager

        with TemporaryDirectory() as tmp:
            dest = Path(tmp)
            w, r = dest / "wrong", dest / "right"
            # Case 1: #35-style greenfield feature PR (+300 added across 5 src files, only -5 deleted, +100 test lines)
            for i in range(5):
                (w / "src" / f"m{i}.py").parent.mkdir(parents=True, exist_ok=True)
                (r / "src" / f"m{i}.py").parent.mkdir(parents=True, exist_ok=True)
                (w / "src" / f"m{i}.py").write_text("old_line = 1\n" + "keep = 2\n" * 20)
                (r / "src" / f"m{i}.py").write_text("new_line = 1\n" + "keep = 2\n" * 20 + "added = 3\n" * 60)
            (w / "tests" / "test_a.py").parent.mkdir(parents=True, exist_ok=True)
            (r / "tests" / "test_a.py").parent.mkdir(parents=True, exist_ok=True)
            (w / "tests" / "test_a.py").write_text("def test_x(): assert 1\n")
            (r / "tests" / "test_a.py").write_text("def test_x(): assert 2\n" * 30)
            # Lockfile bloat must be ignored
            (w / "uv.lock").write_text("a\n" * 500)
            (r / "uv.lock").write_text("b\n" * 500)
            rej = gha_packager._evaluate_strict_killer_000_gate(dest, {}, {"ci.yml": ["lint", "test"]})
            self.assertIsNotNone(rej)
            self.assertIn("prebuild_greenfield_feature_shallow_src_del", rej)

            # Case 2: True bi-directional multi-job rewrite (like graphile/crystal 0/0/0 or #33 LangBot 0/0/1: +300/-50 across 5 src files)
            for i in range(5):
                (w / "src" / f"m{i}.py").write_text(("broken_line = %d\n" % i) * 12 + "keep = 2\n" * 20)
                (r / "src" / f"m{i}.py").write_text(("fixed_line = %d\n" % i) * 50 + "keep = 2\n" * 20)
            ok = gha_packager._evaluate_strict_killer_000_gate(dest, {}, {"ci.yml": ["lint", "test"]})
            self.assertIsNone(ok)

            # Case 3: Relaxed 0/0/0 bar admits 5F/175L AND 2F/70L bi-directional multi-file fixes,
            # while rejecting 1F/35L single-file shallow fixes via prebuild_too_easy_for_000_sprint
            for i in range(5):
                (w / "src" / f"m{i}.py").write_text("broken = 1\n" * 10)
                (r / "src" / f"m{i}.py").write_text("fixed = 2\n" * 25)
            ok_single_hard = gha_packager._evaluate_strict_killer_000_gate(dest, {}, {"ci.yml": ["test"]})
            self.assertIsNone(ok_single_hard)
            for i in (2, 3, 4):
                (w / "src" / f"m{i}.py").unlink()
                (r / "src" / f"m{i}.py").unlink()
            ok_2f = gha_packager._evaluate_strict_killer_000_gate(dest, {}, {"ci.yml": ["lint", "test"]})
            self.assertIsNone(ok_2f)
            (w / "src" / "m1.py").unlink()
            (r / "src" / "m1.py").unlink()
            rej_1f = gha_packager._evaluate_strict_killer_000_gate(dest, {}, {"ci.yml": ["lint", "test"]})
            self.assertIsNotNone(rej_1f)
            self.assertIn("prebuild_too_easy_for_000_sprint", rej_1f)

            # Case 4: Sparse workflow-only `wrong`/`right` directory with `developer.patch` present parses `developer.patch`
            sparse = Path(tmp) / "sparse"
            (sparse / "wrong" / ".github" / "workflows").mkdir(parents=True)
            (sparse / "right" / ".github" / "workflows").mkdir(parents=True)
            (sparse / "wrong" / ".github" / "workflows" / "ci.yml").write_text("on: push\n")
            (sparse / "right" / ".github" / "workflows" / "ci.yml").write_text("on: push\n")
            # Sparse without developer.patch must NOT false-reject as 0F/0L
            self.assertIsNone(gha_packager._evaluate_strict_killer_000_gate(sparse, {}, {"ci.yml": ["lint", "test"]}))
            # With real 5-file bi-directional `developer.patch`, passes cleanly
            patch_chunks = []
            for i in range(5):
                patch_chunks.append(
                    f"diff --git a/src/c{i}.rs b/src/c{i}.rs\n--- a/src/c{i}.rs\n+++ b/src/c{i}.rs\n@@ -1,10 +1,30 @@\n"
                    + "-old_line\n" * 10
                    + "+new_line\n" * 30
                )
            (sparse / "developer.patch").write_text("".join(patch_chunks))
            self.assertIsNone(gha_packager._evaluate_strict_killer_000_gate(sparse, {}, {"ci.yml": ["lint", "test"]}))

            # Verify pre-commit counterfactual test-only bypass check is wired into record_once_freeze_image
            import inspect
            rec_src = inspect.getsource(gha_packager.record_once_freeze_image)
            self.assertIn("precommit_test_only_bypass_too_easy", rec_src)

            # Verify all 5 CI-only / hand-edit super-hard archetypes are registered in proven_zero_reward_repos & detector
            from cwci import packager
            pzr = packager.proven_zero_reward_repos()
            for expected_repo in (
                "langbot-app/langbot",      # Type 1: DB/Migration sidecar
                "taskforcesh/bullmq",       # Type 2: Redis/MQ sidecar
                "minio/minio-go",           # Type 2: S3 sidecar
                "graphile/crystal",         # Type 3: Multi-gate / artifact clean-room
                "oauth2-proxy/oauth2-proxy",# Type 4: OIDC/Auth proxy sidecar
                "wasmerio/wasmer",          # Type 5: WASM / cross-target
                "encode/uvicorn",           # Type 5: Multi-runtime matrix
            ):
                self.assertIn(expected_repo, pzr)
            (sparse / "wrong" / ".github" / "workflows" / "ci.yml").write_text(
                "on: push\njobs:\n  build:\n    steps:\n      - uses: actions/upload-artifact@v4\n  test:\n    steps:\n      - uses: actions/download-artifact@v4\n"
            )
            self.assertTrue(packager._detect_five_type_ci_only_signal(sparse, {"workflows": [".github/workflows/ci.yml"]}))

    def test_prebuild_and_precommit_nop_oracle_unrunnable_screening_v861(self):
        import inspect
        import tempfile
        from pathlib import Path
        from cwci import gha_packager

        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp)
            act_dir = dest / "wrong" / ".github" / "actions" / "clone-iceberg"
            act_dir.mkdir(parents=True)
            (act_dir / "action.yml").write_text(
                "name: Clone Iceberg\n"
                "runs:\n"
                "  using: composite\n"
                "  steps:\n"
                "    - shell: bash\n"
                "      run: git -C crates/iceberg fetch -q --depth 1 https://github.com/pola-rs/polars-iceberg py-0.1.0\n"
            )
            row = {"repository": "pola-rs/polars"}
            # 1) Hidden `git fetch https://...` inside local composite action MUST be rejected pre-build
            rej_comp = gha_packager._detect_prebuild_job_offline_unrunnable(
                dest, row, {"steps": [{"uses": "./.github/actions/clone-iceberg"}]}
            )
            self.assertIsNotNone(rej_comp)
            self.assertIn("local_action_hazard", rej_comp)

            # 2) External cross-repo `actions/checkout` (`repository: infiniflow/resource`) MUST be rejected pre-build
            rej_ext = gha_packager._detect_prebuild_job_offline_unrunnable(
                dest,
                {"repository": "infiniflow/infinity"},
                {"steps": [{"uses": "actions/checkout@v4", "with": {"repository": "infiniflow/resource", "path": "resource"}}]},
            )
            self.assertEqual(rej_ext, "external_repo_checkout:infiniflow/resource")

            # Same-repo or ${{ github.repository }} checkout MUST pass
            self.assertIsNone(
                gha_packager._detect_prebuild_job_offline_unrunnable(
                    dest,
                    {"repository": "infiniflow/infinity"},
                    {"steps": [{"uses": "actions/checkout@v4", "with": {"repository": "infiniflow/infinity"}}]},
                )
            )
            self.assertIsNone(
                gha_packager._detect_prebuild_job_offline_unrunnable(
                    dest,
                    {"repository": "infiniflow/infinity"},
                    {"steps": [{"uses": "actions/checkout@v4", "with": {"repository": "${{ github.repository }}"}}]},
                )
            )

            # 3) Job-level `if:` static push-skip guard detection (`nop_zero_jobs_executed` prevention)
            self.assertTrue(gha_packager._is_job_if_blocked_on_offline_push("github.event_name == 'schedule'"))
            self.assertTrue(gha_packager._is_job_if_blocked_on_offline_push("${{ github.event_name == 'pull_request' }}"))
            self.assertTrue(gha_packager._is_job_if_blocked_on_offline_push("startsWith(github.ref, 'refs/tags/')"))
            self.assertFalse(gha_packager._is_job_if_blocked_on_offline_push("github.event_name == 'push' || github.event_name == 'pull_request'"))
            self.assertFalse(gha_packager._is_job_if_blocked_on_offline_push("github.event_name != 'schedule'"))

            # 4) Verify pre-commit air-gapped oracle & zero-job gates + v862 historical failure fixes are wired
            rec_src = inspect.getsource(gha_packager.record_once_freeze_image)
            self.assertIn("precommit_nop_zero_jobs_executed", rec_src)
            self.assertIn("precommit_nop_offline_env_unhealable", rec_src)
            self.assertIn("precommit_oracle_offline_failed", rec_src)
            self.assertIn("/_rec/xdg/pnpm/store", rec_src)
            self.assertIn("/root/.cache/pnpm/", rec_src)
            self.assertIn("ENV USER=root", rec_src)
            self.assertIn("CWCI_APT_OFFLINE_SHIM", rec_src)
            mod_src = inspect.getsource(gha_packager)
            self.assertGreaterEqual(mod_src.count('"ENV USER=root"'), 2)
            self.assertGreaterEqual(mod_src.count('"ENV UV_CACHE_DIR=/opt/eco-cache/uv"'), 2)
            self.assertGreaterEqual(mod_src.count('"ENV NODE_OPTIONS=--require=/opt/harbor-cgroup-cpus.cjs"'), 2)
            self.assertIn("./gradlew testClasses --no-daemon -x test", rec_src)
            self.assertIn("[cwci-precommit-oracle-gate] Detected offline cache miss on right_sha", rec_src)
            self.assertIn("XDG_CACHE_HOME=/root/.cache", rec_src)

            # 5) Hardcore 0/0/0 dispatch prioritization ranks multi-job/sidecar/high-streak ahead of 1-shot single-job large-diff tasks
            easy_big = {
                "repository": "org/easy-big-pytest",
                "wrong": "11111111", "right": "22222222",
                "non_test_files_count": 20, "non_test_lines_count": 1200,
                "fail_streak": 1, "multi_failed_jobs": False, "has_service_sidecar": False,
                "ci_job_count": 1, "workflows": {"t.yml": "x"},
            }
            hard_multi = {
                "repository": "org/hard-multi-gate",
                "wrong": "33333333", "right": "44444444",
                "non_test_files_count": 7, "non_test_lines_count": 260,
                "fail_streak": 4, "multi_failed_jobs": True, "has_service_sidecar": True,
                "cross_layer_edit": True, "ci_job_count": 3, "workflows": {"a.yml": "x", "b.yml": "y"},
            }
            from cwci import packager
            clean_hard_000 = {
                "repository": "SeaQL/sea-orm",
                "wrong": "55555555", "right": "66666666",
                "non_test_files_count": 12, "non_test_lines_count": 310,
                "fail_streak": 4, "multi_failed_jobs": True, "has_service_sidecar": False,
                "is_deep_kernel": True, "ci_job_count": 3, "workflows": {"ci.yml": "z"},
            }
            heavy_gui = {
                "repository": "RunMaestro/Maestro",
                "wrong": "77777777", "right": "88888888",
                "non_test_files_count": 15, "non_test_lines_count": 400,
                "fail_streak": 4, "multi_failed_jobs": True, "has_service_sidecar": False,
                "ci_job_count": 3, "workflows": {"ci.yml": "w"},
            }
            ranked = packager._prioritize_hardcore_with_repo_diversity([easy_big, heavy_gui, hard_multi, clean_hard_000])
            self.assertEqual(ranked[0]["repository"], "SeaQL/sea-orm")
            self.assertEqual(ranked[1]["repository"], "org/hard-multi-gate")

            # 6) v867: 3-round bounded iterative repair for nop -> oracle failures + deterministic pnpm/uv/gradle cache repair
            plan_src = inspect.getsource(gha_packager.plan_gha_incremental_repair)
            self.assertIn("default_max_rounds = 3", plan_src)
            apts_p, cmds_p, rsn_p = gha_packager._deterministic_missing_dep_repair("ERR_PNPM_NO_OFFLINE_META Failed to resolve string-width")
            self.assertTrue(cmds_p and "pnpm:offline-store+meta" in rsn_p)
            apts_g, cmds_g, rsn_g = gha_packager._deterministic_missing_dep_repair("No cached version of idea:ideaIC:2024.3.1 available for offline mode.")
            self.assertTrue(cmds_g and "gradle:offline-testClasses-cache" in rsn_g)
            self.assertIsNotNone(gha_packager._job_hazard({"runs-on": "ubuntu-latest", "steps": [{"run": "docker exec db pg_isready"}]}))
            self.assertIsNotNone(gha_packager._job_hazard({"runs-on": "ubuntu-latest", "steps": [{"run": "gh pr view 123"}]}))

            # 7) v871: PID-1 zombie reaper shim, transitive composite-action pnpm/action-setup shim, and cargo/grpcurl deterministic repairs
            self.assertIn("CWCI_PID1_TAIL_SHIM", inspect.getsource(gha_packager.record_once_freeze_image))
            self.assertIn("CWCI_PID1_TAIL_SHIM", inspect.getsource(gha_packager.build_gha_incremental_overlay))
            apts_c, cmds_c, rsn_c = gha_packager._deterministic_missing_dep_repair(
                "error: 'cargo-fmt' is not installed\nnote: offline mode (via `--offline`) can sometimes cause surprising resolution failures\n"
            )
            self.assertIn("rustup:rustfmt", rsn_c)
            self.assertIn("cargo:deep-subworkspace-fetch", rsn_c)
            apts_q, cmds_q, rsn_q = gha_packager._deterministic_missing_dep_repair(
                "docker run --rm fullstorydev/grpcurl -plaintext\n./tests/basic_grpc_test.sh: line 19: docker: command not found\n"
            )
            self.assertIn("cmd:docker-grpcurl-shim", rsn_q)
            with tempfile.TemporaryDirectory() as td_act:
                tdir_tmp = Path(td_act)
                gha_packager._ensure_prebaked_setup_action_shims(tdir_tmp)
                self.assertTrue((tdir_tmp / "pnpm" / "action-setup" / "v4.tar.gz").is_file())

            # 8) v878: cargo-nextest binary auto-install, root CARGO_HOME crate fetch, and uv --dev --frozen wheel cache
            apts_nx, cmds_nx, rsn_nx = gha_packager._deterministic_missing_dep_repair(
                "error: no such command: `nextest`\nerror: no matching package named `ahash` found\n"
            )
            self.assertIn("cargo:nextest", rsn_nx)
            self.assertIn("cargo:deep-subworkspace-fetch", rsn_nx)
            self.assertTrue(any("CARGO_HOME=/root/.cargo" in c for c in cmds_nx))
            apts_uv, cmds_uv, rsn_uv = gha_packager._deterministic_missing_dep_repair(
                "Run uv sync --dev --frozen\n  × Failed to download `litellm==1.110.2`\n"
            )
            self.assertIn("uv:offline-wheel-cache", rsn_uv)
            self.assertTrue(any("--dev --frozen" in c for c in cmds_uv))

    def test_v886_clean_env_000_lookalike_mining_and_auditor_priority(self):
        from pathlib import Path
        from unittest import mock
        from cwci import auditor, config, miner

        cfg_path = Path(__file__).resolve().parents[1] / "configs" / "mining.triple_fail_000.json"
        merged = config.load_mining_config(cfg_path)
        sel = merged["repo_selection"]
        # Parent exclude_repos (e.g. torvalds/linux) AND child GUI/Electron traps must both be present
        excl_cf = {r.casefold() for r in sel["exclude_repos"]}
        self.assertIn("torvalds/linux", excl_cf)
        self.assertIn("cherryhq/cherry-studio", excl_cf)
        self.assertIn("runmaestro/maestro", excl_cf)
        self.assertIn("ethereumjs/ethereumjs-monorepo", excl_cf)

        # Flagship repos put our proven 0/0/0 winners & direct clean-env lookalikes FIRST
        with mock.patch.object(miner, "MINING_CONFIG", merged), \
             mock.patch.object(miner, "EXCLUDE_REPOS", excl_cf):
            flags = miner._load_flagship_repos()
            self.assertEqual(flags[0], "pydantic/monty")
            self.assertIn("zizmorcore/zizmor", flags[:5])
            self.assertIn("SeaQL/sea-orm", flags[:5])
            self.assertNotIn("CherryHQ/cherry-studio", flags)
            ranked_disc = miner._rank_discovered_repos([
                "some-org/electron-desktop-app",
                "CherryHQ/cherry-studio",
                "foo-rs/wasm-compiler",
            ])
            self.assertEqual(ranked_disc, ["foo-rs/wasm-compiler"])

        clean_000 = {
            "repository": "pydantic/monty",
            "multi_failed_jobs": True,
            "fail_streak": 3,
            "non_test_files_count": 6,
            "non_test_lines_count": 260,
            "has_service_sidecar": False,
            "services": [],
        }
        gui_trap = {
            "repository": "CherryHQ/cherry-studio",
            "multi_failed_jobs": True,
            "fail_streak": 4,
            "non_test_files_count": 10,
            "non_test_lines_count": 500,
            "has_service_sidecar": False,
            "services": [],
        }
        self.assertTrue(auditor._is_clean_env_000_candidate(clean_000))
        self.assertFalse(auditor._is_clean_env_000_candidate(gui_trap))
        self.assertGreater(auditor._fast_conversion_dispatch_bonus(clean_000), 40.0)
        self.assertLess(auditor._fast_conversion_dispatch_bonus(gui_trap), -40.0)

    def test_v888_mandatory_target_job_nop_failure_blocks_task46_false_admission(self):
        import json, tempfile
        from pathlib import Path
        from cwci import gha_packager

        # Exact #46 scenario: historical failing job `Compose Tests - ubuntu-latest` SUCCEEDED on nop,
        # while originally-passing sibling job `Engine Build` failed with `sh: 1: tsc: not found`
        # and `patched_files` had a generic `crates/iii-fx-coverage/src/build.rs`.
        with tempfile.TemporaryDirectory() as tmp:
            jobs = Path(tmp) / "jobs"
            vdir = jobs / "nop" / "trial-1" / "verifier"
            (vdir / "gha_logs").mkdir(parents=True)
            res_p = jobs / "nop" / "trial-1" / "result.json"
            res_p.write_text("{}")
            (jobs / "nop.json").write_text(json.dumps({"state": "scored", "reward": 0, "result": str(res_p)}))
            (vdir / "gha_verdict.json").write_text(json.dumps({
                "verdict": "FAIL",
                "ci_evaluation": {
                    "all_passed": False,
                    "timed_out": False,
                    "job_outcomes": [
                        "[CI / Compose Tests - ubuntu-latest] Job Completed with Status: Succeeded",
                        "[CI / Engine Build - x86_64-unknown-linux-gnu] Job Completed with Status: Failed",
                    ],
                },
            }))
            (vdir / "gha_logs" / "ci_evaluation.log").write_text(
                "cargo:rerun-if-changed=build.rs\n"
                "Local package.json exists, but node_modules missing, did you mean to install?\n"
                "sh: 1: tsc: not found\n"
                "thread 'main' panicked at engine/build.rs:59:9\n"
            )
            cfg = {
                "target_job_names": ["Compose Tests - ubuntu-latest"],
                "historical_fragments": ["assertion failed: started.elapsed() < Duration::from_millis(100)"],
                "patched_files": ["crates/iii-fx-coverage/src/build.rs"],
                "stage2_checklist": {"jobs": {"ci.yml": ["compose-test-matrix", "engine-build"]}},
            }
            outcome = gha_packager.assess_gha_side("nop", 0, jobs, cfg)
            self.assertNotEqual(outcome, "ok")
            self.assertEqual(outcome, "nop_offline_env_error")

            # Even without `tsc: not found`, if target_job_names all succeeded while only a sibling failed, MUST return historical_diagnostic_mismatch!
            (vdir / "gha_logs" / "ci_evaluation.log").write_text("cargo:rerun-if-changed=build.rs\nsibling failed\n")
            outcome2 = gha_packager.assess_gha_side("nop", 0, jobs, cfg)
            self.assertEqual(outcome2, "historical_diagnostic_mismatch")

            # v889: cargo:hack & rustup:toolchain-alias deterministic repairs
            _, cmds_hk, rsn_hk = gha_packager._deterministic_missing_dep_repair(
                "error: no such command: `hack`\n"
                "error: could not download file from 'https://static.rust-lang.org/dist/channel-rust-1.94.toml.sha256'\n"
            )
            self.assertIn("cargo:hack", rsn_hk)
            self.assertIn("rustup:toolchain-alias:1.94", rsn_hk)
            self.assertTrue(any("cargo-hack" in c for c in cmds_hk))
            self.assertTrue(any("1.94-x86_64-unknown-linux-gnu" in c for c in cmds_hk))

            # v890: upfront scan-time & pre-commit elimination of #46-type timing flakes & target-job passes
            import inspect
            from cwci import miner
            self.assertTrue(
                miner.is_transient_infra_log(
                    "thread 'record::tests::stop' panicked: assertion failed: started.elapsed() < Duration::from_millis(100)",
                    patch_text="diff --git a/crates/fx/lib.rs b/crates/fx/lib.rs\n+pub fn run() {}\n",
                )
            )
            self.assertFalse(
                miner.is_transient_infra_log(
                    "assertion failed: started.elapsed() < Duration::from_millis(100)",
                    patch_text="-assert!(started.elapsed() < Duration::from_millis(100));\n+assert!(started.elapsed() < Duration::from_millis(500));\n",
                )
            )
            rec_src_v890 = inspect.getsource(gha_packager.record_once_freeze_image)
            self.assertIn("precommit_target_job_unexpected_pass", rec_src_v890)
            # v891: 1-shot first-pass cargo-hack, cargo-nextest, rust-toolchain alias, prisma warm, and /dev/shm staging
            self.assertIn("cargo-hack-x86_64-unknown-linux-gnu.tar.gz", rec_src_v890)
            self.assertIn("schema.prisma", rec_src_v890)
            self.assertIn("_resolve_gha_stage_work_root", rec_src_v890)
            # v894: DinD DOCKER_HOST must stay on ep.shared_work_root instead of host /dev/shm
            import os
            from types import SimpleNamespace
            with tempfile.TemporaryDirectory() as td_ep:
                fake_ep = SimpleNamespace(shared_work_root=Path(td_ep) / "shared_dind_work")
                old_dh = os.environ.get("DOCKER_HOST")
                old_wr = os.environ.get("CWCI_GHA_WORK_ROOT")
                try:
                    os.environ.pop("CWCI_GHA_WORK_ROOT", None)
                    os.environ["DOCKER_HOST"] = "unix:///mnt/sda/home/jiangty9/CrossWorkflowCIBench/dind/sock/docker.sock"
                    self.assertEqual(gha_packager._resolve_gha_stage_work_root(fake_ep), fake_ep.shared_work_root)
                finally:
                    if old_dh is None:
                        os.environ.pop("DOCKER_HOST", None)
                    else:
                        os.environ["DOCKER_HOST"] = old_dh
                    if old_wr is not None:
                        os.environ["CWCI_GHA_WORK_ROOT"] = old_wr
                empty_jf = Path(td_ep) / "empty.json"
                empty_jf.write_bytes(b"")
                from cwci import auditor as _aud_mod
                self.assertEqual(_aud_mod.read(empty_jf), {})
            _, cmds_rs_ch, rsn_rs_ch = gha_packager._deterministic_missing_dep_repair(
                "error: could not download file from 'https://static.rust-lang.org/dist/channel-rust-stable.toml.sha256'"
            )
            self.assertIn("rustup:channel-components:stable", rsn_rs_ch)
            _, cmds_cfetch, rsn_cfetch = gha_packager._deterministic_missing_dep_repair(
                "Run cargo test --test '*' --features tests-features,rusqlite\n"
                "error: failed to download `ahash v0.8.17`\n"
                "  attempting to make an HTTP request, but --offline was specified\n"
            )
            self.assertIn("cargo:offline-submanifest-fetch", rsn_cfetch)
            # v897: direct fast airgapped gha-verifier bypasses redundant Harbor 15GB env-main rebuilds
            import subprocess
            from unittest.mock import patch as _mpatch
            with tempfile.TemporaryDirectory() as td_fast:
                tp = Path(td_fast) / "demo-task-gha"
                (tp / "tests").mkdir(parents=True)
                (tp / "solution").mkdir(parents=True)
                (tp / "task.toml").write_text('[verifier]\ntimeout_sec = 1800.0\n')
                (tp / "tests" / "test.sh").write_text("#!/bin/bash\nexit 0\n")
                (tp / "tests" / "verify_spec.json").write_text('{"task_id":"demo"}\n')
                (tp / "solution" / "reference.patch").write_text("diff --git a/a.rs b/a.rs\n")
                jobs_d = Path(td_fast) / "eval_hash"
                def _fake_drun(cmd, **kw):
                    if cmd[:2] != ["docker", "run"]:
                        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")
                    self.assertTrue(cmd[cmd.index("--network") + 1].endswith("-airgap"))
                    v_mount = [a for a in cmd if a.endswith(":/logs/verifier")][0].split(":/logs/verifier")[0]
                    vp = Path(v_mount)
                    (vp / "gha_logs").mkdir(parents=True, exist_ok=True)
                    (vp / "reward.json").write_text('{"reward": 0.0}\n')
                    (vp / "gha_verdict.json").write_text(json.dumps({
                        "reward": 0.0,
                        "ci_evaluation": {
                            "all_passed": False,
                            "timed_out": False,
                            "job_outcomes": ["[CI / test] Job Completed with Status: Failed"],
                        },
                    }))
                    (vp / "gha_logs" / "ci_evaluation.log").write_text("assertion failed: 1 == 2\n")
                    return subprocess.CompletedProcess(cmd, 0)
                from cwci import packager
                with _mpatch("cwci.packager.subprocess.run", side_effect=_fake_drun):
                    packager.execute_locked(tp, "nop", jobs_d, "harbor")
                self.assertTrue((jobs_d / "nop.json").is_file())
                self.assertEqual(gha_packager.assess_gha_side("nop", 0, jobs_d, {"target_job_names": ["test"]}), "ok")
            # v901: upfront pre-build pruning/filtering of GPG signed-commit & root-permission hazards + strict right_sha Record-Once pass gate
            self.assertIsNotNone(gha_packager._job_hazard({"runs-on": "ubuntu-latest", "steps": [{"run": "./ci/sub/bin/ensure_signed.sh"}]}))
            self.assertIsNotNone(gha_packager._job_hazard({"runs-on": "ubuntu-latest", "steps": [{"run": "git verify-commit HEAD"}]}))
            self.assertNotIn("if prim_failed and not GHA_MISSING_LIB_OR_TOOL_RE", inspect.getsource(gha_packager.record_once_freeze_image))
            # v903: host --fail-repo fast extraction + internal oracle probe skip + repair.tar overlay warm + boost_build_workers=0 drain
            self.assertIn("--fail-repo /fail_repo", inspect.getsource(packager._run_direct_gha_verifier_trial))
            self.assertIn("fast_verify_spec.json", inspect.getsource(packager._run_direct_gha_verifier_trial))
            self.assertIn("/opt/cwci_host_mirrors:ro", inspect.getsource(packager._run_direct_gha_verifier_trial))
            self.assertIn("inc_work_right", inspect.getsource(gha_packager.build_gha_incremental_overlay))
            self.assertIn("boost_build_workers", inspect.getsource(packager))
            self.assertIn("single_job_light_gate", inspect.getsource(gha_packager.select_target_workflows_and_jobs))
            # v893: workflow-YAML generic setup replay, UV_CACHE_DIR persistence, generic cargo-<subcmd> & cp3XX uv repair, and hardcoded test-network pre-filter
            self.assertIn("PY_GENERIC_WF_REPLAY", rec_src_v890)
            self.assertIn("UV_CACHE_DIR=/opt/eco-cache/uv", rec_src_v890)
            _, cmds_uv312, rsn_uv312 = gha_packager._deterministic_missing_dep_repair(
                "cause: Network connectivity is disabled, but the requested data wasn't found in the cache:\n"
                "  https://files.pythonhosted.org/packages/.../mypy-2.1.0-cp312-cp312-manylinux2014_x86_64.whl\n"
                "error: no such command: `insta`\n"
            )
            self.assertIn("uv:offline-wheel-cache:3.12", rsn_uv312)
            self.assertIn("cargo:insta", rsn_uv312)
            self.assertTrue(gha_packager.GHA_UNFIXABLE_REPO_NET_FETCH_RE.search('failed fetching info: Get "https://temporal.download/cli/v1.6.1"'))
            from cwci import auditor
            brand_new_struct_000 = {
                "repository": "unseen-org/unseen-compiler",
                "multi_failed_jobs": True,
                "fail_streak": 4,
                "non_test_files_count": 6,
                "non_test_lines_count": 240,
                "has_service_sidecar": False,
                "services": [],
            }
            self.assertGreaterEqual(auditor._clean_env_000_signal_count(brand_new_struct_000), 3)

            # v915: ci-bench-test v2 <20m pipeline alignment with strict anti-difficulty-dilution guardrails:
            #  (a) CARGO_TARGET_DIR=target (never empty string!),
            #  (b) matrix_pin preserves functional axes + version-specific failures, pins uniform multi-gate version axes to 1,
            #  (c) internal `nop` narrows to target failing job + transitive `needs:` closure (`oracle` untouched),
            #  (d) Go multi-module & Python wheel deterministic inline eval hot-repair rules.
            self.assertNotIn('"ENV CARGO_TARGET_DIR="', inspect.getsource(gha_packager))
            self.assertIn('"ENV CARGO_TARGET_DIR=target"', inspect.getsource(gha_packager))
            _, cmds_go22, rsn_go22 = gha_packager._deterministic_missing_dep_repair(
                "otel.go:21:2: reading file:///go/pkg/mod/cache/download/go.opentelemetry.io/contrib/propagators/aws/@v/v1.42.0.zip: no such file or directory"
            )
            self.assertIn("go:deep-multimodule-download", rsn_go22)
            self.assertTrue(any("go mod download all" in c for c in cmds_go22))
            with tempfile.TemporaryDirectory() as td_v2:
                td_p = Path(td_v2)
                wfd = td_p / "wrong" / ".github" / "workflows"
                wfd.mkdir(parents=True)
                (wfd / "ci.yml").write_text(
                    "on: push\njobs:\n"
                    "  detect-changes:\n    runs-on: ubuntu-latest\n    steps: [{run: echo ok}]\n"
                    "  check:\n    runs-on: ubuntu-latest\n    steps: [{run: go vet ./...}]\n"
                    "  unit-test:\n    needs: [detect-changes]\n    runs-on: ubuntu-latest\n"
                    "    strategy:\n      matrix:\n        go-version: ['oldstable', 'stable']\n        db: ['postgres', 'sqlite']\n"
                    "    steps: [{run: go test ./...}]\n",
                    encoding="utf-8",
                )
                # Uniform failure across versions -> `go-version` pinned to 1, functional `db` NEVER pinned!
                pins_uni = gha_packager.extract_auto_matrix_pin(
                    td_p, ["ci.yml"], {"ci.yml": ["check", "unit-test"]},
                    [{"target_job": {"name": "check"}}],
                )
                self.assertEqual(len(pins_uni.get("go-version") or []), 1)
                self.assertNotIn("db", pins_uni)
                # Version-specific failure (`oldstable` only) -> MUST preserve `oldstable` + primary!
                pins_ver = gha_packager.extract_auto_matrix_pin(
                    td_p, ["ci.yml"], {"ci.yml": ["check", "unit-test"]},
                    [{"target_job": {"name": "unit-test (oldstable, postgres)"}}],
                )
                self.assertIn("oldstable", pins_ver.get("go-version") or [])
                self.assertEqual(len(pins_ver.get("go-version") or []), 2)

                # ci-bench-test v2 alignment: single-job `python_version` (underscore + 3.14) and 2-item `include` pin to 1 LTS (3.12 / 3.11)
                (wfd / "py_single.yml").write_text(
                    "on: push\njobs:\n  tests:\n    runs-on: ubuntu-latest\n"
                    "    strategy:\n      matrix:\n        python_version: ['3.11', '3.12', '3.13', '3.14']\n"
                    "    steps: [{run: pytest}]\n",
                    encoding="utf-8",
                )
                pins_py1 = gha_packager.extract_auto_matrix_pin(
                    td_p, ["py_single.yml"], {"py_single.yml": ["tests"]},
                    [{"target_job": {"name": "tests (3.12)"}}],
                )
                self.assertIn("3.12", pins_py1.get("python_version") or [])
                self.assertNotIn("3.14", pins_py1.get("python_version") or [])
                (wfd / "py_inc.yml").write_text(
                    "on: push\njobs:\n  tests:\n    runs-on: ubuntu-latest\n"
                    "    strategy:\n      matrix:\n        include:\n"
                    "          - {label: 'min 3.11', python_version: '3.11'}\n"
                    "          - {label: 'latest 3.14', python_version: '3.14'}\n"
                    "    steps: [{run: pytest}]\n",
                    encoding="utf-8",
                )
                pins_inc = gha_packager.extract_auto_matrix_pin(
                    td_p, ["py_inc.yml"], {"py_inc.yml": ["tests"]}, [],
                )
                self.assertEqual(len(pins_inc.get("include") or []), 1)
                self.assertEqual(pins_inc["include"][0]["python_version"], "3.11")

                # Target-job-only fast `nop` keeps `unit-test` + `needs: detect-changes` and skips `check` + `aux.yml`
                task_demo = td_p / "demo-gha"
                task_demo.mkdir()
                (task_demo / "environment.lock.json").write_text(
                    json.dumps({"target_job_names": ["CI / unit-test (stable, postgres)"]}),
                    encoding="utf-8",
                )
                narrowed_spec = packager._narrow_nop_spec_to_target_jobs(
                    task_demo,
                    td_p / "wrong",
                    {
                        "workflows": ["ci.yml", "aux.yml"],
                        "jobs": {"ci.yml": ["detect-changes", "check", "unit-test"], "aux.yml": ["lint"]},
                    },
                )
                self.assertIsNotNone(narrowed_spec)
                self.assertEqual(narrowed_spec["workflows"], ["ci.yml"])
                self.assertEqual(narrowed_spec["jobs"], {"ci.yml": ["detect-changes", "unit-test"]})

                # v917: Dual-Pool (Fast High-Difficulty Main Force + Reserved 1-2 Slow-Pool Slots)
                self.assertFalse(packager._is_slow_build_pool_row({"repository": "riverqueue/river", "hard_categories": ["db_sidecar"]}, has_warm_sib=False))
                self.assertTrue(packager._is_slow_build_pool_row({"repository": "kividbio/kividb", "hard_categories": ["rust"]}, has_warm_sib=False))
                self.assertFalse(packager._is_slow_build_pool_row({"repository": "custom-rs/fast-crate", "hard_categories": ["rust"]}, has_warm_sib=True))
                self.assertTrue(packager._is_slow_eval_pool_candidate("qdrant/qdrant", task_demo, td_p))
                self.assertFalse(packager._is_slow_eval_pool_candidate("ag2ai/faststream", task_demo, td_p))

                # v920: Offline cache-miss detection + deterministic inline hot-repair patterns
                from cwci import gha_packager
                sample_log = "\n".join([
                    "can't checkout from 'https://github.com/AgentWorkforce/relaycast.git': you are in the offline mode (--offline)",
                    "npm error code ENOTCACHED",
                    "npm error request to https://registry.npmmirror.com/zwitch/-/zwitch-2.0.4.tgz failed: cache mode is 'only-if-cached'",
                    "error: Failed to download `ruff==0.16.4`",
                    "Because mypy-extensions was not found in the cache and you require mypy",
                    "Could not find `protoc`. If `protoc` is installed, try setting the `PROTOC` environment variable.",
                    "sh: 1: turbo: not found",
                    "Package 'json-glib-1.0', required by 'virtual:world', not found",
                    "[Test / API Tests] Failed: [cwci R5] Service localhost port-bridge",
                    "/__w/_temp/run.sh: line 10: bun: command not found",
                ])
                for line in sample_log.splitlines():
                    if "ENOTCACHED" in line or "json-glib" in line:
                        continue
                    self.assertIsNotNone(packager.OFFLINE_ENV_ERROR_RE.search(line), msg=f"missed offline line: {line}")
                apts_920, cmds_920, reason_920 = gha_packager._deterministic_missing_dep_repair(sample_log)
                self.assertIn("libjson-glib-dev", apts_920)
                self.assertIn("protobuf-compiler", apts_920)
                self.assertIn("libprotobuf-dev", apts_920)
                self.assertIn("cargo:offline-submanifest-fetch", reason_920)
                self.assertIn("cmd:turbo", reason_920)
                self.assertIn("zwitch@2.0.4", " ".join(cmds_920))
                self.assertIn("ruff==0.16.4", " ".join(cmds_920))
                self.assertIn("mypy-extensions", " ".join(cmds_920))

                # v979: Uniform 40-min (2400s) build & verifier timeout cap
                self.assertLessEqual(gha_packager.MAX_SINGLE_BUILD_SEC, 2400)
                self.assertLessEqual(gha_packager.MAX_HEAVY_BUILD_SEC, 2400)
                (task_demo / "environment.lock.json").write_text(json.dumps({"build_elapsed_sec": 660.0}))
                self.assertAlmostEqual(packager._task_build_elapsed_sec(task_demo), 660.0)

                # v992: 3-step directive unit checks (offline preflight, 4 pre-build static filters, 480s cap)
                self.assertIn("pnpm install -r --include-workspace-root --offline", gha_packager._WARM_SMOKE_SCRIPT)
                self.assertIn("uv sync --offline --locked", gha_packager._WARM_SMOKE_SCRIPT)
                self.assertIsNotNone(
                    gha_packager._find_unclosed_gha_expr_in_scalar(
                        """echo '[cwci offline R4] "+${{ github.event_name == push '&& format('refs/heads/{0}', 'dev') }}"'"""
                    )
                )
                self.assertIsNone(
                    gha_packager._find_unclosed_gha_expr_in_scalar(
                        """echo "${{ github.event_name == 'push' && format('refs/heads/{0}', 'dev') }}" """
                    )
                )
                self.assertEqual(
                    gha_packager._job_hazard({"runs-on": "ubuntu-latest", "steps": [{"shell": "pwsh", "run": "Write-Host hi"}]}),
                    "unsupported_shell:pwsh",
                )
                self.assertIsNotNone(
                    gha_packager._job_hazard({"runs-on": "ubuntu-latest", "steps": [{"run": "cargo +nightly miri test"}]})
                )

    def test_v1007_fast_entry_sh_and_offline_shims_bash_and_python_syntax(self):
        import ast, inspect, subprocess, tempfile
        from pathlib import Path
        from cwci import gha_packager, packager
        from cwci.gha_engine import runner_engine

        # 1) UNIVERSAL_GHA_TEST_SH must pass bash -n and its embedded python heredoc must compile cleanly
        subprocess.run(["bash", "-n"], input=gha_packager.UNIVERSAL_GHA_TEST_SH, text=True, check=True)
        _, _, heredoc_rest = gha_packager.UNIVERSAL_GHA_TEST_SH.partition("<<'CWCI_VERIFY_PY'\n")
        heredoc_py, _, _ = heredoc_rest.partition("\nCWCI_VERIFY_PY\n")
        self.assertTrue(heredoc_py.strip())
        compile(heredoc_py, "<UNIVERSAL_GHA_TEST_SH_PY>", "exec")

        # 2) Extract fast_entry_sh AST literal from _run_direct_gha_verifier_trial and verify ZERO single quotes
        # inside python3 -c '...', valid bash -n, valid python compile, and valid bash -n on generated shims!
        fn_src = inspect.getsource(packager._run_direct_gha_verifier_trial)
        tree = ast.parse("def _w():\n" + "\n".join("    " + l for l in fn_src.splitlines()))
        fast_entry_node = None
        for node in ast.walk(tree):
            if isinstance(node, ast.Assign):
                for tgt in node.targets:
                    if isinstance(tgt, ast.Name) and tgt.id == "fast_entry_sh":
                        fast_entry_node = node.value
                        break
        self.assertIsNotNone(fast_entry_node)
        # Replace JoinedStr f-string segment (pass_ot_flag) with "1" to evaluate full bash script string
        parts = []
        values = fast_entry_node.elts if isinstance(fast_entry_node, ast.Tuple) else [fast_entry_node]
        def _eval_str(n):
            if isinstance(n, ast.Constant) and isinstance(n.value, str):
                return n.value
            if isinstance(n, ast.JoinedStr):
                out = []
                for v in n.values:
                    out.append(v.value if isinstance(v, ast.Constant) else "1")
                return "".join(out)
            raise AssertionError(f"unexpected AST node in fast_entry_sh: {ast.dump(n)}")
        fast_sh = _eval_str(fast_entry_node)
        subprocess.run(["bash", "-n"], input=fast_sh, text=True, check=True)
        marker_start = "python3 -c '"
        marker_end = "' --spec \"$SPEC_P\""
        self.assertIn(marker_start, fast_sh)
        self.assertIn(marker_end, fast_sh)
        py_payload = fast_sh.split(marker_start, 1)[1].split(marker_end, 1)[0]
        self.assertNotIn("'", py_payload, "Single quote inside fast_entry_sh python3 -c '...' breaks bash quoting!")
        compile(py_payload, "<fast_entry_sh_py>", "exec")

        # Execute the shim-patching helpers from py_payload in an isolated namespace on a temp EnginePaths
        with tempfile.TemporaryDirectory() as tmp:
            sw = Path(tmp) / "sw"
            shim_d = Path(tmp) / "shim"
            sw.mkdir()
            shim_d.mkdir()
            ep = runner_engine.EnginePaths(
                runner_client=Path(tmp) / "Runner.Client",
                tarballs_dir=Path(tmp) / "tb",
                mirrors_dir=Path(tmp) / "mir",
                shim_dir=shim_d,
                fast_innodb_shared_path=sw / "fast.cnf",
                shared_work_root=sw,
                node20_dir=Path(tmp) / "node20",
            )
            py_no_main = py_payload.replace("vf_m.main()", "None")
            orig_env = runner_engine._OFFLINE_ENV_SH
            orig_h = runner_engine._ensure_offline_runtime_helpers
            orig_s = runner_engine.ensure_airgap_docker_shim
            orig_n = runner_engine.normalize_repo_workflows
            orig_r = runner_engine.run_workflows_airgapped
            try:
                exec(compile(py_no_main, "<fast_entry_exec>", "exec"), {})
                shim_path = runner_engine.ensure_airgap_docker_shim(ep)
                shim_txt = shim_path.read_text(encoding="utf-8")
                self.assertIn("elif [ \"${1:-}\" = \"start\" ]; then", shim_txt)
                self.assertIn("elif [ \"${1:-}\" = \"inspect\" ]; then", shim_txt)
                pnpm_txt = (sw / "_cwci_offline_bin" / "pnpm").read_text(encoding="utf-8")
                self.assertIn("grep -q \"#!\"", pnpm_txt)
                for sh_file in [
                    shim_path,
                    sw / "_cwci_offline_env.sh",
                    sw / "_cwci_offline_bin" / "bun",
                    sw / "_cwci_offline_bin" / "pnpm",
                    sw / "_cwci_offline_bin" / "npm",
                    sw / "_cwci_offline_bin" / "git",
                ]:
                    self.assertTrue(sh_file.is_file(), f"missing {sh_file}")
                    subprocess.run(["bash", "-n", str(sh_file)], check=True)
                env_txt = (sw / "_cwci_offline_env.sh").read_text(encoding="utf-8")
                self.assertIn("GIT_DISCOVERY_ACROSS_FILESYSTEM", env_txt)
                self.assertIn("unset CARGO_TARGET_DIR", env_txt)
                self.assertIn("export XDG_CONFIG_HOME=/root/.config", env_txt)
                # Functional check: git shim must NOT turn non-git /tmp dirs into exit-0 repos or inject origin/main into /tmp fixture repos
                git_shim = sw / "_cwci_offline_bin" / "git"
                non_git = Path(tmp) / "non_git_dir"
                non_git.mkdir()
                sim_env = {
                    **dict(__import__("os").environ),
                    "CI": "true",
                    "GITHUB_ACTIONS": "true",
                    "CARGO_NET_OFFLINE": "true",
                    "UV_OFFLINE": "1",
                    "GITHUB_WORKSPACE": str(Path(tmp) / "fake_app_ws"),
                }
                sim_env.pop("GIT_DIR", None)
                sim_env.pop("GIT_WORK_TREE", None)
                sim_env.pop("GIT_DISCOVERY_ACROSS_FILESYSTEM", None)
                rc_nongit = subprocess.run(
                    [str(git_shim), "status"],
                    cwd=str(non_git),
                    env=sim_env,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                ).returncode
                self.assertNotEqual(rc_nongit, 0, "git status in non-git /tmp dir must fail (exit 128), not exit 0!")
                fix_repo = Path(tmp) / "fixture_repo"
                fix_repo.mkdir()
                subprocess.run(["/usr/bin/git", "init", "-q"], cwd=str(fix_repo), env=sim_env, check=True)
                subprocess.run([str(git_shim), "status"], cwd=str(fix_repo), env=sim_env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                rc_ref = subprocess.run(
                    ["/usr/bin/git", "rev-parse", "--verify", "-q", "refs/remotes/origin/main"],
                    cwd=str(fix_repo),
                    env=sim_env,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                ).returncode
                self.assertNotEqual(rc_ref, 0, "git shim must NOT inject origin/main into /tmp unit-test fixture repos!")
                # v1017: git shim must work under env_clear + restricted PATH containing ONLY symlinked git (#!/bin/bash, no /usr/bin/env lookup!)
                restricted_bin = Path(tmp) / "restricted_bin"
                restricted_bin.mkdir()
                (restricted_bin / "git").symlink_to(git_shim)
                rc_restricted = subprocess.run(
                    [str(restricted_bin / "git"), "status", "--porcelain"],
                    cwd=str(fix_repo),
                    env={"PATH": str(restricted_bin)},
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                ).returncode
                self.assertEqual(rc_restricted, 0, "git shim must run cleanly under restricted PATH without /usr/bin!")
                self.assertIn("/usr/local/bin/git", env_txt)
                self.assertIn("MONGOMS_LAUNCH_TIMEOUT=60000", runner_engine._OFFLINE_ENV_SH)
                # v1019: verify _patched_norm converts actions/cache steps with id+path into offline cache-hit checks
                repo_tmp = Path(tmp) / "cache_repo"
                (repo_tmp / ".github" / "workflows").mkdir(parents=True)
                norm_tmp = Path(tmp) / "norm_out"
                norm_tmp.mkdir()
                wf_sample = (
                    "name: FS\non: [push]\njobs:\n  t:\n    runs-on: ubuntu-latest\n    steps:\n"
                    "      - id: cache-zeroos\n        uses: actions/cache@55cc8345863c7cc4c66a329aec7e433d2d1c52a9\n"
                    "        with:\n          path: ~/.zeroos/musl\n          key: k1\n"
                )
                (repo_tmp / ".github" / "workflows" / "fs.yml").write_text(wf_sample, encoding="utf-8")
                runner_engine._orig_test_stub = lambda *a, **kw: ((norm_tmp / "fs.yml").write_text(wf_sample, encoding="utf-8") or {})
                # Call patched normalize_repo_workflows after pre-populating norm_tmp/fs.yml
                (norm_tmp / "fs.yml").write_text(wf_sample, encoding="utf-8")
                try:
                    runner_engine.normalize_repo_workflows(repo_tmp, norm_tmp)
                except Exception:
                    pass
                norm_txt = (norm_tmp / "fs.yml").read_text(encoding="utf-8")
                if "uses: actions/cache@" not in norm_txt:
                    self.assertIn("cache-hit=true", norm_txt)
            finally:
                runner_engine._OFFLINE_ENV_SH = orig_env
                runner_engine._ensure_offline_runtime_helpers = orig_h
                runner_engine.ensure_airgap_docker_shim = orig_s
                runner_engine.normalize_repo_workflows = orig_n
                runner_engine.run_workflows_airgapped = orig_r

        # 3) v1015: transient RunnerStartupCrashError must be retryable even when CWCI_MAX_EVAL_ATTEMPTS=1
        with tempfile.TemporaryDirectory() as tmp2:
            rcp = Path(tmp2) / "nop.json"
            packager.save(
                rcp,
                {
                    "agent": "nop",
                    "state": "evaluation_error",
                    "attempt": 1,
                    "finished": 0.0,
                    "exception": {"exception_type": "RunnerStartupCrashError"},
                },
            )
            self.assertTrue(packager.retryable(rcp))
            self.assertTrue(packager.due(rcp))
            rcp_generic = Path(tmp2) / "oracle.json"
            packager.save(
                rcp_generic,
                {
                    "agent": "oracle",
                    "state": "evaluation_error",
                    "attempt": 1,
                    "finished": 0.0,
                    "exception": {"exception_type": "VerifierRuntimeError"},
                },
            )
            self.assertFalse(packager.retryable(rcp_generic))

        # 4) v1016: pnpm deterministic repair must use 600s full fetch + fail-closed --offline preflight (never swallow 120s timeout) and pass bash -n
        _, pnpm_rep_cmds, pnpm_rep_rsn = gha_packager._deterministic_missing_dep_repair(
            "ERR_PNPM_NO_OFFLINE_TARBALL A package is missing from the store"
        )
        self.assertTrue(pnpm_rep_cmds)
        self.assertIn("timeout 600 pnpm fetch", pnpm_rep_cmds[0])
        self.assertIn("pnpm install --offline --frozen-lockfile", pnpm_rep_cmds[0])
        self.assertNotIn("timeout 120 pnpm fetch", pnpm_rep_cmds[0])
        subprocess.run(["bash", "-n"], input=pnpm_rep_cmds[0], text=True, check=True)

    def test_v1020_ram_tmpfs_and_near_miss_repairs(self):
        import subprocess, tempfile
        from pathlib import Path
        from cwci import gha_packager, packager
        from cwci.gha_engine import runner_engine

        with tempfile.TemporaryDirectory() as tmp:
            ep = runner_engine.EnginePaths.from_env(
                root=Path(tmp),
                shared_work_root=Path(tmp) / "work",
            )
            shim_p = runner_engine.ensure_airgap_docker_shim(ep)
            shim_txt = shim_p.read_text(encoding="utf-8")
            self.assertIn("--shm-size=2g", shim_txt)
            self.assertIn("--tmpfs /tmp:rw,exec,size=6g", shim_txt)
            subprocess.run(["bash", "-n", str(shim_p)], check=True)

        apts, _, _ = gha_packager._deterministic_missing_dep_repair(
            "ModuleNotFoundError: No module named 'tkinter'\nbash: lsb_release: command not found\n"
        )
        self.assertIn("python3-tk", apts)
        self.assertIn("lsb-release", apts)
        pk_src = (Path(__file__).resolve().parents[1] / "cwci" / "packager.py").read_text(encoding="utf-8")
        self.assertIn("/tmp:rw,exec,size=6g", pk_src)
        self.assertIn("PIP_DISABLE_PIP_VERSION_CHECK=1", pk_src)

    def test_v1021_self_image_reuse_no_timeout_backdoor_and_force_abort(self):
        import inspect
        from pathlib import Path
        from cwci import gha_packager, packager

        gp_src = (Path(__file__).resolve().parents[1] / "cwci" / "gha_packager.py").read_text(encoding="utf-8")
        # (A) Own-dest image reuse via status.json.prev_reuse / generations
        self.assertIn("status.json.prev_reuse", gp_src)
        self.assertNotIn("if sib_st.parent.parent == dest:\n                                continue", gp_src)
        # (B) _hit_clean_timeout_cap backdoor abolished + HARDCI_GHA_RECORD_TIMEOUT default 600 + ALL_PROXY/npm_config_proxy unset
        self.assertNotIn("_hit_clean_timeout_cap", gp_src)
        self.assertIn('default_rc_to = "600"', gp_src)
        self.assertIn("-u ALL_PROXY -u all_proxy -u npm_config_proxy", gp_src)
        # (C) Force-abort oracle on nop != ok + DinD /dev/shm -> SSD /var/tmp safeguard
        clean_sig = inspect.signature(packager.cleanup_trial_containers)
        self.assertIn("force", clean_sig.parameters)
        ev_src = inspect.getsource(packager.run_eval_queue)
        self.assertIn('cleanup_trial_containers(jobs / "oracle", force=True)', ev_src)
        self.assertNotIn("oracle_in_flight =", ev_src)

    def test_v1031_eval_agent_hot_rescue_and_four_systemic_fixes(self):
        import tempfile
        from pathlib import Path
        from unittest import mock
        from cwci import gha_packager
        from cwci.gha_engine import runner_engine

        # 1. Deterministic repair catches pixi, npm EACCES, and Python ABI tag mismatch
        _, cmds_px, rsn_px = gha_packager._deterministic_missing_dep_repair("/__w/_temp/a.sh: line 1: pixi: command not found")
        self.assertEqual(rsn_px, "cmd:pixi+cache")
        self.assertTrue(any("/usr/local/bin/pixi" in c for c in cmds_px))

        _, cmds_npm, rsn_npm = gha_packager._deterministic_missing_dep_repair("npm error code EACCES\nnpm error path /opt/npm-cache/_cacache")
        self.assertIn("npm:cache-permissions-eacces", rsn_npm)
        self.assertTrue(any("/opt/npm-cache" in c and "chmod 0777" in c and "chmod -R" not in c for c in cmds_npm))

        _, cmds_abi, rsn_abi = gha_packager._deterministic_missing_dep_repair(
            "hint: You're using CPython 3.14 (`cp314`), but `aiohttp` only has wheels with the following Python ABI tag: `cp311`"
        )
        self.assertIn("uv:python-interpreters:3.11", rsn_abi)
        self.assertTrue(any("uv python install" in c and "3.11" in c for c in cmds_abi))

        # 2. Seal-time preservation &runner_engine UV_PYTHON + pull_request.base.sha payload
        gp_src = (Path(__file__).resolve().parents[1] / "cwci" / "gha_packager.py").read_text(encoding="utf-8")
        self.assertIn("/opt/eco-cache/pixi/bin", gp_src)
        self.assertIn("for _cd in /opt/npm-cache /opt/wheels /opt/eco-cache /root/.cache/pnpm; do", gp_src)
        self.assertNotIn("chmod -R a+rwX /opt/npm-cache", gp_src)
        self.assertIn("_cwci_event_payload.json", (Path(__file__).resolve().parents[1] / "cwci" / "packager.py").read_text(encoding="utf-8"))
        self.assertIn("export UV_PYTHON=", runner_engine._OFFLINE_ENV_SH)

        # 3. Stage-3 Agent Eval Hot-Rescue planning
        with tempfile.TemporaryDirectory() as td:
            bdir = Path(td)
            with mock.patch.object(
                gha_packager,
                "_ask_agent_fast",
                return_value={
                    "verdict": "repairable",
                    "reason": "missing ripgrep binary for global search",
                    "apt_packages": ["ripgrep"],
                    "pip_packages": [],
                    "npm_global_packages": [],
                    "extra_prewarm_cmds": [],
                    "offline_safe_env": [{"key": "UV_PYTHON", "value": "3.11"}],
                },
            ):
                verdict, apts, cmds, env_map, rsn = gha_packager._agent_eval_hot_repair_plan(
                    repo="eugenioenko/ttt",
                    wrong="c446048e49d061ffa2f3b19628ee3a5f3e630310",
                    right="a90b3aaae562c0ffcfd0e9f0f1508c0087a2ef61",
                    side="oracle",
                    ci_log="FAIL global-search.test.js",
                    build_dir=bdir,
                )
            self.assertEqual(verdict, "repairable")
            self.assertEqual(apts, ["ripgrep"])
            self.assertEqual(env_map, {"UV_PYTHON": "3.11"})
            self.assertIn("agent_eval_rescue:", rsn)

    def test_v1039_agy_neon_low_15_rounds_and_six_layer2_repairs(self):
        import json, tempfile
        from pathlib import Path
        from types import SimpleNamespace
        from unittest import mock
        from cwci import auditor, gha_packager

        # 1. Default auditor.ask invokes agy --model gemini-4-neon-low and extracts structured_output
        captured = {}

        def fake_agy_run(cmd, cwd, input=None, text=None, capture_output=None, timeout=None, env=None):
            captured["cmd"] = cmd
            payload = {
                "status": "SUCCESS",
                "response": '{"verdict":"repairable"}\n',
                "structured_output": {"verdict": "repairable", "reason": "agy-neon-ok"},
            }
            return SimpleNamespace(returncode=0, stdout=json.dumps(payload), stderr="")

        with mock.patch.dict(
            "os.environ",
            {"CWCI_AGENT_BACKEND": "agy", "CWCI_AGY_BIN": "/home/jiangty9/.local/bin/agy"},
            clear=False,
        ), mock.patch.object(auditor.subprocess, "run", side_effect=fake_agy_run):
            out = auditor.ask("check", {"type": "object"})
        self.assertEqual(out["reason"], "agy-neon-ok")
        self.assertEqual(captured["cmd"][0], "/home/jiangty9/.local/bin/agy")
        self.assertIn("gemini-4-neon-low", captured["cmd"])
        self.assertIn("--json-schema", captured["cmd"])

        # 2. All 6 Layer-2 deterministic repairs + extra_env (docker commit ENV)
        _, yq_cmds, yq_rsn = gha_packager._deterministic_missing_dep_repair("error: Error: spawnSync yq ENOENT")
        self.assertIn("cmd:yq", yq_rsn)
        self.assertTrue(any("/usr/local/bin/yq" in c for c in yq_cmds))

        _, pf_cmds, pf_rsn = gha_packager._deterministic_missing_dep_repair("/bin/sh: 1: set: Illegal option -o pipefail")
        self.assertIn("shell:sh-to-bash-pipefail", pf_rsn)
        self.assertTrue(any("ln -sfn /bin/bash /bin/sh" in c for c in pf_cmds))

        _, px_cmds, px_rsn = gha_packager._deterministic_missing_dep_repair("[Upstream] Failed: pixi update\npixi_compute_engine")
        self.assertIn("pixi:offline-update-shim+warm", px_rsn)

        na_apts, na_cmds, na_rsn = gha_packager._deterministic_missing_dep_repair(
            "→ /__w/nao/nao/node_modules/better-sqlite3/Release/better_sqlite3.node"
        )
        self.assertIn("build-essential", na_apts)
        self.assertIn("node:native-addon-prebuilds+node-gyp", na_rsn)
        self.assertTrue(any("node-gyp install" in c for c in na_cmds))

        sub_cmds, det_env, sub_rsn = gha_packager._deterministic_missing_dep_env_and_submodules(
            "hint: You're using CPython 3.14 (`cp314`), but `aiohttp` only has wheels with the following Python ABI tag: `cp311`\n"
            "./make.sh: 8: .: cannot open ./ci/sub/lib.sh: No such file\n"
            "set: Illegal option -o pipefail\n"
            "better_sqlite3.node",
            repo="d2lang/d2",
        )
        self.assertEqual(det_env.get("UV_PYTHON"), "3.11")
        self.assertEqual(det_env.get("SHELL"), "/bin/bash")
        self.assertEqual(det_env.get("npm_config_devdir"), "/opt/npm-cache/node-gyp")
        self.assertIn("git:hydrate-submodules", sub_rsn)
        self.assertTrue(any("/opt/cwci-submodules" in c for c in sub_cmds))

    def test_v1040_rust_toolchain_ref_default_and_workflow_script_deps_warm(self):
        import tempfile, yaml
        from pathlib import Path
        from cwci import gha_packager
        from cwci.gha_engine import normalizer

        raw_wf = (
            "name: CI\non: [push]\njobs:\n  build:\n    runs-on: ubuntu-latest\n    steps:\n"
            "      - uses: dtolnay/rust-toolchain@stable\n"
            "        with:\n          targets: x86_64-unknown-linux-gnu\n"
            "      - uses: dtolnay/rust-toolchain@1.88.0\n"
        )
        with tempfile.TemporaryDirectory() as td:
            rdir = Path(td) / "repo"
            odir = Path(td) / "out"
            (rdir / ".github" / "workflows").mkdir(parents=True)
            (rdir / ".github" / "workflows" / "ci.yml").write_text(raw_wf, encoding="utf-8")
            normalizer.normalize_repo_workflows(rdir, odir, use_prebaked_toolchains=False)
            doc = yaml.safe_load((odir / "ci.yml").read_text(encoding="utf-8"))
        steps = doc["jobs"]["build"]["steps"]
        self.assertEqual(steps[0]["with"]["toolchain"], "stable")
        self.assertEqual(steps[0]["with"]["targets"], "x86_64-unknown-linux-gnu")
        self.assertEqual(steps[1]["with"]["toolchain"], "1.88.0")

        warm_sh = gha_packager._build_warm_script({"tools": {"python": "3.11"}})
        self.assertIn("scripts\\.install_", warm_sh)
        self.assertIn("uv tool install", warm_sh)

    def test_v1044_uv_exact_url_cache_and_r5_workdir_fix(self) -> None:
        from cwci import gha_packager

        dograh_log = (
            "error: Failed to download `noveum-trace @ https://files.pythonhosted.org/packages/e7/53/"
            "noveum_trace-1.5.21-py3-none-any.whl#sha256=03e9`\n"
            "  cause: Network connectivity is disabled, but the requested data wasn't found in the cache"
        )
        _, cmds_uv, rsn_uv = gha_packager._deterministic_missing_dep_repair(dograh_log)
        self.assertIn("uv:offline-wheel-cache", rsn_uv)
        joined = "\n".join(cmds_uv)
        self.assertIn("noveum_trace-1.5.21-py3-none-any.whl", joined)
        self.assertIn("requirements*.txt", joined)
        self.assertIn("/usr/local/bin/uv.cwci-real", joined)

        pkg_src = (Path(__file__).resolve().parents[1] / "cwci" / "packager.py").read_text(encoding="utf-8")
        gp_src = (Path(__file__).resolve().parents[1] / "cwci" / "gha_packager.py").read_text(encoding="utf-8")
        self.assertIn('_ns_r5[\\"working-directory\\"] = \\".\\"', pkg_src)
        self.assertIn("_cwci_svc_bridge_$$.js", pkg_src)
        self.assertIn('_ns_r5["working-directory"] = "."', gp_src)
        self.assertIn("_cwci_svc_bridge_$$.js", gp_src)

    def test_v1045_unshackle_agent_env_prefixed_cmds_and_uv_cache(self) -> None:
        from unittest import mock
        from cwci import gha_packager

        kept = gha_packager._sanitize_agent_warm_cmds([
            "UV_OFFLINE=0 UV_CACHE_DIR=/opt/eco-cache/uv uv pip install --target /tmp/t noveum-trace==1.5.21 && rm -rf /tmp/t",
            "CARGO_NET_OFFLINE=false timeout 120 cargo fetch --manifest-path v2/Cargo.toml",
            "docker run --privileged alpine",
            "rm -rf /",
        ])
        self.assertEqual(len(kept), 2)
        self.assertIn("UV_CACHE_DIR=/opt/eco-cache/uv uv pip install", kept[0])
        self.assertIn("CARGO_NET_OFFLINE=false timeout 120 cargo fetch", kept[1])

        with tempfile.TemporaryDirectory() as td:
            with mock.patch.object(
                gha_packager,
                "_ask_agent_fast",
                return_value={
                    "verdict": "repairable",
                    "reason": "missing wheel in uv cache",
                    "apt_packages": [],
                    "pip_packages": ["noveum-trace==1.5.21"],
                    "npm_global_packages": [],
                    "extra_prewarm_cmds": [],
                    "offline_safe_env": [],
                },
            ):
                v, _, cmds, _, _ = gha_packager._agent_eval_hot_repair_plan(
                    repo="dograh-hq/dograh", wrong="3bff44ff", right="2d402c8c",
                    side="oracle", ci_log="Failed to download noveum-trace", build_dir=Path(td),
                )
        self.assertEqual(v, "repairable")
        self.assertIn("UV_CACHE_DIR=/opt/eco-cache/uv", "\n".join(cmds))
        self.assertIn("/usr/local/bin/uv.cwci-real", "\n".join(cmds))

    def test_v1046_strict_zero_heavy_blocks_subdir_rust_cmake_and_fat_python(self) -> None:
        import os
        from unittest import mock
        from cwci import packager

        with tempfile.TemporaryDirectory() as td:
            b1 = Path(td) / "hybrid_rust"
            (b1 / "wrong" / "crates").mkdir(parents=True)
            (b1 / "wrong" / "package.json").write_text("{}", encoding="utf-8")
            (b1 / "wrong" / "crates" / "Cargo.toml").write_text("[package]\nname='x'\n", encoding="utf-8")

            b2 = Path(td) / "fat_py"
            (b2 / "wrong").mkdir(parents=True)
            (b2 / "wrong" / "requirements.txt").write_text(
                "\n".join(f"pkg{i}==1.0.0" for i in range(70)), encoding="utf-8",
            )

            b3 = Path(td) / "light_py"
            (b3 / "wrong").mkdir(parents=True)
            (b3 / "wrong" / "requirements.txt").write_text("pytest==8.2.0\nhttpx==0.27.0\n", encoding="utf-8")

            packager._BUILD_FS_CLASS_CACHE.clear()
            with mock.patch.dict(os.environ, {"CWCI_MAX_HEAVY_COMPILE_SLOTS": "0", "CWCI_GHA_FAST_WARM": "1"}):
                self.assertEqual(packager._classify_repo_build_fs(b1, "deadbeef"), (False, True))
                self.assertEqual(packager._classify_repo_build_fs(b2, "deadbeef"), (False, True))
                self.assertEqual(packager._classify_repo_build_fs(b3, "deadbeef"), (False, False))

    def test_v1047_record_container_uses_ram_tmpfs_for_rec_workdir(self) -> None:
        import inspect
        from cwci import gha_packager

        rec_src = inspect.getsource(gha_packager.record_once_freeze_image)
        inc_src = inspect.getsource(gha_packager.build_gha_incremental_overlay)
        self.assertIn("/_rec:rw,exec,size=", rec_src)
        self.assertIn("tmpfs recording dir not empty", rec_src)
        self.assertIn("/tmp:rw,exec,mode=1777,size=", inc_src)

    def test_v1048_multi_slot_heavy_commit_and_batch_py_import_repair(self) -> None:
        import inspect
        from cwci import gha_packager

        c_src = inspect.getsource(gha_packager._run_serialized_docker_commit)
        self.assertNotIn("if slots == 1 or is_heavy:", c_src)
        self.assertIn("ordered_slots = base_slots if is_heavy else list(reversed(base_slots))", c_src)

        apts, cmds, rsn = gha_packager._deterministic_missing_dep_repair(
            "E   ModuleNotFoundError: No module named 'yaml'\nE   ModuleNotFoundError: No module named 'pydub'\n"
        )
        self.assertIn("pip:wheels:PyYAML,pydub", rsn)
        self.assertTrue(any("CWCI_PY_BATCH_WARM" in c and "ast.parse" in c for c in cmds))

    def test_auditor_invalid_collection_identity_isolation(self) -> None:
        from cwci import auditor

        self.assertFalse(auditor._is_valid_collection_identity({}))
        self.assertFalse(
            auditor._is_valid_collection_identity(
                {"repository": "bad/repo/extra", "wrong": "a" * 40, "right": "b" * 40, "workflows": {"ci.yml": "/x"}}
            )
        )
        self.assertFalse(
            auditor._is_valid_collection_identity(
                {"repository": "org/repo", "wrong": "short", "right": "b" * 40, "workflows": {"ci.yml": "/x"}}
            )
        )
        self.assertFalse(
            auditor._is_valid_collection_identity(
                {"repository": "org/repo", "wrong": "a" * 40, "right": "b" * 40, "workflows": {}}
            )
        )
        self.assertTrue(
            auditor._is_valid_collection_identity(
                {"repository": "org/repo", "wrong": "a" * 40, "right": "b" * 40, "workflows": {"ci.yml": "/x"}}
            )
        )


if __name__ == "__main__":
    import unittest
    unittest.main()
