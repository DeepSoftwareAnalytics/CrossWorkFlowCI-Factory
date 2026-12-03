from copy import deepcopy
from pathlib import Path
import unittest

from workflow_plan import plan_workflow
from workflow_scope import (cached_context, digest, docker_publication, job_exclusion, job_inventory,
                           ref_exclusion, selected_source, verify_translation)
from workflow_yaml import load_workflow


WORKFLOW = """on: pull_request
jobs:
  tests:
    runs-on: ${{ matrix.os }}
    strategy:
      matrix: {os: [ubuntu-24.04, windows-2022]}
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with: {python-version: '3.11'}
      - name: Run tests
        run: python -m unittest
  audit:
    runs-on: ubuntu-latest
    continue-on-error: true
    steps:
      - run: python advisory.py
"""


def inventory(source=WORKFLOW, historical=()):
    return job_inventory(load_workflow(source), set(historical), [], [], lambda path: None)


class WorkflowScopeTest(unittest.TestCase):
    def test_excludes_non_linux_optional_but_guards_historical_failures(self):
        info = inventory()
        self.assertEqual(info["audit"]["disposition"],"exclude")
        self.assertEqual([v["disposition"] for v in info["tests"]["matrix"]],["retain","exclude"])
        self.assertEqual(inventory(historical=["audit"])["audit"]["disposition"],"retain")
        self.assertEqual(inventory(historical=["tests (windows-2022)"])["tests"]["matrix"][1]["disposition"],"retain")
        self.assertEqual(inventory(historical=["unknown rename"])["audit"]["disposition"],"retain")

    def test_compile_and_independently_reject_dropped_or_reordered_check(self):
        info = inventory()
        plan = plan_workflow("ci.yml",selected_source(WORKFLOW,info))
        self.assertEqual(len(plan),1)
        scope = {"required":["ci.yml"],"workflows":{"right":{"ci.yml":{"jobs":info}}}}
        verify_translation(scope,plan,"right")
        with self.assertRaisesRegex(ValueError,"matrix row missing"):
            verify_translation(scope,[],"right")
        altered = deepcopy(plan)
        altered[0]["steps"][2] = {"name":"Run tests","kind":"excluded","reason":"model suggested"}
        with self.assertRaisesRegex(ValueError,"omitted required"):
            verify_translation(scope,altered,"right")
        altered = deepcopy(plan)
        altered[0]["steps"][2]["command"] = "true"
        with self.assertRaisesRegex(ValueError,"command was rewritten"):
            verify_translation(scope,altered,"right")

    def test_ref_filters_retain_uncertain_or_matching_branch(self):
        event = dict(event="pull_request",head_branch="feature/ci",base_branches=["main"])
        self.assertTrue(ref_exclusion({"on":{"push":{"tags":["v*"]}}},[event]))
        self.assertTrue(ref_exclusion({"on":{"push":{"branches":["main"]}}},[event]))
        self.assertIsNone(ref_exclusion({"on":{"push":{"branches":["feature/**"]}}},[event]))
        self.assertIsNone(ref_exclusion({"on":{"pull_request":{"branches":["main"]}}},[event]))
        self.assertIsNone(ref_exclusion({"on":{"push":{"branches":["main"]}}},[None]))

    def test_publishing_classification_checks_dockerfile_and_composer_hooks(self):
        files={"Dockerfile":b"FROM php\nCOPY . /app\nRUN composer install --no-dev\n",
               "composer.json":b'{"scripts":{}}'}
        job={"steps":[{"uses":"actions/checkout@v7"},{"uses":"docker/build-push-action@v7","with":{"push":"true"}}]}
        push=[{"event":"push"}]
        changed=["tests/test.php"]
        self.assertIsNotNone(docker_publication(job,push,changed,files.get))
        self.assertIsNone(docker_publication(job,[{"event":"pull_request"}],changed,files.get))
        self.assertIsNone(docker_publication(job,push,["Dockerfile"],files.get))
        files["composer.json"]=b'{"scripts":{"post-install-cmd":["phpunit"]}}'
        self.assertIsNone(docker_publication(job,push,changed,files.get))
        files["Dockerfile"]+=b"RUN vendor/bin/phpunit\n"
        files["composer.json"]=b"{}"
        self.assertIsNone(docker_publication(job,push,changed,files.get))

    def test_mixed_job_and_unknown_external_or_local_action_stays(self):
        for step in ({"run":"npm test"},{"uses":"example/custom-program-check@v1"}):
            job={"steps":[{"uses":"actions/deploy-pages@v4"},step]}
            self.assertIsNone(job_exclusion(job,[],[],lambda name:None))

    def test_cached_run_must_match_both_sha_and_repository(self):
        import tempfile,json
        with tempfile.TemporaryDirectory() as tmp:
            cache=Path(tmp)
            candidate=dict(repository="org/project",wrong="f")
            wf=dict(workflow=".github/workflows/ci.yml",wrong_run="https://github.com/org/project/actions/runs/100")
            row=dict(id=100,head_sha="f",path=wf["workflow"],repository={"full_name":"org/project"},
                     event="push",head_branch="main")
            path=cache/(digest(b"repos/org/project/actions/runs/100")+".json")
            path.write_text(json.dumps(row))
            self.assertEqual(cached_context(cache,candidate,wf,"wrong")["run_id"],"100")
            for changes in ({"head_sha":"s"},{"repository":{"full_name":"other/repo"}}):
                path.write_text(json.dumps({**row,**changes}))
                self.assertIsNone(cached_context(cache,candidate,wf,"wrong"))
