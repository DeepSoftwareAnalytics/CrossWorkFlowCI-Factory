# === [test_harbor_difficulty.py] ===
import json
import os
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from cwci import auditor as harbor_intake


class HarborDifficultyTest(unittest.TestCase):
    def test_hard_multi_job_priority_and_repo_caps(self):
        from unittest import mock

        policy = {
            "max_accepted_per_repo": 2,
            "hard_repo_max_accepted": 4,
            "hard_priority_repos": ["kividbio/kividb"],
        }
        p0 = dict(repository="kividbio/kividb", multi_failed_jobs=True, changed_files_count=8)
        p1 = dict(repository="org/repo", multi_failed_jobs=True, changed_files_count=3)
        cross = dict(repository="org/repo", cross_layer_edit=True, changed_files_count=4)
        easy = dict(repository="org/repo", changed_files_count=1, ci_job_count=1)

        self.assertEqual(harbor_intake.hard_repo_max_accepted("kividbio/kividb", policy), 4)
        self.assertEqual(harbor_intake.hard_repo_max_accepted("org/repo", policy), 2)
        self.assertEqual(harbor_intake.hard_multi_job_priority_tier(p0, warm_sibling=True, policy=policy), 0)
        self.assertEqual(harbor_intake.hard_multi_job_priority_tier(p0, warm_sibling=False, policy=policy), 0)
        self.assertEqual(harbor_intake.hard_multi_job_priority_tier(p1, policy=policy), 1)
        self.assertEqual(harbor_intake.hard_multi_job_priority_tier(cross, policy=policy), 1)
        self.assertEqual(harbor_intake.hard_multi_job_priority_tier(easy, policy=policy), 3)

        with mock.patch.dict(os.environ, {"CWCI_HARD_REPO_MAX_ACCEPTED": "3"}):
            self.assertEqual(harbor_intake.hard_repo_max_accepted("kividbio/kividb", policy), 3)
        with mock.patch.dict(os.environ, {"CWCI_HARD_MULTIJOB_PRIORITY": "0"}):
            self.assertEqual(harbor_intake.hard_multi_job_priority_tier(p0, warm_sibling=True, policy=policy), 0)

    def test_false_green_trap_score_priority_rank(self):
        config = {
            "mining_policy": {
                "false_green_trap_scoring": {
                    "min_priority_score": 5,
                    "weights": {
                        "multi_failed_jobs_or_multi_workflow": 3,
                        "partial_matrix_failure": 2,
                        "cross_layer_edit": 2,
                        "changed_files_gte_5": 2,
                        "fail_streak_gte_2_or_seesaw": 2,
                        "code_plus_contract_or_config_diff": 3,
                        "proven_genuine_wrong_repo": 3,
                    },
                    "proven_genuine_wrong_repos": ["graphile/crystal"],
                }
            },
            "ecosystems": {"rust": ["kividbio/kividb"]},
        }
        high = {
            "repository": "kividbio/kividb",
            "multi_failed_jobs": True,
            "partial_matrix_failure": True,
            "changed_files_count": 5,
            "fail_streak": 2,
            "ci_job_count": 1,
        }
        easy = {"repository": "org/easy", "changed_files_count": 1, "ci_job_count": 1}
        medium = {"repository": "graphile/crystal", "changed_files_count": 1, "ci_job_count": 2}

        self.assertEqual(harbor_intake.false_green_trap_score(high, config), 12.0)
        self.assertEqual(harbor_intake.false_green_trap_score(medium, config), 3.0)
        self.assertEqual(harbor_intake.false_green_trap_priority_rank(high, config), 0)
        self.assertEqual(harbor_intake.false_green_trap_priority_rank(medium, config), 1)
        self.assertEqual(harbor_intake.false_green_trap_priority_rank(easy, config), 2)

    def test_inventory_and_lock_suffixes(self):
        from cwci.auditor import NON_CORE_BASELINE_OR_ASSET_RE
        for name in ("inventory.json", "data/inventory.json", "Cargo.lock"):
            self.assertIsNotNone(NON_CORE_BASELINE_OR_ASSET_RE.search(name))
        for name in ("inventoryXjson", "clock", "src/inventory.json.rs"):
            self.assertIsNone(NON_CORE_BASELINE_OR_ASSET_RE.search(name))

    def test_production_source_gate(self):
        from cwci.auditor import hard_source_gate
        changed = {"src/a.rs": 30, "src/b.rs": 30, "src/c.rs": 20}
        self.assertTrue(hard_source_gate("seaql/sea-orm", changed))
        self.assertFalse(hard_source_gate("org/app", changed))
        self.assertFalse(hard_source_gate("org/app", dict(changed, **{"generate-db.rs": 300})))
        self.assertFalse(hard_source_gate("seaql/sea-orm", {f"src/a{i}.rs": 8 for i in range(15)}))
        mirrored = {f"{d}/{n}.rs": 24 for d in ["src", "sync"] for n in ["a", "b"]}
        patch = "".join(f"diff --git a/{p} b/{p}\n@@ -0,0 +1 @@\n+logic\n" for p in mirrored)
        self.assertFalse(hard_source_gate("seaql/sea-orm", mirrored, patch))
        self.assertTrue(hard_source_gate("org/app", dict(changed, **{"src/d.rs": 70})))

    def test_collection_registers_distinct_repairs_and_keeps_each_fault(self):
        rows = [dict(repository="org/repo", wrong=fault, right="s", workflows={"ci.yml": fault})
                for fault in ("f1", "f2")]
        reviews = {harbor_intake.pair_key(row): {"reason": row["wrong"]} for row in rows}
        index = harbor_intake.collected_tasks(rows, reviews)
        self.assertEqual(index["count"], 1)
        faults = index["tasks"]["org/repo@s"]["faults"]
        self.assertEqual(set(faults), {"f1", "f2"})
        self.assertEqual(faults["f2"]["review"], reviews[harbor_intake.pair_key(rows[1])])

    def test_concurrent_reviews_are_merged(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(harbor_intake, "ROOT", Path(directory)):
            store = Path(directory) / "harbor-intake"
            store.mkdir()
            def submit(n):
                row = dict(repository="org/repo", wrong=str(n), right="s")
                review = dict(decision="needs_evidence", reason=f"Check job {n}")
                harbor_intake.record_review(row, review)
                return harbor_intake.pair_key(row)
            with ThreadPoolExecutor(max_workers=6) as pool:
                keys = set(pool.map(submit, range(24)))
            self.assertEqual(set(json.loads((store / "difficulty-reviews.json").read_bytes())), keys)

    def test_only_reviewed_pair_with_available_evidence_enters_build_queue(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(harbor_intake, "ROOT", Path(directory)):
            root = Path(directory)
            store = root / "harbor-intake"
            store.mkdir()
            (store / "policy.json").write_text(json.dumps({
                "existing_pairs": [], "minimum_developer_effective_lines": 20,
            }))
            candidate = dict(repository="Org/Repo", wrong="f", right="s",
                             developer_effective_line_ceiling=25, workflows=[{"workflow": "ci.yml"}])
            path = root / "harvest/pairs/org/fs/candidate.json"
            path.parent.mkdir(parents=True)
            path.write_text(json.dumps(candidate))
            key = harbor_intake.pair_key(candidate)
            review = dict(decision="hard", reason="Two preserved constraints",
                          dependency_chain=["source", "mapper", "query"],
                          regression_constraint="Query retains the caller filter",
                          evidence={"failure": str(root / "failure.log"), "repair": str(root / "patch")})
            for name in ("failure.log", "patch"):
                (root / name).touch()
            reviews = store / "difficulty-reviews.json"
            for review_key, record, expected in (
                (key + "other", review, "pending_causal_review"),
                (key, dict(review, dependency_chain=["mapper"] * 3), "pending_causal_review"),
                (key, dict(review, dependency_chain=["mapper"]), "pending_causal_review"),
                (key, dict(review, dependency_chain=["mapper", "query"]), "build_ready"),
                (key, dict(review, decision="simple", sufficient_change="Mock one dependency"), "excluded_simple"),
                (key, review, "build_ready"),
            ):
                with self.subTest(expected=expected, key=review_key):
                    reviews.write_text(json.dumps({review_key: record}))
                    queues = harbor_intake.collect(publish=False)
                    self.assertEqual(queues["new_pairs"], 1)
                    self.assertEqual(len(queues[expected]), 1)
            (root / "patch").unlink()
            self.assertEqual(len(harbor_intake.collect(publish=False)["pending_causal_review"]), 1)


# === [test_harbor_semantic_evidence.py] ===
import base64
import copy
import hashlib
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from cwci.auditor import Sources, contexts, diff_files, priority
from cwci.auditor import verified


DIFF = """diff --git a/load.py b/load.py
@@ -1 +1 @@
-value = ids[key]
+value = aliases.resolve(key)
"""
TEST = "assert deserialize(legacy_id) == message"
DIAG = "AssertionError: legacy_id did not resolve"
ROW = dict(wrong="a"*40, right="b"*40)


class ReviewTests(unittest.TestCase):
    def test_unchanged_test_can_prove_a_dependency(self):
        packet = dict(ROW, diff=DIFF, diff_clipped=False, logs=[DIAG], source_context=[dict(
            side="wrong", commit=ROW["wrong"], path="tests/test_load.py", lines=[TEST])])
        verdict = dict(decision="hard", reason="legacy identifiers flow through the resolver",
                       witness_lines=["value = aliases.resolve(key)"], historical_error=DIAG,
                       dependency_chain=["alias", "deserializer", "message"],
                       regression_constraint="current identifiers must keep working", edges=[
                           dict(producer="alias", consumer="deserializer", side="right", path="load.py",
                                quote="value = aliases.resolve(key)", effect="maps the old identifier"),
                           dict(producer="deserializer", consumer="message", side="wrong", path="tests/test_load.py",
                                quote=TEST, effect="the result must be the original message")])
        self.assertIsNotNone(verified(verdict, packet, {}))
        two_node = dict(verdict, dependency_chain=["alias", "deserializer"], edges=[verdict["edges"][0]])
        self.assertIsNotNone(verified(two_node, packet, {}))
        self.assertIsNone(verified(dict(two_node, dependency_chain=["alias", "alias"]), packet, {}))
        descriptive_chain = dict(
            verdict,
            dependency_chain=[
                "alias (legacy key mapping in load.py)",
                "deserializer (resolves identifier)",
                "message (asserted by test_load.py)",
            ],
        )
        self.assertIsNotNone(verified(descriptive_chain, packet, {}))
        for field, value in (("path", "missing.py"), ("consumer", "elsewhere"), ("side", "right"), ("quote", "unrelated line")):
            bad = copy.deepcopy(verdict)
            bad["edges"][1][field] = value
            self.assertIsNone(verified(bad, packet, {}))
        unrelated = "diff --git a/ui.py b/ui.py\n@@ -0,0 +1 @@\n+paint_unrelated_widget()\n"
        self.assertIsNone(verified(dict(verdict, witness_lines=["paint_unrelated_widget()"]),
                                   dict(packet, diff=DIFF+unrelated), {}))
        self.assertIsNone(verified(dict(verdict, historical_error="a different assertion"), packet, {}))
        self.assertIsNone(verified(dict(verdict, decision="simple", sufficient_change="mechanical"),
                                  dict(packet, diff_clipped=True), {}))

    def test_repository_shape_is_only_a_scheduling_signal(self):
        self.assertTrue(priority({"load.py": 14, "map.py": 6}))
        self.assertFalse(priority({"tests/test_load.py": 123, "map.py": 8}))
        self.assertFalse(priority({"generated.pb.go": 100, "map.go": 19}))

    def test_exact_commit_context_contains_unchanged_failure_test(self):
        with tempfile.TemporaryDirectory() as tmp, patch("cwci.auditor.fetch", side_effect=AssertionError("network")):
            root = Path(tmp)
            def git(*args):
                return subprocess.check_output(["git", "-C", tmp, *args]).decode().strip()
            git("init", "-q")
            git("config", "user.name", "fixture")
            git("config", "user.email", "fixture@example.invalid")
            (root/"tests").mkdir()
            (root/"tests/test_load.py").write_text(TEST+"\n")
            (root/"load.py").write_text("value = ids[key]\n")
            git("add", ".")
            git("commit", "-qm", "wrong")
            wrong = git("rev-parse", "HEAD")
            (root/"load.py").write_text("value = aliases.resolve(key)\n")
            git("commit", "-qam", "fixed")
            right = git("rev-parse", "HEAD")
            (root/"load.py").write_text("dirty worktree must never enter evidence")
            reader = Sources("org/repo", root/".git", root/"cache")
            row = dict(wrong=wrong, right=right)
            ctx = contexts(row, reader, diff_files(DIFF), "tests/test_load.py\n"+DIAG)
            self.assertEqual(len(ctx), 4)
            self.assertEqual({item["lines"][0] for item in ctx if item["path"].startswith("tests/")}, {TEST})
            self.assertEqual([item["lines"] for item in ctx if item["path"]=="load.py"],
                             [["value = ids[key]"], ["value = aliases.resolve(key)"]])
            self.assertIn("+value = aliases.resolve(key)", reader.complete_diff(wrong,right,root))

    def test_remote_evidence_is_cached_by_git_object_and_verified(self):
        data = b"existing regression assertion\n"
        oid = hashlib.sha1(b"blob " + str(len(data)).encode() + b"\0" + data).hexdigest()
        blob = dict(sha=oid,encoding="base64",content=base64.b64encode(data).decode())
        with tempfile.TemporaryDirectory() as tmp:
            reader = Sources("org/repo", Path(tmp)/"absent", Path(tmp)/"cache")
            with patch("cwci.auditor.fetch", return_value=blob) as fetch:
                self.assertEqual(reader.blob(oid), reader.blob(oid))
                fetch.assert_called_once()
            with patch("cwci.auditor.fetch", return_value=dict(blob,sha="0"*40)):
                with self.assertRaisesRegex(ValueError, "checksum"):
                    reader.blob("0"*40)

    def test_static_positive_is_only_a_suggestion(self):
        import json
        from cwci import auditor as worker
        row = dict(ROW, repository="org/repo", workflows={"ci.yml":"sample"})
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder/"evidence.json").write_text(json.dumps(dict(inputs={})))
            with patch.object(worker, "directory", return_value=folder), patch.object(
                    worker, "decide_static_difficulty", return_value=("hard", {"decision":"hard"})):
                self.assertEqual(worker.process_static_difficulty(row, 20), "static_chain_found")
            self.assertEqual(json.loads((folder/"difficulty.json").read_text())["suggested_chain"]["decision"], "hard")

    def test_manual_hold_exits_before_contacting_github_or_starting_workers(self):
        import os
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root/"harbor-intake").mkdir()
            (root/"harbor-intake/user-hold.json").write_text("{}")
            for name in ("gh","python3"):
                executable = root/name
                executable.write_text("#!/bin/sh\ntouch \"$HARDCI_STATE_DIR/started\"\nexit 1\n")
                executable.chmod(0o755)
            env = dict(os.environ, HARDCI_STATE_DIR=tmp, PATH=f"{tmp}:{os.environ['PATH']}")
            subprocess.run(["bash", str(Path(__file__).resolve().parents[1]/"run.sh")], env=env,
                           check=True, capture_output=True, timeout=5)
            self.assertFalse((root/"started").exists())

    def test_numbered_diagnostic_and_source_ids_bind_to_originals(self):
        from cwci.auditor import Citations
        from cwci.auditor import check_result
        packet = dict(ROW, diff=DIFF, diff_clipped=False, logs=[DIAG], diagnostics=[DIAG,"not in the log"],
                      source_context=[dict(side="wrong", commit=ROW["wrong"], path="tests/test_load.py",
                                           first_line=55, lines=[TEST])])
        refs = Citations(packet)
        self.assertEqual(refs.prompt_packet()["diagnostics"], {"L1":DIAG})
        self.assertEqual(refs.resolve("D4", path="load.py", side="right", changed=True),"value = aliases.resolve(key)")
        self.assertIsNone(refs.resolve("D4", side="wrong"))
        self.assertEqual(refs.resolve("S1.55", side="wrong"), TEST)
        self.assertIsNone(refs.resolve("S1.55", changed=True))
        self.assertEqual(refs.resolve("aliases.resolve(key)",path="load.py",side="right"),"value = aliases.resolve(key)")
        simple = dict(decision="simple",historical_error="L1",reason="bad map",witness_lines=["D4"],
                      sufficient_change="resolve legacy keys")
        verdict, issue = check_result(simple,packet,{})
        self.assertIsNone(issue)
        self.assertEqual((verdict["historical_error"], verdict["witness_lines"]), (DIAG,["value = aliases.resolve(key)"]))
        self.assertEqual(check_result(dict(simple,historical_error="L2"),packet,{})[1],"unverified_historical_error")
        self.assertEqual(check_result(dict(simple,witness_lines=["S1.55"]),packet,{})[1],"unverified_changed_line")
        mixed_verdict, mixed_issue = check_result(dict(simple,witness_lines=["D4","S1.55"]),packet,{})
        self.assertIsNone(mixed_issue)
        self.assertEqual(mixed_verdict["witness_lines"],["value = aliases.resolve(key)"])
        packet["diff"] += "+another_value = aliases.resolve(key)\n"
        self.assertIsNone(Citations(packet).resolve("aliases.resolve(key)",side="right"))

    def test_disjoint_source_windows_do_not_drop_later_hunk(self):
        from unittest.mock import Mock
        src = Mock()
        src.tree.return_value = {f"module{i}.py":"blob" for i in range(8)}
        src.blob.return_value = "\n".join(f"return function_{i}(arg)" for i in range(200))
        files = {p:["@@ -4 +4 @@", "@@ -155 +155 @@"] for p in src.tree.return_value}
        snippets = contexts(ROW, src, files, "historical exception")
        self.assertEqual(len({s["path"] for s in snippets}),8)
        for side in ("right","wrong"):
            self.assertTrue(any("return function_154(arg)" in s["lines"] for s in snippets if s["side"]==side))

    def test_missing_remote_quota_preserves_local_evidence_without_repeated_requests(self):
        from cwci.miner import AccessDenied
        with tempfile.TemporaryDirectory() as tmp, patch("cwci.auditor.fetch", side_effect=AccessDenied("paused")) as remote:
            reader = Sources("org/repo", Path(tmp)/"missing", Path(tmp)/"cache")
            self.assertEqual(reader.tree(ROW["wrong"]), {})
            self.assertEqual(reader.tree(ROW["right"]), {})
            self.assertTrue(reader.remote_deferred)
            remote.assert_called_once()

    def test_file_line_anchor_and_followup_contexts_recover_missing_hop(self):
        from unittest.mock import Mock
        from cwci.auditor import followup_contexts
        src = Mock()
        src.tree.return_value = {"src/test_verify.ts": "b1", "src/dispatcher.ts": "b2"}
        blobs = {
            "b1": "\n".join(f"const line_{i} = {i};" for i in range(1, 320)),
            "b2": "\n".join(["export function dispatchAggregate(x) {", "  return computeMin(x);", "}"]),
        }
        src.blob.side_effect = lambda oid: blobs[oid]
        excerpts = contexts(ROW, src, {}, "AssertionError at src/test_verify.ts:250:12")
        self.assertTrue(any("const line_250 = 250;" in e["lines"] for e in excerpts if e["path"] == "src/test_verify.ts"))
        extra = followup_contexts(ROW, src, ["dispatchAggregate"], excerpts, ["src/min.ts"])
        self.assertTrue(any(e["path"] == "src/dispatcher.ts" for e in extra))

    def test_workspace_signature_matching_and_qualified_followup_queries(self):
        from unittest.mock import Mock
        from cwci.auditor import _match_signature_in_logs, _parse_followup_query, followup_contexts, hard_topology_dispatch_bonus
        log_text = (
            "2026-04-12T10:00:00Z error TS6307: File "
            "'/home/runner/work/ethereumjs/ethereumjs/packages/beacon-light/test/fixtures/syntheticCommittee.ts' "
            "is not listed within the file list of project '/home/runner/work/ethereumjs/ethereumjs/tsconfig.json'"
        )
        sig = "error TS6307: File '<workspace>/packages/beacon-light/test/fixtures/syntheticCommittee.ts' is not listed"
        matched = _match_signature_in_logs(sig, log_text)
        self.assertIsNotNone(matched)
        self.assertIn("/home/runner/work/ethereumjs/ethereumjs/packages/beacon-light", matched)

        path_hint, ln, syms = _parse_followup_query("src/langbot/pkg/persistence/mgr.py::PersistenceManager.tenant_scope")
        self.assertEqual(path_hint, "src/langbot/pkg/persistence/mgr.py")
        self.assertIsNone(ln)
        self.assertEqual(syms[0], "tenant_scope")

        path_hint2, ln2, syms2 = _parse_followup_query("ReportEvents::REPORT_POST_SAVE")
        self.assertIsNone(ln2)
        self.assertIn("REPORT_POST_SAVE", syms2)

        src = Mock()
        src.tree.return_value = {"src/langbot/pkg/persistence/mgr.py": "b_mgr", "app/ReportEvents.php": "b_ev"}
        blobs = {
            "b_mgr": "\n".join([f"# line {i}" for i in range(1, 150)] + ["def tenant_scope(self):", "    return 1"]),
            "b_ev": "class ReportEvents {\n    public const REPORT_POST_SAVE = 'report.post_save';\n}\n",
        }
        src.blob.side_effect = lambda oid: blobs[oid]
        extra = followup_contexts(
            ROW, src,
            ["src/langbot/pkg/persistence/mgr.py::PersistenceManager.tenant_scope", "ReportEvents::REPORT_POST_SAVE"],
            [], ["src/langbot/pkg/api/mcp/server.py"],
        )
        paths = {e["path"] for e in extra}
        self.assertIn("src/langbot/pkg/persistence/mgr.py", paths)
        self.assertIn("app/ReportEvents.php", paths)

        elite_bonus = hard_topology_dispatch_bonus({
            "repository": "python/cpython",
            "multi_failed_jobs": True,
            "log_patch_disjoint_ratio": 0.75,
            "non_test_lines_count": 320,
            "non_test_files_count": 8,
        })
        small_bonus = hard_topology_dispatch_bonus({
            "repository": "other/small",
            "multi_failed_jobs": False,
            "log_patch_disjoint_ratio": 0.1,
            "non_test_lines_count": 40,
            "non_test_files_count": 2,
        })
        self.assertGreater(elite_bonus, small_bonus + 70.0)

        repo_root = Path(__file__).resolve().parents[1]
        default_cfg = json.loads((repo_root / "configs" / "mining.default.json").read_text())
        sys_cfg = json.loads((repo_root / "configs" / "mining.systems_60d.json").read_text())
        self.assertEqual(default_cfg["mining"]["pages_per_event"], 15)
        self.assertEqual(default_cfg["mining"]["max_pairs_to_inspect_per_repo"], 40)
        self.assertEqual(default_cfg["mining"]["diff_limits"]["max_files"], 60)
        self.assertEqual(default_cfg["mining"]["diff_limits"]["max_merge_files"], 30)
        self.assertEqual(sys_cfg["window"]["rolling_days"], 88)
        self.assertEqual(sys_cfg["mining"]["diff_limits"]["max_changes"], 4000)
        self.assertEqual(sys_cfg["mining"]["diff_limits"]["max_files"], 60)
        self.assertEqual(sys_cfg["mining"]["diff_limits"]["max_merge_files"], 30)

        # Prompt packet must place diagnostics/logs BEFORE diff and stay within argv byte budget
        from cwci.auditor import Citations
        huge_diff = "diff --git a/big.py b/big.py\n@@ -1 +1 @@\n" + "".join(
            f"+line_{i} = {'x' * 120}\n" for i in range(1200)
        )
        huge_pkt = dict(
            ROW,
            diff=huge_diff,
            diff_clipped=False,
            logs=[DIAG],
            diagnostics=[DIAG],
            source_context=[],
        )
        pp = Citations(huge_pkt).prompt_packet(max_json_bytes=20000)
        raw_json = json.dumps(pp, ensure_ascii=False)
        self.assertLessEqual(len(raw_json.encode("utf-8")), 20000)
        self.assertEqual(pp["diagnostics"], {"L1": DIAG})
        self.assertEqual(pp["logs"], [DIAG])
        self.assertTrue(pp["diff_clipped"])
        self.assertLess(raw_json.index('"diagnostics"'), raw_json.index('"diff"'))


# === [test_harbor_review_scope.py] ===
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from cwci import auditor as queue


class SourceScopeTest(unittest.TestCase):
    def test_existing_source_scoped_once_and_revisited_when_evidence_changes(self):
        with TemporaryDirectory() as tmp, ThreadPoolExecutor(max_workers=1) as pool:
            root = Path(tmp)
            candidate = root/"candidate.json"
            candidate.write_text("{}")
            (root/"source-status.json").write_text("{}")
            row = dict(repository="one/project",wrong="a"*40,right="b"*40,workflows={"ci.yml":str(candidate)})
            dispatcher = queue.ScopeQueue(pool)
            def freeze(*args):
                (root/"workflow-scope.json").write_text('{"fingerprint":"test"}')
                return True
            with patch.object(queue,"directory",return_value=root), patch.object(dispatcher,"freeze",side_effect=freeze) as run:
                dispatcher.observe(row)
                dispatcher.running[queue.pair_key(row)][0].result()
                dispatcher.observe(row)
                dispatcher.observe(row)
                self.assertEqual(run.call_count,1)
                candidate.write_text('{"updated": true}')
                dispatcher.observe(row)
                dispatcher.running[queue.pair_key(row)][0].result()
                self.assertEqual(run.call_count,2)

    def test_one_shot_new_checkout_produces_scope(self):
        with TemporaryDirectory() as tmp:
            root=Path(tmp)
            candidate=root/"source.json"
            candidate.write_text("{}")
            row = dict(repository="one/project",wrong="a"*40,right="b"*40,workflows={"ci.yml":str(candidate)})
            (root/"queue.json").write_text(json.dumps(dict(build_ready=[row],updated=1,pending_causal_review=[])))
            def stage(_):
                (root/"source-status.json").write_text(json.dumps(dict(state="sources_ready",pair=queue.pair_key(row),
                                                                       workflows=["ci.yml"])))
            with patch.object(queue,"STORE",root),patch.object(queue,"directory",return_value=root),patch.object(queue,"stage",stage),patch("cwci.compiler.load_or_build",return_value={"context":{"wrong":[{}],"right":[{}]}}) as scope:
                queue.run_review_queue(False)
            scope.assert_called_once()

    def test_multi_file_and_cross_layer_ci_bench_threshold(self):
        with TemporaryDirectory() as tmp, patch.object(queue, "ROOT", Path(tmp)):
            root = Path(tmp)
            store = root / "harbor-intake"
            store.mkdir()
            (store / "policy.json").write_text(json.dumps({
                "existing_pairs": [],
                "minimum_developer_effective_lines": 25,
                "minimum_changed_files": 2,
                "require_path_a_pr": False,
                "exclude_tier2_backport": True,
            }))

            def put(idx, changed, diff_files_list):
                pdir = root / "harvest" / "pairs" / "org__repo" / f"p{idx}"
                pdir.mkdir(parents=True)
                diff_path = pdir / "comparison-excerpts.diff"
                diff_path.write_text("".join(f"diff --git a/{f} b/{f}\n@@ -1 +1 @@\n-old\n+new\n" for f in diff_files_list))
                (pdir / "candidate.json").write_text(json.dumps({
                    "repository": "org/repo",
                    "wrong": f"{idx:040x}",
                    "right": f"{idx + 100:040x}",
                    "changed": changed,
                    "patch": str(diff_path),
                    "developer_effective_line_ceiling": 35,
                    "workflows": [{"workflow": ".github/workflows/ci.yml", "right_attempt": 1}],
                }))

            # 1) 0 substantive files (.gitignore + README.md) -> excluded
            put(1, {}, [".gitignore", "README.md"])
            # 2) 1 code file + README.md -> still single-file -> excluded
            put(2, {"src/app.py": 30}, ["src/app.py", "README.md"])
            # 3) 1 code file + pyproject.toml (cross-layer >1 file) -> admitted & cross_layer_edit=True
            put(3, {"src/app.py": 30}, ["src/app.py", "pyproject.toml"])
            # 4) 2 code files -> admitted
            put(4, {"src/a.py": 15, "src/b.py": 20}, ["src/a.py", "src/b.py"])
            # 5) 2 test-only files (non_test_files == 0) -> excluded as test_only
            put(5, {"tests/test_a.py": 15, "tests/test_b.py": 20}, ["tests/test_a.py", "tests/test_b.py"])
            # 6) 1 source file + 1 test file (non_test_files == 1) -> admitted
            put(6, {"src/core.py": 20, "tests/test_core.py": 15}, ["src/core.py", "tests/test_core.py"])

            res = queue.collect(publish=False)
            self.assertEqual(res["excluded_few_files"], 2)
            self.assertEqual(res["excluded_test_only"], 1)
            self.assertEqual(res["new_pairs"], 3)
            by_right = {row["right"]: row for row in res["pending_causal_review"]}
            self.assertTrue(by_right[f"{103:040x}"]["cross_layer_edit"])
            self.assertEqual(by_right[f"{103:040x}"]["changed_files_count"], 2)
            self.assertIn(f"{106:040x}", by_right)
            self.assertNotIn(f"{105:040x}", by_right)

            # Verify max_accepted_per_repo diversity cap stops admitting extra pairs from saturated repos
            acc_dir = store / "campaign-100" / "accepted" / "org__repo"
            acc_dir.mkdir(parents=True)
            (acc_dir / f"{900:040x}.json").write_text("{}")
            (acc_dir / f"{901:040x}.json").write_text("{}")
            pol = json.loads((store / "policy.json").read_text())
            pol["max_accepted_per_repo"] = 2
            (store / "policy.json").write_text(json.dumps(pol))
            capped = queue.collect(publish=False)
            self.assertEqual(capped["new_pairs"], 0)
            self.assertEqual(capped["excluded_repo_cap"], 6)

    def test_first_fail_streak_dedup_non_test_lines_and_hard_score_bonuses(self):
        with TemporaryDirectory() as tmp, patch.object(queue, "ROOT", Path(tmp)):
            root = Path(tmp)
            store = root / "harbor-intake"
            store.mkdir()
            (store / "policy.json").write_text(json.dumps({
                "existing_pairs": [],
                "minimum_developer_effective_lines": 5,
                "minimum_non_test_files": 1,
                "minimum_non_test_lines": 10,
                "require_path_a_pr": False,
                "exclude_tier2_backport": True,
            }))

            def write_pair(slug, wrong, right, changed, extra=None):
                pdir = root / "harvest" / "pairs" / "org__repo" / slug
                pdir.mkdir(parents=True)
                doc = {
                    "repository": "org/repo",
                    "wrong": wrong,
                    "right": right,
                    "changed": changed,
                    "developer_effective_line_ceiling": sum(changed.values()),
                    "workflows": [{"workflow": ".github/workflows/ci.yml", "right_attempt": 1}],
                }
                if extra:
                    doc.update(extra)
                (pdir / "candidate.json").write_text(json.dumps(doc))

            # 1) 2-line source + 80-line test -> blocked by minimum_non_test_lines=10
            write_pair("tiny_src", "1" * 40, "a" * 40, {"src/a.go": 2, "src/a_test.go": 80})
            # 2) Same repair commit with both path_a_pr_step (last hop) and path_b_streak_span (first fail)
            write_pair("last_hop", "2" * 40, "b" * 40, {"src/core.go": 20},
                       {"fail_streak": 3, "mining_path": "path_a_pr_step"})
            write_pair("first_fail", "3" * 40, "b" * 40, {"src/core.go": 25, "sub/go.mod": 5, "go.mod": 5},
                       {"fail_streak": 3, "mining_path": "path_b_streak_span", "has_service_sidecar": True, "services": ["postgres:16"], "stars": 15000})

            res = queue.collect(publish=False)
            pending = res["pending_causal_review"]
            self.assertEqual(len(pending), 1)
            self.assertEqual(pending[0]["wrong"], "3" * 40)
            self.assertEqual(pending[0]["mining_path"], "path_b_streak_span")
            reasons = " ".join(pending[0]["score_breakdown"]["reasons"])
            self.assertIn("service_sidecar", reasons)
            self.assertIn("cross_arch_multimod", reasons)
            self.assertIn("stars:15000", reasons)
            self.assertEqual(pending[0]["hard_score"], pending[0]["priority_score"])

    def test_hard_only_star_gates_size_gates_single_file_core_exception_and_rubric(self):
        import hashlib
        from unittest.mock import patch
        from tempfile import TemporaryDirectory

        self.assertIn("no_piggyback_feature", queue.RUBRIC)
        self.assertIn("neighbors8", queue.RUBRIC)
        self.assertIn("if node.IsRelayed", queue.RUBRIC)

        with TemporaryDirectory() as tmp, patch.object(queue, "ROOT", Path(tmp)):
            root = Path(tmp)
            store = root / "harbor-intake"
            up = root / "upstream"
            store.mkdir()
            up.mkdir()
            (store / "policy.json").write_text(json.dumps({
                "existing_pairs": [],
                "minimum_stars": 1000,
                "minimum_systems_stars": 500,
                "minimum_non_test_files": 2,
                "minimum_non_test_lines": 25,
                "minimum_developer_effective_lines": 25,
                "require_path_a_pr": False,
                "exclude_tier2_backport": True,
            }))

            def cache_stars(repo, stars):
                p = up / (hashlib.sha256(repo.encode()).hexdigest() + ".json")
                p.write_text(json.dumps({"full_name": repo, "stargazers_count": stars}))

            def write_pair(repo, slug, wrong, right, changed):
                pdir = root / "harvest" / "pairs" / repo.replace("/", "__") / slug
                pdir.mkdir(parents=True)
                doc = {
                    "repository": repo,
                    "wrong": wrong,
                    "right": right,
                    "changed": changed,
                    "developer_effective_line_ceiling": sum(changed.values()),
                    "workflows": [{"workflow": ".github/workflows/ci.yml", "right_attempt": 1}],
                }
                (pdir / "candidate.json").write_text(json.dumps(doc))

            cache_stars("small/hobby", 420)
            cache_stars("mid/nonseed", 750)
            cache_stars("DataDog/dd-trace-py", 655)  # curated seed repo -> >=500 allowed
            cache_stars("big/engine", 15000)

            # 1) <500 stars -> excluded_low_stars
            write_pair("small/hobby", "p1", "1" * 40, "a" * 40, {"src/a.go": 20, "src/b.go": 20})
            # 2) 750 stars non-seed -> excluded_low_stars
            write_pair("mid/nonseed", "p2", "2" * 40, "b" * 40, {"src/a.go": 20, "src/b.go": 20})
            # 3) 655 stars curated seed repo + 2 files/30L -> ALLOWED & real stars backfilled
            write_pair("DataDog/dd-trace-py", "p3", "3" * 40, "c" * 40, {"ddtrace/a.py": 15, "ddtrace/b.py": 15})
            # 4) 15000 stars, 1 non-test file with 30L (not >=60L core) -> excluded_few_files
            write_pair("big/engine", "p4", "4" * 40, "d" * 40, {"src/util.go": 30})
            # 5) 15000 stars, 1 non-test file in planner/ with 70L -> ALLOWED via single-file core exception
            write_pair("big/engine", "p5", "5" * 40, "e" * 40, {"internal/planner/state.go": 70})
            # 6) 15000 stars, 2 non-test files with 10L total -> excluded_below_minimum
            write_pair("big/engine", "p6", "6" * 40, "f" * 40, {"src/a.go": 5, "src/b.go": 5})

            res = queue.collect(publish=False)
            self.assertEqual(res["excluded_low_stars"], 2)
            self.assertEqual(res["excluded_few_files"], 1)
            kept_repos = {(r["repository"], r["stars"], r["wrong"][:4]) for r in res["pending_causal_review"]}
            self.assertEqual(
                kept_repos,
                {
                    ("DataDog/dd-trace-py", 655, "3333"),
                    ("big/engine", 15000, "5555"),
                },
            )

    def test_v693_hard_sweet_spot_90L3F_150L2F_and_deep_kernel_80L2F(self):
        import hashlib
        from unittest.mock import patch
        from tempfile import TemporaryDirectory

        with TemporaryDirectory() as tmp, patch.object(queue, "ROOT", Path(tmp)):
            root = Path(tmp)
            store = root / "harbor-intake"
            up = root / "upstream"
            store.mkdir()
            up.mkdir()
            (store / "policy.json").write_text(json.dumps({
                "existing_pairs": [],
                "minimum_stars": 1000,
                "minimum_systems_stars": 500,
                "minimum_non_test_files": 3,
                "minimum_non_test_lines": 90,
                "minimum_developer_effective_lines": 60,
                "require_path_a_pr": False,
                "exclude_tier2_backport": True,
            }))

            def cache_stars(repo, stars):
                p = up / (hashlib.sha256(repo.encode()).hexdigest() + ".json")
                p.write_text(json.dumps({"full_name": repo, "stargazers_count": stars}))

            def write_pair(repo, slug, wrong, right, changed):
                pdir = root / "harvest" / "pairs" / repo.replace("/", "__") / slug
                pdir.mkdir(parents=True)
                doc = {
                    "repository": repo,
                    "wrong": wrong,
                    "right": right,
                    "changed": changed,
                    "developer_effective_line_ceiling": sum(changed.values()),
                    "workflows": [{"workflow": ".github/workflows/ci.yml", "right_attempt": 1}],
                }
                (pdir / "candidate.json").write_text(json.dumps(doc))

            cache_stars("org/app", 5000)
            cache_stars("uiua-lang/uiua", 6000)

            # 1) 3F / 95L general -> ALLOWED
            write_pair("org/app", "p1", "1" * 40, "a" * 40, {"src/a.py": 35, "src/b.py": 30, "src/c.py": 30})
            # 2) 2F / 160L general -> ALLOWED via heavy_two_file_ok
            write_pair("org/app", "p2", "2" * 40, "b" * 40, {"src/a.py": 80, "src/b.py": 80})
            # 3) 2F / 85L deep kernel (uiua) -> ALLOWED via deep_kernel_override_ok
            write_pair("uiua-lang/uiua", "p3", "3" * 40, "c" * 40, {"src/array.rs": 45, "src/grid.rs": 40})
            # 4) 1F / 120L general -> REJECTED (no 1-file bypass in production hard mode)
            write_pair("org/app", "p4", "4" * 40, "d" * 40, {"src/planner/only.py": 120})
            # 5) 2F / 100L general (not deep kernel, < 150L) -> REJECTED
            write_pair("org/app", "p5", "5" * 40, "e" * 40, {"src/a.py": 50, "src/b.py": 50})

            res = queue.collect(publish=False)
            kept = {(r["repository"], r["wrong"][:4]) for r in res["pending_causal_review"]}
            self.assertEqual(
                kept,
                {
                    ("org/app", "1111"),
                    ("org/app", "2222"),
                    ("uiua-lang/uiua", "3333"),
                },
            )

    def test_v695_citations_whitespace_and_s_to_d_recovery_and_heavy_compile_cap(self):
        from cwci.packager import _is_heavy_compile_repo
        from cwci.gha_packager import generate_gha_dockerfile
        import io
        from tempfile import TemporaryDirectory

        # 1) Whitespace-collapsed & S-ID->D-ID recovery prevents false `unverified_quotes`
        packet = {
            "wrong": "a" * 40,
            "right": "b" * 40,
            "diff": "diff --git a/src/core.py b/src/core.py\n@@ -10,2 +10,2 @@\n-    return   foo(a,  b)\n+    return   bar(a,  b)\n",
            "logs": ["AssertionError: expected bar"],
            "diagnostics": ["AssertionError: expected bar"],
            "source_context": [{"path": "src/core.py", "side": "right", "commit": "b" * 40, "first_line": 10, "lines": ["    return   bar(a,  b)"]}],
        }
        c = queue.Citations(packet)
        self.assertEqual(c.resolve("return bar(a, b)", changed=True), "return   bar(a,  b)")
        self.assertEqual(c.resolve("S1.10", changed=True), "return   bar(a,  b)")

        # 2) Heavy compile repo detection isolates slow Rust/C++ builds to slow lane
        self.assertTrue(_is_heavy_compile_repo("infiniflow/infinity"))
        self.assertTrue(_is_heavy_compile_repo("pydantic/monty"))
        self.assertFalse(_is_heavy_compile_repo("graphile/crystal"))
        self.assertFalse(_is_heavy_compile_repo("PrefectHQ/fastmcp"))

        # 3) Shared Ubuntu 24.04 apt-get base layer appears BEFORE language COPY --from=rt_* layers
        with TemporaryDirectory() as tmp:
            ctx = Path(tmp)
            eco = {"primary": "go", "order": ["go"], "tools": {"go": "1.26"}, "apt_packages": ["libssl-dev", "clang"]}
            generate_gha_dockerfile(ctx, eco, lambda img, lg: img, io.StringIO())
            df = (ctx / "Dockerfile").read_text(encoding="utf-8")
            self.assertLess(df.index("apt-get install -y --no-install-recommends build-essential"), df.index("COPY --from=rt_go"))

    def test_v702_structural_high_difficulty_fast_track(self):
        import hashlib
        from unittest.mock import patch
        from tempfile import TemporaryDirectory

        with TemporaryDirectory() as tmp, patch.object(queue, "ROOT", Path(tmp)):
            root = Path(tmp)
            store = root / "harbor-intake"
            up = root / "upstream"
            store.mkdir()
            up.mkdir()
            (store / "policy.json").write_text(json.dumps({
                "existing_pairs": [],
                "minimum_stars": 500,
                "minimum_systems_stars": 500,
                "minimum_non_test_files": 3,
                "minimum_non_test_lines": 90,
                "minimum_developer_effective_lines": 60,
                "require_path_a_pr": False,
                "exclude_tier2_backport": True,
            }))
            (up / (hashlib.sha256(b"org/monster").hexdigest() + ".json")).write_text(
                json.dumps({"full_name": "org/monster", "stargazers_count": 12000})
            )
            pdir = root / "harvest" / "pairs" / "org__monster" / "m1"
            pdir.mkdir(parents=True)
            (pdir / "candidate.json").write_text(json.dumps({
                "repository": "org/monster",
                "wrong": "1" * 40,
                "right": "2" * 40,
                "fail_streak": 4,
                "multi_failed_jobs": True,
                "changed": {"src/a.go": 60, "src/b.go": 60, "src/c.go": 60, "src/d.go": 60, "src/e.go": 60, "src/f.go": 60, "src/a_test.go": 40},
                "developer_effective_line_ceiling": 400,
                "workflows": [{"workflow": ".github/workflows/ci.yml", "right_attempt": 1}],
            }))
            res = queue.collect(publish=True)
            # v7.11: Unreviewed candidates MUST wait in pending_causal_review for LLM semantic review (zero bypass!)
            self.assertEqual(len(res["build_ready"]), 0)
            self.assertEqual(len(res["pending_causal_review"]), 1)
            fail_ev = pdir / "fail.log"
            rep_ev = pdir / "repair.diff"
            fail_ev.write_text("err")
            rep_ev.write_text("diff")
            ev_obj = {"failure": str(fail_ev), "repair": str(rep_ev)}
            # Even when an older rubric marked a big PR `simple`, it MUST stay in excluded_simple
            (root / "harbor-intake" / "difficulty-reviews.json").write_text(json.dumps({
                "org/monster@" + ("1" * 40) + ".." + ("2" * 40): {
                    "decision": "simple",
                    "rubric_version": "old_rubric",
                    "reason": "pure formatting + 1 test assertion",
                    "sufficient_change": "update 1 assertion",
                    "evidence": ev_obj,
                }
            }))
            res2 = queue.collect(publish=False)
            self.assertEqual(len(res2["build_ready"]), 0)
            self.assertEqual(len(res2["excluded_simple"]), 1)
            # Only after LLM explicitly approves decision == "hard" with dependency_chain does it enter build_ready
            (root / "harbor-intake" / "difficulty-reviews.json").write_text(json.dumps({
                "org/monster@" + ("1" * 40) + ".." + ("2" * 40): {
                    "decision": "hard",
                    "rubric_version": queue.RUBRIC_VERSION,
                    "reason": "genuine multi-module cascade",
                    "dependency_chain": ["planner", "executor", "storage"],
                    "regression_constraint": "planner and storage transaction invariants must hold together",
                    "evidence": ev_obj,
                }
            }))
            res3 = queue.collect(publish=True)
            self.assertEqual(len(res3["build_ready"]), 1)
            self.assertEqual(res3["build_ready"][0]["repository"], "org/monster")

    def test_v703_gha_dockerfile_fallback_for_unreleased_rust_tag(self):
        import io
        from tempfile import TemporaryDirectory
        from cwci.gha_packager import generate_gha_dockerfile

        seen = []
        def fake_base(ref, lg):
            seen.append(ref)
            if ref == "rust:1.98.1-bookworm":
                raise RuntimeError("manifest unknown")
            return ref

        with TemporaryDirectory() as tmp:
            eco = {"primary": "rust", "order": ["rust"], "tools": {"rust": "1.98.1"}, "apt_packages": []}
            generate_gha_dockerfile(Path(tmp), eco, fake_base, io.StringIO())
            df = (Path(tmp) / "Dockerfile").read_text(encoding="utf-8")
            self.assertIn("rust:1-bookworm", seen)
            self.assertIn("FROM rust:1-bookworm AS rt_rust", df)

    def test_v705_warm_script_subdirectories_and_llvm_tools_preview(self):
        from cwci.gha_packager import _build_warm_script

        eco = {
            "primary": "rust",
            "order": ["rust", "python", "node"],
            "tools": {"rust": "1.88", "python": "3.12", "node": "22"},
            "has_pnpm": True,
            "has_yarn": True,
            "has_bun": True,
        }
        sh = _build_warm_script(eco)
        self.assertIn("llvm-tools-preview", sh)
        self.assertIn("-maxdepth 3 -name uv.lock", sh)
        self.assertIn("-maxdepth 3 -name pnpm-lock.yaml", sh)
        self.assertIn("-maxdepth 4 -name package-lock.json", sh)
        self.assertIn("-name bun.lock -o -name bun.lockb", sh)
        self.assertIn("pip download -d /opt/wheels", sh)
        self.assertIn("uv python install", sh)
        self.assertIn("ln -sf {} /opt/wheels/", sh)
        # v7.08: pnpm fetch and npm ci MUST run even when CWCI_IN_RECORD_ONCE=1 (CWCI_GHA_FAST_WARM=1)
        self.assertIn("ln -sfn /opt/npm-cache /root/.npm", sh)
        self.assertIn("--cache /opt/npm-cache", sh)
        for line in sh.splitlines():
            if "pnpm fetch" in line or "npm ci" in line:
                self.assertNotIn("CWCI_IN_RECORD_ONCE", line)
        # v7.09: offline rustup stable alias, PyO3 ldconfig, multi-python uv cache warming + workflow --no-extra capture
        self.assertIn("/usr/local/rustup/toolchains/stable-x86_64-unknown-linux-gnu", sh)
        self.assertIn("/etc/ld.so.conf.d/cwci-python.conf", sh)
        self.assertIn("ldconfig", sh)
        self.assertIn("UV_PROJECT_ENVIRONMENT=", sh)
        self.assertIn("--(no-extra|extra)", sh)

    def test_v707_pass_rate_crusher_service_and_multijob_priority(self):
        svc_monster = {
            "repository": "langbot-app/LangBot",
            "has_service_sidecar": True,
            "non_test_lines_count": 300,
            "non_test_files_count": 6,
            "test_lines_count": 50,
            "multi_failed_jobs": True,
            "fail_streak": 3,
            "workflows": [{"workflow": "ci.yml"}],
        }
        small_btier = {
            "repository": "org/small",
            "has_service_sidecar": False,
            "non_test_lines_count": 130,
            "non_test_files_count": 5,
            "test_lines_count": 0,
            "multi_failed_jobs": False,
            "fail_streak": 1,
            "workflows": [{"workflow": "ci.yml"}],
        }
        self.assertGreater(
            queue.hard_topology_dispatch_bonus(svc_monster),
            queue.hard_topology_dispatch_bonus(small_btier) + 80.0,
        )

    def test_v710_triple_zero_gate_and_real_service_sidecar_only(self):
        from cwci import miner

        # PR touching migration files under SQLite run-tests.yml (no workflow services:) must NOT be has_service_sidecar
        sig_sqlite = miner.classify_difficulty_signals(
            {"src/langbot/pkg/persistence/alembic/versions/0017.py": 50, "src/a.py": 200},
            fault_jobs=[{"name": "pytest", "conclusion": "failure"}],
            before=[{"name": "pytest", "conclusion": "failure"}],
            workflow_name=".github/workflows/run-tests.yml",
            services=(),
        )
        self.assertFalse(sig_sqlite["has_service_sidecar"])

        # Real workflow services: (pgvector:pg16) MUST set has_service_sidecar=True
        sig_pg = miner.classify_difficulty_signals(
            {"src/a.py": 200},
            fault_jobs=[{"name": "test-migrations", "conclusion": "failure"}],
            before=[{"name": "test-migrations", "conclusion": "failure"}],
            workflow_name=".github/workflows/test-migrations.yml",
            services=("pgvector/pgvector:pg16",),
        )
        self.assertTrue(sig_pg["has_service_sidecar"])
        self.assertIn("Golden-Tier Engineering Bar", queue.RUBRIC)

    def test_v712_prompt_packet_preserves_diff_under_huge_source_context(self):
        big_sources = [
            {"path": f"src/mod_{i}.rs", "side": "wrong", "commit": "1" * 40, "first_line": 1, "lines": [f"let x_{j} = {j}; // filler line" for j in range(180)]}
            for i in range(40)
        ]
        pkt = {
            "repository": "org/huge-monster",
            "wrong": "1" * 40,
            "right": "2" * 40,
            "diagnostics": ["assertion failed: expected 42 got 0 in engine"],
            "logs": ["assertion failed: expected 42 got 0 in engine\n" * 5],
            "diff": "diff --git a/src/core.rs b/src/core.rs\n@@ -10,2 +10,3 @@\n-old_val()\n+new_val()\n+fix_invariant()\n",
            "source_context": big_sources,
            "visible_effective_lines": 450,
            "diff_clipped": False,
        }
        pp = queue.Citations(pkt).prompt_packet(max_json_bytes=104000)
        raw = json.dumps(pp, ensure_ascii=False).encode("utf-8")
        self.assertLessEqual(len(raw), 104000)
        self.assertIn("[D", pp["diff"])
        self.assertIn("fix_invariant()", pp["diff"])
        keys = list(pp.keys())
        self.assertLess(keys.index("diff"), keys.index("source_context"))

    def test_v714_fast_gh_http_transport_used_when_enabled(self):
        import os
        from unittest.mock import MagicMock, patch
        from cwci import core

        fake_resp = MagicMock()
        fake_resp.status_code = 200
        fake_resp.content = b'{"ok": true}'
        fake_resp.json.return_value = {"ok": True}
        fake_resp.headers = {"x-ratelimit-remaining": "4999"}
        with patch.dict(os.environ, {"CWCI_FAST_GH_HTTP": "1"}):
            with patch.object(core, "get_active_gh_token", return_value="ghp_test_token"):
                with patch.object(core, "before_api_request", None):
                    with patch.object(core, "fast_gh_http_request", return_value=fake_resp) as m_http:
                        out = core.api("repos/org/demo")
                        self.assertEqual(out, {"ok": True})
                        m_http.assert_called_once()

    def test_v715_fast_reserve_request_batches_disk_flush_and_respects_reserve_floor(self):
        import os
        import time
        from tempfile import TemporaryDirectory
        from unittest.mock import patch
        from cwci import miner

        with TemporaryDirectory() as tmp:
            st = Path(tmp) / "readonly-scan"
            st.mkdir(parents=True)
            now = time.time()
            (st / "budget.json").write_text(json.dumps({
                "tokens": {
                    "t1": {"remaining": 4000, "limit": 5000, "reset": int(now + 3000), "sampled": now, "last_used": 0.0},
                    "t2": {"remaining": 4000, "limit": 5000, "reset": int(now + 3000), "sampled": now, "last_used": 0.0},
                }
            }))
            with patch.dict(os.environ, {"CWCI_FAST_GH_HTTP": "1"}), \
                 patch.object(miner, "STORE", st), \
                 patch.object(miner, "ROOT", Path(tmp)), \
                 patch.object(miner, "_load_token_pool", return_value=[("t1", "tok1"), ("t2", "tok2")]):
                miner._MEM_BUDGET_STATE.update({"store": None, "tokens": None, "dirty": 0, "flushed": 0.0, "backoff_checked": 0.0})
                for _ in range(10):
                    miner.reserve_request("repos/org/demo/actions/runs")
                self.assertEqual(miner._MEM_BUDGET_STATE["dirty"], 9)
                self.assertEqual(miner._MEM_BUDGET_STATE["tokens"]["t1"]["remaining"], 3995)
                self.assertEqual(miner._MEM_BUDGET_STATE["tokens"]["t2"]["remaining"], 3995)

    def test_v716_rank_discovered_repos_skips_stale_and_non_linux_languages(self):
        import hashlib
        from datetime import datetime, timezone
        from tempfile import TemporaryDirectory
        from unittest.mock import patch
        from cwci import miner

        with TemporaryDirectory() as tmp:
            cache = Path(tmp)
            recent = datetime.now(timezone.utc).strftime("%Y-%m-%dT00:00:00Z")
            samples = {
                "ios/old-objc": {"language": "Objective-C", "stargazers_count": 20000, "pushed_at": recent},
                "dormant/old-rust": {"language": "Rust", "stargazers_count": 15000, "pushed_at": "2020-01-01T00:00:00Z"},
                "active/new-rust": {"language": "Rust", "stargazers_count": 3000, "pushed_at": recent},
            }
            for slug, meta in samples.items():
                (cache / (hashlib.sha256(slug.encode()).hexdigest() + ".json")).write_text(json.dumps(meta))
            with patch.object(miner, "CACHE", cache):
                out = miner._rank_discovered_repos(list(samples.keys()))
            self.assertEqual(out, ["active/new-rust"])

    def test_v717_portable_evidence_and_java_unsatisfied_link_and_prejob_filter(self):
        from tempfile import TemporaryDirectory
        from unittest.mock import patch
        from cwci import auditor, gha_packager, miner

        # 1. Cross-host portable evidence path resolution in difficulty_route
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            f_fail = root / "harvest" / "pairs" / "org__repo" / "a_b_1" / "job-logs" / "1.log.gz"
            f_rep = root / "harvest" / "pairs" / "org__repo" / "a_b_1" / "comparison-excerpts.diff"
            f_fail.parent.mkdir(parents=True)
            f_fail.write_bytes(b"ok")
            f_rep.write_bytes(b"ok")
            review = {
                "decision": "hard",
                "reason": "Cross-layer state machine bug",
                "dependency_chain": ["A", "B"],
                "regression_constraint": "Must preserve invariant",
                "evidence": {
                    "failure": "/mnt/other-host/state/harvest/pairs/org__repo/a_b_1/job-logs/1.log.gz",
                    "repair": "/mnt/other-host/state/harvest/pairs/org__repo/a_b_1/comparison-excerpts.diff",
                },
            }
            with patch.object(auditor, "ROOT", root):
                self.assertEqual(auditor.difficulty_route(review), "build_ready")

        # 2. Java JNI UnsatisfiedLinkError recognized by GHA_MISSING_LIB_OR_TOOL_RE
        self.assertIsNotNone(
            gha_packager.GHA_MISSING_LIB_OR_TOOL_RE.search(
                "java.lang.UnsatisfiedLinkError: Failed to locate library: libX11.so.6"
            )
        )

        # 3. Pre-job filter in miner.inspect_pair skips 1-file patch before fetching jobs
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            hstore = root / "harvest"
            (root / "harbor-intake").mkdir(parents=True)
            (root / "harbor-intake" / "policy.json").write_text(json.dumps({
                "existing_pairs": [],
                "minimum_developer_effective_lines": 60,
                "minimum_non_test_files": 3,
                "minimum_non_test_lines": 90,
            }))
            patch_1file = "\n".join([f"+def handle_step_{i}(state, value): return state.update({i}, value * 2)" for i in range(95)])
            compare_resp = {
                "status": "ahead",
                "ahead_by": 1,
                "total_commits": 1,
                "commits": [{"commit": {"message": "fix core"}, "parents": [{"sha": "0" * 40}]}],
                "files": [{"filename": "src/only_one.py", "additions": 95, "deletions": 0, "changes": 95, "patch": f"--- a/src/only_one.py\n+++ b/src/only_one.py\n@@ -1,0 +1,95 @@\n{patch_1file}"}],
            }
            calls = []
            def fake_fetch(ep):
                calls.append(ep)
                if "/compare/" in ep:
                    return compare_resp
                raise AssertionError(f"Should not fetch jobs/logs for 1-file PR: {ep}")
            bad = {"id": 1, "head_sha": "a" * 40, "run_attempt": 1, "event": "pull_request", "head_branch": "feat"}
            good = {"id": 2, "head_sha": "b" * 40, "run_attempt": 1, "event": "pull_request", "head_branch": "feat"}
            with patch.object(miner, "ROOT", root), patch.object(miner, "HARVEST_STORE", hstore), patch.object(miner, "STORE", hstore / "readonly-scan"), patch.object(miner, "CACHE", hstore / "cache"):
                ok = miner.inspect_pair("org/demo", {"id": 9, "path": ".github/workflows/ci.yml"}, bad, good, fetch=fake_fetch)
            self.assertFalse(ok)
            self.assertTrue(all("/jobs" not in c for c in calls))
            ass = json.loads((hstore / "pairs" / "org__demo" / f"{'a'*40}_{'b'*40}_9" / "assessment.json").read_text())
            self.assertIn("fewer than 2 non-test substantive files", ass["reason"])

    def test_v718_prek_and_slack_notify_actions_neutralized_offline(self):
        from cwci.gha_engine import normalizer

        self.assertIn("j178/prek-action", normalizer.CLOUD_ONLY_ACTIONS)
        self.assertIn("pre-commit/action", normalizer.CLOUD_ONLY_ACTIONS)
        self.assertIn("slackapi/slack-github-action", normalizer.CLOUD_ONLY_ACTIONS)

    def test_v719_suspended_token_quarantined_24h_and_healthy_token_used(self):
        import os
        import time
        from tempfile import TemporaryDirectory
        from unittest.mock import patch
        from cwci import miner

        with TemporaryDirectory() as tmp:
            st = Path(tmp) / "readonly-scan"
            st.mkdir(parents=True)
            now = time.time()
            def fake_req(ep, *, diff=False, token=None):
                if token == "bad_tok":
                    raise miner.AccessDenied("GitHub account suspended (HTTP 403)")
                return {"resources": {"core": {"remaining": 4500, "limit": 5000, "reset": int(now + 3000)}}}, 4500
            with patch.dict(os.environ, {"CWCI_FAST_GH_HTTP": "0"}), \
                 patch.object(miner, "STORE", st), \
                 patch.object(miner, "ROOT", Path(tmp)), \
                 patch.object(miner, "_load_token_pool", return_value=[("t_bad", "bad_tok"), ("t_ok", "ok_tok")]), \
                 patch.object(miner, "request", side_effect=fake_req):
                miner.reserve_request("repos/org/demo/actions/runs")
            b = json.loads((st / "budget.json").read_text())
            self.assertTrue(b["tokens"]["t_bad"].get("suspended"))
            self.assertGreater(b["tokens"]["t_bad"]["retry_after"], now + 80000)
            self.assertEqual(b["tokens"]["t_ok"]["remaining"], 4499)

    def test_v720_pnpm_v11_config_env_vars_in_normalizer(self):
        from pathlib import Path
        src = (Path(__file__).resolve().parent.parent / "cwci" / "gha_engine" / "normalizer.py").read_text()
        self.assertIn("pnpm_config_manage_package_manager_versions", src)
        self.assertIn("PNPM_CONFIG_MANAGE_PACKAGE_MANAGER_VERSIONS", src)
        self.assertIn("pnpm_config_store_dir", src)
        self.assertIn("XDG_CONFIG_HOME", src)

    def test_v723_normalizer_cascades_orphaned_artifact_assembler_jobs(self):
        from tempfile import TemporaryDirectory
        import yaml
        from cwci.gha_engine.normalizer import normalize_repo_workflows

        wf_yaml = """
name: ci
on: [push]
jobs:
  build-js-binaries:
    runs-on: macos-latest
    steps:
      - run: echo build macos
  test-rust:
    runs-on: ubuntu-latest
    steps:
      - run: cargo test
  assemble-js-packages:
    needs: [build-js-binaries]
    runs-on: ubuntu-latest
    steps:
      - uses: actions/download-artifact@v4
      - run: node scripts/assemble.mjs
  test-js-packages:
    needs: [assemble-js-packages]
    runs-on: ubuntu-latest
    steps:
      - uses: actions/download-artifact@v4
      - run: node scripts/test-pkg.mjs
"""
        with TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            out = Path(tmp) / "out"
            (repo / ".github" / "workflows").mkdir(parents=True)
            (repo / ".github" / "workflows" / "ci.yml").write_text(wf_yaml)
            normalize_repo_workflows(repo, out)
            norm = yaml.safe_load((out / "ci.yml").read_text())
            self.assertIn("test-rust", norm["jobs"])
            self.assertNotIn("assemble-js-packages", norm["jobs"])
            self.assertNotIn("test-js-packages", norm["jobs"])

    def test_v724_prompt_packet_prioritizes_core_diff_ahead_of_locales(self):
        from cwci.auditor import Citations

        locale_hunk = "diff --git a/client/i18n/locales/zh-TW.ts b/client/i18n/locales/zh-TW.ts\n" + "\n".join(
            [f"+export const msg_{i} = 'translation line {i} ' + 'x' * 80;" for i in range(400)]
        )
        core_hunk = "diff --git a/engine/scheduler.rs b/engine/scheduler.rs\n+pub fn fix_deadlock() -> bool { true }\n"
        pkt = {
            "title": "fix deadlock",
            "repository": "org/demo",
            "wrong": "a" * 40,
            "right": "b" * 40,
            "diagnostics": ["panic in scheduler"],
            "logs": ["panic in scheduler"],
            "diff": locale_hunk + "\n" + core_hunk,
            "source_context": [],
        }
        c = Citations(pkt)
        out = c.prompt_packet(max_json_bytes=30000)
        self.assertIn("engine/scheduler.rs", out["diff"])
        self.assertIn("fix_deadlock", out["diff"])

    def test_v725_nextest_archive_job_skips_cargo_target_symlink(self):
        from tempfile import TemporaryDirectory
        import yaml
        from cwci.gha_engine.normalizer import normalize_repo_workflows

        wf_yaml = """
name: ci
on: [push]
jobs:
  test-shard:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: dtolnay/rust-toolchain@stable
      - run: cargo nextest run --archive-file nextest-archive.tar.zst
"""
        with TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            out = Path(tmp) / "out"
            (repo / ".github" / "workflows").mkdir(parents=True)
            (repo / ".github" / "workflows" / "ci.yml").write_text(wf_yaml)
            normalize_repo_workflows(repo, out)
            norm = yaml.safe_load((out / "ci.yml").read_text())
            blob = json.dumps(norm["jobs"]["test-shard"]["steps"])
            self.assertNotIn("ln -sfn /opt/cargo-target target", blob)
            self.assertIn("unset CARGO_TARGET_DIR; [ -L target ] && rm -f target;", blob)

        # v7.26/v7.31: hyphenated `cargo-nextest nextest run --archive-file` + `cargo nextest archive --archive-file` (kividbio/kividb)
        wf_yaml_hyphen = wf_yaml.replace("cargo nextest run", "cargo-nextest nextest run --profile ci").replace(
            "steps:\n      - uses: actions/checkout@v4",
            "steps:\n      - uses: actions/checkout@v4\n      - run: cargo nextest archive --archive-file nextest-archive.tar.zst",
        )
        with TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            out = Path(tmp) / "out"
            (repo / ".github" / "workflows").mkdir(parents=True)
            (repo / ".github" / "workflows" / "ci.yml").write_text(wf_yaml_hyphen)
            normalize_repo_workflows(repo, out)
            norm = yaml.safe_load((out / "ci.yml").read_text())
            blob = json.dumps(norm["jobs"]["test-shard"]["steps"])
            self.assertNotIn("ln -sfn /opt/cargo-target target", blob)
            self.assertEqual(blob.count("unset CARGO_TARGET_DIR; [ -L target ] && rm -f target;"), 2)

    def test_v727_matrix_service_image_expansion(self):
        from tempfile import TemporaryDirectory
        from cwci.gha_engine.normalizer import normalize_repo_workflows

        wf_yaml = """
name: tests
on: [push]
jobs:
  phpunit:
    runs-on: ubuntu-latest
    strategy:
      matrix:
        db-types: ['mariadb:10.11', 'mysql:8.4']
        redis-ver: ['7-alpine']
    services:
      db:
        image: ${{ matrix.db-types }}
      cache:
        image: redis:${{ matrix.redis-ver }}
    steps:
      - uses: actions/checkout@v4
      - run: echo ok
"""
        with TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            out = Path(tmp) / "out"
            (repo / ".github" / "workflows").mkdir(parents=True)
            (repo / ".github" / "workflows" / "tests.yml").write_text(wf_yaml)
            rep = normalize_repo_workflows(repo, out)
            svcs = set(rep["discovered_service_images"])
            self.assertEqual(svcs, {"mariadb:10.11", "mysql:8.4", "redis:7-alpine"})

    def test_v728_gc_protects_rebuilt_image_newer_than_old_admission(self):
        import os, time
        from tempfile import TemporaryDirectory
        from cwci import gc as cwci_gc

        with TemporaryDirectory() as tmp:
            st = Path(tmp)
            tag = "hardci-gha:abc1234567890abcdef0"
            tdir = st / "harbor-intake" / "campaign-100" / "tasks" / "org-repo-1111-2222-deadbeef-gha"
            tdir.mkdir(parents=True)
            (tdir / "environment.lock.json").write_text(json.dumps({"image_tag": tag}))
            adm = st / "harbor-intake" / "campaign-100" / "evidence" / "org-repo-1111-2222-deadbeef-gha" / "evaluations" / "oldhash" / "admission.json"
            adm.parent.mkdir(parents=True)
            adm.write_text(json.dumps({"status": "nop_offline_env_error"}))
            old_ts = time.time() - 3600
            os.utime(adm, (old_ts, old_ts))
            sf = st / "harbor-intake" / "builds" / "org__repo" / "1111..2222" / "workflow-build" / "status.json"
            sf.parent.mkdir(parents=True)
            sf.write_text(json.dumps({"state": "image_ready", "tag": tag, "finished": time.time() - 10}))
            keep = cwci_gc.protected_hardci_env_tags(st)
            self.assertIn(tag, keep)

    def test_v729_verifier_strips_unapplicable_binary_stubs_before_git_apply(self):
        from cwci.gha_engine.verifier import _strip_unapplicable_binary_sections

        patch = (
            "diff --git a/dist/pkg.whl b/dist/pkg.whl\n"
            "new file mode 100644\n"
            "Binary files /dev/null and b/dist/pkg.whl differ\n"
            "diff --git a/src/lib.rs b/src/lib.rs\n"
            "index 1111111..2222222 100644\n"
            "--- a/src/lib.rs\n"
            "+++ b/src/lib.rs\n"
            "@@ -1 +1 @@\n"
            "-fn a() {}\n"
            "+fn a() { let _ = 1; }\n"
        )
        cleaned = _strip_unapplicable_binary_sections(patch)
        self.assertNotIn("dist/pkg.whl", cleaned)
        self.assertIn("diff --git a/src/lib.rs b/src/lib.rs", cleaned)
        self.assertIn("+fn a() { let _ = 1; }", cleaned)

    def test_v732_warm_script_syncs_uv_dependency_groups_into_opt_venv(self):
        from cwci.gha_packager import _build_warm_script

        script = _build_warm_script({"tools": {"python": "3.14", "rust": "1.88"}, "primary": "rust", "order": ["rust", "python"], "apt_packages": []})
        self.assertIn("UV_PROJECT_ENVIRONMENT=/opt/venv", script)
        self.assertIn("--all-groups --frozen --no-install-project", script)

    def test_codex_reviewer_ignores_legacy_gemini_settings(self):
        import os
        from types import SimpleNamespace
        from unittest import mock
        import cwci.auditor as auditor

        captured = {}

        def fake_run(cmd, cwd, input=None, text=None, capture_output=None, timeout=None, env=None):
            captured["cmd"] = cmd
            captured["input"] = input
            out_idx = cmd.index("-o") + 1
            Path(cmd[out_idx]).write_text(json.dumps({"decision": "hard", "reason": "ok"}), encoding="utf-8")
            return SimpleNamespace(returncode=0, stdout="", stderr="")

        with mock.patch.dict(
            os.environ,
            {"CWCI_CODEX_BIN": "/usr/local/bin/codex", "HARDCI_MODEL_CLI": "agy", "HARDCI_REVIEW_MODEL": "gemini-4-carbon-low"},
            clear=False,
        ), mock.patch.object(auditor.subprocess, "run", side_effect=fake_run):
            res = auditor.ask("check this diff", {"type": "object", "properties": {"decision": {"type": "string"}}})

        self.assertEqual(res["decision"], "hard")
        self.assertEqual(captured["cmd"][0], "/usr/local/bin/codex")
        self.assertEqual(captured["cmd"][1], "exec")
        self.assertIn("model_reasoning_effort=low", captured["cmd"])
        self.assertIn("--output-schema", captured["cmd"])
        self.assertNotIn("-m", captured["cmd"])
        self.assertIn("check this diff", captured["input"])

    def test_codex_reviewer_tolerates_fenced_json_and_direct_mode(self):
        import os
        from types import SimpleNamespace
        from unittest import mock
        import cwci.auditor as auditor

        captured = {}

        def fake_run(cmd, cwd, input=None, text=None, capture_output=None, timeout=None, env=None):
            captured["cmd"] = cmd
            captured["env"] = env
            out_idx = cmd.index("-o") + 1
            Path(cmd[out_idx]).write_text(
                'Review result:\n```json\n{"decision": "hard", "reason": "ok"}\n```\n',
                encoding="utf-8",
            )
            return SimpleNamespace(returncode=0, stdout="", stderr="")

        with mock.patch.dict(
            os.environ,
            {
                "CWCI_CODEX_BIN": "/usr/local/bin/codex",
                "CWCI_CODEX_DIRECT": "1",
                "CWCI_CODEX_REASONING_EFFORT": "high",
                "http_proxy": "http://blocked-proxy",
                "HTTPS_PROXY": "http://blocked-proxy",
            },
            clear=True,
        ), mock.patch.object(auditor.subprocess, "run", side_effect=fake_run):
            res = auditor.ask("check this diff", {"type": "object", "properties": {"decision": {"type": "string"}}})

        self.assertEqual(res["decision"], "hard")
        self.assertIn("model_reasoning_effort=high", captured["cmd"])
        self.assertNotIn("http_proxy", captured["env"])
        self.assertNotIn("HTTPS_PROXY", captured["env"])

    def test_v760_rule_only_intake_promotes_rule_hard_without_llm_review(self):
        import cwci.auditor as auditor

        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            pdir = root / "harvest" / "pairs" / "uiua-lang__uiua" / "aaaa_bbbb_1"
            pdir.mkdir(parents=True)
            patch_p = pdir / "comparison-excerpts.diff"
            patch_p.write_text(
                "diff --git a/src/vm.rs b/src/vm.rs\n@@ -1 +1 @@\n-a\n+b\n"
                "diff --git a/src/compile.rs b/src/compile.rs\n@@ -1 +1 @@\n-a\n+b\n"
                "diff --git a/src/array.rs b/src/array.rs\n@@ -1 +1 @@\n-a\n+b\n",
                encoding="utf-8",
            )
            (pdir / "candidate.json").write_text(
                json.dumps({
                    "repository": "uiua-lang/uiua",
                    "wrong": "a" * 40,
                    "right": "b" * 40,
                    "stars": 5000,
                    "changed": {"src/vm.rs": 40, "src/compile.rs": 35, "src/array.rs": 25},
                    "patch": str(patch_p),
                    "developer_effective_line_ceiling": 100,
                    "workflows": [{"workflow": ".github/workflows/ci.yml", "wrong_run": 1, "right_run": 2, "right_attempt": 1}],
                }),
                encoding="utf-8",
            )
            store = root / "harbor-intake"
            store.mkdir(parents=True)
            (store / "policy.json").write_text(
                json.dumps({
                    "effective_from": 0,
                    "existing_pairs": [],
                    "hard_source_gate": True,
                    "rule_only_intake": True,
                    "require_path_a_pr": False,
                    "minimum_stars": 1000,
                    "minimum_ci_signal_score": 0,
                    "require_hard_topology_under_full_log": False,
                }),
                encoding="utf-8",
            )
            orig_root = auditor.ROOT
            try:
                auditor.ROOT = root
                res = auditor.collect(publish=False)
            finally:
                auditor.ROOT = orig_root
            self.assertEqual(len(res["build_ready"]), 1)
            self.assertEqual(len(res["pending_causal_review"]), 0)
            self.assertEqual(res["build_ready"][0]["repository"], "uiua-lang/uiua")

    def test_v761_rule_only_anti_easy_screws_and_published_repo_cap(self):
        import os
        import cwci.auditor as auditor
        from unittest import mock

        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            ht = root / "harbor_tasks"
            # Pre-publish 2 tasks for capped-org/capped-repo
            for idx, sha in enumerate(("1111111111111111111111111111111111111111", "2222222222222222222222222222222222222222"), 1):
                td = ht / f"capped-task-{idx}"
                td.mkdir(parents=True)
                (td / "task.toml").write_text(
                    f'[metadata]\nsource_repo = "capped-org/capped-repo"\npass_sha = "{sha}"\n',
                    encoding="utf-8",
                )

            def add_cand(repo: str, tag: str, files: dict[str, int], extra: dict | None = None):
                pdir = root / "harvest" / "pairs" / repo.replace("/", "__") / tag
                pdir.mkdir(parents=True)
                diff_txt = "".join(f"diff --git a/{p} b/{p}\n@@ -1 +1 @@\n-a\n+b\n" for p in files)
                patch_p = pdir / "comparison-excerpts.diff"
                patch_p.write_text(diff_txt, encoding="utf-8")
                doc = {
                    "repository": repo,
                    "wrong": f"{hash(tag) & 0xffffffff:040x}",
                    "right": f"{(hash(tag) + 7) & 0xffffffff:040x}",
                    "source_type": "pr_head_step",
                    "stars": 5000,
                    "changed": files,
                    "patch": str(patch_p),
                    "developer_effective_line_ceiling": sum(files.values()),
                    "workflows": [{"workflow": ".github/workflows/ci.yml", "wrong_run": 1, "right_run": 2, "right_attempt": 1}],
                }
                if extra:
                    doc.update(extra)
                (pdir / "candidate.json").write_text(json.dumps(doc), encoding="utf-8")

            # 1) Non-golden single-job leaf app -> blocked by Screw 1 into excluded_simple
            add_cand(
                "acme/leaf-app",
                "leaf_single",
                {"app/a.ts": 50, "app/b.ts": 50, "app/c.ts": 40, "app/d.ts": 40},
                {"multi_failed_jobs": False, "fail_streak": 1, "has_service_sidecar": False},
            )
            # 2) Non-golden app WITH multi_failed_jobs -> promoted by Screw 1 into build_ready
            add_cand(
                "acme/hard-app",
                "leaf_multi",
                {"app/a.ts": 50, "app/b.ts": 50, "app/c.ts": 40, "app/d.ts": 40},
                {"multi_failed_jobs": True, "fail_streak": 1, "has_service_sidecar": False},
            )
            # 3) Already capped in harbor_tasks/ (2 published) -> blocked by Screw 2 (excluded_repo_cap)
            add_cand(
                "capped-org/capped-repo",
                "capped_extra",
                {"src/vm.rs": 60, "src/compile.rs": 60, "src/eval.rs": 60, "src/ir.rs": 60},
                {"multi_failed_jobs": True, "fail_streak": 2},
            )

            store = root / "harbor-intake"
            store.mkdir(parents=True)
            (store / "policy.json").write_text(
                json.dumps({
                    "effective_from": 0,
                    "existing_pairs": [],
                    "hard_source_gate": True,
                    "rule_only_intake": True,
                    "max_accepted_per_repo": 2,
                    "require_path_a_pr": False,
                    "minimum_stars": 1000,
                    "minimum_ci_signal_score": 0,
                    "require_hard_topology_under_full_log": False,
                }),
                encoding="utf-8",
            )
            with mock.patch.object(auditor, "ROOT", root), mock.patch.dict(os.environ, {"CWCI_HARBOR_TASKS_DIR": str(ht)}, clear=False):
                res = auditor.collect(publish=False)

            self.assertEqual([r["repository"] for r in res["build_ready"]], ["acme/hard-app"])
            self.assertEqual([r["repository"] for r in res["excluded_simple"]], ["acme/leaf-app"])
            self.assertEqual(res["excluded_repo_cap"], 1)

    def test_final_commit_gate_blocks_merge_and_pure_test_while_rescuing_multicommit_fix(self):
        import subprocess
        from cwci import auditor
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td) / "repo"
            repo.mkdir()
            def git(*a):
                return subprocess.check_output(["git", "-C", str(repo), *a], text=True).strip()
            git("init", "-b", "main")
            git("config", "user.email", "t@example.com")
            git("config", "user.name", "Tester")
            (repo / "src").mkdir()
            (repo / "tests").mkdir()
            (repo / "src" / "a.py").write_text("x = 1\n" * 25)
            (repo / "src" / "b.py").write_text("y = 2\n" * 25)
            (repo / "tests" / "test_ab.py").write_text("def test_ok(): assert True\n")
            git("add", ".")
            git("commit", "-m", "base wrong")
            wrong = git("rev-parse", "HEAD")

            # Case B (Illusion B): Single-commit pure test edit -> REJECTED
            (repo / "tests" / "test_ab.py").write_text("def test_ok(): assert 1 == 1\n")
            git("add", ".")
            git("commit", "-m", "fix test assertion")
            pure_test_right = git("rev-parse", "HEAD")
            self.assertFalse(auditor.final_commit_touches_non_test_source(repo / ".git", wrong, pure_test_right))

            # Case C (Real multi-commit bug fix): Commit 1 fixes 2 core files (50L), Commit 2 polishes 6 lines -> ACCEPTED
            git("reset", "--hard", wrong)
            (repo / "src" / "a.py").write_text("x = 10\n" * 30)
            (repo / "src" / "b.py").write_text("y = 20\n" * 30)
            git("add", ".")
            git("commit", "-m", "fix core logic across a and b")
            (repo / "README.md").write_text("updated notes\n")
            git("add", ".")
            git("commit", "-m", "polish notes after core fix")
            multi_right = git("rev-parse", "HEAD")
            self.assertTrue(auditor.final_commit_touches_non_test_source(repo / ".git", wrong, multi_right))

            # Case A (Illusion A): Merge commit -> REJECTED
            git("checkout", "-b", "other", wrong)
            (repo / "src" / "c.py").write_text("z = 3\n" * 30)
            git("add", ".")
            git("commit", "-m", "upstream main change")
            git("checkout", "main")
            git("merge", "--no-ff", "other", "-m", "Merge branch 'other' into main")
            merge_right = git("rev-parse", "HEAD")
            self.assertFalse(auditor.final_commit_touches_non_test_source(repo / ".git", wrong, merge_right))


if __name__ == "__main__":
    import unittest
    unittest.main()
