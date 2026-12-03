from copy import deepcopy
import unittest

import yaml
from workflow_environment import runtime_env, warm_commands
from workflow_plan import Unsupported, download_cache, plan_workflow, slack_report
from workflow_scope import job_exclusion, job_inventory, selected_source, verify_translation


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
        from workflow_scope import docker_publication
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
        from workflow_environment import verifier
        from workflow_scope import auxiliary_exclusion_reason, target_unrunnable_reason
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
        from workflow_environment import make_inputs, verifier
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
