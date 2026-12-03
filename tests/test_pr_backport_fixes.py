import unittest

import pr_backport_harvester as pbh
import workflow_scope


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
        import workflow_plan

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
        import workflow_environment

        self.assertEqual(workflow_environment.image_spec("go", "1.18"), ("golang:1.18-bullseye", "/usr/local/go"))
        self.assertEqual(workflow_environment.image_spec("go", "1.24"), ("golang:1.24-bookworm", "/usr/local/go"))
        self.assertEqual(workflow_environment.image_spec("rust", "1.65.0"), ("rust:1.65.0-bullseye", "/usr/local/cargo"))

    def test_go_v_pytest_rust_signatures_and_ansi_normalization(self):
        import failure_signatures
        import harbor_admission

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
        from workflow_yaml import load_workflow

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
        import harbor_admission
        import harbor_eval_queue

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
        import failure_signatures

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


if __name__ == "__main__":
    unittest.main()
