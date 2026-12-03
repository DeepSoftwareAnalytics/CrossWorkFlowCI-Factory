import json
import subprocess
import tempfile
import unittest
from pathlib import Path

from harbor_dependencies import inventory
from workflow_environment import preflight_script, warm_script
from workflow_plan import plan_workflow


class DependencyInputsTest(unittest.TestCase):
    def test_two_trees_find_nested_modules_and_distinct_lock_versions(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            def git(*args):
                return subprocess.check_output(["git", "-C", tmp, *args]).decode().strip()
            git("init", "-q")
            (root/"nested").mkdir()
            (root/"nested/go.mod").write_text("module example.test/demo\n")
            lock = root/"package-lock.json"
            lock.write_text(json.dumps({"packages":{"node_modules/canvas":{"version":"1"}}}))
            git("add", ".")
            fault = git("write-tree")
            lock.write_text(json.dumps({"packages":{"node_modules/canvas":{"version":"2"}}}))
            git("add", ".")
            right = git("write-tree")
            f, s = inventory(root,fault), inventory(root,right)
            self.assertNotEqual(f["files"]["package-lock.json"],s["files"]["package-lock.json"])
            self.assertIn("nested/go.mod", f["files"])
            self.assertIn("canvas", s["native"])
            warm = warm_script([dict(tools={"go":"1.24.4","node":"24"},steps=[])], f)
            self.assertIn("cd -- nested",warm)
            self.assertIn("go mod download",warm)
            self.assertIn("npm_package_config_node_gyp_nodedir",warm)
            self.assertIn("npm_config_fetch_retries=5",warm)

    def test_preflight_deduplicates_same_job_install_and_preserves_directory(self):
        plan = plan_workflow("ci.yml", """jobs:
  tests:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v5
      - uses: actions/setup-node@v4
        with: {node-version: 24}
      - run: npm ci
        working-directory: frontend
""")
        script, enabled = preflight_script(plan+plan)
        self.assertTrue(enabled)
        self.assertEqual(script.count("-c 'npm ci'"),1)
        self.assertIn("cd -- frontend",script)
