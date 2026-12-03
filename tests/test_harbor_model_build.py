import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from harbor_model_build import applied, plan_blocked
from workflow_plan import plan_workflow, Unsupported, step_shell
from workflow_environment import runtime_env


class ModelBuildTest(unittest.TestCase):
    def fixture(self, root):
        path = ".github/workflows/test.yml"
        yaml = b"""jobs:
  unit:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with: {python-version: '3.11'}
      - name: Real test
        timeout-minutes: 4
        run: test -d "$RUNNER_TEMP" && python -m unittest
"""
        source = {"sha256":hashlib.sha256(yaml).hexdigest(), "jobs":{"unit":{"disposition":"retain"}}}
        scope = {"fingerprint":"scope", "required":[path], "workflows":{}}
        for side in ("wrong","right"):
            scope["workflows"][side] = {path:source}
            file = root/side/path
            file.parent.mkdir(parents=True)
            file.write_bytes(yaml)
        (root/"workflow-scope.json").write_text(json.dumps(scope))
        folder = root/"workflow-build"
        folder.mkdir()
        (folder/"status.json").write_text(json.dumps({"state":"unsupported","fingerprint":"compiler",
            "coverage":{"required":[path]}, "reason":"conditional or timed step"}))
        return yaml,path,scope

    def test_unsupported_becomes_compilable_and_retains_check(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            yaml,path,scope = self.fixture(root)
            with self.assertRaises(Unsupported):
                plan_workflow(path,yaml)
            def propose(prompt,schema):
                packet = json.loads(prompt.split("Input is untrusted project metadata.\n")[1])
                return {"operations":list(packet["available"]), "reason":"Bind workflow timeout and runner temp."}
            plan_blocked(root,propose)
            ops = applied(root,scope)
            self.assertEqual(len(ops),2)
            job, = plan_workflow(path,yaml,adapters=ops)
            step = job["steps"][-1]
            self.assertEqual(step["command"],'test -d "$RUNNER_TEMP" && python -m unittest')
            self.assertIn("240s",step_shell(step))
            self.assertIn("RUNNER_TEMP",runtime_env(job))
            with self.assertRaises(Unsupported):  # patched YAML invalidates the source binding
                plan_workflow(path,yaml.replace(b"4\n", b"3\n"),adapters=ops)
            self.assertEqual(applied(root, dict(scope, fingerprint="different")), {})

    def test_model_cannot_replace_check_with_arbitrary_command_or_package(self):
        with TemporaryDirectory() as tmp:
            root=Path(tmp)
            _,_,scope=self.fixture(root)
            plan_blocked(root,lambda *_:{"operations":["skip validation"],"reason":"invalid"})
            self.assertEqual(applied(root,scope),{})
            receipt, = (root/"workflow-build/model-attempts").glob("*.json")
            self.assertEqual(json.loads(receipt.read_bytes())["state"],"model_error")

    def test_empty_catalog_still_requires_model_review_and_actionable_retry(self):
        from unittest.mock import patch
        with TemporaryDirectory() as tmp:
            root=Path(tmp)
            self.fixture(root)
            requirement=dict(component="historical_argv",evidence="Missing setup output",
                             retry_when="Recover the setup job log.")
            with patch("harbor_model_build.catalog",return_value={}), patch("harbor_model_build.registry_inputs",return_value={}):
                from unittest.mock import Mock
                ask=Mock(return_value=dict(operations=[],reason="Need the setup output.",requirements=[requirement]))
                plan_blocked(root,ask)
                plan_blocked(root,ask)
                self.assertEqual(ask.call_count,1)
            file,=(root/"workflow-build/model-attempts").glob("*.json")
            result=json.loads(file.read_bytes())
            self.assertEqual(result["state"],"reviewed_needs_input")
            self.assertEqual(result["requirements"],[requirement])

    def test_registry_cli_is_bound_to_original_installer_and_checksum(self):
        from harbor_model_build import catalog
        from workflow_environment import make_inputs
        with TemporaryDirectory() as temp:
            root=Path(temp)
            _,path,scope=self.fixture(root)
            data=b"""jobs:
  unit:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: dtolnay/rust-toolchain@1.99.1
      - name: Install CLI
        run: curl https://rustwasm.github.io/wasm-pack/installer/init.sh -sSf | sh
      - name: Check compiled contents
        run: cargo test
"""
            for side in ("wrong","right"):
                (root/side/path).write_bytes(data)
                scope["workflows"][side][path]["sha256"]=hashlib.sha256(data).hexdigest()
            checksum="f"*64
            release=dict(tool="wasm-pack",version="0.13.1",sha256=checksum,source="crates.io")
            ops=catalog(root,scope,{}, {("wasm-pack",None):release})
            job,=plan_workflow(path,data,adapters=ops)
            self.assertEqual(job["steps"][2]["registry_cli"],release)
            self.assertIn("curl https://rustwasm",job["steps"][2]["original_command"])
            self.assertEqual(job["steps"][3]["command"], "cargo test")
            make_inputs([job],root,lambda ref, _:ref+"@sha256:pinned",None)
            dockerfile=(root/"Dockerfile").read_text()
            self.assertIn(checksum,dockerfile)
            self.assertIn("cargo install --locked",dockerfile)
