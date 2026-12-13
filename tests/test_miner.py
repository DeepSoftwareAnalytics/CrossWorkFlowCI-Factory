# === [test_discovery_slot.py] ===
import tempfile
import unittest
from collections import deque
from concurrent.futures import Future
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import Mock, patch

from cwci import miner as harvest
from cwci import miner as scanner


class RepositoryDiscoverySlotTest(unittest.TestCase):
    def test_only_one_search_in_a_spare_slot(self):
        for jobs, searches in ((0, 1), (1, 1), (5, 1), (6, 0)):
            with self.subTest(jobs=jobs), tempfile.TemporaryDirectory() as path, ExitStack() as mocks:
                store = Path(path)
                pool = Mock()
                pool.submit.side_effect = lambda *args: Future()
                # Exercise a second scheduling pass while every submitted job is still running.
                ticks = []
                def tick(*args, **kwargs):
                    ticks.append(1)
                    if len(ticks) == 2:
                        (store / "pause.json").touch()
                queue = deque(("archive", f"org/repo{i}", -1) for i in range(jobs))
                mocks.enter_context(patch.object(scanner, "STORE", store))
                mocks.enter_context(patch.object(scanner, "ROOT", store))
                mocks.enter_context(patch.object(scanner, "ACCOUNT", "tester"))
                mocks.enter_context(patch.object(scanner, "schedule", return_value=([], queue)))
                mocks.enter_context(patch.object(scanner.subprocess, "check_output", return_value="tester"))
                mocks.enter_context(patch.object(scanner, "request", return_value=({"login":"tester"}, 5000)))
                mocks.enter_context(patch.object(scanner, "reserve_request"))
                mocks.enter_context(patch("cwci.core.before_api_request"))
                executor = mocks.enter_context(patch.object(scanner, "ThreadPoolExecutor"))
                executor.return_value.__enter__.return_value = pool
                mocks.enter_context(patch.object(scanner, "wait", side_effect=tick))
                scanner.run_scanner()
                calls = [c.args[0] for c in pool.submit.call_args_list]
                self.assertEqual(calls.count(harvest.expand), searches)
                self.assertEqual(len(calls), jobs + searches)


# === [test_scan_resume.py] ===
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from cwci import miner as resume


class QuotaResumeTest(unittest.TestCase):
    def test_supervisor_resumes_each_quota_window_and_keeps_manual_pause(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Path(tmp)
            pause = store / "pause.json"
            budget = store / "budget.json"
            responses = []
            quota = dict(account="tester", remaining=100, reason="核心 API 预留线")
            def scan():
                responses.append(pause.exists())
                record = quota if len(responses) == 1 else dict(account="tester", reason="user hold")
                pause.write_text(json.dumps(record))
                budget.write_text(json.dumps(dict(reset=90)))
            (store / "pause.json").write_text(json.dumps(quota))
            headers = b'HTTP/2.0 200 OK\r\nX-Ratelimit-Resource: core\r\nX-Ratelimit-Remaining: 4998\r\nX-Ratelimit-Reset: 180\r\n\r\n{"login":"tester"}'
            with patch.object(resume, "STORE", store), patch.object(resume, "ROOT", store), patch.object(resume, "ACCOUNT", "tester"), patch.object(resume, "run_scanner", scan), patch.object(resume.time, "sleep"), patch.object(resume.subprocess, "check_output", return_value=headers):
                with self.assertRaisesRegex(SystemExit, "separate review"):
                    resume.supervise(90)
            self.assertEqual(responses, [False, False])
            self.assertEqual(json.loads(pause.read_bytes())["reason"], "user hold")

    def test_capacity_never_spends_the_last_reserve(self):
        from cwci import miner
        r = miner.RESERVE
        self.assertGreaterEqual(r, 300)
        self.assertFalse(miner._is_full_reset(4999, 5000))
        self.assertTrue(miner._is_full_reset(5000, 5000))
        self.assertEqual(
            [miner.capacity(n) for n in (r - 1, r, r + 1, r + 5, r + miner.WORKERS + 1)],
            [0, 0, 1, min(5, miner.WORKERS), miner.WORKERS],
        )

    def test_offline_workflow_vet_allows_mixed_os_docker_and_rejects_macos_only(self):
        mixed_wf = """
name: CI
on: [push, pull_request]
jobs:
  test:
    strategy:
      matrix:
        os: [ubuntu-24.04, macos-14, windows-latest]
    runs-on: ${{ matrix.os }}
    steps:
      - uses: actions/checkout@v4
      - uses: docker/setup-buildx-action@v3
      - if: github.event_name == 'pull_request'
        env:
          GITHUB_TOKEN: ${{ secrets.GITHUB_TOKEN }}
        run: cargo test --workspace
"""
        self.assertEqual(harvest.vet_workflow_offline(mixed_wf), 1)
        macos_only = """
name: macOS
on: [pull_request]
jobs:
  ios:
    runs-on: macos-14
    steps:
      - run: xcodebuild test
"""
        with self.assertRaises(harvest.Ineligible):
            harvest.vet_workflow_offline(macos_only)

    def test_secret_and_six_trap_log_filters_and_exclude_repos(self):
        self.assertTrue(harvest.is_transient_infra_log("HTTP 401 Unauthorized fetching private registry"))
        self.assertTrue(harvest.is_transient_infra_log("error: ptrace appears to be blocked by seccomp"))
        self.assertTrue(harvest.is_transient_infra_log("failed to verify SHA256SUMS.sig"))
        self.assertTrue(harvest.is_transient_infra_log("This pull request changes the public API, and its description"))
        self.assertIn("torvalds/linux", harvest.EXCLUDE_REPOS)
        self.assertEqual(harvest.workflows("torvalds/linux"), [])

    def test_scan_target_unrunnable_reason_rejects_gpu_container_early(self):
        wf_gpu = {
            "on": "pull_request",
            "jobs": {
                "python_native_tests": {
                    "name": "Python Native Tests",
                    "runs-on": "ubuntu-latest",
                    "container": {"image": "pytorch/pytorch:2.4-cuda12.1"},
                    "steps": [{"run": "pytest"}],
                }
            },
        }
        reason = harvest._scan_target_unrunnable_reason(wf_gpu, ["Python Native Tests"])
        self.assertIsNotNone(reason)
        self.assertIn("custom or GPU container", reason)

        wf_ok = {
            "on": "pull_request",
            "jobs": {
                "linux_test": {"name": "Linux Test", "runs-on": "ubuntu-latest", "steps": [{"run": "pytest"}]},
                "win_test": {"name": "Win Test", "runs-on": "windows-latest", "steps": [{"run": "pytest"}]},
            },
        }
        self.assertIsNone(harvest._scan_target_unrunnable_reason(wf_ok, ["Linux Test"]))

    def test_flagship_heavy_repos_loaded_for_60d_priority(self):
        self.assertGreaterEqual(len(harvest.FLAGSHIP_REPOS), 60)
        for repo in ("etcd-io/etcd", "pola-rs/polars", "launchbadge/sqlx", "go-gitea/gitea"):
            self.assertIn(repo, harvest.FLAGSHIP_REPOS)

    def test_multi_token_rotation_switches_without_pausing(self):
        import os
        from cwci import core
        with tempfile.TemporaryDirectory() as tmp:
            store = Path(tmp)
            tok_file = store / "tokens.txt"
            tok2 = "ghp_" + "B" * 36
            tok_file.write_text(f"# comment\nsecond={tok2}\n")
            quotas = {
                None: {"remaining": harvest.RESERVE, "reset": 9999999999},
                tok2: {"remaining": 4800, "reset": 9999999999},
            }
            def fake_req(endpoint, *, diff=False, token=harvest._UNSET):
                t = None if token is harvest._UNSET else token
                return {"resources": {"core": quotas[t]}}, quotas[t]["remaining"]

            with (
                patch.dict(os.environ, {"HARDCI_GH_TOKENS_FILE": str(tok_file)}, clear=False),
                patch.object(harvest, "STORE", store),
                patch.object(harvest, "ROOT", store),
                patch.object(harvest, "_TOKEN_POOL_CACHE", None),
                patch.object(harvest, "_ambient_gh_token", return_value="gho_" + "A" * 36),
                patch.object(harvest, "request", side_effect=fake_req),
            ):
                pool = harvest._load_token_pool()
                self.assertEqual(len(pool), 2)
                self.assertEqual(pool[0], ("default", None))
                self.assertTrue(pool[1][0].startswith("tok_"))
                self.assertNotIn(tok2, pool[1][0])

                # Default token is at RESERVE, so reserve_request locks default in cooldown and rotates to tok2
                harvest.reserve_request("repos/org/repo/actions/runs")
                self.assertEqual(core.get_active_gh_token(), tok2)
                self.assertFalse((store / "pause.json").exists())
                budget = json.loads((store / "budget.json").read_bytes())
                self.assertEqual(budget["token_count"], 2)
                self.assertEqual(budget["active_token"], pool[1][0])
                self.assertTrue(budget["tokens"]["default"].get("cooldown_until"))
                self.assertNotIn(tok2, json.dumps(budget))

                # Even if default's cooldown time passes, it must NOT unlock until reset to ~5000
                budget["tokens"]["default"]["cooldown_until"] = 1
                quotas[None] = {"remaining": 600, "limit": 5000, "reset": 9999999999}
                quotas[tok2] = {"remaining": harvest.RESERVE, "limit": 5000, "reset": 9999999999}
                budget["tokens"][pool[1][0]]["remaining"] = harvest.RESERVE
                (store / "budget.json").write_text(json.dumps(budget))
                with self.assertRaises(harvest.AccessDenied):
                    harvest.reserve_request("repos/org/repo/actions/runs")
                self.assertTrue((store / "pause.json").exists())

                # Once default genuinely resets to 5000 (and pause is cleared), default unlocks while tok2 stays cooled
                (store / "pause.json").unlink()
                budget = json.loads((store / "budget.json").read_bytes())
                budget["tokens"]["default"]["cooldown_until"] = 1
                (store / "budget.json").write_text(json.dumps(budget))
                quotas[None] = {"remaining": 5000, "limit": 5000, "reset": 9999999999}
                harvest.reserve_request("repos/org/repo/actions/runs")
                self.assertIsNone(core.get_active_gh_token())
                budget = json.loads((store / "budget.json").read_bytes())
                self.assertNotIn("cooldown_until", budget["tokens"]["default"])
                self.assertTrue(budget["tokens"][pool[1][0]].get("cooldown_until"))
                core.set_active_gh_token(None)

    def test_fast_repo_scan_is_runs_first_and_skips_workflow_yaml_fetches_when_empty(self):
        called = []
        def fake_api(ep):
            called.append(ep)
            if ep == "repos/org/empty":
                return {"full_name": "org/empty", "archived": False, "fork": False, "stargazers_count": 1000, "size": 5000, "default_branch": "main"}
            if ep.startswith("repos/org/empty/actions/runs"):
                return {"workflow_runs": []}
            raise AssertionError("Unexpected expensive API call on empty repo: " + ep)

        with tempfile.TemporaryDirectory() as tmp:
            with patch.object(harvest, "CACHE", Path(tmp)), patch.object(harvest, "api", side_effect=fake_api):
                res = harvest.fast_repo_scan("org/empty", chunk=0, include_push=False)
        self.assertEqual(res, 0)
        self.assertFalse(any("/contents/" in ep or "/actions/workflows" in ep or "/commits/" in ep or "event=push" in ep for ep in called))

    def test_tokens_only_mode_excludes_ambient_default_account(self):
        import os
        from cwci import core
        with tempfile.TemporaryDirectory() as tmp:
            store = Path(tmp)
            tok_file = store / "tokens.txt"
            tok1 = "ghp_" + "C" * 36
            tok2 = "ghp_" + "D" * 36
            tok_file.write_text(f"{tok1}\n{tok2}\n")
            quotas = {
                tok1: {"remaining": 4500, "limit": 5000, "reset": 9999999900},
                tok2: {"remaining": 4900, "limit": 5000, "reset": 9999999999},
            }
            def fake_req(endpoint, *, diff=False, token=harvest._UNSET):
                t = None if token is harvest._UNSET else token
                self.assertIsNotNone(t, "Ambient default account must NEVER be called when HARDCI_GH_TOKENS_ONLY=1")
                return {"resources": {"core": quotas[t]}}, quotas[t]["remaining"]

            with (
                patch.dict(os.environ, {"HARDCI_GH_TOKENS_FILE": str(tok_file), "HARDCI_GH_TOKENS_ONLY": "1"}, clear=False),
                patch.object(harvest, "STORE", store),
                patch.object(harvest, "ROOT", store),
                patch.object(harvest, "_TOKEN_POOL_CACHE", None),
                patch.object(harvest, "request", side_effect=fake_req),
            ):
                pool = harvest._load_token_pool()
                self.assertEqual(len(pool), 2)
                self.assertTrue(all(tid != "default" and tok is not None for tid, tok in pool))
                harvest.reserve_request("repos/org/repo/actions/runs")
                self.assertEqual(core.get_active_gh_token(), tok1)
                budget = json.loads((store / "budget.json").read_bytes())
                self.assertEqual(budget["token_count"], 2)
                self.assertNotIn("default", budget["tokens"])
                core.set_active_gh_token(None)

            # Empty token file under HARDCI_GH_TOKENS_ONLY=1 must refuse rather than fall back to ambient gh login
            empty_file = store / "empty.txt"
            empty_file.write_text("# no tokens\n")
            with (
                patch.dict(os.environ, {"HARDCI_GH_TOKENS_FILE": str(empty_file), "HARDCI_GH_TOKENS_ONLY": "1"}, clear=False),
                patch.object(harvest, "_TOKEN_POOL_CACHE", None),
            ):
                with self.assertRaises(harvest.AccessDenied):
                    harvest._load_token_pool()

    def test_reserve_request_avoids_thundering_herd_refresh_on_idle_tokens(self):
        import os, time
        from cwci import core
        with tempfile.TemporaryDirectory() as tmp:
            store = Path(tmp)
            tok_file = store / "tokens.txt"
            toks = [f"ghp_{chr(65+i)}" + "X" * 35 for i in range(6)]
            tok_file.write_text("\n".join(toks) + "\n")
            probed = []
            def fake_req(endpoint, *, diff=False, token=harvest._UNSET):
                probed.append(token)
                return {"resources": {"core": {"remaining": 4800, "limit": 5000, "reset": int(time.time()) + 3000}}}, 4800

            with (
                patch.dict(os.environ, {"HARDCI_GH_TOKENS_FILE": str(tok_file), "HARDCI_GH_TOKENS_ONLY": "1"}, clear=False),
                patch.object(harvest, "STORE", store),
                patch.object(harvest, "ROOT", store),
                patch.object(harvest, "_TOKEN_POOL_CACHE", None),
                patch.object(harvest, "request", side_effect=fake_req),
            ):
                # Initial bootstrap probes each unknown token once
                harvest.reserve_request("repos/org/r/actions/runs")
                self.assertEqual(len(probed), 6)
                probed.clear()

                # Simulate 25 seconds passing (previously refreshed ALL 6 tokens every 15s!)
                b = json.loads((store / "budget.json").read_bytes())
                for tb in b["tokens"].values():
                    tb["sampled"] -= 25
                (store / "budget.json").write_text(json.dumps(b))

                harvest.reserve_request("repos/org/r/actions/runs")
                self.assertEqual(probed, [], "Neither active (<60s) nor idle (<600s) tokens should be re-probed at 25s")
                core.set_active_gh_token(None)

    def test_rank_discovered_repos_prefers_high_convert_languages_and_drops_archived(self):
        import hashlib
        with tempfile.TemporaryDirectory() as tmp:
            cache = Path(tmp)
            meta = {
                "org/ios-app": {"language": "Swift", "stargazers_count": 50000, "archived": False, "fork": False},
                "org/old-go": {"language": "Go", "stargazers_count": 9000, "archived": True, "fork": False},
                "org/mid-py": {"language": "Python", "stargazers_count": 2000, "archived": False, "fork": False},
                "org/top-rs": {"language": "Rust", "stargazers_count": 15000, "archived": False, "fork": False},
            }
            for repo, doc in meta.items():
                (cache / (hashlib.sha256(repo.encode()).hexdigest() + ".json")).write_text(json.dumps(doc))
            with patch.object(harvest, "CACHE", cache):
                ranked = harvest._rank_discovered_repos(["org/ios-app", "org/old-go", "org/unknown", "org/mid-py", "org/top-rs"])
            self.assertEqual(ranked, ["org/top-rs", "org/mid-py", "org/unknown"])

    def test_window_accepts_default_include_push_without_name_error(self):
        called_eps = []
        def fake_cached(key, fn):
            if key == "org/demo":
                return {"default_branch": "main"}
            called_eps.append(key)
            return {"workflow_runs": []}

        with (
            patch.object(harvest, "workflows", return_value=[{"id": 101, "path": ".github/workflows/ci.yml"}]),
            patch.object(harvest, "cached", side_effect=fake_cached),
        ):
            n = harvest.window("org/demo", 1)
        self.assertEqual(n, 1)
        self.assertTrue(any("event=pull_request" in ep for ep in called_eps))

    def test_fetch_workflow_yaml_cached_uses_injected_fetch(self):
        import base64
        wf_b64 = base64.b64encode(b"name: CI\non: [push]\njobs:\n  t:\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo ok\n").decode()
        seen = []
        def fake_fetch(ep):
            seen.append(ep)
            return {"content": wf_b64}

        with patch.object(harvest, "cached", side_effect=lambda key, fn: fn()):
            doc = harvest.fetch_workflow_yaml_cached("org/demo", "abc123", ".github/workflows/ci.yml", fetch=fake_fetch)
        self.assertIsInstance(doc, dict)
        self.assertIn("jobs", doc)
        self.assertEqual(seen, ["repos/org/demo/contents/.github/workflows/ci.yml?ref=abc123"])

    def test_all_cwci_modules_have_no_undefined_names(self):
        import builtins
        import symtable
        pkg_dir = Path(harvest.__file__).resolve().parent
        builtin_names = set(dir(builtins)) | {"__file__", "__name__", "__doc__", "__package__", "__spec__"}
        undefined = []
        for py in sorted(pkg_dir.glob("*.py")):
            st = symtable.symtable(py.read_text(encoding="utf-8"), str(py), "exec")
            mod_def = {
                s.get_name() for s in st.get_symbols()
                if s.is_assigned() or s.is_imported() or s.is_namespace()
            } | builtin_names

            def walk(tbl, parent_names):
                local_def = {
                    s.get_name() for s in tbl.get_symbols()
                    if s.is_assigned() or s.is_imported() or s.is_parameter() or s.is_namespace()
                }
                scope_names = parent_names | local_def
                for s in tbl.get_symbols():
                    if s.is_referenced() and not (
                        s.is_assigned() or s.is_imported() or s.is_parameter() or s.is_namespace()
                    ):
                        if s.get_name() not in scope_names:
                            undefined.append(f"{py.name}:{tbl.get_name()}:{s.get_name()}")
                for child in tbl.get_children():
                    walk(child, scope_names)

            walk(st, mod_def)
        self.assertEqual(undefined, [])

    def test_expand_wraps_into_next_epoch_instead_of_stalling(self):
        with tempfile.TemporaryDirectory() as td:
            hstore = Path(td)
            (hstore / "repositories.json").write_text(json.dumps({"repos": ["a/b"], "cursor": 99999}))
            fake_found = {"items": [{"full_name": "fresh/repo", "stargazers_count": 5000, "fork": False, "archived": False, "disabled": False}]}
            with (
                patch.object(harvest, "HARVEST_STORE", hstore),
                patch.object(harvest, "api", return_value=fake_found),
                patch.object(harvest, "_accepted_category_counts", return_value={}),
            ):
                ok = harvest.expand()
            self.assertTrue(ok)
            st = json.loads((hstore / "repositories.json").read_text())
            self.assertEqual(st["cursor"], 1)
            self.assertEqual(st["epoch"], 1)
            self.assertIn("fresh/repo", st["repos"])

    def test_reserve_request_round_robins_tokens_lru_and_policy_bumped(self):
        self.assertGreaterEqual(harvest.COVERAGE_POLICY, 6)
        with tempfile.TemporaryDirectory() as td:
            store = Path(td)
            budget = {
                "tokens": {
                    "tok1": {"remaining": 4800, "limit": 5000, "reset": 9999999999, "sampled": 1000.0},
                    "tok2": {"remaining": 4800, "limit": 5000, "reset": 9999999999, "sampled": 1000.0},
                    "tok3": {"remaining": 4800, "limit": 5000, "reset": 9999999999, "sampled": 1000.0},
                }
            }
            (store / "budget.json").write_text(json.dumps(budget))
            pool = [("tok1", "ghp_1"), ("tok2", "ghp_2"), ("tok3", "ghp_3")]
            picked = []
            with (
                patch.object(harvest, "STORE", store),
                patch.object(harvest, "ROOT", store),
                patch.object(harvest, "_load_token_pool", return_value=pool),
                patch.object(harvest.time, "time", return_value=1001.0),
                patch.object(harvest.core, "set_active_gh_token", side_effect=lambda t: picked.append(t)),
            ):
                for _ in range(6):
                    harvest.reserve_request("repos/org/repo/actions/runs")
            self.assertEqual(picked, ["ghp_1", "ghp_2", "ghp_3", "ghp_1", "ghp_2", "ghp_3"])

    def test_is_suspected_test_skip_patch_linear_no_redos(self):
        import time
        evil = "+" + ("if(a)disable=1;flaky=0;" * 2000)
        t0 = time.monotonic()
        self.assertFalse(harvest.is_suspected_test_skip_patch(evil, paths=("tests/bundle.test.js",)))
        self.assertLess(time.monotonic() - t0, 0.2)
        self.assertTrue(harvest.is_suspected_test_skip_patch("+if (skip_ci) { return; }", paths=("src/app.js",)))
        self.assertTrue(harvest.is_suspected_test_skip_patch("+if flaky_env: return", paths=("tests/test_foo.py",)))


if __name__ == "__main__":
    import unittest
    unittest.main()
