import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import harbor_services as services
from workflow_environment import preflight_script, verifier
from workflow_plan import Unsupported, plan_workflow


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
                services.image_layers([{"services":[pg]}], context, lambda *_: "latest", None)
            layers, copies, pins = services.image_layers([{"services":[pg]}], context, lambda *_: digest, None)
            self.assertIn(digest, layers[0])
            self.assertEqual(pins[pg["image"]], digest)
            self.assertIn("COPY --from=service0 / ", copies[0])
            env = (context / "service-0.env").read_text()
            self.assertIn("guest_command=(docker-entrypoint.sh postgres)", env)
            self.assertIn("guest_volume=/var/lib/postgresql/data", env)
            cfg["Cmd"] = ["custom"]
            with self.assertRaises(Unsupported):
                services.image_layers([{"services":[pg]}], context, lambda *_: digest, None)

    def test_multiline_install_does_not_confuse_git_package_and_git_command(self):
        from harbor_linux import runner_setup
        from workflow_plan import uses_git_snapshot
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
