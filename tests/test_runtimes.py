# === [test_harbor_dependency_inputs.py] ===
import json
import subprocess
import tempfile
import unittest
from pathlib import Path

from cwci.runtimes import inventory
from cwci.compiler import preflight_script, warm_script
from cwci.compiler import plan_workflow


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


# === [test_harbor_ecosystems.py] ===
import gzip
import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from cwci.runtimes import dependency_commands, preflight_commands, tool_pins
from cwci.compiler import plan_workflow, Unsupported
from cwci.compiler import make_inputs, preflight_script, verifier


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
        self.assertIn("examples && (pnpm fetch --frozen-lockfile", commands)
        self.assertIn("pnpm install --frozen-lockfile --ignore-scripts", commands)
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


# === [test_harbor_php.py] ===
import unittest
from cwci.compiler import Unsupported, plan_workflow
from cwci.compiler import verifier, preflight_script


YAML = """jobs:
  db:
    runs-on: ubuntu-latest
    services:
      database:
        image: mysql:5.7
        ports: [33407:3306]
        env: {MYSQL_DATABASE: inventory, MYSQL_ALLOW_EMPTY_PASSWORD: yes}
        options: --health-cmd="mysqladmin ping" --health-interval=10s --health-timeout=5s --health-retries=3
    strategy:
      matrix: {version: ['8.2', '8.5']}
    steps:
      - uses: shivammathur/setup-php@v2
        with: {php-version: '${{ matrix.version }}', coverage: none, ini-values: memory_limit=1G}
      - uses: actions/checkout@v5
      - run: composer install --no-interaction --prefer-dist
      - name: Application tests
        env:
          PORT: ${{ job.services.database.ports[3306] }}
        run: vendor/bin/phpunit
"""


class PhpAdapterTests(unittest.TestCase):
    def test_mysql_matrix_keeps_exact_steps_and_port(self):
        plan = plan_workflow("app.yml",YAML)
        self.assertEqual([j["tools"]["php"] for j in plan], ["8.2","8.5"])
        self.assertTrue(all(j["steps"][-1]["env"]["PORT"]=="33407" for j in plan))
        self.assertTrue(all(j["php_ini"] == "memory_limit=1G" for j in plan))
        self.assertEqual(verifier(plan).count("vendor/bin/phpunit"),2)
        pinned = plan_workflow("app.yml", YAML, pins={"php-8.5":"8.5.12"})
        self.assertEqual(pinned[1]["tools"]["php"], "8.5.12")
        self.assertTrue(preflight_script(plan)[1])
        self.assertIn("COMPOSER_DISABLE_NETWORK=1",preflight_script(plan)[0])

    def test_unknown_service_and_validation_caches_fail_closed(self):
        with self.assertRaises(Unsupported):
            plan_workflow("app.yml",YAML.replace("mysql:5.7","mariadb:11"))
        cache = "      - uses: actions/cache@v4\n        with: {path: ./generated-contract, key: blob}\n"
        with self.assertRaises(Unsupported):
            plan_workflow("app.yml",YAML + cache)
        with self.assertRaises(Unsupported):
            plan_workflow("app.yml",YAML.replace("mysqladmin ping","mysql -e custom_health_assertion"))


# === [test_harbor_services.py] ===
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from cwci import runtimes as services
from cwci.compiler import preflight_script, verifier
from cwci.compiler import Unsupported, plan_workflow


WORKFLOW = """jobs:
  verify:
    runs-on: ubuntu-24.04
    services:
      db:
        image: pgvector/pgvector:pg16
        env: {POSTGRES_USER: suite, POSTGRES_PASSWORD: fixture, POSTGRES_DB: test}
        ports: ['5432:5432']
        options: --health-cmd pg_isready --health-interval 10s --health-timeout 5s --health-retries 5
      cache:
        image: redis:7-alpine
        ports: ['6379:6379']
        options: --health-cmd="redis-cli ping" --health-interval=10s --health-timeout=5s --health-retries=5
    env: {DB_PORT: "${{ job.services.db.ports[5432] }}"}
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with: {python-version: '3.12'}
      - name: Integration
        run: python -m unittest
"""


class ServiceTests(unittest.TestCase):
    def test_plan_keeps_checks_and_both_services(self):
        jobs = plan_workflow("test.yml", WORKFLOW)
        self.assertEqual([s["kind"] for s in jobs[0]["services"]], ["postgres", "redis"])
        step = jobs[0]["steps"][-1]
        self.assertEqual((step["name"], step["command"], step["env"]["DB_PORT"]),
                         ("Integration", "python -m unittest", "5432"))
        self.assertEqual(jobs[0]["services"][1]["image"], "redis:7-alpine")
        for script in (services.RUNNER, verifier(jobs), preflight_script(jobs)[0]):
            subprocess.run(["bash", "-n"], input=script, text=True, check=True)
        self.assertTrue(preflight_script(jobs)[1])
        self.assertEqual(verifier(jobs).count("service_start "), 2)

    def test_unsupported_input_never_drops_service(self):
        for before, after in (("pgvector/pgvector:pg16", "org/custom:tag"),
                              ("fixture", "'${{ secrets.DATABASE_PASSWORD }}'"),
                              ("5432:5432", "12456:5432"),
                              ("pg_isready", "pg_isready && echo ok"),
                              ("--health-interval 10s", "--network host"),
                              ("--health-retries 5", "--health-retries xyz"),
                              ("image: redis:7-alpine", "image: redis:7-alpine\n        volumes: [/data]")):
            with self.subTest(after=after), self.assertRaises(Unsupported):
                plan_workflow("test.yml", WORKFLOW.replace(before, after))

    def test_requires_digest_and_preserves_original_entrypoint_and_volume(self):
        pg = plan_workflow("test.yml", WORKFLOW)[0]["services"][0]
        cfg = dict(Entrypoint=["docker-entrypoint.sh"], Cmd=["postgres"], Env=["PG_MAJOR=16", "LANG=en_US.utf8"],
                   Volumes={"/var/lib/postgresql/data": {}}, User="")
        digest = "pgvector/pgvector@sha256:"+"d"*64
        with tempfile.TemporaryDirectory() as folder, patch.object(services, "image_config", return_value=cfg):
            context = Path(folder)
            with self.assertRaises(Unsupported):
                services.service_image_layers([{"services":[pg]}], context, lambda *_: "latest", None)
            layers, copies, pins = services.service_image_layers([{"services":[pg]}], context, lambda *_: digest, None)
            self.assertIn(digest, layers[0])
            self.assertEqual(pins[pg["image"]], digest)
            self.assertIn("COPY --from=service0 / ", copies[0])
            env = (context / "service-0.env").read_text()
            self.assertIn("guest_command=(docker-entrypoint.sh postgres)", env)
            self.assertIn("guest_volume=/var/lib/postgresql/data", env)
            cfg["Cmd"] = ["custom"]
            with self.assertRaises(Unsupported):
                services.service_image_layers([{"services":[pg]}], context, lambda *_: digest, None)

    def test_multiline_install_does_not_confuse_git_package_and_git_command(self):
        from cwci.runtimes import runner_setup
        from cwci.compiler import uses_git_snapshot
        command = "sudo apt-get install -y " + chr(92) + "\n git " + chr(92) + "\n libicu-dev"
        normalized, packages, _ = runner_setup(command)
        self.assertEqual(packages, {"git", "libicu-dev"})
        self.assertFalse(uses_git_snapshot(normalized))
        with self.assertRaises(Unsupported):
            uses_git_snapshot(normalized + "\ngit rev-parse HEAD")

    def test_mysql_health_probe_arguments_and_env(self):
        service = services.service_plan({"database":dict(image="mysql:8.0", ports=["3306:3306"],
            env=dict(MYSQL_ROOT_PASSWORD="test", MYSQL_DATABASE="suite"),
            options='--health-cmd="mysqladmin ping -h 127.0.0.1 -uroot -ptest" --health-retries=12')})[0]
        self.assertEqual(service["health"]["command"], ["mysqladmin","ping","-h","127.0.0.1","-uroot","-ptest"])
        self.assertEqual(service["health"]["retries"], 12)


# === [test_harbor_model_build.py] ===
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from cwci.runtimes import applied, plan_blocked
from cwci.compiler import plan_workflow, Unsupported, step_shell
from cwci.compiler import runtime_env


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
        from cwci.runtimes import step_ops
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            yaml,path,scope = self.fixture(root)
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
            # Mutated step YAML invalidates the source-bound adapter ops
            mutated_step = {"name": "Real test", "timeout-minutes": 3, "run": 'test -d "$RUNNER_TEMP" && python -m unittest'}
            self.assertEqual(step_ops(ops, path, "unit", 2, mutated_step), {})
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
            with patch("cwci.runtimes.catalog",return_value={}), patch("cwci.runtimes.registry_inputs",return_value={}):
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
        from cwci.runtimes import catalog
        from cwci.compiler import make_inputs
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



    def test_service_plan_accepts_bare_or_omitted_ports_and_typed_env(self):
        from cwci.runtimes import service_plan
        plans = service_plan({
            "db": {"image": "mariadb:11", "env": {"MYSQL_ALLOW_EMPTY_PASSWORD": True, "MYSQL_DATABASE": "ci"}},
            "cache": {"image": "valkey/valkey:8", "ports": [6379]},
            "broker": {"image": "apache/kafka:3.8", "ports": ["9092:9092"], "env": {"KAFKA_NODE_ID": 1}},
        })
        by_name = {p["name"]: p for p in plans}
        self.assertEqual(by_name["db"]["env"]["MYSQL_ALLOW_EMPTY_PASSWORD"], "true")
        self.assertEqual(by_name["cache"]["port"], 6379)
        self.assertEqual(by_name["broker"]["env"]["KAFKA_NODE_ID"], "1")


if __name__ == "__main__":
    import unittest
    unittest.main()
