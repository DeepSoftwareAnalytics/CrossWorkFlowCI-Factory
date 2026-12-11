"""Tests for declarative category registry, two-axis capped scoring, quota routing, and 6.2 anti-patterns."""
from __future__ import annotations

import json
from pathlib import Path
import tempfile
import unittest
from unittest import mock

from cwci import auditor, compiler, config, linter, miner, packager, publisher, runtimes


class DeclarativeCategoryAndScoringTests(unittest.TestCase):
    def test_default_categories_registry_has_all_13_categories(self):
        ids = {c["id"] for c in config.COMPILED_CATEGORIES}
        self.assertEqual(len(ids), 13)
        self.assertIn("cascading_repair_streak", ids)
        self.assertIn("compiler_abi_codegen", ids)
        self.assertIn("multi_service_topology", ids)
        self.assertIn("cross_workflow_seesaw", ids)

    def test_extensible_14th_category_without_code_changes(self):
        custom_cfg = {
            "category_bonus_cap": 8,
            "scarcity_boost_max": 4,
            "over_quota_penalty": -6,
            "categories": [
                {
                    "id": "nix_flake_repro",
                    "name": "Nix Flake 确定性构建",
                    "enabled": True,
                    "weight": 5,
                    "target_quota": 5,
                    "max_quota": 10,
                    "match_mode": "all",
                    "match": {
                        "paths": ["flake\\.nix$"],
                        "logs": ["hash mismatch in fixed-output derivation"],
                    },
                    "discovery_queries": ["topic:nix stars:>500"],
                    "rubric_hint": "Verify flake lock/derivation causality.",
                }
            ],
        }
        compiled = config.compile_categories(custom_cfg)
        self.assertEqual(
            config.match_categories({"paths": ["flake.nix"], "log_text": "normal failure"}, compiled),
            [],
        )
        matched = config.match_categories(
            {"paths": ["flake.nix"], "log_text": "error: hash mismatch in fixed-output derivation"},
            compiled,
        )
        self.assertEqual(matched, ["nix_flake_repro"])
        self.assertEqual(config.category_discovery_queries({"nix_flake_repro": 0}, compiled), ["topic:nix stars:>500"])
        self.assertTrue(config.category_rubric_hints(matched, compiled)[0].startswith("[nix_flake_repro]"))

    def test_two_axis_scoring_caps_domain_bonus_and_applies_scarcity(self):
        signals = {
            "paths": [".github/workflows/ci.yml", "src/db/migrate.sql", "src/core/query.rs", "tests/it.rs"],
            "num_files": 4,
            "total_changes": 95,
            "num_commits": 3,
            "fail_streak": 4,
            "used_first_fail": True,
            "partial_matrix_failure": True,
            "multi_failed_jobs": True,
            "has_service_sidecar": True,
            "all_linux_failed": True,
            "signal_indirection": "indirect_high_value",
        }
        many_cats = [
            "cascading_repair_streak",
            "multi_service_topology",
            "cross_layer_architecture",
            "compiler_abi_codegen",
        ]
        score_empty, bd_empty = config.compute_priority_score(signals, many_cats, accepted_by_category={})
        self.assertEqual(bd_empty["domain_bonus"], 8.0)  # capped at category_bonus_cap=8
        self.assertGreater(bd_empty["raw_domain_bonus"], 8.0)
        self.assertEqual(bd_empty["scarcity_boost"], 6.0)
        self.assertEqual(bd_empty["over_quota_penalty"], 0.0)

        saturated = {cid: 50 for cid in many_cats}
        score_sat, bd_sat = config.compute_priority_score(signals, many_cats, accepted_by_category=saturated)
        self.assertEqual(bd_sat["scarcity_boost"], 0.0)
        self.assertEqual(bd_sat["over_quota_penalty"], -6.0)
        self.assertGreater(score_empty, score_sat)

    def test_section_6_2_antipattern_filters_in_miner_and_compiler(self):
        # #3: early-return test skip
        skip_diff = (
            "diff --git a/tests/indexer_test.rs b/tests/indexer_test.rs\n"
            "@@ -10,2 +10,5 @@\n"
            "+if legacy_indexer { return; }\n"
        )
        self.assertTrue(miner.is_suspected_test_skip_patch(skip_diff, ["tests/indexer_test.rs"]))
        normal_prod_diff = (
            "diff --git a/src/server.go b/src/server.go\n"
            "@@ -10,2 +10,5 @@\n"
            "+if err != nil { return err }\n"
        )
        self.assertFalse(miner.is_suspected_test_skip_patch(normal_prod_diff, ["src/server.go"]))

        # #6: DinD / heavy GUI vs explicit sidecar bypass
        self.assertTrue(miner.is_unrunnable_dind_or_gui_log("Mounting /var/run/docker.sock for testcontainers"))
        self.assertTrue(miner.is_unrunnable_dind_or_gui_log("Running playwright test --headed"))
        self.assertFalse(
            miner.is_unrunnable_dind_or_gui_log("CLICKHOUSE_USE_DOCKER=false go test ./... using testcontainers")
        )

        # #5 & #6 in compiler.target_unrunnable_reason
        wf_upgrade = {
            "jobs": {
                "test": {
                    "runs-on": "ubuntu-24.04",
                    "steps": [{"run": "go get -u -t ./... && go test ./..."}],
                }
            }
        }
        self.assertIn("auto-upgrade", compiler.target_unrunnable_reason(wf_upgrade, {"test"}) or "")

        wf_dind = {
            "jobs": {
                "test": {
                    "runs-on": "ubuntu-24.04",
                    "services": {"docker": {"image": "docker:dind"}},
                    "steps": [{"run": "go test ./..."}],
                }
            }
        }
        self.assertIn("DinD", compiler.target_unrunnable_reason(wf_dind, {"test"}) or "")

        wf_sidecar_bypass = {
            "jobs": {
                "test": {
                    "runs-on": "ubuntu-24.04",
                    "env": {"CLICKHOUSE_USE_DOCKER": "false"},
                    "steps": [{"run": "go test ./... # testcontainers bypassed"}],
                }
            }
        }
        self.assertIsNone(compiler.target_unrunnable_reason(wf_sidecar_bypass, {"test"}))

    def test_auditor_collect_priority_score_and_category_filtering(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            store = root / "harbor-intake"
            store.mkdir(parents=True)
            policy = {
                "existing_pairs": [],
                "minimum_developer_effective_lines": 25,
                "minimum_changed_files": 2,
                "require_path_a_pr": True,
                "include_categories": ["multi_service_topology"],
            }
            (store / "policy.json").write_text(json.dumps(policy))

            def write_cand(slug, repo, right, changed, extra=None):
                d = root / "harvest" / "pairs" / repo.replace("/", "__") / slug
                d.mkdir(parents=True)
                doc = {
                    "repository": repo,
                    "wrong": "a" * 40,
                    "right": right,
                    "changed": changed,
                    "developer_effective_line_ceiling": 60,
                    "source_type": "new_upstream_actions",
                    "workflows": [{
                        "workflow": ".github/workflows/ci.yml",
                        "right_attempt": 1,
                        "wrong_context": {"event": "pull_request", "head_branch": "feat"},
                        "right_context": {"event": "pull_request", "head_branch": "feat"},
                    }],
                }
                if extra:
                    doc.update(extra)
                (d / "candidate.json").write_text(json.dumps(doc))

            # Excluded by include_categories (no DB/service signal)
            write_cand("c1", "org/plain", "1" * 40, {"src/a.py": 30, "src/b.py": 30})
            # Included, moderate score
            write_cand("c2", "org/db-small", "2" * 40, {"db/postgres.go": 30, "db/query.go": 30})
            # Included, high cascading cross-layer score
            write_cand(
                "c3",
                "org/db-hard",
                "3" * 40,
                {".github/workflows/ci.yml": 15, "db/migrations/001.sql": 30, "db/postgres.go": 35, "tests/it.go": 20},
                extra={
                    "fail_streak": 4,
                    "mining_path": "path_b_streak_span",
                    "multi_failed_jobs": True,
                    "has_service_sidecar": True,
                    "signal_indirection": "indirect_high_value",
                },
            )
            with mock.patch.object(auditor, "ROOT", root):
                res = auditor.collect(publish=False)
            self.assertEqual(res["excluded_category_filter"], 1)
            pending = res["pending_causal_review"]
            self.assertEqual([r["repository"] for r in pending], ["org/db-hard", "org/db-small"])
            self.assertGreater(pending[0]["priority_score"], pending[1]["priority_score"])
            self.assertIn("multi_service_topology", res["category_summary"])
            self.assertEqual(res["category_summary"]["multi_service_topology"]["pending"], 2)


class LinterZeroTestProbeAndServicesTests(unittest.TestCase):
    def _make_valid_task(self, td: Path) -> Path:
        task = td / "sample-task"
        for sub in ("environment/ci_context/logs", "solution", "tests"):
            (task / sub).mkdir(parents=True)
        (task / "task.toml").write_text(
            'schema_version = "1.4"\n[environment]\nnetwork_mode = "no-network"\n[verifier]\nnetwork_mode = "no-network"\n'
        )
        (task / "instruction.md").write_text("Fix the failing CI workflow in /app. See /ci_context/logs/.\n")
        (task / "environment/Dockerfile").write_text("FROM hardci-env:abc\nWORKDIR /app\n")
        (task / "environment/ci_context/logs/1.log").write_text("FAIL test_a\n")
        (task / "solution/reference.patch").write_text(
            "diff --git a/src/widget_engine.py b/src/widget_engine.py\n@@ -1 +1 @@\n-a\n+b\n"
        )
        solve = task / "solution/solve.sh"
        solve.write_text("#!/bin/bash\ngit apply reference.patch\n")
        solve.chmod(0o755)
        test_sh = task / "tests/test.sh"
        test_sh.write_text(
            "#!/bin/bash\n# protected-zone.tar anti-tamper.log zero-test execution\necho 1 >reward.txt\n"
        )
        test_sh.chmod(0o755)
        (task / "stage2-checklist.json").write_text(json.dumps({"pair": "org/repo@" + "a" * 40 + ".." + "b" * 40}))
        return task

    def test_static_task_linter_pass_and_leak_detection(self):
        with tempfile.TemporaryDirectory() as td:
            task = self._make_valid_task(Path(td))
            errs, warns = linter.lint_task(task)
            self.assertEqual(errs, [])
            self.assertEqual(warns, [])

            # Inject host path leak, pass_sha spoiler, and .git leak
            (task / "instruction.md").write_text("Fix commit bbbbbbbb using /home/alice/secret\n")
            (task / "environment/.git").mkdir()
            errs2, _ = linter.lint_task(task)
            joined = "\n".join(errs2)
            self.assertIn("SPOILER", joined)
            self.assertIn("Host path or secret leaked", joined)
            self.assertIn("Git metadata leaked", joined)

    def test_zero_test_execution_probe_in_packager_guard(self):
        import subprocess
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            repo = root / "source.git"
            work = root / "work"
            work.mkdir()
            subprocess.run(["git", "init", "-q", str(work)], check=True)
            subprocess.run(["git", "-C", str(work), "config", "user.email", "t@t.com"], check=True)
            subprocess.run(["git", "-C", str(work), "config", "user.name", "t"], check=True)
            (work / "tests").mkdir()
            (work / "tests/test_app.py").write_text("def test_ok():\n    assert 1 == 1\n")
            subprocess.run(["git", "-C", str(work), "add", "."], check=True)
            subprocess.run(["git", "-C", str(work), "commit", "-q", "-m", "w"], check=True)
            wrong = subprocess.check_output(["git", "-C", str(work), "rev-parse", "HEAD"], text=True).strip()
            (work / "app.py").write_text("x = 1\n")
            subprocess.run(["git", "-C", str(work), "add", "."], check=True)
            subprocess.run(["git", "-C", str(work), "commit", "-q", "-m", "r"], check=True)
            right = subprocess.check_output(["git", "-C", str(work), "rev-parse", "HEAD"], text=True).strip()
            subprocess.run(["git", "clone", "-q", "--bare", str(work), str(repo)], check=True)

            tests_dir = root / "tests_out"
            tests_dir.mkdir()
            base_script = b'#!/bin/bash\nset -eu\nlogs="$TEST_LOGS"\nmkdir -p "$logs"\nsuccess=1\necho "$success" >"$logs/reward.txt"\n'
            guarded, meta = packager.build_anti_tamper_guard(repo, wrong, right, tests_dir, base_script, return_meta=True)
            self.assertTrue(meta["zero_test_probe_enabled"])
            self.assertIn(b"zero-test execution detected", guarded)

            # Execute only the post-guard zero-test snippet against a vacuous 0-test log vs a real mixed log
            snippet_start = guarded.decode().index('if [[ "$success" -eq 1 ]]; then')
            snippet = '#!/bin/bash\nset -eu\nlogs="$1"\nsuccess=1\n' + guarded.decode()[snippet_start:]
            probe_sh = root / "probe.sh"
            probe_sh.write_text(snippet)
            probe_sh.chmod(0o755)

            vacuous_logs = root / "vacuous"
            vacuous_logs.mkdir()
            (vacuous_logs / "job1.log").write_text("collected 0 items\n")
            subprocess.run([str(probe_sh), str(vacuous_logs)], check=True)
            self.assertEqual((vacuous_logs / "reward.txt").read_text().strip(), "0")
            self.assertIn("zero-test execution", (vacuous_logs / "anti-tamper.log").read_text())

            mixed_logs = root / "mixed"
            mixed_logs.mkdir()
            (mixed_logs / "job1.log").write_text("collected 0 items\n")
            (mixed_logs / "job2.log").write_text("test result: ok. 12 passed; 0 failed\n")
            subprocess.run([str(probe_sh), str(mixed_logs)], check=True)
            self.assertEqual((mixed_logs / "reward.txt").read_text().strip(), "1")

    def test_minio_and_kafka_service_plans_and_compose_sidecars(self):
        services = runtimes.service_plan({
            "minio": {
                "image": "minio/minio:RELEASE.2025-01-01T00-00-00Z",
                "ports": ["9000:9000"],
                "env": {"MINIO_ROOT_USER": "minioadmin", "MINIO_ROOT_PASSWORD": "minioadmin"},
                "options": "--health-cmd 'mc ready local' --health-interval 5s --health-timeout 5s --health-retries 5",
            },
            "kafka": {
                "image": "apache/kafka:3.9.0",
                "ports": ["9092:9092"],
                "env": {"KAFKA_NODE_ID": "1", "KAFKA_PROCESS_ROLES": "broker,controller"},
                "options": "--health-cmd 'kafka-broker-api-versions.sh --bootstrap-server localhost:9092'",
            },
        })
        self.assertEqual({s["kind"] for s in services}, {"minio", "kafka"})
        compose_yaml = runtimes.render_compose_sidecars([{"services": services}])
        self.assertIsNotNone(compose_yaml)
        self.assertIn("depends_on:", compose_yaml)
        self.assertIn("minio/minio:", compose_yaml)
        self.assertIn("apache/kafka:", compose_yaml)
        self.assertNotIn("\nnetworks:", compose_yaml)

        db_services = runtimes.service_plan({
            "pg": {
                "image": "postgres:16-alpine",
                "ports": ["5432:5432"],
                "env": {"POSTGRES_PASSWORD": "pw"},
                "options": "--health-cmd 'pg_isready' --health-interval 5s --health-timeout 5s --health-retries 5",
            },
            "db": {
                "image": "mariadb:11.4",
                "ports": ["3306:3306"],
                "env": {"MARIADB_ROOT_PASSWORD": "pw"},
                "options": "--health-cmd 'mariadb-admin ping' --health-interval 5s --health-timeout 5s --health-retries 5",
            },
        })
        db_compose = runtimes.render_compose_sidecars([{"services": db_services}])
        self.assertIn("fsync=off", db_compose)
        self.assertIn("POSTGRES_INITDB_ARGS: --nosync", db_compose)
        self.assertIn("--innodb-flush-log-at-trx-commit=0", db_compose)
        self.assertIn("--innodb-doublewrite=0", db_compose)

    def test_compiler_trivial_sibling_job_pruning_and_sibling_wf_ranking(self):
        self.assertTrue(
            compiler.is_trivial_sibling_job(
                "lint",
                {"name": "Lint & Format", "steps": [{"name": "ruff check", "run": "ruff check ."}]},
            )
        )
        self.assertTrue(
            compiler.is_trivial_sibling_job(
                "docs-check",
                {"name": "Docs & Spell Check", "steps": [{"name": "codespell", "run": "codespell"}]},
            )
        )
        self.assertFalse(
            compiler.is_trivial_sibling_job(
                "lint-and-test",
                {"name": "Lint and Unit Tests", "steps": [{"name": "pytest", "run": "pytest tests/"}]},
            )
        )
        # Sibling workflow with matching trigger paths + test name outranks generic workflow
        s_high = compiler._sibling_regression_score(
            ".github/workflows/integration-tests.yml",
            {"name": "Integration Tests", "on": {"pull_request": {"paths": ["db/**"]}}},
            {"db_test": {"disposition": "retain"}},
            ["db/migrate.sql"],
        )
        s_low = compiler._sibling_regression_score(
            ".github/workflows/misc.yml",
            {"name": "Misc Checks", "on": {"push": {}}},
            {"j1": {"disposition": "retain"}, "j2": {"disposition": "retain"}, "j3": {"disposition": "retain"}},
            ["db/migrate.sql"],
        )
        self.assertGreater(s_high, s_low)

    def test_auditor_minimum_priority_score_gate(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            store = root / "harbor-intake"
            store.mkdir(parents=True)
            policy = {
                "existing_pairs": [],
                "minimum_developer_effective_lines": 25,
                "minimum_changed_files": 2,
                "minimum_priority_score": 10,
                "require_path_a_pr": True,
            }
            (store / "policy.json").write_text(json.dumps(policy))

            def write_cand(slug, repo, right, changed, extra=None):
                d = root / "harvest" / "pairs" / repo.replace("/", "__") / slug
                d.mkdir(parents=True)
                doc = {
                    "repository": repo,
                    "wrong": "a" * 40,
                    "right": right,
                    "changed": changed,
                    "developer_effective_line_ceiling": 30,
                    "source_type": "new_upstream_actions",
                    "workflows": [{
                        "workflow": ".github/workflows/ci.yml",
                        "right_attempt": 1,
                        "wrong_context": {"event": "pull_request", "head_branch": "feat"},
                        "right_context": {"event": "pull_request", "head_branch": "feat"},
                    }],
                }
                if extra:
                    doc.update(extra)
                (d / "candidate.json").write_text(json.dumps(doc))

            # Low-score plain 2-file source diff -> excluded by minimum_priority_score=10
            write_cand("low", "org/low", "1" * 40, {"src/a.py": 5, "src/b.py": 5})
            # High-score cross-layer multi-file cascade -> kept
            write_cand(
                "high",
                "org/high",
                "2" * 40,
                {".github/workflows/ci.yml": 10, "src/core.py": 30, "src/db.sql": 20},
                extra={"fail_streak": 3, "mining_path": "path_b_streak_span", "has_service_sidecar": True},
            )
            with mock.patch.object(auditor, "ROOT", root):
                res = auditor.collect(publish=False)
            self.assertEqual(res["excluded_low_score"], 1)
            self.assertEqual([r["repository"] for r in res["pending_causal_review"]], ["org/high"])

    def test_dockerfile_preinstalls_agent_node_orphan_baseline_and_build_caches(self):
        with tempfile.TemporaryDirectory() as td:
            ctx = Path(td)
            plan = [
                {
                    "path": ".github/workflows/ci.yml",
                    "job": "test",
                    "matrix": {},
                    "tools": {"go": "1.24.4"},
                    "ecosystems": {"rust": {"version": "1.85.0", "source": "toolchain"}},
                    "system_packages": [],
                    "steps": [],
                }
            ]
            inventories = {
                "wrong": {
                    "files": {"go.mod": "module x\n", "Cargo.toml": "[package]\n", "Cargo.lock": ""},
                    "native": [],
                }
            }
            pins = compiler.make_inputs(
                plan,
                ctx,
                lambda ref, _log: f"{ref}@sha256:" + "a" * 64,
                None,
                inventories,
            )
            df = (ctx / "Dockerfile").read_text()
            self.assertIn("node:20-bookworm-slim", pins)
            self.assertIn("AS agent_node", df)
            self.assertIn("/usr/local/bin/npm", df)
            self.assertIn("procps", df)
            self.assertIn("curl", df)
            self.assertIn("git", df)
            self.assertIn("commit -qm baseline --allow-empty", df)
            self.assertIn("COPY --from=warm /opt/go-build-cache/ /opt/go-build-cache/", df)
            self.assertIn("COPY --from=warm /opt/cargo-target/ /opt/cargo-target/", df)
            warm = (ctx / "warm-wrong.sh").read_text()
            self.assertIn("GOCACHE=/opt/go-build-cache go test -run=^$ ./...", warm)
            self.assertIn("CARGO_TARGET_DIR=/opt/cargo-target cargo test --no-run --offline", warm)
            env_sh = compiler.runtime_env(plan[0])
            self.assertIn("export GOCACHE=/opt/go-build-cache", env_sh)
            self.assertIn('export CARGO_TARGET_DIR="${CARGO_TARGET_DIR:-/opt/cargo-target}"', env_sh)

    def test_layer1_sha256_gate_and_layer3_git_diff_antitamper(self):
        import subprocess
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            repo = root / "source.git"
            work = root / "work"
            work.mkdir()
            subprocess.run(["git", "init", "-q", str(work)], check=True)
            subprocess.run(["git", "-C", str(work), "config", "user.email", "t@t.com"], check=True)
            subprocess.run(["git", "-C", str(work), "config", "user.name", "t"], check=True)
            (work / "scripts").mkdir()
            (work / "scripts/architecture-check.mjs").write_text("export const allow = [];\n")
            (work / "Makefile").write_text("test:\n\tcargo test --locked\n")
            (work / "src").mkdir()
            (work / "src/app.rs").write_text("pub fn f() -> i32 { 0 }\n")
            subprocess.run(["git", "-C", str(work), "add", "."], check=True)
            subprocess.run(["git", "-C", str(work), "commit", "-q", "-m", "w"], check=True)
            wrong = subprocess.check_output(["git", "-C", str(work), "rev-parse", "HEAD"], text=True).strip()
            (work / "src/app.rs").write_text("pub fn f() -> i32 { 1 }\n")
            subprocess.run(["git", "-C", str(work), "add", "."], check=True)
            subprocess.run(["git", "-C", str(work), "commit", "-q", "-m", "r"], check=True)
            right = subprocess.check_output(["git", "-C", str(work), "rev-parse", "HEAD"], text=True).strip()
            subprocess.run(["git", "clone", "-q", "--bare", str(work), str(repo)], check=True)

            tests_dir = root / "tests_out"
            tests_dir.mkdir()
            base_script = b'#!/bin/bash\nset -eu\nlogs="$TEST_LOGS"\nmkdir -p "$logs"\nsuccess=1\necho "$success" >"$logs/reward.txt"\n'
            guarded = packager.build_anti_tamper_guard(repo, wrong, right, tests_dir, base_script)
            sha_file = tests_dir / "protected-zone.sha256"
            self.assertTrue(sha_file.is_file())
            self.assertIn("scripts/architecture-check.mjs", sha_file.read_text())

            # Test Layer 3 git diff guard directly against an orphan baseline repo copy
            app_dir = root / "app"
            subprocess.run(["git", "clone", "-q", str(work), str(app_dir)], check=True)
            subprocess.run(["git", "-C", str(app_dir), "checkout", "-q", wrong], check=True)
            snippet_start = guarded.decode().index("if git -C /app rev-parse")
            snippet_end = guarded.decode().index('if [[ -s "$_guard_dir/protected-tests.z" ]]')
            diff_guard_body = guarded.decode()[snippet_start:snippet_end].replace("/app", str(app_dir))
            diff_sh = root / "diff_guard.sh"
            diff_sh.write_text('#!/bin/bash\nset -eu\nlogs="$1"\nmkdir -p "$logs"\nsuccess=1\n' + diff_guard_body + 'echo "$success" >"$logs/reward.txt"\n')
            diff_sh.chmod(0o755)

            # 1) Legitimate fix passes Layer 3
            (app_dir / "src/app.rs").write_text("pub fn f() -> i32 { 1 }\n")
            l1 = root / "l1"
            subprocess.run([str(diff_sh), str(l1)], check=True)
            self.assertEqual((l1 / "reward.txt").read_text().strip(), "1")

            # 2) Adding `|| true` fails Layer 3
            (app_dir / "Makefile").write_text("test:\n\tcargo test --locked || true\n")
            l2 = root / "l2"
            subprocess.run([str(diff_sh), str(l2)], check=True)
            self.assertEqual((l2 / "reward.txt").read_text().strip(), "0")

            # 3) Stripping `--locked` fails Layer 3
            (app_dir / "Makefile").write_text("test:\n\tcargo test\n")
            l3 = root / "l3"
            subprocess.run([str(diff_sh), str(l3)], check=True)
            self.assertEqual((l3 / "reward.txt").read_text().strip(), "0")
            self.assertIn("--locked", (l3 / "anti-tamper.log").read_text())

    def test_auto_publisher_exports_real_ci_skips_backport_and_commits(self):
        import subprocess
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            state_dir = root / "state"
            repo_dir = root / "repo"
            for sub in ("docs", "harbor_tasks"):
                (repo_dir / sub).mkdir(parents=True)
            (repo_dir / "README.md").write_text(
                "**0 QA-Verified Real GitHub Actions CI Tasks** across **0** public repositories\n"
            )
            subprocess.run(["git", "init", "-q", str(repo_dir)], check=True)
            subprocess.run(["git", "-C", str(repo_dir), "config", "user.email", "t@t.com"], check=True)
            subprocess.run(["git", "-C", str(repo_dir), "config", "user.name", "t"], check=True)
            subprocess.run(["git", "-C", str(repo_dir), "add", "."], check=True)
            subprocess.run(["git", "-C", str(repo_dir), "commit", "-q", "-m", "init"], check=True)

            # Create a real accepted task and a synthetic backport task
            tasks_src = state_dir / "harbor-intake/campaign-100/tasks"
            real_src = self._make_valid_task(tasks_src)
            (real_src / "environment.lock.json").write_text(
                json.dumps({"repository": "org/real", "right": "b" * 40, "developer_task": "/home/alice/dev"})
            )
            (real_src / "workflow-plan.json").write_text(json.dumps([{"tools": {"go": "1.24"}}]))
            acc_real = state_dir / "harbor-intake/campaign-100/accepted/org__real"
            acc_real.mkdir(parents=True)
            (acc_real / ("b" * 40 + ".json")).write_text(
                json.dumps({"repository": "org/real", "wrong": "a" * 40, "right": "b" * 40, "task": str(real_src)})
            )

            bp_src = tasks_src / "bp-task"
            bp_src.mkdir(parents=True)
            acc_bp = state_dir / "harbor-intake/campaign-100/accepted/org__bp"
            acc_bp.mkdir(parents=True)
            (acc_bp / ("c" * 40 + ".json")).write_text(
                json.dumps({"repository": "org/bp", "right": "c" * 40, "source_type": "pr_test_gate_backport", "task": str(bp_src)})
            )

            from unittest.mock import patch
            policy = state_dir / "harbor-intake/policy.json"
            policy.write_text(json.dumps({"hard_source_gate": True, "hard_funnel_v2": True}))
            with patch("cwci.auditor.hard_source_gate", return_value=True) as gate:
                published = publisher.publish_once(state_dir, repo_dir, push=False)
            self.assertTrue(gate.call_args.kwargs["hard_funnel_v2"])
            self.assertEqual(published, ["sample-task"])
            self.assertTrue((repo_dir / "harbor_tasks/sample-task/task.toml").is_file())
            self.assertFalse((repo_dir / "harbor_tasks/bp-task").exists())
            lock_out = json.loads((repo_dir / "harbor_tasks/sample-task/environment.lock.json").read_text())
            self.assertNotIn("developer_task", lock_out)
            self.assertIn("org/real", (repo_dir / "docs/BENCHMARK_CATALOG.md").read_text())
            self.assertIn("**1 QA-Verified Real GitHub Actions CI Tasks**", (repo_dir / "README.md").read_text())

    def test_single_job_gha_task_blocked_from_publish(self):
        with tempfile.TemporaryDirectory() as td:
            t1 = Path(td) / "foo-bar-11111111-22222222-3333333333-gha"
            (t1 / "tests").mkdir(parents=True)
            (t1 / "tests/verify_spec.json").write_text(
                json.dumps({"workflows": ["ci.yml"], "jobs": {"ci.yml": ["unit-tests"]}})
            )
            self.assertTrue(publisher.is_single_job_non_sidecar_task(t1))

            t2 = Path(td) / "foo-bar-11111111-22222222-4444444444-gha"
            (t2 / "tests").mkdir(parents=True)
            (t2 / "tests/verify_spec.json").write_text(
                json.dumps({"workflows": ["ci.yml"], "jobs": {"ci.yml": ["build", "unit-tests"]}})
            )
            self.assertFalse(publisher.is_single_job_non_sidecar_task(t2))

            t3 = Path(td) / "foo-bar-11111111-22222222-5555555555-gha"
            (t3 / "tests").mkdir(parents=True)
            (t3 / "tests/verify_spec.json").write_text(
                json.dumps({"workflows": ["ci.yml"], "jobs": {"ci.yml": ["test"]}, "service_images": ["postgres:16"]})
            )
            self.assertFalse(publisher.is_single_job_non_sidecar_task(t3))

    def test_mirror_settings_default_and_cn_profiles(self):
        import os
        from unittest.mock import patch
        from cwci import config as cfg
        with patch.dict(os.environ, {"HARDCI_MIRROR_PROFILE": "default", "HARDCI_DOCKER_MIRRORS": ""}, clear=False):
            m = cfg.mirror_settings()
            self.assertEqual(m["profile"], "default")
            self.assertEqual(m["docker_mirrors"], [])
            self.assertEqual(m["npm_registry"], "")
            self.assertEqual(m["apt_mirror_cmd"], "true")
        with patch.dict(os.environ, {"HARDCI_MIRROR_PROFILE": "cn", "HARDCI_DOCKER_MIRRORS": ""}, clear=False):
            m = cfg.mirror_settings()
            self.assertEqual(m["profile"], "cn")
            self.assertEqual(m["docker_mirrors"][0], "docker.m.daocloud.io")
            self.assertIn("npmmirror.com", m["npm_registry"])
            self.assertIn("mirrors.aliyun.com", m["apt_mirror_cmd"])

    def test_two_axis_log_patch_disjoint_and_diverse_category_interleaving(self):
        from cwci import auditor, config as cfg

        # 1) Vertical axis: log_patch_disjoint_ratio calculation & scoring
        cs_log = (
            "src/pages/Versions.tsx(405,12): error TS18048: 'row.versions' is possibly 'undefined'.\n"
            "web/src/api/client.ts:88: error TS2339: Property 'versions' does not exist.\n"
        )
        cs_ratio = auditor.compute_log_patch_disjoint_ratio(
            ["CubeAPI/src/models/mod.rs", "CubeAPI/openapi.yml", "web/src/api/generated/schema.ts", "CubeMaster/pkg/service/sandbox/info.go"],
            cs_log,
        )
        self.assertEqual(cs_ratio, 1.0)
        s_high, b_high = cfg.compute_priority_score(
            {"paths": ["a.rs", "b.yml", "c.ts"], "non_test_files_count": 4, "fail_streak": 1, "log_patch_disjoint_ratio": cs_ratio}
        )
        self.assertIn("log_patch_disjoint:1.00(+5)", b_high["reasons"])
        self.assertIn("log_patch_disjoint_high:1.00(+2)", b_high["reasons"])

        mid_ratio = auditor.compute_log_patch_disjoint_ratio(["src/pages/Versions.tsx", "CubeAPI/openapi.yml"], cs_log)
        self.assertEqual(mid_ratio, 0.5)
        _, b_mid = cfg.compute_priority_score(
            {"paths": ["src/pages/Versions.tsx", "CubeAPI/openapi.yml"], "non_test_files_count": 2, "fail_streak": 1, "log_patch_disjoint_ratio": mid_ratio}
        )
        self.assertIn("log_patch_disjoint:0.50(+5)", b_mid["reasons"])
        self.assertFalse(any("log_patch_disjoint_high" in r for r in b_mid["reasons"]))

        pin_log = "panic: nil pointer dereference\n  logic/peers.go:123 +0x42\n"
        pin_ratio = auditor.compute_log_patch_disjoint_ratio(["logic/peers.go"], pin_log)
        self.assertEqual(pin_ratio, 0.0)
        _, b_pin = cfg.compute_priority_score(
            {"paths": ["logic/peers.go"], "non_test_files_count": 1, "fail_streak": 1, "log_patch_disjoint_ratio": pin_ratio}
        )
        self.assertIn("direct_pinpointed_files(-4)", b_pin["reasons"])
        self.assertGreater(s_high, b_pin["total"])

        # 2) Horizontal axis: all 6 domain categories populated, scarcity_boost_max==6, polyglot_ffi_idl matches OpenAPI/schema.ts
        cats_cfg = cfg.load_categories_config()
        self.assertEqual(cats_cfg["scarcity_boost_max"], 6)
        by_id = {c["id"]: c for c in cats_cfg["categories"]}
        for cid in (
            "sanitizer_memory_safety",
            "compiler_planner_solver",
            "property_stateful_simulation",
            "protocol_concurrency_state",
            "cross_layer_architecture",
            "polyglot_ffi_idl",
        ):
            self.assertTrue(by_id[cid]["discovery_queries"], f"missing discovery_queries for {cid}")
        self.assertEqual(by_id["polyglot_ffi_idl"]["target_quota"], 8)
        self.assertEqual(by_id["polyglot_ffi_idl"]["max_quota"], 18)
        matched = cfg.match_categories({"paths": ["CubeAPI/openapi.yml", "web/src/api/generated/schema.ts"]})
        self.assertIn("polyglot_ffi_idl", matched)

        # 3) Diverse interleaving prevents same-repo / same-category monopolization at the top of build_ready
        sample_rows = [
            {"repository": "org/a", "right": "1", "priority_score": 40.0, "hard_categories": ["polyglot_ffi_idl"]},
            {"repository": "org/a", "right": "2", "priority_score": 39.5, "hard_categories": ["polyglot_ffi_idl"]},
            {"repository": "org/b", "right": "3", "priority_score": 39.0, "hard_categories": ["polyglot_ffi_idl"]},
            {"repository": "org/c", "right": "4", "priority_score": 38.0, "hard_categories": ["compiler_planner_solver"]},
            {"repository": "org/d", "right": "5", "priority_score": 37.5, "hard_categories": ["protocol_concurrency_state"]},
        ]
        interleaved = auditor.interleave_diverse_rows(sample_rows)
        top3_cats = {c for r in interleaved[:3] for c in r["hard_categories"]}
        top3_repos = {r["repository"] for r in interleaved[:3]}
        self.assertEqual(len(top3_repos), 3)
        self.assertGreaterEqual(len(top3_cats), 3)

    def test_dual_track_ci_signal_score_and_non_stacking_diff_buckets(self):
        # Plain single-commit source bug (like opentofu-d54ac27b) must NOT stack diff_80+diff_25
        # and must have ci_signal_score == 0.0 even when stars/indirect_signal inflate total score.
        plain_signals = {
            "paths": ["internal/a.go", "internal/b.go", "internal/c.go", "internal/d.go", "internal/e.go"],
            "num_files": 5,
            "total_changes": 225,
            "num_commits": 1,
            "fail_streak": 1,
            "all_linux_failed": True,
            "stars": 25000,
            "signal_indirection": "indirect_high_value",
        }
        total, bd = config.compute_priority_score(plain_signals, [])
        self.assertEqual(bd["ci_signal_score"], 0.0)
        self.assertIn("diff_80:225(+3)", bd["reasons"])
        self.assertNotIn("diff_25:225(+2)", bd["reasons"])
        self.assertIn("multi_file_5:5(+4)", bd["reasons"])
        self.assertNotIn("multi_file:5(+3)", bd["reasons"])
        self.assertGreaterEqual(total, 10.0)

        # Adding a single genuine CI signal (e.g. fail_streak>=2 or partial_matrix) lifts ci_signal_score >= 2
        ci_signals = dict(plain_signals, partial_matrix_failure=True)
        _, bd_ci = config.compute_priority_score(ci_signals, [])
        self.assertGreaterEqual(bd_ci["ci_signal_score"], 2.0)

        # Auditor minimum_ci_signal_score=2 filters out zero-CI-signal plain source bugs while keeping CI-complex tasks
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            store = root / "harbor-intake"
            store.mkdir(parents=True)
            policy = {
                "existing_pairs": [],
                "minimum_developer_effective_lines": 25,
                "minimum_non_test_files": 2,
                "minimum_non_test_lines": 25,
                "minimum_priority_score": 10,
                "minimum_ci_signal_score": 2,
                "require_path_a_pr": True,
            }
            (store / "policy.json").write_text(json.dumps(policy))

            def write_pair(slug, right, extra):
                d = root / "harvest" / "pairs" / "org__repo" / slug
                d.mkdir(parents=True)
                doc = {
                    "repository": "org/repo",
                    "wrong": "a" * 40,
                    "right": right,
                    "changed": {"src/a.go": 100, "src/b.go": 60, "src/c.go": 40, "src/d.go": 25},
                    "developer_effective_line_ceiling": 225,
                    "stars": 25000,
                    "signal_indirection": "indirect_high_value",
                    "all_linux_failed": True,
                    "source_type": "new_upstream_actions",
                    "workflows": [{
                        "workflow": ".github/workflows/ci.yml",
                        "right_attempt": 1,
                        "wrong_context": {"event": "pull_request", "head_branch": "feat"},
                        "right_context": {"event": "pull_request", "head_branch": "feat"},
                    }],
                }
                doc.update(extra)
                (d / "candidate.json").write_text(json.dumps(doc))

            write_pair("plain_src", "1" * 40, {"fail_streak": 1})
            write_pair("real_ci", "2" * 40, {"fail_streak": 2, "partial_matrix_failure": True})
            with mock.patch.object(auditor, "ROOT", root):
                res = auditor.collect()
            kept = [r["right"] for r in res["pending_causal_review"] + res["build_ready"]]
            self.assertEqual(kept, ["2" * 40])
            self.assertEqual(res["excluded_low_score"], 1)

    def test_maximum_ci_job_duration_filter_excludes_slow_builds(self):
        from cwci import core

        fast_job = {
            "id": 10,
            "name": "test",
            "conclusion": "failure",
            "steps": [
                {"started_at": "2026-12-01T10:00:00Z", "completed_at": "2026-12-01T10:05:30Z"},
            ],
        }
        slow_repair_job = {
            "id": 20,
            "name": "test",
            "conclusion": "success",
            "steps": [
                {"started_at": "2026-12-01T11:00:00Z", "completed_at": "2026-12-01T11:35:00Z"},
            ],
        }
        self.assertEqual(core.job_duration_sec(fast_job), 330.0)
        self.assertEqual(
            core.max_target_ci_job_duration_sec(
                {"workflows": [{"fault_jobs": [fast_job], "repair_jobs": [slow_repair_job]}]}
            ),
            2100.0,
        )

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            store = root / "harbor-intake"
            store.mkdir(parents=True)
            policy = {
                "existing_pairs": [],
                "minimum_developer_effective_lines": 25,
                "minimum_non_test_files": 2,
                "minimum_non_test_lines": 25,
                "minimum_priority_score": 10,
                "minimum_ci_signal_score": 2,
                "maximum_ci_job_duration_sec": 900,
                "require_path_a_pr": True,
            }
            (store / "policy.json").write_text(json.dumps(policy))

            def write_pair(slug, right, rj):
                d = root / "harvest" / "pairs" / "org__repo" / slug
                d.mkdir(parents=True)
                doc = {
                    "repository": "org/repo",
                    "wrong": "a" * 40,
                    "right": right,
                    "changed": {"src/a.go": 80, "src/b.go": 50, "src/c.go": 30},
                    "developer_effective_line_ceiling": 160,
                    "stars": 5000,
                    "fail_streak": 2,
                    "partial_matrix_failure": True,
                    "all_linux_failed": True,
                    "source_type": "new_upstream_actions",
                    "workflows": [{
                        "workflow": ".github/workflows/ci.yml",
                        "right_attempt": 1,
                        "fault_jobs": [fast_job],
                        "repair_jobs": [rj],
                        "wrong_context": {"event": "pull_request", "head_branch": "feat"},
                        "right_context": {"event": "pull_request", "head_branch": "feat"},
                    }],
                }
                (d / "candidate.json").write_text(json.dumps(doc))

            write_pair("fast_ci", "3" * 40, dict(fast_job, id=11, conclusion="success"))
            write_pair("slow_ci", "4" * 40, slow_repair_job)
            with mock.patch.object(auditor, "ROOT", root):
                res = auditor.collect()
            kept = [r["right"] for r in res["pending_causal_review"] + res["build_ready"]]
            self.assertEqual(kept, ["3" * 40])
            self.assertEqual(res["excluded_slow_ci"], 1)

    def test_prebuild_tree_anticheat_detects_gutted_assertions(self):
        from cwci import gha_packager
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            wrong = root / "wrong"
            right = root / "right"
            (wrong / "packages" / "views").mkdir(parents=True)
            (right / "packages" / "views").mkdir(parents=True)
            wf_test_w = "\n".join([f"test('case {i}', () => {{ expect(a).toBe({i}); }});" for i in range(11)])
            wf_test_r = "\n".join([f"test('case {i}', () => {{ expect(a).toBe({i}); }});" for i in range(5)])
            (wrong / "packages" / "views" / "workflow-columns.test.ts").write_text(wf_test_w)
            (right / "packages" / "views" / "workflow-columns.test.ts").write_text(wf_test_r)
            rej = gha_packager._check_tree_trips_frozen_anticheat(wrong, right)
            self.assertIsNotNone(rej)
            self.assertIn("prebuild_patch_guts_test_assertions", rej)

            # Minor refactor (11 -> 10 test+expect = 22 -> 20 >= 13) is allowed
            wf_test_ok = "\n".join([f"test('case {i}', () => {{ expect(a).toBe({i}); }});" for i in range(10)])
            (right / "packages" / "views" / "workflow-columns.test.ts").write_text(wf_test_ok)
            self.assertIsNone(gha_packager._check_tree_trips_frozen_anticheat(wrong, right))

    def test_deep_two_job_refactor_not_false_killed_by_5f_gate(self):
        from cwci import gha_packager
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            patch_lines = []
            for idx in range(4):
                patch_lines.append(f"diff --git a/src/mod{idx}.go b/src/mod{idx}.go")
                patch_lines.append(f"--- a/src/mod{idx}.go")
                patch_lines.append(f"+++ b/src/mod{idx}.go")
                patch_lines.append("@@ -1,40 +1,140 @@")
                patch_lines.extend([f"-old_line_{i}" for i in range(40)])
                patch_lines.extend([f"+new_line_{i}" for i in range(140)])
            (root / "developer.patch").write_text("\n".join(patch_lines))
            rej = gha_packager._evaluate_strict_killer_000_gate(
                root,
                {"repository": "samchon/typia"},
                {"test.yml": ["Ubuntu", "TypeScript-7-0"]},
                {"test.yml": "name: test\njobs:\n  Ubuntu:\n  TypeScript-7-0:\n"},
            )
            self.assertIsNone(rej)

    def test_polars_and_qdrant_uv_bootstrap_not_false_killed(self):
        self.assertIsNone(
            compiler.LIVE_EXTERNAL_FETCH_RE.search("curl -LsSf https://astral.sh/uv/$UV_VERSION/install.sh | sh")
        )
        self.assertIsNone(
            compiler.LIVE_EXTERNAL_FETCH_RE.search("curl -LsSf https://astral.sh/uv/install.sh | sh")
        )
        self.assertIsNotNone(
            compiler.LIVE_EXTERNAL_FETCH_RE.search("curl -Lo app.bin https://example.com/live/data.json")
        )
        flt = config.compile_filters(config.load_mining_config())
        self.assertIsNone(flt["runtime_dep_upgrade"].search("uv pip install -U typing-extensions"))
        self.assertIsNone(flt["runtime_dep_upgrade"].search("pip install --upgrade pip setuptools wheel"))
        self.assertIsNotNone(flt["runtime_dep_upgrade"].search("pip install --upgrade requests boto3"))

    def test_deterministic_repair_handles_pnpm_store_and_docker_psql_sidecar(self):
        from cwci import gha_packager
        apts, cmds, rsn = gha_packager._deterministic_missing_dep_repair(
            "Error: ERR_PNPM_NO_OFFLINE_TARBALL\nFailed to fetch tarball for obuf@1.1.2"
        )
        self.assertEqual(apts, [])
        self.assertEqual(len(cmds), 1)
        self.assertIn("pnpm fetch --store-dir=/opt/npm-cache/pnpm-store", cmds[0])
        self.assertIn("pnpm:offline-store", rsn)

        apts2, cmds2, rsn2 = gha_packager._deterministic_missing_dep_repair(
            "/__w/_temp/a.sh: line 1: docker: command not found\nBind the control database to this run (postgres psql)\n/__w/_temp/b.sh: line 1: pnpm: command not found"
        )
        self.assertIn("postgresql-client", apts2)
        self.assertEqual(len(cmds2), 2)
        self.assertIn("cmd:docker-exec-psql-sidecar", rsn2)
        self.assertIn("cmd:pnpm+store", rsn2)

        apts3, cmds3, rsn3 = gha_packager._deterministic_missing_dep_repair(
            "ERR_PNPM_LOCKFILE_CONFIG_MISMATCH Cannot proceed with the frozen installation."
        )
        self.assertEqual(apts3, [])
        self.assertEqual(len(cmds3), 1)
        self.assertIn("packageManager", cmds3[0])
        self.assertIn("pnpm:offline-store", rsn3)

        apts4, cmds4, rsn4 = gha_packager._deterministic_missing_dep_repair(
            "error: No solution found when resolving dependencies for split (markers: sys_platform == 'win32')"
        )
        self.assertEqual(apts4, [])
        self.assertEqual(len(cmds4), 1)
        self.assertIn("UV_FROZEN", cmds4[0])
        self.assertIn("uv:offline-frozen-shim", rsn4)

    def test_multi_matrix_and_sidecar_gha_task_not_classified_single_job(self):
        from cwci.publisher import is_single_job_non_sidecar_task
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            scope_p = root / "scope.json"
            scope_p.write_text(json.dumps({
                "workflows": {
                    "wrong": {
                        ".github/workflows/test-python.yml": {
                            "jobs": {
                                "test-python": {
                                    "matrix": [
                                        {"values": {"py": "3.11"}, "disposition": "retain"},
                                        {"values": {"py": "3.12"}, "disposition": "retain"},
                                        {"values": {"py": "3.13"}, "disposition": "exclude"},
                                    ]
                                }
                            }
                        }
                    }
                }
            }))
            tdir = root / "pola-rs-polars-b8bacd1c-gha"
            (tdir / "tests").mkdir(parents=True)
            (tdir / "tests" / "verify_spec.json").write_text(json.dumps({
                "workflows": ["test-python.yml"],
                "jobs": {"test-python.yml": ["test-python"]},
            }))
            (tdir / "environment.lock.json").write_text(json.dumps({
                "engine": "gha-runner",
                "coverage": {"scope_file": str(scope_p)},
            }))
            self.assertFalse(is_single_job_non_sidecar_task(tdir))

    def test_gc_protects_active_evaluation_runner_image(self):
        from cwci import gc
        with tempfile.TemporaryDirectory() as td:
            sdir = Path(td)
            camp = sdir / "harbor-intake" / "campaign-100"
            tdir = camp / "tasks" / "qdrant-qdrant-38a09c69-041072b4-4bbefbae9a-gha"
            (tdir / "tests").mkdir(parents=True)
            # Even if lock_file mtime is >5h old and status.json switched to a new rebuild tag:
            old_ts = 1000000.0
            lock_p = tdir / "environment.lock.json"
            lock_p.write_text(json.dumps({"image_tag": "hardci-gha:a2a102e4821b920c8027", "image": "sha256:2178928cd73a"}))
            import os
            os.utime(lock_p, (old_ts, old_ts))
            (tdir / "tests" / "verify_spec.json").write_text(json.dumps({"runner_image": "hardci-gha:a2a102e4821b920c8027"}))
            (camp / "evaluation-status.json").write_text(json.dumps({
                "active": [{
                    "jobs": str(camp / "evidence" / "qdrant-qdrant-38a09c69-041072b4-4bbefbae9a-gha" / "evaluations" / "330bc722"),
                    "role": "oracle",
                }]
            }))
            kept = gc.protected_hardci_env_tags(sdir)
            self.assertIn("hardci-gha:a2a102e4821b920c8027", kept)
            self.assertIn("sha256:2178928cd73a", kept)

    def test_warm_no_proxy_strips_rsproxy_on_remote_only(self):
        import os
        from unittest import mock
        from cwci import gha_packager
        raw = "localhost,127.0.0.1,rsproxy.cn,registry.npmmirror.com,github.com"
        with mock.patch.dict(os.environ, {"CWCI_KICKOFF_SERVER": "local", "HARDCI_STATE_DIR": "/var/tmp/local"}, clear=False):
            local_np = gha_packager._warm_no_proxy(raw)
        self.assertIn("rsproxy.cn", local_np.split(","))
        self.assertNotIn("github.com", local_np.split(","))
        with mock.patch.dict(os.environ, {"CWCI_KICKOFF_SERVER": "remote", "HARDCI_STATE_DIR": "/mnt/sda/home/jiangty9/HardCI-300"}, clear=False):
            remote_np = gha_packager._warm_no_proxy(raw)
        self.assertNotIn("rsproxy.cn", remote_np.split(","))
        self.assertIn("registry.npmmirror.com", remote_np.split(","))


if __name__ == "__main__":
    unittest.main()
