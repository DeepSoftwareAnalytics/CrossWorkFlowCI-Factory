import unittest
from workflow_plan import Unsupported, plan_workflow
from workflow_environment import verifier, preflight_script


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
