import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import harbor_resource_gc as gc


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
        import harbor_intake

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
        import harbor_eval_queue
        import pr_backport_harvester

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
                harbor_eval_queue.run("harbor", follow=True, workers=2)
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

    def test_agy_carbon_reviewer_and_expanded_hard_topologies(self):
        import json
        import harbor_intake
        import harbor_linux
        import harbor_model
        import harbor_services
        from workflow_plan import plan_workflow

        # 1. agy + Carbon reviewer invocation & structured_output parsing
        with mock.patch.dict("os.environ", {"HARDCI_MODEL_CLI": "/usr/local/bin/agy", "HARDCI_REVIEW_MODEL": "carbon"}):
            self.assertEqual(harbor_model.resolve_review_model(), "gemini-4-carbon-high")
            fake_out = json.dumps({"status": "SUCCESS", "structured_output": {"decision": "hard", "ok": True}})
            with mock.patch.object(
                harbor_model.subprocess,
                "run",
                return_value=mock.Mock(returncode=0, stdout=fake_out, stderr=""),
            ) as run_mock:
                ans = harbor_model.ask("check packet", {"type": "object"})
            self.assertEqual(ans, {"decision": "hard", "ok": True})
            called_cmd = run_mock.call_args[0][0]
            self.assertEqual(called_cmd[0], "/usr/local/bin/agy")
            self.assertIn("gemini-4-carbon-high", called_cmd)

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
        import failure_signatures
        import harbor_intake
        import harbor_services
        from workflow_plan import plan_workflow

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


if __name__ == "__main__":
    unittest.main()
