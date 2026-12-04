# === [test_harbor_auto_review.py] ===
import tempfile
from pathlib import Path
import unittest
from cwci.core import review
from cwci.compiler import plan_workflow, Unsupported, expand, only_external_actions
from cwci.compiler import verifier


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
        from cwci.compiler import initialize_git_snapshot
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
        from cwci.compiler import uses_git_snapshot
        self.assertTrue(uses_git_snapshot('if [ -n "$(git status --porcelain)" ]; then\n git --no-pager diff\nfi'))
        for cmd in ("git diff origin/main", "git log", "git diff --quiet && git describe"):
            with self.assertRaises(Unsupported):
                uses_git_snapshot(cmd)

    def test_matrix_choice(self):
        from cwci.compiler import resolve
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


# === [test_workflow_scope.py] ===
from copy import deepcopy
from pathlib import Path
import unittest

from cwci.compiler import plan_workflow
from cwci.compiler import (cached_context, digest, docker_publication, job_exclusion, job_inventory,
                           ref_exclusion, selected_source, verify_translation)
from cwci.core import load_workflow


_SCOPE_WORKFLOW = """on: pull_request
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


def inventory(source=_SCOPE_WORKFLOW, historical=()):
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
        plan = plan_workflow("ci.yml",selected_source(_SCOPE_WORKFLOW,info))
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


# === [test_workflow_auxiliary.py] ===
from copy import deepcopy
import unittest

import yaml
from cwci.compiler import runtime_env, warm_commands
from cwci.compiler import Unsupported, download_cache, plan_workflow, slack_report
from cwci.compiler import job_exclusion, job_inventory, selected_source, verify_translation


SLACK = '''if [ -z "$SLACK_WEBHOOK" ]; then echo "SLACK_WEBHOOK not set, skipping"; exit 0; fi
PAYLOAD=$(jq -n --arg text "New PR #${PR_NUM} by *${PR_AUTHOR}*" '{text: $text}')
curl -sf -X POST "$SLACK_WEBHOOK" -H "Content-Type: application/json" -d "$PAYLOAD"'''
NOTICE = dict(name="Notify Slack",run=SLACK,env={"SLACK_WEBHOOK":"${{ secrets.SLACK_WEBHOOK }}"})
CACHE = {"name":"Cache downloads","uses":"actions/cache@v5","with":{"path":"~/.npm","key":"locked"}}
SETUP = [{"uses":"actions/checkout@v4"},{"uses":"actions/setup-node@v5","with":{"node-version":"22"}}]


def as_workflow(steps):
    job={"runs-on":"ubuntu-latest","steps":steps}
    return {"on":"pull_request","jobs":{"check":job}}, job


class AuxiliaryConversionTest(unittest.TestCase):
    def test_slack_standalone_and_mixed(self):
        wf, job=as_workflow([NOTICE])
        self.assertTrue(slack_report(wf,job,NOTICE))
        self.assertIn("Slack",job_exclusion(job,[],[],lambda name:None,wf))
        for extra in ('\npytest', '\nfalse', ' ; touch output'):
            self.assertFalse(slack_report(wf,job,dict(NOTICE,run=SLACK+extra)))
        unsafe=SLACK.replace("New PR","$(python check.py) New PR")
        self.assertFalse(slack_report(wf,job,dict(NOTICE,run=unsafe)))
        wf, job=as_workflow(SETUP+[{"run":"npm test"},NOTICE])
        self.assertIsNone(job_exclusion(job,[],[],lambda name:None,wf))
        plan=plan_workflow("ci",yaml.safe_dump(wf))
        self.assertEqual(plan[0]["steps"][-2]["command"],"npm test")
        info=job_inventory(wf,set(),[],[],lambda name:None)
        verify_translation({"required":["ci"],"workflows":{"wrong":{"ci":{"jobs":info}}}},plan,"wrong")
        protected=job_inventory(wf,{"check"},[],[],lambda name:None)
        with self.assertRaisesRegex(ValueError,"protected"):
            verify_translation({"required":["ci"],"workflows":{"wrong":{"ci":{"jobs":protected}}}},plan,"wrong")

    def test_codeql_local_analysis_requires_disjoint_inputs(self):
        actions = [{"uses":"actions/checkout@v7"},
                   {"uses":"github/codeql-action/init@v4","with":{"languages":"javascript"}},
                   {"uses":"github/codeql-action/autobuild@v4"},{"uses":"github/codeql-action/analyze@v4"}]
        wf,job=as_workflow(actions)
        job["permissions"]={"security-events":"write"}
        changed=["app/Http/Controllers/ViewAssetsController.php","phpstan-baseline.neon"]
        read=lambda name:b"<?php class ViewAssetsController {}"
        self.assertIn("JavaScript-only",job_exclusion(job,[],changed,read))
        self.assertIsNone(job_exclusion(job,[],changed,lambda name:b"<?php ?> <script>"))
        for path in ["ui/app.js","resources/views/layout.blade.php",".github/codeql.yml"]:
            self.assertIsNone(job_exclusion(job,[],changed+[path],read))
        self.assertEqual(job_inventory(wf,{"check"},[],changed,read)["check"]["disposition"],"retain")
        job["steps"][1]["with"]["queries"]="./checks"
        self.assertIsNone(job_exclusion(job,[],changed,read))

    def test_cache_keeps_output_controls_and_artifact_inputs(self):
        cache=dict(CACHE,id="packages")
        wf,job=as_workflow(SETUP+[cache,{"run":"npm ci"},{"run":"npm test"}])
        self.assertTrue(download_cache(wf,job,2))
        plan=plan_workflow("ci",yaml.safe_dump(wf))
        self.assertEqual([s.get("command") for s in plan[0]["steps"][-2:]],["npm ci","npm test"])
        for consumer in ("steps.packages.outputs.cache-hit","steps['packages'].outputs","toJSON(steps)"):
            other=deepcopy(wf)
            other["jobs"]["check"]["steps"][-1]["if"]=consumer
            self.assertFalse(download_cache(other,other["jobs"]["check"],2))
        for opts in ({"path":"dist", "key":"k"}, {"path":"~/.npm","key":"k","fail-on-cache-miss":"true"}):
            other=deepcopy(wf)
            other["jobs"]["check"]["steps"][2]["with"]=opts
            self.assertFalse(download_cache(other,other["jobs"]["check"],2))
        del job["steps"][3]
        self.assertFalse(download_cache(wf,job,2))

    def test_scope_guard_preserves_real_pr_build(self):
        wf,job=as_workflow([{"run":"git fetch --tags", "if":"github.event_name == 'schedule'"},
                            {"uses":"docker/build-push-action@v7","with":{"push":"false"}}])
        job["if"]="github.repository == 'org/repo'"
        ctx=[dict(event="pull_request",workflow="ci")]
        info=job_inventory(wf,set(),ctx,[],lambda name:None,repository="Org/Repo",path="ci")
        raw=selected_source(yaml.safe_dump(wf),info)
        self.assertTrue(info["check"]["repository_condition"]["value"])
        self.assertFalse(info["check"]["steps"][0]["event_condition"]["value"])
        self.assertIn(b"docker/build-push-action",raw)
        with self.assertRaisesRegex(Unsupported,"docker/build-push-action"):
            plan_workflow("ci",raw)
        other=job_inventory(wf,{"check"},ctx,[],lambda name:None,repository="other/fork")
        self.assertEqual(other["check"]["disposition"],"retain")
        self.assertIn(b"github.repository",selected_source(yaml.safe_dump(wf),other))

    def test_java_download_cache_requires_pinned_maven_tool(self):
        cache=deepcopy(CACHE);cache["with"]["path"]="~/.m2/repository"
        wf,_=as_workflow([SETUP[0],{"uses":"actions/setup-java@v5","with":{"java-version":"21"}},
                           cache,{"name":"Build","run":"mvn -B install --file pom.xml"}])
        source=yaml.safe_dump(wf)
        with self.assertRaisesRegex(Unsupported,"historical Maven"):
            plan_workflow("ci",source)
        job=plan_workflow("ci",source,pins={"maven":"3.9.9"})[0]
        self.assertEqual(job["steps"][-1]["command"],"mvn -B install --file pom.xml")
        self.assertIn("/opt/maven-3.9.9/bin",runtime_env(job))
        self.assertIn("dependency:go-offline",warm_commands(job["steps"][-1])[0])

    def test_static_env_expressions_and_venv_cache_and_pr_docker_publication(self):
        from cwci.compiler import docker_publication
        wf = {
            "on": "pull_request",
            "env": {"GO_VERSION": "1.24"},
            "jobs": {
                "check": {
                    "runs-on": "ubuntu-latest",
                    "steps": [
                        {"uses": "actions/checkout@v5", "with": {"fetch-depth": "0"}},
                        {"uses": "actions/setup-go@v6", "with": {"go-version": "${{ env.GO_VERSION }}"}},
                        {"uses": "actions/setup-python@v5", "with": {"python-version": "3.12.x"}},
                        {"uses": "actions/cache@v4", "with": {"path": "svc/.venv", "key": "venv-1"}},
                        {"run": "python -m venv .venv && .venv/bin/pip install -r requirements.txt"},
                        {"run": "go test ./..."},
                    ],
                }
            },
        }
        job, = plan_workflow("ci.yml", yaml.safe_dump(wf))
        self.assertEqual(job["tools"], {"go": "1.24", "python": "3.12"})
        self.assertEqual(job["steps"][3]["kind"], "excluded")
        files = {"Dockerfile": b"FROM php\nCOPY . /app\nRUN composer install --no-dev\n", "composer.json": b'{"scripts":{}}'}
        pub_job = {"steps": [{"uses": "actions/checkout@v7"},
                             {"uses": "docker/build-push-action@v7", "with": {"push": "${{ github.event_name != 'pull_request' }}"}}]}
        self.assertIsNotNone(docker_publication(pub_job, [{"event": "pull_request"}], ["app/Models/User.php", "phpstan-baseline.neon"], files.get))

    def test_github_env_sync_and_non_linux_filter_and_auxiliary_exclusion(self):
        import subprocess
        from cwci.compiler import verifier
        from cwci.compiler import auxiliary_exclusion_reason, target_unrunnable_reason
        wf = {
            "on": "pull_request",
            "jobs": {
                "build": {
                    "runs-on": "ubuntu-latest",
                    "steps": [
                        {"uses": "actions/checkout@v4"},
                        {"uses": "actions/setup-node@v5", "with": {"node-version": "22.x"}},
                        {"run": 'echo "CLI_BIN=$PWD/dist/cli.js" >> $GITHUB_ENV'},
                        {"run": 'test -n "$CLI_BIN" && node --version', "needs_check": None},
                    ],
                },
                "e2e": {
                    "needs": ["build"],
                    "runs-on": "ubuntu-latest",
                    "steps": [
                        {"uses": "actions/checkout@v4"},
                        {"uses": "actions/setup-node@v5", "with": {"node-version": "22"}},
                        {"run": "npm test"},
                    ],
                },
            },
        }
        del wf["jobs"]["build"]["steps"][3]["needs_check"]
        plans = plan_workflow("ci.yml", yaml.safe_dump(wf))
        self.assertEqual(len(plans), 2)
        script = verifier(plans)
        subprocess.run(["bash", "-n"], input=script, text=True, check=True)
        self.assertIn("_sync_gh_env", script)
        self.assertIn("harbor-cgroup-cpus.cjs", script)
        self.assertIsNotNone(target_unrunnable_reason({"jobs": {"gpu": {"runs-on": "ubuntu-latest", "container": "nvidia/cuda:12.2"}}}, {"gpu"}))
        self.assertIsNotNone(target_unrunnable_reason({"jobs": {"mac": {"runs-on": "macos-latest", "steps": []}}}, {"mac"}))
        self.assertIsNotNone(auxiliary_exclusion_reason(".github/workflows/publish-docker.yml", {"on": "push", "jobs": {}}))
        self.assertIsNotNone(auxiliary_exclusion_reason(".github/workflows/scan.yml", {
            "on": "pull_request",
            "jobs": {"s": {"steps": [{"uses": "jpr5/sentinel@v1"}]}},
        }))

    def test_extended_adapters_nvmrc_apt_cache_pnpm_cpp_and_rust(self):
        import tempfile
        from pathlib import Path
        from cwci.compiler import make_inputs, verifier
        files = {
            ".nvmrc": b"v20.18.0\n",
            "Cargo.toml": b'[package]\nname = "demo"\nrust-version = "1.85"\n',
        }
        wf = {
            "on": "pull_request",
            "env": {"NODE_FALLBACK": 22},
            "jobs": {
                "cpp": {
                    "runs-on": "ubuntu-24.04",
                    "steps": [
                        {"uses": "actions/checkout@v4"},
                        {"run": "sudo apt-get update && sudo apt-get install -y cmake g++"},
                        {"run": "cmake --version"},
                        {"uses": "actions/upload-artifact@v4", "if": "always()", "with": {"name": "logs", "path": "build/"}},
                    ],
                },
                "web": {
                    "runs-on": "ubuntu-latest",
                    "steps": [
                        {"uses": "actions/checkout@v4"},
                        {"uses": "awalsh128/cache-apt-pkgs-action@master", "with": {"packages": "ghostscript", "version": "1.0"}},
                        {"uses": "actions/setup-node@v5", "with": {"node-version-file": ".nvmrc", "registry-url": "https://registry.npmjs.org"}},
                        {"run": "npm test"},
                    ],
                },
                "pnpm_only": {
                    "runs-on": "ubuntu-latest",
                    "steps": [
                        {"uses": "actions/checkout@v4"},
                        {"uses": "pnpm/action-setup@v4", "with": {"version": "10.18.2"}},
                        {"uses": "dtolnay/rust-toolchain@stable"},
                        {"uses": "Swatinem/rust-cache@v2", "with": {"cache-on-failure": "true"}},
                        {"run": "pnpm test && cargo test"},
                    ],
                },
            },
        }
        plans = plan_workflow("ci.yml", yaml.safe_dump(wf), files.__getitem__)
        by_job = {p["job"]: p for p in plans}
        self.assertEqual(by_job["cpp"]["tools"], {"system": "bookworm"})
        self.assertIn("cmake", by_job["cpp"]["system_packages"])
        self.assertEqual(by_job["web"]["tools"], {"node": "20.18.0"})
        self.assertIn("ghostscript", by_job["web"]["system_packages"])
        self.assertEqual(by_job["pnpm_only"]["tools"], {"node": "20.18.0", "rust": "1.85.0"})
        with tempfile.TemporaryDirectory() as tmp:
            pins = make_inputs([by_job["cpp"]], Path(tmp), lambda ref, _log: ref + "@sha256:" + "a" * 64, None)
            self.assertIn("debian:bookworm", pins)
        script = verifier(plans)
        self.assertIn("cpu.cfs_quota_us", script)


# === [test_harbor_image_queue.py] ===
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from cwci import packager as worker
from cwci.compiler import required_workflows


class ImageQueueTest(unittest.TestCase):
    def test_build_and_reuse_identical_receipt(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); wf=".github/workflows/test.yml"
            row=dict(repository="example/previously-unseen",wrong="f",right="s",workflows={wf:str(root/"source.json")})
            worker.save(root/"source.json", {"workflows":[]})
            worker.save(root/"source-status.json",dict(pair=worker.pair_key(row),state="sources_ready",
                        workflows=[wf],trees=dict(wrong="x",right="y")))
            for side in ("wrong","right"):
                p=root/side/wf;p.parent.mkdir(parents=True);p.write_text(WORKFLOW)
            builds=[]
            def execute(args,**kwargs):
                if args[:2]==["docker","build"]:
                    builds.append(args)
                    Path(args[args.index("--iidfile")+1]).write_text("sha256:fixture")
            with patch.object(worker.runtimes,"inventory",return_value={"files":{}, "native":[]}),patch.object(worker,"job_expectations",return_value={}),patch.object(worker,"directory",return_value=root),patch.object(worker,"base",return_value="python@sha256:pinned"),patch.object(worker.subprocess,"check_output",return_value=b"file.py\0"),patch.object(worker.subprocess,"run",side_effect=execute):
                worker.build(row);worker.build(row)
            self.assertEqual(len(builds),1)
            self.assertEqual(json.loads((root/"workflow-build/status.json").read_text())["state"],"image_ready")
            self.assertEqual(len(json.loads((root/"workflow-build/workflow-plan.json").read_text())),2)

    def test_keeps_other_applicable_workflows(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            for side in ("wrong","right"):
                d=root/side/".github/workflows";d.mkdir(parents=True)
                (d/"regression.yml").write_text("on: [push]\n")
                (d/"docs.yml").write_text("on: {push: {paths: ['docs/**']}}\n")
            paths,excluded=required_workflows(root,{"workflows":["fault.yml"]},["core/units.py"])
            self.assertIn(".github/workflows/regression.yml",paths)
            self.assertNotIn(".github/workflows/docs.yml",paths)
            self.assertTrue(excluded)

    def test_scope_review_protects_faults_changed_files_and_new_workflow_versions(self):
        import hashlib
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = ".github/workflows/gate.yml"
            original = b"on: push\njobs: {}\n"
            for side in ("wrong", "right"):
                file = root/side/path
                file.parent.mkdir(parents=True)
                file.write_bytes(original)
            digest = hashlib.sha256(original).hexdigest()
            review = {path: dict(category="repository_metadata", reason="Checks PR milestone",
                                  wrong_sha256=digest, right_sha256=digest)}
            def required(observed=(), changed=()):
                return required_workflows(root, {"workflows":observed}, changed, review)[0]
            self.assertNotIn(path, required())
            self.assertIn(path, required([path]))
            self.assertIn(path, required(changed=[path]))
            (root/"right"/path).write_bytes(original + b"# new version\n")
            self.assertIn(path, required())

    def test_multi_os_target_retains_linux_and_rejects_gpu_only_or_windows_only(self):
        from cwci.compiler import target_unrunnable_reason
        mixed = {
            "on": "pull_request",
            "jobs": {
                "interpreter": {"runs-on": "ubuntu-latest", "steps": [{"run": "pytest"}]},
                "windows": {"runs-on": "windows-2025", "steps": [{"run": "pytest"}]},
            },
        }
        self.assertIsNone(target_unrunnable_reason(mixed, {"interpreter", "windows"}))
        win_only = {
            "on": "pull_request",
            "jobs": {
                "windows": {"runs-on": "windows-2025", "steps": [{"run": "pytest"}]},
            },
        }
        self.assertIn("windows-2025", target_unrunnable_reason(win_only, {"windows"}))
        gpu_only = {
            "on": "pull_request",
            "jobs": {
                "cuda": {"runs-on": "ubuntu-latest", "container": "nvidia/cuda:12.4", "steps": [{"run": "pytest"}]},
            },
        }
        self.assertIn("custom or GPU container", target_unrunnable_reason(gpu_only, {"cuda"}))

    def test_cache_apt_pkgs_refresh_and_modern_download_caches(self):
        apt_wf = {
            "on": "pull_request",
            "jobs": {
                "tests": {
                    "runs-on": "ubuntu-latest",
                    "steps": [
                        {"uses": "actions/checkout@v4"},
                        {"name": "Install ghostscript", "uses": "awalsh128/cache-apt-pkgs-action@master",
                         "with": {"packages": "ghostscript", "version": "1.0", "refresh": True}},
                        {"uses": "shivammathur/setup-php@v2", "with": {"php-version": "8.4", "coverage": "none"}},
                        {"run": "composer test"},
                    ],
                }
            },
        }
        plan = plan_workflow(".github/workflows/snapshots.yml", yaml.safe_dump(apt_wf), pins={"php-8.4": "8.4.1"})
        self.assertIn("ghostscript", plan[0]["system_packages"])

        uv_wf, uv_job = as_workflow([
            {"uses": "actions/checkout@v4"},
            {"uses": "actions/cache@v4", "with": {"path": "~/.cache/uv\n", "key": "uv-k", "save-always": True}},
            {"uses": "mozilla-actions/sccache-action@v0.0.6"},
            {"run": "cd sub && uv sync --locked && uv run pytest"},
        ])
        self.assertTrue(download_cache(uv_wf, uv_job, 1))
        self.assertTrue(download_cache(uv_wf, uv_job, 2))

    def test_eol_matrix_pruning_local_reusable_gradle_and_npm_warm_fallback(self):
        from cwci.compiler import auxiliary_exclusion_reason
        # 1. EOL non-target PHP 5.6 pruned while target PHP 8.5 retained
        php_wf = {
            "on": "pull_request",
            "jobs": {
                "tests": {
                    "runs-on": "ubuntu-latest",
                    "strategy": {"matrix": {"php": ["5.6", "7.3", "8.5"]}},
                    "steps": [{"uses": "actions/checkout@v4"}, {"run": "composer test"}],
                }
            },
        }
        inv = job_inventory(php_wf, {"tests (8.5)"}, [], [], lambda _: None)
        mat = {m["values"]["php"]: m["disposition"] for m in inv["tests"]["matrix"]}
        self.assertEqual(mat, {"5.6": "exclude", "7.3": "exclude", "8.5": "retain"})

        # 2. Local reusable workflow expansion + gradle/actions/setup-gradle
        caller = {
            "on": "pull_request",
            "jobs": {
                "ci": {
                    "uses": "./.github/workflows/reusable-java.yml",
                    "with": {"java_ver": "21"},
                }
            },
        }
        callee = {
            "on": {"workflow_call": {"inputs": {"java_ver": {"type": "string", "default": "17"}}}},
            "jobs": {
                "build": {
                    "runs-on": "ubuntu-latest",
                    "steps": [
                        {"uses": "actions/checkout@v4"},
                        {"uses": "actions/setup-java@v4", "with": {"java-version": "${{ inputs.java_ver }}"}},
                        {"uses": "gradle/actions/setup-gradle@v4"},
                        {"run": "./gradlew test"},
                    ],
                }
            },
        }
        files = {".github/workflows/reusable-java.yml": yaml.safe_dump(callee).encode()}
        plan = plan_workflow(".github/workflows/ci.yml", yaml.safe_dump(caller), read_file=lambda p: files[p])
        self.assertEqual(len(plan), 1)
        self.assertEqual(plan[0]["job"], "ci__build")
        self.assertEqual(plan[0]["tools"]["java"], "21")

        # 3. govulncheck auxiliary exclusion + subdir npm install fallback
        from cwci.compiler import warm_script
        self.assertIsNotNone(auxiliary_exclusion_reason(".github/workflows/govulncheck.yml", {"on": "pull_request", "jobs": {}}))
        warm = warm_script(
            [{"tools": {"node": "22"}, "ecosystems": {}, "steps": []}],
            {"files": {"frontend/package-lock.json": "a", "frontend/package.json": "b", "plugins/app/package.json": "c"}},
        )
        self.assertIn("npm install --ignore-scripts --no-audit --no-fund", warm)
        self.assertIn("plugins/app", warm)

    def test_common_rust_retry_cargo_disk_and_report_actions(self):
        rust_wf = {
            "on": "pull_request",
            "jobs": {
                "build": {
                    "runs-on": "ubuntu-latest",
                    "steps": [
                        {"uses": "jlumbroso/free-disk-space@main"},
                        {"uses": "actions/checkout@v4"},
                        {"uses": "hecrj/setup-rust-action@v1", "with": {"rust-version": "1.85"}},
                        {"uses": "actions/cache@v4", "with": {"path": "~/.cache/sccache", "key": "k"}},
                        {"uses": "nick-fields/retry@v3", "with": {"max_attempts": 3, "command": "cargo check"}},
                        {"uses": "actions-rs/cargo@v1", "with": {"command": "test", "args": "--workspace"}},
                        {"uses": "dorny/test-reporter@v1", "with": {"name": "Tests", "path": "report.xml"}},
                    ],
                }
            },
        }
        plan = plan_workflow(".github/workflows/rust.yml", yaml.safe_dump(rust_wf))
        self.assertEqual(len(plan), 1)
        self.assertEqual(plan[0]["tools"]["rust"], "1.85.0")
        cmds = [s["command"] for s in plan[0]["steps"] if s.get("kind") == "run"]
        self.assertEqual(cmds, ["cargo check", "cargo test --workspace"])

    def test_online_sibling_job_excluded_and_npm_registry_matches_warm_cache(self):
        import os
        from unittest.mock import patch
        # 1. Online-fetching sibling job (like curl antlr.jar) excluded while failing target & offline sibling retained
        wf = {
            "on": "pull_request",
            "jobs": {
                "build": {
                    "name": "Build",
                    "runs-on": "ubuntu-latest",
                    "steps": [
                        {"uses": "actions/checkout@v4"},
                        {"run": "curl -o /tmp/antlr.jar https://www.antlr.org/download/antlr-4.13.2-complete.jar && make compile"},
                    ],
                },
                "security": {
                    "name": "Security Tests",
                    "runs-on": "ubuntu-latest",
                    "steps": [{"uses": "actions/checkout@v4"}, {"run": "go test ./test/security/..."}],
                },
                "race": {
                    "name": "Race Tests",
                    "runs-on": "ubuntu-latest",
                    "steps": [{"uses": "actions/checkout@v4"}, {"run": "go test -race ./..."}],
                },
            },
        }
        inv = job_inventory(wf, {"Race Tests"}, [], [], lambda _: None)
        self.assertEqual(inv["build"]["disposition"], "exclude")
        self.assertEqual(inv["security"]["disposition"], "retain")
        self.assertEqual(inv["race"]["disposition"], "retain")

        # 2. runtime_env exports matching npm_config_registry in cn mirror profile to prevent ENOTCACHED
        with patch.dict(os.environ, {"HARDCI_MIRROR_PROFILE": "cn"}, clear=False):
            env_lines = runtime_env({"tools": {"node": "22"}, "steps": []})
            self.assertIn("npm_config_registry=https://registry.npmmirror.com", env_lines)
        with patch.dict(os.environ, {"HARDCI_MIRROR_PROFILE": "default", "HARDCI_NPM_REGISTRY": ""}, clear=False):
            env_lines = runtime_env({"tools": {"node": "22"}, "steps": []})
            self.assertNotIn("npm_config_registry=", env_lines)



class UnsupportedReductionTest(unittest.TestCase):
    def test_pure_dependency_cache_with_script_consumer_is_excluded(self):
        from cwci.compiler import download_cache
        for path, cmd in (("~/go/pkg/mod", "GORM_DIALECT=sqlite ./tests/tests_all.sh"),
                          ("~/.m2", "./mvnw test -q")):
            job = {"steps": [{"uses": "actions/cache@v4", "with": {"path": path, "key": "k"}},
                             {"name": "Tests", "run": cmd}]}
            self.assertTrue(download_cache({"jobs": {"t": job}}, job, 0), path)
        # A conditional consumer cannot prove the cache is populated.
        job = {"steps": [{"uses": "actions/cache@v4", "with": {"path": "~/go/pkg/mod", "key": "k"}},
                         {"if": "false", "run": "go test ./..."}]}
        self.assertFalse(download_cache({"jobs": {"t": job}}, job, 0))

    def test_git_diff_exit_code_with_pathspec_is_snapshot_safe(self):
        from cwci.compiler import uses_git_snapshot
        self.assertTrue(uses_git_snapshot("npm run build\ngit diff --exit-code -- src/web/assets\n"))
        with self.assertRaises(Unsupported):
            uses_git_snapshot("git log --no-merges -1 --oneline")

    def test_pinned_sha_rust_toolchain_means_stable(self):
        from cwci.runtimes import setup_ecosystem
        step = {"uses": "dtolnay/rust-toolchain@" + "a" * 40}
        name, opts = setup_ecosystem(step, None, {"rust": "1.88.0"}, lambda v: v)
        self.assertEqual((name, opts["version"]), ("rust", "1.88.0"))

    def test_failing_windows_peer_omitted_when_linux_target_failed(self):
        wf = {"on": "pull_request", "jobs": {
            "test": {"runs-on": "ubuntu-latest", "steps": [{"run": "cargo test"}]},
            "windows": {"name": "win", "runs-on": "windows-latest", "steps": [{"run": "cargo test"}]}}}
        inv = job_inventory(wf, {"test", "win"}, [], [], lambda n: None)
        self.assertEqual(inv["test"]["disposition"], "retain")
        self.assertEqual(inv["windows"]["disposition"], "exclude")


class OfflinePruningTest(unittest.TestCase):
    def test_prunes_only_listed_non_target_variant(self):
        from cwci.compiler import apply_offline_pruning
        wf = {"on": "pull_request", "jobs": {
            "php": {"runs-on": "ubuntu-latest", "strategy": {"matrix": {"v": ["8.2", "8.5"]}},
                    "steps": [{"run": "phpunit"}]},
            "maps": {"runs-on": "ubuntu-latest", "steps": [{"run": "npm run gen-maps"}]}}}
        inv = job_inventory(wf, {"php (8.2)"}, [], [], lambda n: None)
        apply_offline_pruning(inv, "ci.yml", [
            {"path": "ci.yml", "job": "php", "matrix": {"v": "8.5"}},
            {"path": "ci.yml", "job": "maps", "matrix": {}},
            {"path": "other.yml", "job": "php", "matrix": {"v": "8.2"}}])
        self.assertEqual([m["disposition"] for m in inv["php"]["matrix"]], ["retain", "exclude"])
        self.assertEqual(inv["php"]["disposition"], "retain")
        self.assertEqual(inv["maps"]["disposition"], "exclude")


class GateJobTest(unittest.TestCase):
    def test_failed_job_drops_pure_change_detection_gate(self):
        from cwci.compiler import required_needs
        wf = {"on": "pull_request", "jobs": {
            "changes": {"runs-on": "ubuntu-latest", "outputs": {"backend": "x"},
                        "steps": [{"uses": "dorny/paths-filter@v3", "id": "f", "with": {"filters": "a"}}]},
            "test": {"runs-on": "ubuntu-latest", "needs": "changes",
                     "if": "${{ needs.changes.outputs.backend == 'true' }}", "steps": [
                         {"uses": "actions/checkout@v4"},
                         {"uses": "actions/setup-go@v5", "with": {"go-version": "~1.22.3"}},
                         {"run": "go test ./..."}]}}}
        self.assertEqual(required_needs(wf["jobs"]["test"], True), set())
        self.assertEqual(required_needs(wf["jobs"]["test"], False), {"changes"})
        inv = job_inventory(wf, {"test"}, [], [], lambda n: None)
        self.assertEqual(inv["test"]["historical_ran_condition"]["expression"], wf["jobs"]["test"]["if"])
        inv["changes"]["disposition"] = "exclude"
        out = selected_source(yaml.safe_dump(wf).encode(), inv)
        plan = plan_workflow("ci.yml", out)
        self.assertEqual([p["job"] for p in plan], ["test"])

    def test_taiki_harden_build_essential_and_aggregator_gate(self):
        from cwci.compiler import download_cache, _is_aggregator_gate_job
        wf = {
            "on": "pull_request",
            "jobs": {
                "backend": {
                    "runs-on": "ubuntu-latest",
                    "steps": [
                        {"uses": "step-security/harden-runner@v2", "with": {"egress-policy": "audit"}},
                        {"uses": "actions/checkout@v4"},
                        {"uses": "dtolnay/rust-toolchain@stable"},
                        {"uses": "actions/cache@v4", "with": {"path": "~/.cargo/registry\nwindows/target\n", "key": "k"}},
                        {"uses": "taiki-e/install-action@nextest"},
                        {"uses": "taiki-e/install-action@v2", "with": {"tool": "cargo-deny"}},
                        {"run": "make && cargo nextest run"},
                    ],
                },
                "ci-gate": {
                    "name": "CI gate",
                    "runs-on": "ubuntu-latest",
                    "needs": ["backend"],
                    "if": "always()",
                    "steps": [{"run": "echo ${{ join(needs.*.result, ' ') }}"}],
                },
            },
        }
        self.assertTrue(_is_aggregator_gate_job("ci-gate", wf["jobs"]["ci-gate"]))
        self.assertTrue(_is_aggregator_gate_job("tests-pass", {
            "name": "All Tests Passed",
            "needs": ["changes", "tests"],
            "if": "always()",
            "steps": [{"env": {"NEEDS_JSON": "${{ toJson(needs) }}"}, "run": "jq . <<< \"$NEEDS_JSON\""}],
        }))
        self.assertTrue(download_cache(wf, wf["jobs"]["backend"], 3))
        inv = job_inventory(wf, {"backend", "CI gate"}, [], [], lambda n: None)
        self.assertEqual(inv["backend"]["disposition"], "retain")
        self.assertEqual(inv["ci-gate"]["disposition"], "exclude")
        plan = plan_workflow("ci.yml", selected_source(yaml.safe_dump(wf).encode(), inv))
        self.assertEqual(len(plan), 1)
        self.assertEqual(plan[0]["taiki_installs"], ["cargo-deny", "cargo-nextest"])
        self.assertIn("build-essential", plan[0]["system_packages"])

    def test_local_composite_action_and_github_workspace_preserve_step_order(self):
        from cwci.core import step_shell
        wf = {
            "on": "pull_request",
            "env": {"CARGO_TARGET_DIR": "${{ github.workspace }}/target"},
            "jobs": {
                "test": {
                    "runs-on": "ubuntu-latest",
                    "steps": [
                        {"uses": "actions/checkout@v4"},
                        {"name": "Setup Go", "uses": "./.github/actions/go-setup", "with": {"cache": "true"}},
                        {"name": "Run tests", "run": "go test ./... && ls ${{ github.workspace }}"},
                    ],
                }
            },
        }
        files = {
            ".github/actions/go-setup/action.yml": b"""
name: go-setup
inputs:
  cache:
    default: 'false'
runs:
  using: composite
  steps:
    - uses: jlumbroso/free-disk-space@v1
    - uses: actions/setup-go@v5
      with:
        go-version: '1.22.5'
    - if: ${{ inputs.cache == 'true' }}
      uses: actions/cache@v4
      with:
        path: ~/go/pkg/mod
        key: k
""",
        }
        inv = job_inventory(wf, {"test"}, [], [], lambda n: files.get(n))
        plan = plan_workflow("ci.yml", selected_source(yaml.safe_dump(wf).encode(), inv), lambda n: files[n])
        verify_translation({"required": ["ci.yml"], "workflows": {"right": {"ci.yml": {"jobs": inv}}}}, plan, "right")
        self.assertEqual(plan[0]["tools"]["go"], "1.22.5")
        self.assertEqual(len(plan[0]["steps"]), 3)
        run_step = plan[0]["steps"][2]
        self.assertIn("GITHUB_WORKSPACE", run_step["runner_context"])
        self.assertIn('export CARGO_TARGET_DIR="$GITHUB_WORKSPACE"/target', step_shell(run_step))

    def test_p0_compiler_fixes_rust_cache_env_lint_paths_filter_multi_gocache_and_repo_workdir(self):
        from unittest.mock import patch
        from cwci import runtimes

        # 1. Lowercase swatinem/rust-cache + dorny/paths-filter gate job + env-expanded golangci-lint version
        wf = {
            "on": "pull_request",
            "env": {"GOLANGCI_LINT_VERSION": "v1.64.5"},
            "jobs": {
                "changes": {
                    "runs-on": "ubuntu-latest",
                    "outputs": {"backend": "${{ steps.f.outputs.backend }}"},
                    "steps": [
                        {"uses": "actions/checkout@v4"},
                        {"id": "f", "uses": "dorny/paths-filter@v3", "with": {"filters": "backend:\n  - 'src/**'"}},
                    ],
                },
                "backend": {
                    "needs": "changes",
                    "if": "needs.changes.outputs.backend == 'true'",
                    "runs-on": "ubuntu-latest",
                    "steps": [
                        {"uses": "actions/checkout@v4"},
                        {"uses": "actions/setup-go@v5", "with": {"go-version": "1.24.0"}},
                        {"uses": "dtolnay/rust-toolchain@stable"},
                        {"uses": "swatinem/rust-cache@v2", "with": {"cache-directories": "target"}},
                        {"uses": "golangci/golangci-lint-action@v6", "with": {"version": "${{ env.GOLANGCI_LINT_VERSION }}"}},
                        {"run": "go test ./..."},
                    ],
                },
            },
        }
        inv = job_inventory(wf, {"backend"}, [], [], lambda _: None)
        self.assertEqual(inv["changes"]["disposition"], "exclude")
        self.assertEqual(inv["backend"]["disposition"], "retain")
        plan = plan_workflow("ci.yml", selected_source(yaml.safe_dump(wf).encode(), inv))
        self.assertEqual(len(plan), 1)
        self.assertEqual(plan[0]["steps"][4]["lint_ref"], "v1.64.5")

        # 2. Multi-Go version-scoped GOCACHE + repo-named verifier workdir + npm install -g warming
        multi_go_wf = {
            "on": "pull_request",
            "jobs": {
                "test": {
                    "runs-on": "ubuntu-latest",
                    "strategy": {"matrix": {"go": ["1.24.0", "1.25.0"]}},
                    "steps": [
                        {"uses": "actions/checkout@v4"},
                        {"uses": "actions/setup-go@v5", "with": {"go-version": "${{ matrix.go }}"}},
                        {"run": "go test ./..."},
                    ],
                }
            },
        }
        mplan = plan_workflow("go.yml", yaml.safe_dump(multi_go_wf))
        v = verifier(mplan, repository="go-gorm/gorm")
        self.assertIn('work="$work_root/gorm"', v)
        self.assertIn("export GOCACHE=/opt/go-build-cache/1.24.0", v)
        self.assertIn("export GOCACHE=/opt/go-build-cache/1.25.0", v)
        self.assertIn("GOPROXY=file:///opt/go-mod/cache/download", v)

        # 3. npm install -g warming
        from cwci.compiler import warm_commands
        wcmds = warm_commands({"workdir": ".", "command": "npm install -g npm@11"})
        self.assertTrue(any("npm install -g" in c and "npm@11" in c for c in wcmds))

        # 4. PHP <= 8.0 defaults to bullseye, >= 8.1 defaults to bookworm
        with patch.object(runtimes.subprocess, "check_output", return_value=""):
            self.assertEqual(runtimes.php_image_ref("7.4"), "php:7.4-cli-bullseye")
            self.assertEqual(runtimes.php_image_ref("8.0"), "php:8.0-cli-bullseye")
            self.assertEqual(runtimes.php_image_ref("8.3"), "php:8.3-cli-bookworm")

    def test_runner_temp_coverage_noop_and_protected_job_pr_gate(self):
        from cwci.core import step_shell
        wf = {
            "on": "pull_request",
            "env": {"TMP_CACHE": "${{ runner.temp }}/cache"},
            "jobs": {
                "unit": {
                    "runs-on": "ubuntu-latest",
                    "if": "github.event.pull_request.draft == false && !contains(github.event.pull_request.title, '[skip]')",
                    "steps": [
                        {"uses": "actions/checkout@v4"},
                        {"uses": "actions/setup-python@v5", "with": {"python-version": "3.12"}},
                        {"name": "Run", "run": "mkdir -p ${{ runner.temp }}/out && pytest"},
                        {"uses": "codecov/codecov-action@v4", "if": "always()", "with": {"files": "coverage.xml", "handle_no_reports_found": True}},
                        {"uses": "coverallsapp/github-action@v2"},
                    ],
                }
            },
        }
        inv = job_inventory(wf, {"unit"}, [], [], lambda _: None)
        self.assertEqual(inv["unit"]["disposition"], "retain")
        self.assertIn("historical_ran_condition", inv["unit"])
        plan = plan_workflow("ci.yml", selected_source(yaml.safe_dump(wf).encode(), inv))
        self.assertEqual(len(plan), 1)
        run_step = [s for s in plan[0]["steps"] if s.get("kind") == "run"][0]
        self.assertIn("$RUNNER_TEMP/out", run_step["command"])
        self.assertIn("RUNNER_TEMP", run_step["runner_context"])
        self.assertIn('export TMP_CACHE="$RUNNER_TEMP"/cache', step_shell(run_step))
        excluded_uses = {s.get("uses") for s in plan[0]["steps"] if s.get("kind") == "excluded"}
        self.assertIn("codecov/codecov-action@v4", excluded_uses)
        self.assertIn("coverallsapp/github-action@v2", excluded_uses)

    def test_guardrailed_timeout_diag_cache_checkout_matrix_and_paths_filter_eval(self):
        # 1. Step timeout-minutes, static Linux/macOS if, read-only always()/failure() diagnostics,
        #    cold-cache miss guard, actions/cache/save, checkout current-commit ref, and safe matrix literals.
        wf = {
            "on": "pull_request",
            "jobs": {
                "test": {
                    "runs-on": "ubuntu-latest",
                    "strategy": {"matrix": {"pkg": ["@scope/pkg:v1"], "extra": [""]}},
                    "steps": [
                        {"uses": "actions/checkout@v4", "with": {
                            "ref": "${{ github.event.pull_request.head.sha || github.sha }}",
                            "fetch-depth": 0,
                        }},
                        {"uses": "actions/setup-node@v4", "with": {"node-version": "22"}},
                        {"id": "nm", "uses": "actions/cache@v5", "with": {"path": "node_modules", "key": "nm-k"}},
                        {"name": "Install", "if": "steps.nm.outputs.cache-hit != 'true'", "timeout-minutes": 10, "run": "npm ci"},
                        {"name": "Linux only", "if": "runner.os == 'Linux' && !cancelled()", "run": "echo ${{ matrix.pkg }} ${{ matrix.extra }}"},
                        {"name": "macOS skip", "if": "runner.os == 'macOS'", "run": "brew install foo"},
                        {"name": "Disk diag", "if": "always()", "run": 'df -h / | tail -n 1 && (du -sh target 2>/dev/null || echo "none")'},
                        {"name": "Failure diag", "if": "failure()", "run": "df -h\nsudo du -xh --max-depth=2 / 2>/dev/null | head -n 10 || true"},
                        {"uses": "actions/cache/save@v4", "if": "always()", "with": {"path": "node_modules", "key": "nm-k"}},
                    ],
                }
            },
        }
        plan = plan_workflow("ci.yml", yaml.safe_dump(wf))
        self.assertEqual(len(plan), 1)
        run_steps = [s for s in plan[0]["steps"] if s.get("kind") == "run"]
        self.assertEqual([s["name"] for s in run_steps], ["Install", "Linux only"])
        self.assertEqual(run_steps[0]["timeout_minutes"], 10)
        self.assertIn("timeout --kill-after=10s 600s", verifier(plan))
        self.assertIn("@scope/pkg:v1", run_steps[1]["command"])

        # Negative guardrails:
        # a) non-diagnostic failure() step must still be rejected
        bad_fail = {
            "on": "pull_request",
            "jobs": {"t": {"runs-on": "ubuntu-latest", "steps": [
                {"uses": "actions/checkout@v4"},
                {"uses": "actions/setup-node@v4", "with": {"node-version": "22"}},
                {"name": "Bad fail", "if": "failure()", "run": "npm test"},
            ]}},
        }
        with self.assertRaises(Unsupported):
            plan_workflow("ci.yml", yaml.safe_dump(bad_fail))

        # b) cache-hit == 'true' consumer must still be rejected
        bad_cache_hit = {
            "on": "pull_request",
            "jobs": {"t": {"runs-on": "ubuntu-latest", "steps": [
                {"uses": "actions/checkout@v4"},
                {"uses": "actions/setup-node@v4", "with": {"node-version": "22"}},
                {"id": "nm", "uses": "actions/cache@v5", "with": {"path": "node_modules", "key": "nm-k"}},
                {"name": "Assume hit", "if": "steps.nm.outputs.cache-hit == 'true'", "run": "npm test"},
            ]}},
        }
        with self.assertRaises(Unsupported):
            plan_workflow("ci.yml", yaml.safe_dump(bad_cache_hit))

        # c) checkout ref: main and shell-metacharacter matrix values must still be rejected
        bad_ref = {
            "on": "pull_request",
            "jobs": {"t": {"runs-on": "ubuntu-latest", "steps": [
                {"uses": "actions/checkout@v4", "with": {"ref": "main"}},
                {"uses": "actions/setup-node@v4", "with": {"node-version": "22"}},
                {"run": "npm test"},
            ]}},
        }
        with self.assertRaises(Unsupported):
            plan_workflow("ci.yml", yaml.safe_dump(bad_ref))

        bad_mat = {
            "on": "pull_request",
            "jobs": {"t": {
                "runs-on": "ubuntu-latest",
                "strategy": {"matrix": {"arg": ["ok; rm -rf /"]}},
                "steps": [
                    {"uses": "actions/checkout@v4"},
                    {"uses": "actions/setup-node@v4", "with": {"node-version": "22"}},
                    {"run": "echo ${{ matrix.arg }}"},
                ],
            }},
        }
        with self.assertRaises(Unsupported):
            plan_workflow("ci.yml", yaml.safe_dump(bad_mat))

        # 2. Faithful dorny/paths-filter evaluation: retains matching sibling test, excludes non-matching sibling, drops pure gate
        pf_wf = {
            "on": "pull_request",
            "jobs": {
                "changes": {
                    "runs-on": "ubuntu-latest",
                    "outputs": {
                        "server": "${{ steps.filter.outputs.server }}",
                        "web": "${{ steps.filter.outputs.web }}",
                    },
                    "steps": [
                        {"uses": "actions/checkout@v4"},
                        {"id": "filter", "uses": "dorny/paths-filter@v3", "with": {
                            "filters": "server:\n  - 'server/**'\nweb:\n  - 'web/**'\n",
                        }},
                    ],
                },
                "go-test": {
                    "runs-on": "ubuntu-latest",
                    "needs": "changes",
                    "if": "needs.changes.outputs.server == 'true'",
                    "steps": [
                        {"uses": "actions/checkout@v4"},
                        {"uses": "actions/setup-go@v5", "with": {"go-version": "1.24.0"}},
                        {"run": "go test ./..."},
                    ],
                },
                "go-race": {
                    "runs-on": "ubuntu-latest",
                    "needs": "changes",
                    "if": "needs.changes.outputs.server == 'true'",
                    "steps": [
                        {"uses": "actions/checkout@v4"},
                        {"uses": "actions/setup-go@v5", "with": {"go-version": "1.24.0"}},
                        {"run": "go test -race ./..."},
                    ],
                },
                "web-test": {
                    "runs-on": "ubuntu-latest",
                    "needs": "changes",
                    "if": "needs.changes.outputs.web == 'true'",
                    "steps": [
                        {"uses": "actions/checkout@v4"},
                        {"uses": "actions/setup-node@v4", "with": {"node-version": "22"}},
                        {"run": "npm test"},
                    ],
                },
            },
        }
        inv = job_inventory(pf_wf, {"go-test"}, [{"event": "pull_request"}], ["server/handler.go"], lambda _: None)
        self.assertEqual(inv["changes"]["disposition"], "exclude")
        self.assertEqual(inv["go-test"]["disposition"], "retain")
        self.assertEqual(inv["go-race"]["disposition"], "retain")
        self.assertEqual(inv["web-test"]["disposition"], "exclude")
        pf_plan = plan_workflow("ci.yml", selected_source(yaml.safe_dump(pf_wf).encode(), inv))
        self.assertEqual(sorted(j["job"] for j in pf_plan), ["go-race", "go-test"])

        # 3. Pure event-scope gate job (no checkout, reads GITHUB_EVENT_PATH -> GITHUB_OUTPUT) pruned while sibling test retained
        scope_wf = {
            "on": "pull_request",
            "jobs": {
                "validation_scope": {
                    "runs-on": "ubuntu-latest",
                    "outputs": {"full": "${{ steps.scope.outputs.full }}"},
                    "steps": [{"id": "scope", "run": 'echo "full=true" >> "$GITHUB_OUTPUT" # reads $GITHUB_EVENT_PATH'}],
                },
                "unit": {
                    "runs-on": "ubuntu-latest",
                    "needs": "validation_scope",
                    "if": "needs.validation_scope.outputs.full == 'true'",
                    "steps": [
                        {"uses": "actions/checkout@v4"},
                        {"uses": "actions/setup-python@v5", "with": {"python-version": "3.12"}},
                        {"run": "pytest"},
                    ],
                },
                "lint": {
                    "runs-on": "ubuntu-latest",
                    "needs": "validation_scope",
                    "if": "needs.validation_scope.outputs.full == 'true'",
                    "steps": [
                        {"uses": "actions/checkout@v4"},
                        {"uses": "actions/setup-python@v5", "with": {"python-version": "3.12"}},
                        {"run": "python -m unittest discover"},
                    ],
                },
            },
        }
        sinv = job_inventory(scope_wf, {"unit"}, [{"event": "pull_request"}], ["src/a.py"], lambda _: None)
        self.assertEqual(sinv["validation_scope"]["disposition"], "exclude")
        self.assertEqual(sinv["unit"]["disposition"], "retain")
        self.assertEqual(sinv["lint"]["disposition"], "retain")
        splan = plan_workflow("ci.yml", selected_source(yaml.safe_dump(scope_wf).encode(), sinv))
        self.assertEqual(sorted(j["job"] for j in splan), ["lint", "unit"])

    def test_warm_snapshot_corepack_yarn_pnpm_make_and_uv_python(self):
        from cwci.compiler import warm_script, warm_commands
        # Corepack + Yarn + pnpm + make frontend-install + uv automatic python download in warm
        plan = [
            {
                "tools": {"node": "22"},
                "ecosystems": {"pnpm": {"version": "10.0.0"}},
                "steps": [
                    {"kind": "run", "workdir": ".", "command": "make frontend-install && yarn test"},
                ],
            },
            {
                "tools": {"python": "3.13"},
                "ecosystems": {"uv": {"version": "0.6.0"}},
                "steps": [
                    {"kind": "run", "workdir": ".", "command": "uv sync --locked"},
                ],
            },
        ]
        ws = warm_script(plan, {"files": {"package.json": "a", "yarn.lock": "b", "pnpm-lock.yaml": "c", "uv.lock": "d"}})
        import subprocess
        subprocess.run(["bash", "-n"], input=ws, text=True, check=True)
        self.assertIn("COREPACK_HOME=/opt/eco-cache/corepack", ws)
        self.assertIn("YARN_CACHE_FOLDER=/opt/npm-cache/yarn", ws)
        self.assertIn("YARN_ENABLE_GLOBAL_CACHE=true", ws)
        self.assertIn("YARN_GLOBAL_FOLDER=/opt/npm-cache/yarn", ws)
        self.assertIn("corepack prepare --activate", ws)
        self.assertIn("pnpm install --frozen-lockfile --ignore-scripts", ws)
        self.assertIn("make frontend-install", ws)
        self.assertIn("UV_PYTHON_INSTALL_DIR=/opt/eco-cache/uv-python", ws)
        self.assertIn("export UV_PYTHON_DOWNLOADS=automatic", ws)
        # Runtime env keeps offline UV_PYTHON_DOWNLOADS=never
        renv = runtime_env(plan[1])
        self.assertIn("UV_PYTHON_DOWNLOADS=never", renv)
        self.assertIn("UV_PYTHON_INSTALL_DIR=/opt/eco-cache/uv-python", renv)
        self.assertTrue(any("make frontend-install" in c for c in warm_commands(plan[0]["steps"][0])))
        # Verifier includes dirty runtime artifact cleanup (.db/.sqlite*/.wal/.shm/.pid) and valid bash syntax
        v_script = verifier([
            {
                "job": "unit",
                "name": "unit",
                "path": ".github/workflows/ci.yml",
                "tools": {"node": "22"},
                "steps": [{"kind": "run", "name": "test", "workdir": ".", "command": "yarn test", "shell": "bash", "explicit_shell": False, "env": {}}],
            }
        ], repository="org/demo")
        subprocess.run(["bash", "-n"], input=v_script, text=True, check=True)
        self.assertIn("_cwci_clean_runtime_artifacts", v_script)
        self.assertIn("*.sqlite", v_script)
        self.assertIn("-name node_modules", v_script)


if __name__ == "__main__":
    import unittest
    unittest.main()
