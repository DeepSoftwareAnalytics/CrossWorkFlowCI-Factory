import tempfile
from pathlib import Path
import unittest
from dependency_review import review
from workflow_plan import plan_workflow, Unsupported, expand, only_external_actions
from workflow_environment import verifier


WORKFLOW = """on: pull_request
jobs:
  check:
    strategy:
      matrix: {runtime: ['3.12', '3.11']}
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with: {python-version: '${{ matrix.runtime }}'}
      - name: Check
        run: python -m unittest discover -s arbitrary_tests
"""


class GeneralWorkflowTest(unittest.TestCase):
    def test_arbitrary_matrix_and_extra_step_survive(self):
        def plan(s): return plan_workflow("ci.yml",s)
        jobs=plan(WORKFLOW)
        self.assertEqual(jobs,plan(WORKFLOW.replace("'3.12', '3.11'","'3.11', '3.12'")))
        extra="      - name: New regression\n        working-directory: lib\n        run: python another_check.py\n"
        code=verifier(plan(WORKFLOW+extra))
        self.assertEqual(code.count("python another_check.py"),2)
        self.assertEqual(code.count("cd -- lib"),2)
        self.assertEqual(len(jobs),2)

    def test_untranslated_check_blocks(self):
        with self.assertRaisesRegex(Unsupported,"unrecognized|unsupported action"):
            plan_workflow("ci.yml",WORKFLOW+"      - uses: acme/custom-regression@v1\n")

    def test_matrix_include_and_exclude(self):
        matrix=dict(os=["linux","windows"],runtime=["old","new"],
                    exclude=[dict(os="windows",runtime="old")],include=[dict(os="linux",flag="1")])
        self.assertEqual(len(expand(matrix)),3)
        self.assertEqual(sum(v.get("flag")=="1" for v in expand(matrix)),2)

    def test_proof_requires_anchored_contract_and_preserved_assertion(self):
        diff="""diff --git a/core/Delegate.ts b/core/Delegate.ts
@@ -0,0 +1,3 @@
+  resolveQuota(arg: string): number {
+    return this.store.resolveQuota(arg);
+  }
diff --git a/ui/widget.ts b/ui/widget.ts
@@ -0,0 +1,1 @@
+const available = controller.resolveQuota(name);
diff --git a/tests/quota.test.ts b/tests/quota.test.ts
@@ -0,0 +1,2 @@
+const remaining = delegate.resolveQuota('member');
+expect(remaining).toEqual(10);
"""
        msg="Delegate.ts error TS2345. Property 'resolveQuota' is missing in type 'Delegate'."
        self.assertTrue(review(diff,msg))
        self.assertIsNone(review(diff,msg.replace('Delegate.ts','Unrelated.ts')))
        self.assertIsNone(review(diff.replace('expect(remaining).toEqual(10);','// ignored'),msg))


class HistoricalInputsTest(unittest.TestCase):
    def test_checkout_options_and_version_from_commit(self):
        text = """jobs:
  test:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v5
        with: {submodules: false}
      - uses: actions/setup-go@v6
        with: {go-version-file: tools/go.mod}
      - run: go test ./...
"""
        def read(name):
            self.assertEqual(name, "tools/go.mod")
            return b"module fixture\ngo 1.23.0\ntoolchain go1.23.4\n"
        job, = plan_workflow("ci.yml", text, read)
        self.assertEqual(job["tools"], {"go":"1.23.4"})
        self.assertEqual(job["steps"][-1]["name"], "Run go test ./...")
        with self.assertRaisesRegex(Unsupported,"checkout needs"):
            plan_workflow("ci.yml",text.replace("submodules: false","submodules: true"),read)

    def test_external_only_workflow_never_discards_a_mixed_check(self):
        steps = [{"uses":"actions/deploy-pages@v4"}]
        workflow = {"jobs":{"publish":{"steps":steps}}}
        self.assertTrue(only_external_actions(workflow))
        steps.append({"run":"npm test"})
        self.assertFalse(only_external_actions(workflow))

class CleanWorkingTreeTest(unittest.TestCase):
    def test_snapshot_is_based_on_evaluated_tree_and_tracks_ignored_artifacts(self):
        import subprocess
        from workflow_environment import initialize_git_snapshot
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            manifest = work.parent / (work.name + ".tracked")
            self.addCleanup(manifest.unlink, missing_ok=True)
            manifest.write_bytes(b".gitignore\0impl.py\0generated.txt\0deleted.txt\0")
            (work / ".gitignore").write_text("generated.txt\n")
            (work / "impl.py").write_text("fixed implementation\n")
            (work / "generated.txt").write_text("expected\n")
            (work / "new-source.py").write_text("part of the repair\n")
            script = "\n".join(["set -eu", 'tracked_paths="$1"', *initialize_git_snapshot()])
            subprocess.run(["bash", "-c", script, "verifier", str(manifest)], cwd=work, check=True)
            status = ["git", "status", "--porcelain"]
            self.assertEqual(subprocess.check_output(status, cwd=work), b"")
            (work / "generated.txt").write_text("stale\n")
            self.assertIn(b"M generated.txt", subprocess.check_output(status, cwd=work))

    def test_history_queries_stay_unsupported(self):
        from workflow_plan import uses_git_snapshot
        self.assertTrue(uses_git_snapshot('if [ -n "$(git status --porcelain)" ]; then\n git --no-pager diff\nfi'))
        for cmd in ("git diff origin/main", "git log", "git diff --quiet && git describe"):
            with self.assertRaises(Unsupported):
                uses_git_snapshot(cmd)

    def test_matrix_choice(self):
        from workflow_plan import resolve
        expr = "${{ matrix.go-version == '' && 'go.mod' || '' }}"
        self.assertEqual(resolve(expr, {"go-version":""}), "go.mod")
        self.assertEqual(resolve(expr, {"go-version":"stable"}), "")
        with self.assertRaises(Unsupported):
            resolve(expr, {})

    def test_optional_terminal_upload_keeps_the_test_and_mandatory_upload_blocks(self):
        upload = "      - uses: codecov/codecov-action@v5\n"
        plan = plan_workflow("ci.yml", WORKFLOW + upload)
        self.assertTrue(all(j["steps"][-1]["kind"] == "excluded" for j in plan))
        self.assertIn("unittest discover", verifier(plan))
        with self.assertRaises(Unsupported):
            plan_workflow("ci.yml", WORKFLOW + upload + "        with: {fail_ci_if_error: true}\n")
