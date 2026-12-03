import gzip
import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from harbor_ecosystems import dependency_commands, preflight_commands, tool_pins
from workflow_plan import plan_workflow, Unsupported
from workflow_environment import make_inputs, preflight_script, verifier


class EcosystemTest(unittest.TestCase):
    def test_pins_ignore_ambiguous_or_tampered_logs(self):
        with tempfile.TemporaryDirectory() as temp:
            jobs = []
            for n in (1, 2):
                raw = f"installed package uv 0.2.{n}, installed using Python 3.11.9\n".encode()
                path = Path(temp)/str(n)
                path.write_bytes(gzip.compress(raw))
                jobs.append(dict(log=str(path), log_sha256=hashlib.sha256(raw).hexdigest()))
            candidate = {"workflows":[{"fault_jobs":jobs}]}
            self.assertNotIn("uv", tool_pins([candidate]))
            jobs[0]["log_sha256"] = "wrong"
            with self.assertRaisesRegex(ValueError,"digest"):
                tool_pins([candidate])

    def test_multi_env_preserves_original_extras_and_activation(self):
        yaml = """jobs:
  test:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - run: pipx install uv
      - uses: actions/setup-python@v5
        with: {python-version: '3.11'}
      - run: |
          uv venv --python "3.11" .venv-cpu
          source .venv-cpu/bin/activate
          uv sync --active --locked --extra "cpu,test"
          uv pip check
      - run: python -m unittest
"""
        job, = plan_workflow("test.yml", yaml, pins={"uv":"0.12.34"})
        with self.assertRaisesRegex(Unsupported,"no exact uv"):
            plan_workflow("test.yml",yaml)
        inputs = {"files":{"uv.lock":"h","examples/a/uv.lock":"h"}, "native":[]}
        warm = "\n".join(dependency_commands(job, inputs))
        self.assertIn("examples/a", warm)
        self.assertIn('source .venv-cpu/bin/activate && uv sync --active --locked --extra "cpu,test"', warm)
        script, check = preflight_script([job])
        self.assertTrue(check)
        self.assertIn('export UV_OFFLINE=1', script)
        self.assertNotIn("python -m unittest", script)
        self.assertIn("python -m unittest", verifier([job]))

    def test_pnpm_rust_images_and_nested_manifests(self):
        yaml = """jobs:
  build:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: pnpm/action-setup@v5
      - uses: actions/setup-node@v5
        with: {node-version: '24'}
      - uses: dtolnay/rust-toolchain@stable
        with: {components: 'clippy, rustfmt', targets: wasm32-unknown-unknown}
      - run: cargo test --locked
      - run: pnpm install --frozen-lockfile
"""
        job, = plan_workflow("ci.yml",yaml, lambda _: json.dumps({"packageManager":"pnpm@11.13.0"}).encode(),
                             pins={"rust":"1.99.1"})
        inputs = {"files":{"crates/a/Cargo.lock":"x", "crates/a/Cargo.toml":"y",
                           "examples/pnpm-lock.yaml":"z"}, "native":[]}
        commands = " ".join(dependency_commands(job, inputs))
        self.assertIn("crates/a && cargo fetch --locked", commands)
        self.assertIn("examples && pnpm fetch --frozen-lockfile", commands)
        with tempfile.TemporaryDirectory() as tmp:
            make_inputs([job], Path(tmp), lambda ref,_:ref+"@sha256:fixture", None, {"wrong":inputs})
            file=(Path(tmp)/"Dockerfile").read_text()
            self.assertIn("rustup target add wasm32-unknown-unknown",file)
            self.assertIn("pnpm@11.13.0",file)
        pre = " ".join(preflight_commands(job))
        self.assertIn("cargo fetch --offline --locked",pre)
        self.assertIn("pnpm install --offline --frozen-lockfile",pre)

    def test_setup_uv_action_supports_python_version_venv_activation_and_pip_install(self):
        with tempfile.TemporaryDirectory() as temp:
            raw = b"Successfully installed uv version 0.13.7\n"
            path = Path(temp) / "uv.log.gz"
            path.write_bytes(gzip.compress(raw))
            pins = tool_pins([{"workflows": [{"fault_jobs": [
                dict(log=str(path), log_sha256=hashlib.sha256(raw).hexdigest())]}]}])
            self.assertEqual(pins["uv"], "0.13.7")
        yaml = """jobs:
  tests:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: astral-sh/setup-uv@v6
        with:
          python-version: '3.12'
          enable-cache: 'true'
          cache-dependency-glob: backend/requirements.txt
          activate-environment: 'true'
      - run: uv pip install -r backend/requirements.txt pytest pytest-xdist
      - run: pytest backend/tests -n auto
"""
        job, = plan_workflow("backend.yml", yaml, pins={"uv": "0.13.7"})
        self.assertEqual(job["tools"]["python"], "3.12")
        self.assertEqual(job["ecosystems"]["uv"]["activate_venv"], ".")
        warm = "\n".join(dependency_commands(job, {"files": {}, "native": []}))
        self.assertIn("uv pip install -r backend/requirements.txt pytest pytest-xdist", warm)
        v = verifier([job])
        self.assertIn("UV_VENV_CLEAR=1", v)
        self.assertIn("PYTEST_XDIST_AUTO_NUM_WORKERS", v)
        self.assertIn('VIRTUAL_ENV="$_uv_venv"', v)
