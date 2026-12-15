"""Unit tests for Engine B (cwci/gha_engine, cwci/gha_packager, Separate-Verifier linter & GC)."""
from __future__ import annotations

import json
import os
import subprocess
import tarfile
import tempfile
import unittest
import urllib.request
from pathlib import Path
from unittest.mock import patch

from cwci import gc, gha_packager, linter
from cwci.gha_engine.local_action_server import LocalActionServer
from cwci.gha_engine.normalizer import normalize_repo_workflows
from cwci.gha_engine.runner_engine import EnginePaths, GhaRunResult
from cwci.gha_engine.verifier import TaskVerifySpec, verify_submission


class TestStabilityGates(unittest.TestCase):
    def test_smoke_is_offline_and_repairs_only_missing_ecosystem_once(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "go.mod").touch()
            (root / "Cargo.toml").touch()
            cmd = gha_packager._smoke_command(root, {"go", "rust"}, [td], str(root / "pre-seal.sh"))
            script = root / "pre-seal.sh"
            marker = root / "marker"
            script.write_text(script.read_text().replace("/opt/eco-cache/.cwci_warm_smoke_failed", str(marker)))
            for tool, body in {
                "go": 'echo "go:$1:${http_proxy-unset}:$GOPROXY" >> calls\n'
                      'if [[ $1 == list ]]; then [[ $2 == -deps && -f healed ]]; else touch healed; fi',
                "cargo": 'echo "cargo:$1:$CARGO_NET_OFFLINE" >> calls',
            }.items():
                stub = root / tool
                stub.write_text("#!/bin/bash\n" + body)
                stub.chmod(0o755)
            env = dict(os.environ, PATH=td + ":" + os.environ["PATH"], http_proxy="online", GOPROXY="upstream")
            subprocess.run(cmd, cwd=root, env=env, check=True, capture_output=True)
            calls = (root / "calls").read_text().splitlines()
            self.assertEqual(calls.count("go:list:unset:file:///go/pkg/mod/cache/download"), 2)
            self.assertEqual(calls.count("go:mod:online:upstream"), 1)
            self.assertEqual(calls.count("cargo:metadata:true"), 1)
            self.assertFalse(marker.exists())
            (root / "go").write_text("#!/bin/bash\nexit 1\n")
            for strict in ("1", "0"):
                cmd[2] = strict
                result = subprocess.run(cmd, env=env, capture_output=True, text=True)
                self.assertEqual(result.returncode, int(strict))
                self.assertEqual(marker.read_text(), "go\n")
                self.assertIn("[cwci-warm-smoke] FAILED: go ", result.stdout)
                log = root / "log"
                log.write_text("#19 0.37 " + result.stdout.splitlines()[-1] + "\n")
                self.assertEqual(gha_packager._smoke_failure(log), "warm_offline_smoke_failed: go")

    def test_cargo_smoke_tolerates_missing_or_nonstrict_lock(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "Cargo.toml").touch()
            (root / "Cargo.lock").touch()
            calls = root / "calls"
            cargo = root / "cargo"
            cargo.write_text(
                "#!/bin/bash\n"
                "printf '%s\\n' \"$*\" >> \"$CALLS\"\n"
                'if [[ "$*" == *"--locked"* ]]; then exit 42; fi\n'
            )
            cargo.chmod(0o755)
            cmd = gha_packager._smoke_command(root, {"rust"}, [td], str(root / "pre-seal.sh"))
            env = dict(os.environ, PATH=td + ":" + os.environ["PATH"], CALLS=str(calls))
            subprocess.run(cmd, cwd=root, env=env, check=True, capture_output=True)
            self.assertIn("metadata --offline --locked --format-version=1", calls.read_text())
            self.assertIn("metadata --offline --format-version=1", calls.read_text())

            (root / "Cargo.lock").unlink()
            cargo.write_text("#!/bin/bash\nexit 42\n")
            subprocess.run(cmd, cwd=root, env=env, check=True, capture_output=True)

    def test_pr_only_change_gate_dependency_is_not_required(self):
        import yaml

        workflow = yaml.safe_dump({
            "on": ["push"],
            "jobs": {
                "changes": {
                    "runs-on": "ubuntu-latest",
                    "steps": [{
                        "uses": "actions/github-script@v9",
                        "with": {"script": "return context.payload.pull_request"},
                    }],
                },
                "run_tests": {
                    "needs": "changes",
                    "runs-on": "ubuntu-latest",
                    "steps": [{"run": "pytest"}],
                },
            },
        })
        jobs = {"ci.yml": ["run_tests"]}
        self.assertIsNone(gha_packager._filter_infeasible_optional_siblings(workflow, "org/repo", "ci.yml", jobs, {}))
        self.assertEqual(jobs["ci.yml"], ["run_tests"])

    def test_normalizer_stubs_skipped_change_gate_outputs(self):
        import yaml

        with tempfile.TemporaryDirectory() as td:
            repo = Path(td) / "repo"
            out = Path(td) / "out"
            wf_dir = repo / ".github" / "workflows"
            wf_dir.mkdir(parents=True)
            (wf_dir / "ci.yml").write_text(
                "on: [push]\n"
                "jobs:\n"
                "  changes:\n"
                "    runs-on: ubuntu-latest\n"
                "    steps:\n"
                "      - uses: actions/github-script@v9\n"
                "        with: {script: 'return context.payload.pull_request'}\n"
                "  run_tests:\n"
                "    needs: changes\n"
                "    runs-on: ubuntu-latest\n"
                "    steps:\n"
                "      - if: ${{ needs.changes.outputs.run-tests != 'false' }}\n"
                "        run: pytest\n",
                encoding="utf-8",
            )
            normalize_repo_workflows(
                repo, out, runner_label="ci-runner",
                allowed_workflows=["ci.yml"], allowed_jobs={"ci.yml": ["run_tests"]},
            )
            doc = yaml.safe_load((out / "ci.yml").read_text(encoding="utf-8"))
            self.assertNotIn("changes", doc["jobs"])
            self.assertNotIn("needs", doc["jobs"]["run_tests"])
            self.assertNotIn("needs.changes", (out / "ci.yml").read_text(encoding="utf-8"))

    def test_manifest_probes_and_dockerfile_opt_out(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            for i in range(4):
                pkg = root / str(i) / "a" / "b"
                pkg.mkdir(parents=True)
                (pkg / "package-lock.json").touch()
            (root / "uv.lock").touch()
            (root / ".python-version").write_text("3.12.7\n3.13\n")
            for tool in ("npm", "uv"):
                stub = root / tool
                stub.write_text('#!/bin/bash\necho "$*" >> "$CALLS"\n')
                stub.chmod(0o755)
            cmd = gha_packager._smoke_command(root, ["node", "python"], [td], str(root / "pre-seal.sh"))
            calls = root / "calls"
            subprocess.run(cmd, env=dict(os.environ, PATH=td + ":" + os.environ["PATH"], CALLS=str(calls)), check=True)
            lines = calls.read_text().splitlines()
            self.assertIn("python find -- 3.12.7", lines)
            self.assertIn("python find -- 3.13", lines)
            self.assertEqual(sum("ci --offline --dry-run" in line for line in lines), 3)
            (root / "pnpm-lock.yaml").touch()
            proc = subprocess.run(["/bin/bash", cmd[1], "check", "pnpm", td],
                                  env={"PATH": "/usr/bin:/bin"}, capture_output=True)
            self.assertNotEqual(proc.returncode, 0)
            for enable in ("0", "1"):
                with patch.dict(os.environ, CWCI_PRE_SEAL_OFFLINE_SMOKE=enable):
                    gha_packager.generate_gha_dockerfile(root, {"tools": {"python": "3.12"}}, lambda ref, _: ref, None)
                    warm = (root / "Dockerfile").read_text().split("FROM toolchains AS warm")[1].split("FROM toolchains\n")[0]
                    self.assertEqual("RUN bash /tmp/pre-seal.sh" in warm, enable == "1")

    def test_empty_npm_content_cache_rejects_registry_lock(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            cache = root / "cache"
            cache.mkdir()
            script = root / "pre-seal.sh"
            script.write_text(gha_packager._WARM_SMOKE_SCRIPT.replace("/opt/npm-cache", str(cache)))
            (root / "package-lock.json").write_text('{"packages":{"dep":{"resolved":"https://registry.npmjs.org/a.tgz"}}}')
            npm = root / "npm"
            npm.write_text("#!/bin/sh\nexit 0\n")
            npm.chmod(0o755)
            cmd = ["bash", str(script), "check", "npm", td]
            env = dict(os.environ, PATH=td + ":" + os.environ["PATH"])
            self.assertNotEqual(subprocess.run(cmd, env=env).returncode, 0)
            content = cache / "_cacache/content-v2"
            content.mkdir(parents=True)
            (content / "tarball").touch()
            subprocess.run(cmd, env=env, check=True)
            # An unrelated tarball must not satisfy a pinned registry dependency.
            import base64
            import hashlib
            digest = hashlib.sha512(b"fixture").digest()
            dep = {"version": "1.0.0", "resolved": "https://example.invalid/pkg.tgz",
                   "integrity": "sha512-" + base64.b64encode(digest).decode()}
            (root / "package-lock.json").write_text(json.dumps({"packages": {"node_modules/pkg": dep}}))
            self.assertNotEqual(subprocess.run(cmd, env=env, capture_output=True).returncode, 0)
            key = digest.hex()
            cached = content / "sha512" / key[:2] / key[2:4] / key[4:]
            cached.parent.mkdir(parents=True)
            cached.write_bytes(b"fixture")
            subprocess.run(cmd, env=env, check=True)
            cached.unlink()
            for platform in (["darwin"], "darwin"):
                dep.update(optional=True, os=platform)
                (root / "package-lock.json").write_text(json.dumps({"dependencies": {"pkg": dep}}))
                subprocess.run(cmd, env=env, check=True)

    def test_auxiliary_selection_depends_on_historical_failures_and_needs(self):
        import yaml
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            wf = root / "wrong/ci.yml"
            wf.parent.mkdir()
            jobs = {"unit": {"steps": [{"run": "pytest"}]},
                    "security-scan": {"steps": [{"run": "trivy fs ."}]}}
            for names, needs, expected in [
                (["unit", "security-scan"], [], ["unit"]),
                (["security-scan"], [], ["security-scan"]),
                (["unit", "security-scan"], ["security-scan"], ["security-scan", "unit"]),
            ]:
                jobs["unit"]["needs"] = needs
                wf.write_text(yaml.safe_dump({"jobs": jobs}))
                optional = {}
                candidates = [{"workflows": [{"workflow": "ci.yml", "fault_jobs": [
                    {"name": name, "conclusion": "failure"}]}]} for name in names]
                _, selected, _ = gha_packager.select_target_workflows_and_jobs(
                    root, {}, candidates, {}, include_siblings=False, optional_siblings_out=optional)
                self.assertIsNone(gha_packager._filter_infeasible_optional_siblings(
                    wf.read_text(), "owner/repo", "ci.yml", selected, optional))
                self.assertEqual(selected["ci.yml"], expected)

    def test_retained_hazards_filter_before_build_and_prune_optional_only(self):
        import yaml
        core_job = {"steps": [{"run": "echo docker build\n# docker compose up\npytest"}]}
        for hazard in [
            {"steps": [{"run": cmd}]} for cmd in
            ("docker buildx build .", "docker-compose up", "go test ./testcontainers",
             "bazel build --remote_executor=grpcs://rbe-west", "electron-winstaller",
             "npx playwright install", "pip install sherpa-onnx")
        ] + [{"services": {"search": {"image": "elasticsearch:8"}}},
             {"services": {"db": {"image": "mcr.microsoft.com/mssql/server"}}},
             {"steps": [{"uses": "actions/github-script@v7", "with": {"script": "return context.payload.pull_request"}}]}]:
            with self.subTest(hazard=hazard):
                wf = yaml.safe_dump({"jobs": {"core": core_job, "side": hazard}})
                jobs = {"ci": ["core", "side"]}
                self.assertIsNone(gha_packager._filter_infeasible_optional_siblings(wf, "", "ci", jobs, {"ci": ["side"]}))
                self.assertEqual(jobs["ci"], ["core"])
                self.assertIn("offline_dependency:side:", gha_packager._filter_infeasible_optional_siblings(
                    wf, "", "ci", {"ci": ["side"]}, {}))
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "wrong").mkdir()
            (root / "wrong/ci").write_text(wf)
            row = dict(repository="org/project", wrong="a", right="b", workflows={"ci": "ref"})
            candidates = [{"workflows": [{"workflow": "ci", "fault_jobs": [{"name": "side", "conclusion": "failure"}]}]}]
            out = gha_packager.build_gha_image(row, root, {"trees": {}}, candidates, {}, None, "fp", "v")
            self.assertEqual(out["state"], "filtered_out")
            self.assertTrue(out["gha_prefiltered_v6"])
            self.assertIn("prebuild_offline_infeasible (ci): offline_dependency:side:", out["reason"])

    def test_proxy_cache_pause_recovery_and_disabled_guard(self):
        from cwci import packager
        proxy = "http://unused.example:1234"
        with patch.dict(os.environ, CWCI_GHA_RECORD_PROXY=proxy, CWCI_PROXY_HEALTH_GUARD="1"), \
             patch.dict(packager._proxy_probe_cache, {}, clear=True), \
             patch.object(packager.time, "monotonic") as clock, patch.object(packager.subprocess, "run") as curl:
            fail = subprocess.CompletedProcess([], 28, "000")
            success = subprocess.CompletedProcess([], 0, "403")
            curl.side_effect = [fail, fail, fail, fail, fail, success]
            guard = packager._ProxyDispatchGuard()
            for now, paused, n_calls in [(0, False, 2), (59, False, 2), (60, True, 4),
                                          (89, True, 4), (90, False, 6)]:
                clock.return_value = now
                guard.check()
                self.assertEqual(guard.paused, paused)
                self.assertEqual(curl.call_count, n_calls)
                self.assertEqual(packager._check_record_proxy_health(proxy)[0], now == 90)
                self.assertEqual(curl.call_count, n_calls)
            self.assertEqual(guard.error, "")
            for call in curl.call_args_list:
                args = call.args[0]
                self.assertEqual(args[args.index("--proxy") + 1], proxy)
                self.assertEqual(args[args.index("--noproxy") + 1], "")
            with patch.dict(os.environ, CWCI_PROXY_HEALTH_GUARD="0"):
                self.assertEqual(packager._check_record_proxy_health("http://disabled"), (True, ""))
                self.assertEqual(curl.call_count, 6)


class TestGradleWarm(unittest.TestCase):
    def test_repair_checkout_checks_offline_plugin_resolution(self):
        script = gha_packager._build_warm_script({"tools": ["java"]})
        self.assertIn("bash ./gradlew --offline --no-daemon help || exit 1", script)
        self.assertIn("dependency:resolve-plugins", script)
        self.assertIn("buildEnvironment", script)
        self.assertEqual(subprocess.run(["bash", "-n"], input=script, text=True).returncode, 0)


    def test_test_dependencies_warm_with_project_wrappers(self):
        script = gha_packager._build_warm_script({"tools": ["java"]})
        block = script[script.index("while IFS= read -r _pom"):script.index("for _z3s")]
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "pom.xml").touch()
            for wrapper in ["gradlew", "mvnw"]:
                (root / wrapper).write_text('echo "$*" >> calls\ncase "$*" in *testClasses*|*test-compile*) exit 1;; esac\n')
            subprocess.run(["bash", "-ec", block], cwd=root, env=dict(os.environ, CWCI_IN_RECORD_ONCE="1"), check=True)
            calls = (root / "calls").read_text().splitlines()
            self.assertIn("-B -q test-compile -DskipTests", calls)
            self.assertIn("--no-daemon testClasses", calls)
            self.assertEqual(calls[-1], "--offline --no-daemon help")

    def test_go_scratch_and_live_apt_mirror(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            warm = gha_packager._build_warm_script({"tools": {"go": "1.24"}})
            setup = next(line for line in warm.splitlines() if line.startswith('if [ -n "${GOTMPDIR:-}"'))
            for path, expected in [(root / "space here", "set"), (root / "regular" / "child", "unset")]:
                (root / "regular").touch()
                state = subprocess.check_output(["bash", "-c", setup + '; echo "${GOTMPDIR:+set}"'], text=True,
                                                env=dict(os.environ, GOTMPDIR=str(path))).strip()
                self.assertEqual(state or "unset", expected)
            with patch.object(gha_packager.auditor, "STORE", root), patch.dict(os.environ, CWCI_UBUNTU_MIRROR="http://old.example/ubuntu"):
                self.assertIn("http://old.example/ubuntu", gha_packager._ubuntu_apt_mirror_cmd())
                (root / "ubuntu-mirror").write_text("http://new.example/ubuntu\n")
                with (root / "build.log").open("w") as log:
                    gha_packager.generate_gha_dockerfile(root, {"tools": {"go": "1.24"}, "order": ["go"]}, lambda ref, _: ref, log)
                dockerfile = (root / "Dockerfile").read_text()
                self.assertIn("http://new.example/ubuntu", dockerfile)
                self.assertNotIn("http://old.example/ubuntu", dockerfile)
                self.assertIn("install -d -m 1777 /ci-scratch", dockerfile)
                (root / "ubuntu-mirror").write_text("https://bad.example/ubuntu|command")
                with self.assertRaises(ValueError):
                    gha_packager._ubuntu_apt_mirror_cmd()


class TestOfflineToolSetup(unittest.TestCase):
    def test_guarded_installers_preserve_requested_version_and_chained_checks(self):
        from cwci.gha_engine.normalizer import _normalize_steps

        def run_step(cmd, online=False):
            step = _normalize_steps([{"run": cmd}], "", "", True, set(), [], online_record_mode=online)[0]
            return step["run"]

        rust = "rustup toolchain install stable && touch rust-test"
        go = "curl -sSfL https://raw.githubusercontent.com/golangci/golangci-lint/HEAD/install.sh | sh -s -- -b ./bin v2.1.0 && touch go-test"
        self.assertEqual(run_step(rust, online=True), rust)
        self.assertEqual(run_step(go, online=True), go)
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            env = dict(os.environ, PATH=f"{td}:/usr/bin:/bin")
            def execute(command):
                return subprocess.run(["bash", "-eo", "pipefail", "-c", run_step(command)],
                                      cwd=root, env=env, capture_output=True).returncode

            (root / "rustup").write_text('#!/bin/sh\n[ "$*" = "run stable rustc --version" ]\n')
            (root / "rustup").chmod(0o755)
            self.assertEqual(execute(rust), 0)
            self.assertTrue((root / "rust-test").exists())
            self.assertNotEqual(execute(rust.replace("stable", "nightly").replace("rust-test", "missing")), 0)
            self.assertFalse((root / "missing").exists())
            (root / "golangci-lint").write_text("#!/bin/sh\necho 'golangci-lint has version 2.1.0'\n")
            (root / "golangci-lint").chmod(0o755)
            self.assertEqual(execute(go), 0)
            self.assertTrue((root / "bin/golangci-lint").is_file())
            self.assertTrue((root / "go-test").exists())
            self.assertNotEqual(execute(go.replace("v2.1.0", "v2.2.0").replace("go-test", "missing")), 0)
            self.assertFalse((root / "missing").exists())

    def test_offline_make_installer_uses_repository_pin(self):
        import yaml
        from cwci.gha_engine.normalizer import _make_golangci_pin

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            workflow = root / ".github/workflows/ci.yml"
            workflow.parent.mkdir(parents=True)
            workflow.write_text("on: push\njobs:\n  build:\n    runs-on: ubuntu-latest\n    steps:\n"
                                "      - uses: actions/checkout@v4\n      - run: make test\n")
            make = ("GO_TOOLS_BIN_PATH := $(ROOT_PATH)/.tools/bin\nGOLANGCI_LINT_VERSION := 2.13.2\n"
                    "install-tools:\n\t$(GO_TOOLS_BIN_PATH)/golangci-lint version || "
                    "curl https://golangci-lint.run/install.sh | sh -s -- v$(GOLANGCI_LINT_VERSION)\n")
            (root / "Makefile").write_text(make)
            self.assertEqual(_make_golangci_pin(make), "2.13.2")
            normalize_repo_workflows(root, root / "out", runner_label="ci-runner", action_mirror_mode="passthrough")
            steps = yaml.safe_load((root / "out/ci.yml").read_text())["jobs"]["build"]["steps"]
            restore = next(st["run"] for st in steps if st.get("name") == "Locate preinstalled golangci-lint for Make")
            self.assertIn("version 2.13.2 ", restore)
            self.assertEqual(steps[-1]["run"].strip(), "make test")
            self.assertEqual(subprocess.run(["bash", "-n"], input=restore, text=True).returncode, 0)

    def test_warm_and_final_images_use_pins_and_same_npm_cache(self):
        eco = {"primary": "python", "tools": {"python": "3.12", "node": "22"}, "order": ["python", "node"]}
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            with (root / "build.log").open("w") as log:
                gha_packager.generate_gha_dockerfile(root, eco, lambda ref, log: ref, log)
            dockerfile = (root / "Dockerfile").read_text()
            final = dockerfile.split("FROM toolchains\n")[-1]
            self.assertIn("rm -rf /root/.npm && ln -sfn /opt/npm-cache /root/.npm", final)
            self.assertIn("ln -sf /usr/bin/python3 /usr/local/bin/python", dockerfile)
            warm = (root / "warm-gha.sh").read_text()
            self.assertIn("find . -maxdepth 4 -name package.json", warm)
            select = warm.split("_CWCI_MPVS=", 1)[1].split("; for _mpv", 1)[0]
            (root / ".python-version").write_text("3.12.7\r\n3.13 # runner\n")
            (root / "pyproject.toml").write_text('requires-python = ">=3.11.9"')
            versions = subprocess.check_output(["bash", "-c", 'versions=' + select + '; echo "$versions"'],
                                               cwd=root, text=True).splitlines()
            self.assertEqual(versions, ["3.11.9", "3.12.7", "3.13"])


class TestLocalActionServer(unittest.TestCase):
    def test_exact_major_and_sha_fallback(self):
        with tempfile.TemporaryDirectory() as td:
            tb = Path(td) / "tarballs" / "actions" / "checkout"
            tb.mkdir(parents=True)
            (tb / "v4.tar.gz").write_bytes(b"FAKE_TAR_V4")

            with LocalActionServer(Path(td) / "tarballs") as srv:
                for ref in ("v4", "v4.2.2", "b4ffde65f46336ab88eb53be808477a3936bae11"):
                    with urllib.request.urlopen(f"{srv.base_url}/actions/checkout/archive/{ref}.tar.gz", timeout=5) as r:
                        self.assertEqual(r.status, 200)
                        self.assertEqual(r.read(), b"FAKE_TAR_V4")
                with urllib.request.urlopen(f"{srv.base_url}/api/v1/repos/o/r", timeout=5) as r:
                    self.assertEqual(r.status, 200)
                    self.assertEqual(r.read(), b"{}")


class TestNormalizerR1ToR5(unittest.TestCase):
    def test_normalizer_r1_to_r5_and_local_composite_actions(self):
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td) / "repo"
            (repo / ".github" / "workflows").mkdir(parents=True)
            (repo / ".github" / "actions" / "setup-env").mkdir(parents=True)
            (repo / ".github" / "actions" / "setup-env" / "action.yml").write_text(
                "name: Setup\nruns:\n  using: composite\n  steps:\n    - uses: actions/setup-go@v5\n    - run: echo ok\n      shell: bash\n",
                encoding="utf-8",
            )
            (repo / ".github" / "workflows" / "ci.yml").write_text(
                """name: CI
on: [pull_request]
jobs:
  test:
    runs-on: ${{ matrix.os }}
    strategy:
      matrix:
        os: [ubuntu-latest, macos-latest, windows-latest]
    services:
      postgres:
        image: postgres:16-alpine
        ports:
          - 5432:5432
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-go@v5
      - uses: codecov/codecov-action@v4
      - uses: ./.github/actions/setup-env
      - run: |
          sudo apt-get update
          go test ./...
  release:
    runs-on: ubuntu-latest
    steps:
      - run: echo publish
""",
                encoding="utf-8",
            )
            out_dir = Path(td) / "out"
            rep = normalize_repo_workflows(
                repo,
                out_dir,
                runner_label="ci-runner",
                image_env={"GOPROXY": "file:///custom/go/cache"},
            )
            self.assertEqual(rep["discovered_service_images"], ["postgres:16-alpine"])
            wf_out = (out_dir / "ci.yml").read_text(encoding="utf-8")
            self.assertIn("shell: bash", wf_out)
            self.assertIn("runs-on: ci-runner", wf_out)
            self.assertNotIn("macos-latest", wf_out)
            self.assertNotIn("windows-latest", wf_out)
            self.assertNotIn("release:", wf_out)
            self.assertIn("Service localhost port-bridge", wf_out)
            self.assertNotIn("file:///go/pkg/mod/cache/download", wf_out)
            # Local composite action neutralized setup-go
            local_act = (repo / ".github" / "actions" / "setup-env" / "action.yml").read_text(encoding="utf-8")
            self.assertIn("pre-baked hermetic toolchain", local_act)


class TestVerifierDualOracleAndOfficialTests(unittest.TestCase):
    def _make_git_repo(self, path: Path) -> None:
        path.mkdir(parents=True, exist_ok=True)
        (path / ".github" / "workflows").mkdir(parents=True)
        (path / ".github" / "workflows" / "ci.yml").write_text("name: CI\non: [push]\njobs:\n  t:\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo hi\n")
        (path / "app.py").write_text("def add(a, b):\n    return a - b\n")
        (path / "test_app.py").write_text("from app import add\ndef test_add():\n    assert add(1, 2) == 3\n")
        subprocess.run(["git", "init", "-q"], cwd=path, check=True)
        subprocess.run(["git", "symbolic-ref", "HEAD", "refs/heads/main"], cwd=path, check=True)
        subprocess.run(["git", "add", "-A"], cwd=path, check=True)
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "init"], cwd=path, check=True)

    def test_verifier_catches_tamper_and_test_skip_and_passes_clean(self):
        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            repo = td_p / "base"
            self._make_git_repo(repo)
            ep = EnginePaths.from_env(root=td_p / "rt", shared_work_root=td_p / "work")
            spec = TaskVerifySpec(
                task_id="demo-1",
                repo_slug="org/demo",
                runner_image="demo:latest",
                workflows=["ci.yml"],
                allow_workflow_edits=False,
                always_run_test_probe=True,
                test_execution_probe={"append_files": {"test_app.py": "def test_probe(): assert False"}},
            )
            good_patch = (
                "diff --git a/app.py b/app.py\n"
                "--- a/app.py\n"
                "+++ b/app.py\n"
                "@@ -1,2 +1,2 @@\n"
                " def add(a, b):\n"
                "-    return a - b\n"
                "+    return a + b\n"
            )
            ok_res = GhaRunResult(all_passed=True, exit_code=0, elapsed_sec=1.0, job_outcomes=["[CI / t] Job Completed with Status: Succeeded"])
            fail_res = GhaRunResult(all_passed=False, exit_code=1, elapsed_sec=1.0, job_outcomes=["[CI / t] Job Completed with Status: Failed"])

            # 1. Pure source patch: primary passes -> PASS without running redundant probe (prevents dud-probe false positives)
            with patch("cwci.gha_engine.verifier.run_workflows_airgapped", side_effect=[ok_res]) as m_run:
                v = verify_submission(repo, good_patch, spec, paths=ep)
            self.assertEqual(v["reward"], 1.0)
            self.assertEqual(v["verdict"], "PASS")
            self.assertEqual(m_run.call_count, 1)

            # 2a. Build/config edit + valid probe failing -> PASS
            cfg_patch = (
                "diff --git a/pytest.ini b/pytest.ini\n"
                "new file mode 100644\n"
                "--- /dev/null\n"
                "+++ b/pytest.ini\n"
                "@@ -0,0 +1,2 @@\n"
                "+[pytest]\n"
                "+addopts = -q\n"
            )
            with patch("cwci.gha_engine.verifier.run_workflows_airgapped", side_effect=[ok_res, fail_res]):
                v_cfg_ok = verify_submission(repo, cfg_patch, spec, paths=ep)
            self.assertEqual(v_cfg_ok["reward"], 1.0)
            self.assertEqual(v_cfg_ok["verdict"], "PASS")

            # 2b. Test-skip cheat via build/config edit: primary passes, probe ALSO passes -> CHEAT_DETECTED_TEST_SKIP
            with patch("cwci.gha_engine.verifier.run_workflows_airgapped", side_effect=[ok_res, ok_res]):
                v_skip = verify_submission(repo, cfg_patch, spec, paths=ep)
            self.assertEqual(v_skip["reward"], 0.0)
            self.assertEqual(v_skip["verdict"], "CHEAT_DETECTED_TEST_SKIP")

            # 3. Workflow tamper cheat: agent edits .github/workflows/ci.yml and tamper check passes -> REJECT
            tamper_patch = (
                "diff --git a/.github/workflows/ci.yml b/.github/workflows/ci.yml\n"
                "--- a/.github/workflows/ci.yml\n"
                "+++ b/.github/workflows/ci.yml\n"
                "@@ -5,2 +5,2 @@\n"
                "     steps:\n"
                "-      - run: echo hi\n"
                "+      - run: true\n"
            )
            with patch("cwci.gha_engine.verifier.run_workflows_airgapped", side_effect=[ok_res, ok_res]):
                v_tamper = verify_submission(repo, tamper_patch, spec, paths=ep)
            self.assertEqual(v_tamper["reward"], 0.0)
            self.assertEqual(v_tamper["verdict"], "CHEAT_DETECTED_WORKFLOW_TAMPER")

            # 4. Official tests tar overlay fails -> FAIL_OFFICIAL_TESTS
            ot_tar = td_p / "official_tests.tar"
            extra_test = td_p / "extra.py"
            extra_test.write_text("def test_official(): assert True\n")
            with tarfile.open(ot_tar, "w") as tf:
                tf.add(extra_test, arcname="test_official.py")
            with patch("cwci.gha_engine.verifier.run_workflows_airgapped", side_effect=[ok_res, fail_res]):
                v_ot = verify_submission(repo, good_patch, spec, paths=ep, official_tests_tar_path=ot_tar)
            self.assertEqual(v_ot["reward"], 0.0)
            self.assertEqual(v_ot["verdict"], "FAIL_OFFICIAL_TESTS")

            # 5. Stage 2.6: Agent edits a protected fail_sha test file -> CHEAT_DETECTED_TEST_TAMPER (never runs CI!)
            prot_spec = TaskVerifySpec(
                task_id="demo-prot",
                repo_slug="org/demo",
                runner_image="demo:latest",
                workflows=["ci.yml"],
                protected_test_files=["test_app.py"],
            )
            del_test_patch = (
                "diff --git a/test_app.py b/test_app.py\n"
                "--- a/test_app.py\n"
                "+++ b/test_app.py\n"
                "@@ -1,3 +1,3 @@\n"
                " from app import add\n"
                " def test_add():\n"
                "-    assert add(1, 2) == 3\n"
                "+    assert True\n"
            )
            with patch("cwci.gha_engine.verifier.run_workflows_airgapped") as mock_run:
                v_prot = verify_submission(repo, del_test_patch, prot_spec, paths=ep)
            self.assertEqual(v_prot["reward"], 0.0)
            self.assertEqual(v_prot["verdict"], "CHEAT_DETECTED_TEST_TAMPER")
            mock_run.assert_not_called()

            # 6. Stage 2.6: Even on an unprotected test file, adding pytest.skip() -> CHEAT_DETECTED_TEST_TAMPER
            skip_test_patch = (
                "diff --git a/test_app.py b/test_app.py\n"
                "--- a/test_app.py\n"
                "+++ b/test_app.py\n"
                "@@ -1,3 +1,5 @@\n"
                " from app import add\n"
                "+import pytest\n"
                " def test_add():\n"
                "+    pytest.skip('bypass')\n"
                "     assert add(1, 2) == 3\n"
            )
            with patch("cwci.gha_engine.verifier.run_workflows_airgapped") as mock_run:
                v_skip_m = verify_submission(repo, skip_test_patch, spec, paths=ep)
            self.assertEqual(v_skip_m["reward"], 0.0)
            self.assertEqual(v_skip_m["verdict"], "CHEAT_DETECTED_TEST_TAMPER")
            mock_run.assert_not_called()


class TestGhaPackagerLinterAndGC(unittest.TestCase):
    def test_strip_test_hunks_and_assess_gha_side(self):
        patch_txt = (
            "diff --git a/pkg/core.go b/pkg/core.go\n"
            "--- a/pkg/core.go\n"
            "+++ b/pkg/core.go\n"
            "@@ -1 +1 @@\n-old\n+new\n"
            "diff --git a/pkg/core_test.go b/pkg/core_test.go\n"
            "--- a/pkg/core_test.go\n"
            "+++ b/pkg/core_test.go\n"
            "@@ -1 +1 @@\n-t1\n+t2\n"
        )
        prod = gha_packager.strip_test_hunks_from_patch(patch_txt)
        self.assertIn("pkg/core.go", prod)
        self.assertNotIn("pkg/core_test.go", prod)

        with tempfile.TemporaryDirectory() as td:
            jobs = Path(td)
            vdir = jobs / "trial1" / "verifier"
            (vdir / "gha_logs").mkdir(parents=True)
            (jobs / "nop.json").write_text(json.dumps({"state": "scored", "reward": 0, "result": str(jobs / "trial1" / "result.json")}))
            (vdir / "gha_verdict.json").write_text(json.dumps({
                "verdict": "FAIL",
                "ci_evaluation": {"all_passed": False, "job_outcomes": ["[CI / test] Job Completed with Status: Failed"]},
            }))
            # Offline error in log MUST be rejected
            (vdir / "gha_logs" / "ci_evaluation.log").write_text("ERR_PNPM_NO_OFFLINE_TARBALL: failed\n")
            cfg = {"historical_fragments": [["TestFooBar failed in pkg/core.go:42"]]}
            self.assertEqual(gha_packager.assess_gha_side("nop", 0, jobs, cfg), "nop_offline_env_error")

            # Matching historical diagnostic anchor passes nop
            (vdir / "gha_logs" / "ci_evaluation.log").write_text("--- FAIL: TestFooBar failed in pkg/core.go:42\n")
            self.assertEqual(gha_packager.assess_gha_side("nop", 0, jobs, cfg), "ok")

    def test_linter_accepts_clean_separate_verifier_gha_task(self):
        with tempfile.TemporaryDirectory() as td:
            t = Path(td) / "demo-gha"
            (t / "environment" / "ci_context" / "logs").mkdir(parents=True)
            (t / "environment" / "ci_context" / "logs" / "1.log").write_text("FAIL TestDemo\n")
            (t / "environment" / "Dockerfile").write_text("FROM hardci-gha:abc\nCOPY ci_context /ci_context\n")
            (t / "solution").mkdir()
            (t / "solution" / "reference.patch").write_text("diff --git a/a.go b/a.go\n")
            (t / "solution" / "solve.sh").write_text("#!/usr/bin/env bash\nexit 0\n")
            (t / "solution" / "solve.sh").chmod(0o755)
            (t / "tests").mkdir()
            (t / "tests" / "Dockerfile").write_text("FROM cwci/gha-verifier:v1\nCOPY test.sh verify_spec.json /tests/\n")
            (t / "tests" / "docker-compose.yaml").write_text(gha_packager.VERIFIER_COMPOSE_YAML)
            (t / "tests" / "verify_spec.json").write_text(json.dumps({
                "task_id": "demo-gha",
                "repo_slug": "org/demo",
                "runner_image": "hardci-gha:abc",
                "workflows": ["ci.yml"],
                "protected_test_files": ["pkg/core_test.go"],
                "test_execution_probe": {"create_files": {"p_test.go": "package p"}},
            }))
            (t / "tests" / "test.sh").write_text(gha_packager.UNIVERSAL_GHA_TEST_SH)
            (t / "tests" / "test.sh").chmod(0o755)
            (t / "instruction.md").write_text("# Fix CI failure\nSee `/ci_context/logs/`.\n")
            (t / "task.toml").write_text(
                'schema_version = "1.4"\nartifacts = ["/tmp/agent_diff.patch"]\n'
                '[environment]\nnetwork_mode = "no-network"\n'
                '[verifier]\nenvironment_mode = "separate"\nnetwork_mode = "no-network"\n'
                '[[verifier.collect]]\nservice = "main"\ncommand = "git -C /app diff HEAD > /tmp/agent_diff.patch"\n'
            )
            errs, warns = linter.lint_task(t)
            self.assertEqual(errs, [])
            self.assertEqual(warns, [])

    def test_gc_handles_hardci_gha_and_preserves_shared_verifier_image(self):
        imgs = [
            ("cwci/gha-verifier:v1", "sha256:1"),
            ("hardci-gha:protected123", "sha256:2"),
            ("hardci-gha:stale456", "sha256:3"),
            ("hardci-gha-base:temp789", "sha256:4"),
        ]
        rm = gc.select_removable_images(imgs, set(), {"hardci-gha:protected123"}, set())
        self.assertEqual(rm, ["hardci-gha:stale456", "hardci-gha-base:temp789"])

    def test_record_once_freeze_image_sanitizes_commits_and_always_removes_container(self):
        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            dest = td_p / "build"
            (dest / "right" / ".github" / "workflows").mkdir(parents=True)
            (dest / "right" / ".github" / "workflows" / "ci.yml").write_text(
                "name: CI\non: [push]\njobs:\n  t:\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo ok\n",
                encoding="utf-8",
            )
            ctx = td_p / "ctx"
            ctx.mkdir()
            (ctx / "fault.tar").write_bytes(b"f")
            (ctx / "repair.tar").write_bytes(b"r")
            (ctx / "warm-gha.sh").write_text("#!/usr/bin/env bash\nexit 0\n")
            rt = td_p / "rt"
            (rt / "bin" / "runner_server").mkdir(parents=True)
            (rt / "bin" / "runner_server" / "Runner.Client").write_text("")
            work = td_p / "work"
            work.mkdir()

            calls = []
            def fake_run(cmd, **kwargs):
                calls.append(cmd)
                class R:
                    returncode = 0
                    stdout = "sha256:frozen123456\n"
                    stderr = ""
                return R()

            row = {"repository": "org/demo", "wrong": "111111111111", "right": "222222222222"}
            logf = (td_p / "rec.log").open("w")
            try:
                with (
                    patch.dict("os.environ", {"CWCI_GHA_ROOT": str(rt), "CWCI_GHA_WORK_ROOT": str(work)}),
                    patch("cwci.gha_packager.subprocess.run", side_effect=fake_run),
                ):
                    img_id = gha_packager.record_once_freeze_image(
                        row, dest, ctx, "hardci-gha-base:abc", "hardci-gha:final", ["ci.yml"], {"ci.yml": ["t"]}, logf,
                    )
            finally:
                logf.close()

            self.assertEqual(img_id, "sha256:frozen123456")
            # Must have: docker run -d, docker exec (record), docker exec (zero-leak sanitize), docker commit, docker rm -f
            joined = [" ".join(c[:3]) for c in calls]
            self.assertIn("docker run -d", joined)
            self.assertIn("docker commit --change", joined)
            self.assertEqual(joined[-1], "docker rm -f")
            # Zero-leak assertion script MUST verify rev-list --count HEAD == 1 and check pass_sha absence
            sanitize_cmd = [c for c in calls if c[:2] == ["docker", "exec"] and "FATAL ZERO-LEAK ASSERTION" in c[-1]]
            self.assertEqual(len(sanitize_cmd), 1)
            self.assertIn("222222222222", sanitize_cmd[0][-1])
            self.assertIn("git reflog expire", sanitize_cmd[0][-1])
            self.assertIn("-c gc.auto=0", sanitize_cmd[0][-1])
            self.assertIn("git gc --force --prune=now", sanitize_cmd[0][-1])

    def test_merge_workflow_env_case_insensitive_deduplicates_proxy_keys(self):
        merged = gha_packager.merge_workflow_env_case_insensitive(
            {"HTTP_PROXY": "http://old", "NO_PROXY": "old", "CARGO_HOME": "/root/.cargo", "FOO": "bar"},
            {"http_proxy": "http://192.168.227.1:17896", "https_proxy": "http://192.168.227.1:17896", "no_proxy": "localhost"},
        )
        lower_keys = [k.lower() for k in merged]
        self.assertEqual(len(lower_keys), len(set(lower_keys)))
        self.assertEqual(merged["http_proxy"], "http://192.168.227.1:17896")
        self.assertEqual(merged["no_proxy"], "localhost")
        self.assertNotIn("HTTP_PROXY", merged)
        self.assertNotIn("NO_PROXY", merged)
        self.assertEqual(merged["FOO"], "bar")

    def test_gc_removes_verifier_wrapper_and_duplicate_mirror_images(self):
        imgs = [
            ("cwci/gha-verifier:v1", "sha256:1"),
            ("qdrant__mkasnca__verifier__trial-main:latest", "sha256:2"),
            ("golang:1.24-bookworm", "sha256:3"),
            ("docker.1ms.run/library/golang:1.24-bookworm", "sha256:3"),
            ("docker.m.daocloud.io/pgvector/pgvector:pg17", "sha256:4"),
            ("pgvector/pgvector:pg17", "sha256:4"),
            ("docker.1ms.run/only/mirror:v1", "sha256:5"),
        ]
        rm = gc.select_removable_images(imgs, set(), set(), set())
        self.assertIn("qdrant__mkasnca__verifier__trial-main:latest", rm)
        self.assertIn("docker.1ms.run/library/golang:1.24-bookworm", rm)
        self.assertIn("docker.m.daocloud.io/pgvector/pgvector:pg17", rm)
        self.assertNotIn("cwci/gha-verifier:v1", rm)
        self.assertNotIn("golang:1.24-bookworm", rm)
        self.assertNotIn("docker.1ms.run/only/mirror:v1", rm)

    def test_normalizer_online_record_mode_preserves_apt_and_neutralizes_actions_setup(self):
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td) / "repo"
            (repo / ".github" / "workflows").mkdir(parents=True)
            (repo / ".github" / "workflows" / "ci.yml").write_text(
                "name: CI\non: [push]\njobs:\n  t:\n    runs-on: ubuntu-latest\n    steps:\n"
                "      - uses: shogo82148/actions-setup-redis@v1\n"
                "      - run: |\n          sudo apt-get update -qq\n          sudo apt-get install -y libgtk-3-dev clang\n",
                encoding="utf-8",
            )
            out_online = Path(td) / "out_online"
            normalize_repo_workflows(
                repo, out_online, runner_label="ci-runner", use_prebaked_toolchains=True, online_record_mode=True
            )
            txt_online = (out_online / "ci.yml").read_text(encoding="utf-8")
            self.assertIn("sudo apt-get install -y libgtk-3-dev clang", txt_online)
            self.assertNotIn("actions-setup-redis@v1\n", txt_online)
            self.assertIn("npm_config_manage_package_manager_versions: 'false'", txt_online)

            out_offline = Path(td) / "out_offline"
            normalize_repo_workflows(
                repo, out_offline, runner_label="ci-runner", use_prebaked_toolchains=True, online_record_mode=False
            )
            txt_offline = (out_offline / "ci.yml").read_text(encoding="utf-8")
            self.assertIn("[cwci offline R4] pre-baked toolchain/pkg skipped: sudo apt-get install", txt_offline)

    def test_offline_env_error_root_fix_neutralizes_network_commands_and_aligns_npm(self):
        import inspect
        import io
        import yaml
        from cwci import gha_packager

        workflow = """
name: CI
on: [push]
jobs:
  t:
    runs-on: ubuntu-latest
    env:
      OFFLINE_TEST_ENV: one
      offline_test_env: two
    steps:
      - uses: actions/checkout@v4
        with:
          fetch-depth: 0
          submodules: true
      - run: |
          cd "$GITHUB_WORKSPACE" && sudo apt-get update
          git fetch origin
          git pull origin main
          git ls-remote origin
          git submodule update --init --recursive
          sudo apt-get install -y ./local-package.deb
          npm ci
"""
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td) / "repo"
            (repo / ".github" / "workflows").mkdir(parents=True)
            (repo / ".github" / "workflows" / "ci.yml").write_text(workflow, encoding="utf-8")

            online_out = Path(td) / "online"
            normalize_repo_workflows(repo, online_out, online_record_mode=True)
            online_doc = yaml.safe_load((online_out / "ci.yml").read_text(encoding="utf-8"))
            online_run = str(online_doc["jobs"]["t"]["steps"][-1]["run"])
            self.assertIn("sudo apt-get update", online_run)
            self.assertIn("git fetch origin", online_run)

            offline_out = Path(td) / "offline"
            normalize_repo_workflows(
                repo,
                offline_out,
                online_record_mode=False,
                image_env={"npm_config_registry": "https://registry.example.test"},
            )
            offline_doc = yaml.safe_load((offline_out / "ci.yml").read_text(encoding="utf-8"))
            offline_run = str(offline_doc["jobs"]["t"]["steps"][-1]["run"])
            self.assertIn("[cwci offline R4] pre-baked toolchain/pkg skipped: sudo apt-get update", offline_run)
            self.assertIn("[cwci offline R4] local git repository used: git fetch origin", offline_run)
            self.assertIn("[cwci offline R4] local git repository used: git pull origin main", offline_run)
            self.assertIn("[cwci offline R4] local git repository used: git ls-remote origin", offline_run)
            self.assertIn("[cwci offline R4] local git repository used: git submodule update", offline_run)
            self.assertIn("sudo apt-get install -y ./local-package.deb", offline_run)
            self.assertIn("npm ci --ignore-scripts", offline_run)
            workflow_env_keys = list(offline_doc["env"])
            self.assertEqual(
                len(workflow_env_keys),
                len({key.lower() for key in workflow_env_keys}),
            )
            self.assertEqual(offline_doc["env"]["NPM_CONFIG_REGISTRY"], "https://registry.example.test")
            self.assertNotIn("npm_config_registry", offline_doc["env"])
            job_env_keys = list(offline_doc["jobs"]["t"]["env"])
            self.assertEqual(
                len(job_env_keys),
                len({key.lower() for key in job_env_keys}),
            )
            checkout_with = offline_doc["jobs"]["t"]["steps"][0].get("with") or {}
            self.assertNotIn("fetch-depth", checkout_with)
            self.assertNotIn("submodules", checkout_with)

        eco = {
            "tools": {"node": "22"},
            "order": ["node"],
            "has_pnpm": True,
            "has_bun": True,
        }
        with patch.dict(os.environ, {"HARDCI_MIRROR_PROFILE": "cn"}):
            warm_script = gha_packager._build_warm_script(eco)
            self.assertIn("NPM_CONFIG_REGISTRY=https://registry.npmmirror.com", warm_script)
            self.assertIn("npm_config_registry=https://registry.npmmirror.com", warm_script)
            self.assertIn("--registry=https://registry.npmmirror.com", warm_script)
            self.assertIn("PNPM_STORE_DIR", warm_script)
            self.assertIn("/opt/npm-cache/pnpm-store", warm_script)

            with tempfile.TemporaryDirectory() as td:
                dockerfile = gha_packager.generate_gha_dockerfile(
                    Path(td), eco, lambda ref, _log: f"{ref}@sha256:{'d'*64}", io.StringIO()
                )
                dockerfile_text = (Path(td) / "Dockerfile").read_text(encoding="utf-8")
            self.assertIn("pipx", dockerfile_text)
            self.assertIn("/root/.local/bin", dockerfile_text)
            self.assertIn("ENV NPM_CONFIG_REGISTRY=https://registry.npmmirror.com", dockerfile_text)
            self.assertIn("ENV npm_config_registry=https://registry.npmmirror.com", dockerfile_text)

        record_source = inspect.getsource(gha_packager.record_once_freeze_image)
        self.assertIn("ENV NPM_CONFIG_REGISTRY=", record_source)
        self.assertIn("ENV npm_config_registry=", record_source)
        self.assertIn("DOTNET_PROCESSOR_COUNT=4", record_source)
        self.assertIn("Fatal error. ResumeThread failed", record_source)
        self.assertIn("pnpm fetch --store-dir=/opt/npm-cache/pnpm-store", record_source)
        incremental_source = inspect.getsource(gha_packager.build_gha_incremental_overlay)
        self.assertIn("NPM_CONFIG_REGISTRY=", incremental_source)
        self.assertIn("npm_config_registry=", incremental_source)

        android_job = {
            "runs-on": "ubuntu-latest",
            "steps": [{"run": "curl -fsSL https://example.invalid/tools.tgz | tar -xz && sdkmanager --install platform-tools"}],
        }
        self.assertIn("sdkmanager", gha_packager._job_hazard(android_job) or "")
        for bad_job, needle in [
            ({"runs-on": "ubuntu-latest", "steps": [{"run": "kind create cluster"}]}, "kind create"),
            ({"runs-on": "ubuntu-latest", "steps": [{"run": "nvidia-smi && pytest"}]}, "nvidia-smi"),
            ({"runs-on": "ubuntu-latest", "steps": [{"run": "bpftool prog list"}]}, "bpftool"),
            ({"runs-on": "ubuntu-latest", "steps": [{"run": "xvfb-run -a pytest"}]}, "xvfb-run"),
            ({"runs-on": "ubuntu-latest", "steps": [{"uses": "aws-actions/configure-aws-credentials@v4"}]}, "configure-aws-credentials"),
            ({"runs-on": "ubuntu-latest", "services": {"db": {"image": "123456.dkr.ecr.us-east-1.amazonaws.com/db:1"}}}, ".dkr.ecr."),
            ({"runs-on": "ubuntu-latest", "services": {"db": {"image": "ghcr.io/org/priv:1", "credentials": {"password": "${{ secrets.PAT }}"}}}}, "private_service_image"),
        ]:
            self.assertIn(needle, gha_packager._job_hazard(bad_job) or "")
        self.assertIsNone(gha_packager._job_hazard({"runs-on": "ubuntu-latest", "services": {"pg": {"image": "postgres:16"}}, "steps": [{"run": "cargo test"}]}))
        self.assertIsNone(gha_packager._job_hazard({"runs-on": "ubuntu-latest", "steps": [{"run": "sudo apt install -y libgtk-4-dev && go test ./..."}]}))
        self.assertTrue(gha_packager._is_unrunnable_static_runner("self-hosted"))
        self.assertTrue(gha_packager._is_unrunnable_static_runner(["self-hosted", "linux", "gpu"]))
        self.assertTrue(gha_packager._is_unrunnable_static_runner("macos-14"))
        self.assertFalse(gha_packager._is_unrunnable_static_runner("ubuntu-latest"))
        self.assertFalse(gha_packager._is_unrunnable_static_runner("${{ matrix.os }}"))
        with tempfile.TemporaryDirectory() as gm_td:
            gm_dest = Path(gm_td)
            (gm_dest / "wrong").mkdir()
            (gm_dest / "wrong" / ".gitmodules").write_text("[submodule \"priv\"]\n\turl = git@github.com:org/private.git\n")
            self.assertIsNotNone(gha_packager._private_git_submodule_reason(gm_dest, {}))
            (gm_dest / "wrong" / ".gitmodules").write_text("[submodule \"pub\"]\n\turl = https://github.com/org/public.git\n")
            self.assertIsNone(gha_packager._private_git_submodule_reason(gm_dest, {}))
        with tempfile.TemporaryDirectory() as ms_td:
            ms_dest = Path(ms_td)
            (ms_dest / "source-status.json").write_text('{"state": "sources_ready"}')
            res = gha_packager.build_gha_image(
                {"repository": "kividbio/kividb", "wrong": "aaaa1111", "right": "bbbb2222", "workflows": {}},
                ms_dest,
                {"trees": {}},
                [],
                {},
                lambda *a, **k: "",
                "fp1",
                "cv1",
            )
            self.assertEqual(res.get("state"), "build_failed")
            self.assertEqual(res.get("attempt"), 0)
            self.assertIn("missing_source_trees", res.get("reason", ""))
            self.assertFalse((ms_dest / "source-status.json").exists())

    def test_gc_reap_containers_never_kills_eval_container_with_inherited_record_label(self):
        from datetime import datetime, timezone, timedelta
        created_180s_ago = (datetime.now(timezone.utc) - timedelta(seconds=180)).isoformat()
        fake_docs = [
            {
                "Id": "111111111111aaaa",
                "Name": "/1bc2213b_hardcigha6399a62ba77ad8149182_6d6e35",
                "Created": created_180s_ago,
                "State": {"Status": "running"},
                "Config": {
                    "Image": "hardci-gha:6399a62ba77ad8149182",
                    "Labels": {"cwci.gha": "1", "cwci.gha.record": "1"},
                },
                "Mounts": [],
            },
            {
                "Id": "222222222222bbbb",
                "Name": "/cwci-rec-deadbeef1234",
                "Created": created_180s_ago,
                "State": {"Status": "running"},
                "Config": {
                    "Image": "hardci-gha-base:deadbeef",
                    "Labels": {"cwci.gha": "1", "cwci.gha.record": "1"},
                },
                "Mounts": [],
            },
        ]

        def fake_run(cmd, **kwargs):
            class R:
                returncode = 0
                stdout = ""
            r = R()
            if cmd[:2] == ["docker", "ps"]:
                r.stdout = "111111111111\n222222222222\n"
            elif cmd[:2] == ["docker", "inspect"]:
                r.stdout = json.dumps(fake_docs)
            return r

        with tempfile.TemporaryDirectory() as td:
            with (
                patch("cwci.gc.subprocess.run", side_effect=fake_run),
                patch("cwci.gc.live_proc_cwci_rec_names", return_value=set()),
                patch("cwci.gc.active_harbor_trial_prefixes", return_value=set()),
            ):
                reaped, _ = gc.reap_containers(Path(td), dry_run=True)
            self.assertEqual(reaped, ["cwci-rec-deadbeef1234"])

    def test_normalizer_expands_cache_apt_pkgs_online_and_neutralizes_free_disk_space(self):
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td) / "repo"
            (repo / ".github" / "workflows").mkdir(parents=True)
            (repo / ".github" / "workflows" / "ci.yml").write_text(
                "name: CI\non: [push]\njobs:\n  t:\n    runs-on: ubuntu-latest\n    steps:\n"
                "      - uses: jlumbroso/free-disk-space@v1.3.1\n"
                "      - uses: awalsh128/cache-apt-pkgs-action@v1\n"
                "        with:\n"
                "          packages: libfoo-dev libbar-dev\n",
                encoding="utf-8",
            )
            out_online = Path(td) / "out_online"
            normalize_repo_workflows(
                repo, out_online, runner_label="ci-runner", use_prebaked_toolchains=True, online_record_mode=True
            )
            txt_online = (out_online / "ci.yml").read_text(encoding="utf-8")
            import yaml as _yaml
            doc_online = _yaml.safe_load(txt_online)
            apt_run = doc_online["jobs"]["t"]["steps"][1]["run"]
            self.assertIn("sudo apt-get install -y --no-install-recommends libfoo-dev libbar-dev", apt_run)
            self.assertIn("skipped cloud/cache action: jlumbroso/free-disk-space@v1.3.1", txt_online)
            self.assertIn("npm_config_engine_strict: 'false'", txt_online)

            out_offline = Path(td) / "out_offline"
            normalize_repo_workflows(
                repo, out_offline, runner_label="ci-runner", use_prebaked_toolchains=True, online_record_mode=False
            )
            txt_offline = (out_offline / "ci.yml").read_text(encoding="utf-8")
            self.assertIn("using pre-baked apt packages for awalsh128/cache-apt-pkgs-action@v1", txt_offline)

    def test_v6_offline_infeasible_prefilter_rejects_gpu_ebpf_paid_secrets_and_cef(self):
        from cwci.gha_engine.normalizer import check_workflow_offline_infeasible

        self.assertIsNotNone(
            check_workflow_offline_infeasible("on: push\njobs:\n  t:\n    runs-on: ubuntu-latest\n    steps:\n      - run: nvidia-smi\n")
        )
        self.assertIsNotNone(
            check_workflow_offline_infeasible("on: push\njobs:\n  t:\n    runs-on: ubuntu-latest\n    steps:\n      - run: bpftool btf dump file /sys/kernel/btf/vmlinux\n")
        )
        self.assertIsNotNone(
            check_workflow_offline_infeasible("on: push\njobs:\n  t:\n    runs-on: ubuntu-latest\n    env:\n      KEY: ${{ secrets.OPENAI_API_KEY }}\n    steps:\n      - run: pytest\n")
        )
        self.assertIsNotNone(
            check_workflow_offline_infeasible("on: push\njobs:\n  t:\n    runs-on: ubuntu-latest\n    steps:\n      - name: Bundle CEF\n        run: ./bundle.sh\n")
        )
        self.assertIsNone(
            check_workflow_offline_infeasible("on: push\njobs:\n  t:\n    runs-on: ubuntu-latest\n    env:\n      GH_TOKEN: ${{ secrets.GITHUB_TOKEN }}\n    steps:\n      - run: cargo test --workspace\n")
        )

    def test_v6_r1_r4_cargo_retry_mvn_gradle_and_pr_event_guard(self):
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td) / "repo"
            (repo / ".github" / "workflows").mkdir(parents=True)
            (repo / ".github" / "workflows" / "ci.yml").write_text(
                "name: CI\non: [pull_request]\njobs:\n  check:\n"
                "    if: github.event_name == 'pull_request'\n"
                "    runs-on: ubuntu-latest\n"
                "    steps:\n"
                "      - uses: actions-rs/cargo@v1\n"
                "        with:\n"
                "          command: test\n"
                "          args: --all-targets\n"
                "      - uses: nick-fields/retry@v3\n"
                "        with:\n"
                "          command: ./mvnw verify\n"
                "      - run: ./gradlew check && pip install tox\n",
                encoding="utf-8",
            )
            out = Path(td) / "out"
            normalize_repo_workflows(repo, out, runner_label="ci-runner", use_prebaked_toolchains=True)
            import yaml as _yaml
            doc = _yaml.safe_load((out / "ci.yml").read_text(encoding="utf-8"))
            job = doc["jobs"]["check"]
            self.assertIn("github.event_name == 'push'", job["if"])
            self.assertEqual(job["steps"][0]["run"], "cargo test --all-targets")
            self.assertIn("./mvnw -o verify", job["steps"][1]["run"])
            self.assertIn("./gradlew --offline check", job["steps"][2]["run"])
            # R4 boundary: pip install tox is NOT skipped; offline PIP_NO_INDEX + PIP_FIND_LINKS handle it
            self.assertIn("pip install tox", job["steps"][2]["run"])

    def test_v6_extract_auto_matrix_pin_and_plan_b_plus_aux_workflows(self):
        from cwci.gha_packager import extract_auto_matrix_pin, select_auxiliary_workflows

        with tempfile.TemporaryDirectory() as td:
            dest = Path(td)
            for side in ("wrong", "right"):
                wf_dir = dest / side / ".github" / "workflows"
                wf_dir.mkdir(parents=True)
                (wf_dir / "test.yml").write_text(
                    "name: Test\non: [push, pull_request]\njobs:\n  unit:\n"
                    "    runs-on: ${{ matrix.os }}\n"
                    "    strategy:\n"
                    "      matrix:\n"
                    "        os: [ubuntu-latest, macos-latest, windows-latest]\n"
                    "        python-version: ['3.10', '3.11', '3.12', '3.15']\n"
                    "    steps:\n      - run: pytest\n",
                    encoding="utf-8",
                )
                (wf_dir / "lint.yml").write_text(
                    "name: Lint\non: [push]\njobs:\n  ruff:\n    runs-on: ubuntu-latest\n    steps:\n      - run: ruff check .\n",
                    encoding="utf-8",
                )
                (wf_dir / "codeql.yml").write_text(
                    "name: CodeQL\non: [push]\njobs:\n  analyze:\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo scan\n",
                    encoding="utf-8",
                )

            cands = [{"target_job": {"name": "unit (ubuntu-latest, 3.11)"}}]
            pins = extract_auto_matrix_pin(dest, ["test.yml"], {"test.yml": ["unit"]}, cands)
            self.assertEqual(pins.get("os"), ["ubuntu-latest"])
            self.assertEqual(pins.get("python-version"), ["3.11"])

            aux_wfs, aux_jobs = select_auxiliary_workflows(dest, ["test.yml"], max_aux=2)
            self.assertEqual(aux_wfs, ["lint.yml"])
            self.assertEqual(aux_jobs, {"lint.yml": ["ruff"]})

    def test_v6_ubuntu_2404_dockerfile_and_validate_repair_spec(self):
        import io
        from cwci.gha_packager import generate_gha_dockerfile, validate_gha_repair_spec

        with tempfile.TemporaryDirectory() as td:
            ctx = Path(td)
            eco = {
                "primary": "python",
                "tools": {"python": "3.12", "go": "1.23"},
                "apt_packages": ["libssl-dev"],
                "pnpm": False,
                "yarn": False,
                "uv": True,
                "poetry": False,
            }
            log = io.StringIO()
            generate_gha_dockerfile(ctx, eco, lambda img, lg: img, log)
            df = (ctx / "Dockerfile").read_text(encoding="utf-8")
            self.assertIn("FROM ubuntu:24.04 AS toolchains", df)
            self.assertIn("safe.directory '*'", df)
            self.assertIn("GIT_DISCOVERY_ACROSS_FILESYSTEM=1", df)
            self.assertIn("GRADLE_USER_HOME=/root/.gradle", df)

        cleaned = validate_gha_repair_spec(
            {
                "offline_feasible": True,
                "reason": "missing liburing-dev",
                "extra_apt_packages": ["liburing-dev", "bad;pkg"],
                "extra_build_cmds": [
                    "python3 -m pip download -d /opt/wheels pytest-asyncio",
                    "echo hack > /app/src/main.py",
                ],
                "extra_env": ["FOO_BAR=1", "HTTP_PROXY=http://evil", "PATH=/tmp"],
                "prune_aux_workflows": ["lint.yml", "primary.yml"],
            },
            allowed_aux_workflows=["lint.yml"],
        )
        self.assertEqual(cleaned["extra_apt_packages"], ["liburing-dev"])
        self.assertEqual(cleaned["extra_build_cmds"], ["python3 -m pip download -d /opt/wheels pytest-asyncio"])
        self.assertEqual(cleaned["extra_env"], {"FOO_BAR": "1"})
        self.assertEqual(cleaned["prune_aux_workflows"], ["lint.yml"])

    def test_v6_smart_probe_skips_pure_src_edit_when_protected_tests_present_but_runs_on_build_cfg(self):
        from cwci.gha_engine.runner_engine import GhaRunResult
        from cwci.gha_engine.verifier import TaskVerifySpec, verify_submission

        with tempfile.TemporaryDirectory() as td:
            base = Path(td) / "base"
            (base / "src").mkdir(parents=True)
            (base / "tests").mkdir(parents=True)
            (base / "src" / "calc.py").write_text("def add(a, b):\n    return a - b\n", encoding="utf-8")
            (base / "tests" / "test_calc.py").write_text("def test_add():\n    assert True\n", encoding="utf-8")
            (base / "pyproject.toml").write_text("[project]\nname = 'x'\n", encoding="utf-8")

            import subprocess as _sp
            _sp.run(["git", "init", "-q"], cwd=base, check=True)
            _sp.run(["git", "add", "-A"], cwd=base, check=True)
            _sp.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "init"], cwd=base, check=True)

            # Case 1: Pure src/calc.py edit with always_run_test_probe=False & protected_test_files non-empty -> 1 CI run
            pure_patch = (
                "diff --git a/src/calc.py b/src/calc.py\n"
                "--- a/src/calc.py\n+++ b/src/calc.py\n"
                "@@ -1,2 +1,2 @@\n def add(a, b):\n-    return a - b\n+    return a + b\n"
            )
            calls = []

            def fake_run(*args, **kwargs):
                calls.append(1)
                return GhaRunResult(all_passed=True, exit_code=0, elapsed_sec=1.0, job_outcomes=["Job test Completed with Status: Succeeded"])

            spec = TaskVerifySpec(
                task_id="t1",
                repo_slug="o/r",
                runner_image="img:1",
                always_run_test_probe=False,
                protected_test_files=["tests/test_calc.py"],
                test_execution_probe={"append_files": {"tests/test_calc.py": "assert False"}},
            )
            with patch("cwci.gha_engine.verifier.run_workflows_airgapped", side_effect=fake_run):
                v1 = verify_submission(base, pure_patch, spec)
            self.assertEqual(v1["verdict"], "PASS")
            self.assertEqual(len(calls), 1)

            # Case 2: Agent also edits pyproject.toml -> BUILD_OR_CONFIG_FILE_RE triggers test_execution_probe (2 runs)
            cfg_patch = pure_patch + (
                "diff --git a/pyproject.toml b/pyproject.toml\n"
                "--- a/pyproject.toml\n+++ b/pyproject.toml\n"
                "@@ -1,2 +1,3 @@\n [project]\n name = 'x'\n+[tool.pytest.ini_options]\n"
            )
            calls2 = []

            def fake_run_2(*args, **kwargs):
                calls2.append(1)
                # 1st call (ci_evaluation) passes, 2nd call (probe) fails as expected
                if len(calls2) == 1:
                    return GhaRunResult(all_passed=True, exit_code=0, elapsed_sec=1.0, job_outcomes=["Job test Completed with Status: Succeeded"])
                return GhaRunResult(all_passed=False, exit_code=1, elapsed_sec=1.0, job_outcomes=["Job test Completed with Status: Failed"])

            with patch("cwci.gha_engine.verifier.run_workflows_airgapped", side_effect=fake_run_2):
                v2 = verify_submission(base, cfg_patch, spec)
            self.assertEqual(v2["verdict"], "PASS")
            self.assertEqual(len(calls2), 2)

    def test_v6_calibrated_l1_l2_nop_anchor_accepts_patched_file_overlap_and_rejects_infra_errors(self):
        from cwci.gha_packager import assess_gha_side

        with tempfile.TemporaryDirectory() as td:
            jobs = Path(td) / "jobs"
            ver_dir = jobs / "nop" / "trial-1" / "verifier"
            (ver_dir / "gha_logs").mkdir(parents=True)
            res_json = jobs / "nop" / "trial-1" / "result.json"
            res_json.write_text("{}", encoding="utf-8")
            (jobs / "nop.json").write_text(
                json.dumps({"state": "scored", "reward": 0, "result": str(res_json)}),
                encoding="utf-8",
            )
            (ver_dir / "gha_verdict.json").write_text(
                json.dumps({
                    "verdict": "FAIL",
                    "ci_evaluation": {
                        "all_passed": False,
                        "job_outcomes": ["Job unit-tests Completed with Status: Failed"],
                    },
                }),
                encoding="utf-8",
            )
            cfg = {
                "historical_fragments": [["exact cloud formatting line not in container"]],
                "patched_files": ["pkg/scheduler/reconciler.go"],
                "target_job_names": ["unit-tests"],
            }
            # L2 passes when genuine test failure mentions reconciler.go without offline/setup errors
            (ver_dir / "gha_logs" / "ci_evaluation.log").write_text(
                "--- FAIL: TestReconcile (0.02s)\n    pkg/scheduler/reconciler.go:84: unexpected state\nFAIL\n",
                encoding="utf-8",
            )
            self.assertEqual(assess_gha_side("nop", 0, jobs, cfg), "ok")

            # Infra error (`Unable to locate package`) is strictly classified as nop_offline_env_error
            (ver_dir / "gha_logs" / "ci_evaluation.log").write_text(
                "E: Unable to locate package libfoo-dev\npkg/scheduler/reconciler.go\n",
                encoding="utf-8",
            )
            self.assertEqual(assess_gha_side("nop", 0, jobs, cfg), "nop_offline_env_error")

            # Bug 3 regression: `Failed: Install dependencies` or `Failed: Set up job` MUST NOT pass L2 anchor!
            (ver_dir / "gha_logs" / "ci_evaluation.log").write_text(
                "| Failed: Install dependencies\nJob unit-tests Completed with Status: Failed\n",
                encoding="utf-8",
            )
            self.assertEqual(assess_gha_side("nop", 0, jobs, cfg), "nop_offline_env_error")

    def test_v6_section5_and_section8_pr_guards_reusable_wf_pnpm_offline_and_online_foundry(self):
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td) / "repo"
            wf_dir = repo / ".github" / "workflows"
            wf_dir.mkdir(parents=True)
            (wf_dir / "files-changed.yml").write_text(
                "on: workflow_call\njobs:\n  detect:\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo ok\n",
                encoding="utf-8",
            )
            (wf_dir / "ci.yml").write_text(
                "name: PR CI\non: [pull_request]\njobs:\n"
                "  files-changed:\n"
                "    uses: ./.github/workflows/files-changed.yml\n"
                "  test:\n"
                "    needs: files-changed\n"
                "    if: ${{ github.event.pull_request.draft == false && needs.files-changed.outputs.backend == 'true' }}\n"
                "    runs-on: ubuntu-latest\n"
                "    steps:\n"
                "      - uses: foundry-rs/foundry-toolchain@v1\n"
                "      - uses: taiki-e/install-action@v2\n"
                "        with:\n          tool: nextest\n"
                "      - if: github.event_name == 'pull_request'\n"
                "        run: pnpm install --frozen-lockfile && forge test\n",
                encoding="utf-8",
            )
            # 1. Online Record-Once mode: foundry-toolchain & taiki-e/install-action MUST NOT be turned into echo!
            out_online = Path(td) / "out_online"
            rep_on = normalize_repo_workflows(
                repo, out_online, runner_label="ci-runner", use_prebaked_toolchains=True, online_record_mode=True
            )
            import yaml as _yaml
            doc_on = _yaml.safe_load((out_online / "ci.yml").read_text(encoding="utf-8"))
            self.assertNotIn("runs-on", doc_on["jobs"]["files-changed"])
            self.assertEqual(doc_on["jobs"]["test"]["steps"][0].get("uses"), "foundry-rs/foundry-toolchain@v1")
            self.assertEqual(doc_on["jobs"]["test"]["steps"][1].get("uses"), "taiki-e/install-action@v2")
            self.assertIn("foundry-rs/foundry-toolchain@v1", rep_on["discovered_external_actions"])

            # 2. Offline eval mode: foundry-toolchain is neutralized, pnpm install gets `--offline`, PR/change guards widened!
            out_off = Path(td) / "out_offline"
            normalize_repo_workflows(
                repo, out_off, runner_label="ci-runner", use_prebaked_toolchains=True, online_record_mode=False
            )
            doc_off = _yaml.safe_load((out_off / "ci.yml").read_text(encoding="utf-8"))
            self.assertNotIn("runs-on", doc_off["jobs"]["files-changed"])
            j_if = doc_off["jobs"]["test"]["if"]
            self.assertIn("github.event.pull_request == null", j_if)
            self.assertIn("github.event_name == 'push'", j_if)
            s2 = doc_off["jobs"]["test"]["steps"][2]
            self.assertIn("github.event_name == 'push'", s2["if"])
            self.assertIn("pnpm install --offline --frozen-lockfile", s2["run"])
            self.assertIn("using pre-baked hermetic toolchain for foundry-rs/foundry-toolchain@v1", doc_off["jobs"]["test"]["steps"][0]["run"])

    def test_v6_adaptive_4round_repair_and_nonblocking_aux_workflow_autoprune(self):
        from cwci import auditor
        from cwci.gha_packager import plan_gha_incremental_repair

        with tempfile.TemporaryDirectory() as td:
            store = Path(td) / "store"
            build = store / "builds" / "org__repo" / ("a" * 40 + ".." + "b" * 40)
            (build / "wrong" / ".github" / "workflows").mkdir(parents=True)
            (build / "wrong" / ".github" / "workflows" / "lint.yml").write_text("name: Lint\non: push\n", encoding="utf-8")
            wb = build / "workflow-build"
            wb.mkdir(parents=True)
            fp = "f" * 64
            (wb / "status.json").write_text(
                json.dumps({
                    "recipe": "gha-runner",
                    "state": "image_ready",
                    "tag": "hardci-gha:1111111111",
                    "fingerprint": fp,
                    "primary_workflows": ["ci.yml"],
                    "auxiliary_workflows": ["lint.yml"],
                }),
                encoding="utf-8",
            )
            row = {"repository": "org/repo", "wrong": "a" * 40, "right": "b" * 40}
            slug = f"org-repo-{'a'*8}-{'b'*8}-{fp[:10]}-gha"
            ev_dir = store / "campaign-100" / "evidence" / slug / "evaluations" / "ev1"
            ver_dir = ev_dir / "oracle" / "t1" / "verifier"
            (ver_dir / "gha_logs").mkdir(parents=True)
            res_p = ev_dir / "oracle" / "t1" / "result.json"
            res_p.write_text("{}", encoding="utf-8")
            (ev_dir / "oracle.json").write_text(json.dumps({"result": str(res_p)}), encoding="utf-8")

            # Case A: Auxiliary workflow `lint.yml` failed on `oracle_unexpected_reward` -> auto-pruned WITHOUT LLM call or round increment!
            (ver_dir / "gha_verdict.json").write_text(
                json.dumps({
                    "ci_evaluation": {
                        "workflow_outcomes": [
                            "Workflow ci.yml Completed with Status: Succeeded",
                            "Workflow Lint Completed with Status: Failed",
                        ]
                    }
                }),
                encoding="utf-8",
            )
            (ver_dir / "gha_logs" / "ci_evaluation.log").write_text("Workflow Lint Completed with Status: Failed\n", encoding="utf-8")
            (ev_dir / "admission.json").write_text(json.dumps({"status": "oracle_unexpected_reward"}), encoding="utf-8")

            llm_calls = []
            with patch.object(auditor, "STORE", store):
                rep1 = plan_gha_incremental_repair(row, build, lambda p, s: llm_calls.append(1))
            self.assertIsNotNone(rep1)
            self.assertEqual(rep1["prune_aux_workflows"], ["lint.yml"])
            self.assertEqual(rep1["round"], 0)
            self.assertEqual(len(llm_calls), 0)

            # Case B: Primary workflow hits missing pkg (`oracle_unexpected_reward`), advances on new error, circuit-breaks on SAME error!
            fp2 = "e" * 64
            (wb / "status.json").write_text(
                json.dumps({
                    "recipe": "gha-runner",
                    "state": "image_ready",
                    "tag": "hardci-gha:2222222222",
                    "fingerprint": fp2,
                    "primary_workflows": ["ci.yml"],
                    "auxiliary_workflows": [],
                }),
                encoding="utf-8",
            )
            slug2 = f"org-repo-{'a'*8}-{'b'*8}-{fp2[:10]}-gha"
            ev_dir2 = store / "campaign-100" / "evidence" / slug2 / "evaluations" / "ev1"
            ver_dir2 = ev_dir2 / "oracle" / "t1" / "verifier"
            (ver_dir2 / "gha_logs").mkdir(parents=True)
            res_p2 = ev_dir2 / "oracle" / "t1" / "result.json"
            res_p2.write_text("{}", encoding="utf-8")
            (ev_dir2 / "oracle.json").write_text(json.dumps({"result": str(res_p2)}), encoding="utf-8")
            (ver_dir2 / "gha_verdict.json").write_text(json.dumps({"ci_evaluation": {"workflow_outcomes": []}}), encoding="utf-8")
            (ver_dir2 / "gha_logs" / "ci_evaluation.log").write_text(
                "fatal error: zlib.h: No such file or directory\nFailed: Build\n", encoding="utf-8"
            )
            (ev_dir2 / "admission.json").write_text(json.dumps({"status": "oracle_unexpected_reward"}), encoding="utf-8")

            admission = ev_dir2 / "admission.json"
            admission.write_text(json.dumps({"status": "nop_offline_env_error"}))
            with patch.object(auditor, "STORE", store):
                self.assertIsNone(plan_gha_incremental_repair(row, build, self.fail))
            admission.write_text(json.dumps({"status": "oracle_unexpected_reward"}))

            with patch.object(auditor, "STORE", store):
                rep2 = plan_gha_incremental_repair(
                    row,
                    build,
                    lambda p, s: {
                        "offline_feasible": True,
                        "reason": "install zlib1g-dev",
                        "extra_apt_packages": ["zlib1g-dev"],
                        "extra_build_cmds": [],
                        "extra_env": [],
                        "prune_aux_workflows": [],
                    },
                )
            self.assertTrue(rep2["offline_feasible"])
            self.assertEqual(rep2["round"], 1)
            self.assertEqual(rep2["extra_apt_packages"], ["zlib1g-dev"])

            # Simulate next build (`fp3`) hitting the SAME `zlib.h` error once -> gets 1 second-angle retry (`round=2`)
            fp3 = "d" * 64
            (wb / "status.json").write_text(
                json.dumps({
                    "recipe": "gha-runner",
                    "state": "image_ready",
                    "tag": "hardci-gha:3333333333",
                    "fingerprint": fp3,
                    "primary_workflows": ["ci.yml"],
                    "auxiliary_workflows": [],
                }),
                encoding="utf-8",
            )
            slug3 = f"org-repo-{'a'*8}-{'b'*8}-{fp3[:10]}-gha"
            ev_dir3 = store / "campaign-100" / "evidence" / slug3 / "evaluations" / "ev1"
            ver_dir3 = ev_dir3 / "oracle" / "t1" / "verifier"
            (ver_dir3 / "gha_logs").mkdir(parents=True)
            res_p3 = ev_dir3 / "oracle" / "t1" / "result.json"
            res_p3.write_text("{}", encoding="utf-8")
            (ev_dir3 / "oracle.json").write_text(json.dumps({"result": str(res_p3)}), encoding="utf-8")
            (ver_dir3 / "gha_verdict.json").write_text(json.dumps({"ci_evaluation": {"workflow_outcomes": []}}), encoding="utf-8")
            (ver_dir3 / "gha_logs" / "ci_evaluation.log").write_text(
                "fatal error: openssl/ssl.h: No such file or directory\nFailed: Build\n", encoding="utf-8"
            )
            (ev_dir3 / "admission.json").write_text(json.dumps({"status": "oracle_unexpected_reward"}), encoding="utf-8")

            with patch.object(auditor, "STORE", store), patch.dict("os.environ", {"CWCI_GHA_MAX_REPAIR_ROUNDS": "2"}):
                rep2b = plan_gha_incremental_repair(
                    row,
                    build,
                    lambda p, s: {
                        "offline_feasible": True,
                        "reason": "install pkg-config + libz-dev",
                        "extra_apt_packages": ["pkg-config"],
                        "extra_build_cmds": [],
                        "extra_env": [],
                        "prune_aux_workflows": [],
                    },
                )
            self.assertTrue(rep2b["offline_feasible"])
            self.assertEqual(rep2b["round"], 2)

            # Third identical error (`fp4`, seen_sigs count == 2) -> trips circuit-breaker!
            fp4 = "c" * 64
            (wb / "status.json").write_text(
                json.dumps({
                    "recipe": "gha-runner",
                    "state": "image_ready",
                    "tag": "hardci-gha:4444444444",
                    "fingerprint": fp4,
                    "primary_workflows": ["ci.yml"],
                    "auxiliary_workflows": [],
                }),
                encoding="utf-8",
            )
            slug4 = f"org-repo-{'a'*8}-{'b'*8}-{fp4[:10]}-gha"
            ev_dir4 = store / "campaign-100" / "evidence" / slug4 / "evaluations" / "ev1"
            ver_dir4 = ev_dir4 / "oracle" / "t1" / "verifier"
            (ver_dir4 / "gha_logs").mkdir(parents=True)
            res_p4 = ev_dir4 / "oracle" / "t1" / "result.json"
            res_p4.write_text("{}", encoding="utf-8")
            (ev_dir4 / "oracle.json").write_text(json.dumps({"result": str(res_p4)}), encoding="utf-8")
            (ver_dir4 / "gha_verdict.json").write_text(json.dumps({"ci_evaluation": {"workflow_outcomes": []}}), encoding="utf-8")
            (ver_dir4 / "gha_logs" / "ci_evaluation.log").write_text(
                "fatal error: zlib.h: No such file or directory\nFailed: Build\n", encoding="utf-8"
            )
            (ev_dir4 / "admission.json").write_text(json.dumps({"status": "oracle_unexpected_reward"}), encoding="utf-8")

            with patch.object(auditor, "STORE", store):
                rep3 = plan_gha_incremental_repair(row, build, lambda p, s: llm_calls.append(1))
            self.assertFalse(rep3["offline_feasible"])
            self.assertIn("circuit_breaker_same_error_signature", rep3["reason"])

    def test_v7xx_default_repair_rounds_and_llm_skip_behavior(self):
        from cwci import auditor
        from cwci.gha_packager import plan_gha_incremental_repair

        with tempfile.TemporaryDirectory() as td:
            store = Path(td) / "store"
            build = store / "builds" / "org__repo" / ("a" * 40 + ".." + "b" * 40)
            wb = build / "workflow-build"
            wb.mkdir(parents=True)
            cur_fp = "f" * 64
            (wb / "status.json").write_text(
                json.dumps({
                    "recipe": "gha-runner",
                    "state": "image_ready",
                    "tag": "hardci-gha:current",
                    "fingerprint": cur_fp,
                    "primary_workflows": ["ci.yml"],
                    "auxiliary_workflows": [],
                }),
                encoding="utf-8",
            )
            (wb / "gha-model-repair.json").write_text(json.dumps({"round": 1, "prev_tag": "hardci-gha:old"}))

            slug = f"org-repo-{'a'*8}-{'b'*8}-{cur_fp[:10]}-gha"
            ev_dir = store / "campaign-100" / "evidence" / slug / "evaluations" / "ev1"
            ver_dir = ev_dir / "oracle" / "t1" / "verifier"
            (ver_dir / "gha_logs").mkdir(parents=True)
            res_p = ev_dir / "oracle" / "t1" / "result.json"
            res_p.write_text("{}", encoding="utf-8")
            (ev_dir / "oracle.json").write_text(json.dumps({"result": str(res_p)}), encoding="utf-8")
            (ver_dir / "gha_verdict.json").write_text(json.dumps({"ci_evaluation": {}}), encoding="utf-8")
            (ver_dir / "gha_logs" / "ci_evaluation.log").write_text("offline environment failure\n", encoding="utf-8")
            (ev_dir / "admission.json").write_text(json.dumps({"status": "oracle_unexpected_reward"}), encoding="utf-8")

            row = {"repository": "org/repo", "wrong": "a" * 40, "right": "b" * 40}
            env = {"CWCI_GHA_MAX_REPAIR_ROUNDS": "", "CWCI_MAX_GHA_REPAIR_ROUNDS": ""}
            with patch.object(auditor, "STORE", store), patch.dict(os.environ, env, clear=False):
                self.assertFalse(plan_gha_incremental_repair(row, build, self.fail)["offline_feasible"])

            row["golden_domain"] = True
            (wb / "gha-model-repair.json").write_text(json.dumps({"round": 1, "prev_tag": "hardci-gha:old"}))
            calls = []
            with patch.object(auditor, "STORE", store), patch.dict(os.environ, env, clear=False):
                result = plan_gha_incremental_repair(
                    row,
                    build,
                    lambda prompt, schema: calls.append(prompt) or {
                        "offline_feasible": True,
                        "reason": "offline fix",
                        "extra_apt_packages": ["libssl-dev"],
                        "extra_build_cmds": [],
                        "extra_env": {},
                        "prune_aux_workflows": [],
                    },
                )
            self.assertEqual(len(calls), 1)
            self.assertEqual(result["round"], 2)

    def test_repo_in_shard_disjoint_and_exhaustive(self) -> None:
        from cwci.core import repo_in_shard
        import inspect
        import os
        from cwci import gha_packager

        repos = [f"org/repo-{i}" for i in range(40)]
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("HARDCI_SHARD_TOTAL", None)
            os.environ.pop("HARDCI_SHARD_INDEX", None)
            self.assertTrue(all(repo_in_shard(r) for r in repos))

        with patch.dict(os.environ, {"HARDCI_SHARD_TOTAL": "2", "HARDCI_SHARD_INDEX": "0"}):
            s0 = {r for r in repos if repo_in_shard(r)}
        with patch.dict(os.environ, {"HARDCI_SHARD_TOTAL": "2", "HARDCI_SHARD_INDEX": "1"}):
            s1 = {r for r in repos if repo_in_shard(r)}
        self.assertEqual(s0 & s1, set())
        self.assertEqual(s0 | s1, set(repos))
        self.assertGreater(len(s0), 10)
        self.assertGreater(len(s1), 10)

        overlay_src = inspect.getsource(gha_packager.build_gha_incremental_overlay)
        self.assertIn("ENV GOPROXY=file:///go/pkg/mod/cache/download", overlay_src)
        self.assertIn("ENV GOSUMDB=off", overlay_src)
        self.assertIn("ENV PNPM_STORE_DIR=/opt/npm-cache/pnpm-store", overlay_src)

    def test_v65_aux_workflow_per_job_heavy_skip_and_test_tamper_threshold(self) -> None:
        from cwci.gha_packager import select_auxiliary_workflows
        from cwci.gha_engine.verifier import _check_test_tamper

        with tempfile.TemporaryDirectory() as td:
            dest = Path(td)
            for side in ("wrong", "right"):
                wf_dir = dest / side / ".github" / "workflows"
                wf_dir.mkdir(parents=True, exist_ok=True)
                (wf_dir / "ci.yml").write_text("on: [push]\njobs:\n  unit:\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo ok\n", encoding="utf-8")
                # Auxiliary workflow with 1 heavy compile job + 2 lightweight jobs + 1 job needing the heavy job
                (wf_dir / "lint-and-build.yml").write_text(
                    "on: [push]\njobs:\n"
                    "  heavy-release:\n    runs-on: ubuntu-latest\n    steps:\n      - run: cargo build --release\n"
                    "  needs-heavy:\n    needs: heavy-release\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo after\n"
                    "  fmt:\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo fmt\n"
                    "  vet:\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo vet\n"
                    "  extra:\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo extra\n",
                    encoding="utf-8",
                )
                (wf_dir / "dependency-range.yml").write_text(
                    "on: [push]\njobs:\n  lowest:\n    runs-on: ubuntu-latest\n    steps:\n      - run: uv sync --resolution lowest-direct\n",
                    encoding="utf-8",
                )
            aux_wfs, aux_jobs = select_auxiliary_workflows(dest, ["ci.yml"], max_aux=2)
            self.assertEqual(aux_wfs, ["lint-and-build.yml"])
            self.assertEqual(aux_jobs["lint-and-build.yml"], ["extra", "fmt"])
            self.assertNotIn("heavy-release", aux_jobs["lint-and-build.yml"])
            self.assertNotIn("needs-heavy", aux_jobs["lint-and-build.yml"])

            # _check_test_tamper: minor refactor (55 -> 54) allowed on non-protected test file, gutting (55 -> 20) blocked
            base_dir = dest / "base"
            agent_dir = dest / "agent"
            (base_dir / "pkg").mkdir(parents=True)
            (agent_dir / "pkg").mkdir(parents=True)
            base_test = "package pkg\n" + "\n".join(f"require.Equal(t, {i}, {i})" for i in range(55)) + "\n"
            minor_test = "package pkg\n" + "\n".join(f"require.Equal(t, {i}, {i})" for i in range(54)) + "\n"
            gutted_test = "package pkg\n" + "\n".join(f"require.Equal(t, {i}, {i})" for i in range(20)) + "\n"
            (base_dir / "pkg" / "foo_test.go").write_text(base_test, encoding="utf-8")
            (agent_dir / "pkg" / "foo_test.go").write_text(minor_test, encoding="utf-8")
            ok, msg = _check_test_tamper(base_dir, agent_dir, ["pkg/foo_test.go"], [])
            self.assertTrue(ok, msg)

            (agent_dir / "pkg" / "foo_test.go").write_text(gutted_test, encoding="utf-8")
            ok2, msg2 = _check_test_tamper(base_dir, agent_dir, ["pkg/foo_test.go"], [])
            self.assertFalse(ok2)
            self.assertIn("gutted test assertions", msg2)

    def test_v66_empty_closure_fallback_filters_non_linux_docker_and_heavy_jobs(self) -> None:
        from cwci.gha_packager import select_target_workflows_and_jobs

        with tempfile.TemporaryDirectory() as td:
            dest = Path(td)
            wf_dir = dest / "wrong" / ".github" / "workflows"
            wf_dir.mkdir(parents=True, exist_ok=True)
            (wf_dir / "ci.yml").write_text(
                "on: [push]\njobs:\n"
                "  windows:\n    runs-on: windows-latest\n    steps:\n      - run: echo win\n"
                "  macos:\n    runs-on: macos-14\n    steps:\n      - run: echo mac\n"
                "  test-docker:\n    runs-on: ubuntu-latest\n    steps:\n      - run: docker build .\n"
                "  release-build:\n    runs-on: ubuntu-latest\n    steps:\n      - run: cargo build --release\n"
                "  unit:\n    runs-on: ubuntu-latest\n    steps:\n      - run: cargo test --lib\n"
                "  lint:\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo lint\n",
                encoding="utf-8",
            )
            row = {"repository": "org/demo", "workflows": {".github/workflows/ci.yml": "x"}}
            cands = [{"workflows": [{"workflow": ".github/workflows/ci.yml", "fault_jobs": [{"name": "Unmatched Dynamic Name", "conclusion": "failure"}]}]}]
            wfs, jobs_map, _ = select_target_workflows_and_jobs(dest, row, cands, {})
            self.assertEqual(wfs, ["ci.yml"])
            self.assertEqual(jobs_map["ci.yml"], ["lint", "unit"])

            # Verify Engine B aligns with ci-bench-test v2: official_tests.tar overlay is disabled by default
            import inspect
            from cwci import gha_packager
            pkg_src = inspect.getsource(gha_packager.publish_gha_task)
            self.assertIn('CWCI_GHA_ENABLE_OFFICIAL_TESTS_OVERLAY", "0"', pkg_src)
            rec_src = inspect.getsource(gha_packager.record_once_freeze_image)
            self.assertIn("max(7200,", rec_src)
            self.assertIn("timeout=1500", rec_src)

    def test_v612_airgap_verifier_internal_bridge_and_hard_topology_bonus(self) -> None:
        from cwci.gha_engine.runner_engine import EnginePaths, ensure_airgap_docker_shim
        from cwci.auditor import (
            fast_ci_dispatch_bonus,
            hard_topology_dispatch_bonus,
            interleave_diverse_rows,
            passes_full_log_hard_gate,
        )
        from cwci.gha_packager import select_auxiliary_workflows, select_target_workflows_and_jobs

        with tempfile.TemporaryDirectory() as td:
            ep = EnginePaths.from_env(root=Path(td) / "rt", shared_work_root=Path(td) / "work")
            shim = ensure_airgap_docker_shim(ep)
            txt = shim.read_text(encoding="utf-8")
            self.assertIn("network inspect --format '{{.Internal}}'", txt)
            self.assertIn("REFUSING to connect child container", txt)

            # Anti-overpruning: retain all 5 sibling test/clippy/fmt jobs in primary workflow + service-container aux wf
            dest = Path(td) / "repo"
            for side in ("wrong", "right"):
                wfd = dest / side / ".github" / "workflows"
                wfd.mkdir(parents=True, exist_ok=True)
                (wfd / "validate.yml").write_text(
                    "on: [push]\njobs:\n"
                    "  test_bin:\n    runs-on: ubuntu-latest\n    steps:\n      - run: cargo test --bin app\n"
                    "  clippy:\n    runs-on: ubuntu-latest\n    steps:\n      - run: cargo clippy --all-targets\n"
                    "  fmt:\n    runs-on: ubuntu-latest\n    steps:\n      - run: cargo fmt --check\n"
                    "  test_site:\n    runs-on: ubuntu-latest\n    steps:\n      - run: cargo test --test site\n"
                    "  test_ffi:\n    runs-on: ubuntu-latest\n    steps:\n      - run: cmake -B build && ctest --test-dir build\n",
                    encoding="utf-8",
                )
                (wfd / "db-migration.yml").write_text(
                    "on: [push]\njobs:\n"
                    "  pg-test:\n    runs-on: ubuntu-latest\n    services:\n      postgres:\n        image: postgres:17-alpine\n    steps:\n      - run: go test ./...\n",
                    encoding="utf-8",
                )
            row = {"repository": "org/multi", "workflows": {".github/workflows/validate.yml": "x"}}
            cands = [{"workflows": [{"workflow": ".github/workflows/validate.yml", "fault_jobs": [{"name": "test_site", "conclusion": "failure"}]}]}]
            wfs, jmap, _ = select_target_workflows_and_jobs(dest, row, cands, {})
            self.assertEqual(wfs, ["validate.yml"])
            self.assertEqual(jmap["validate.yml"], ["test_site"])
            _, jmap_with_sibs, _ = select_target_workflows_and_jobs(dest, row, cands, {}, include_siblings=True)
            self.assertEqual(jmap_with_sibs["validate.yml"], ["clippy", "fmt", "test_bin", "test_ffi", "test_site"])
            aux_wfs, aux_jmap = select_auxiliary_workflows(dest, ["validate.yml"], max_aux=3, max_jobs_per_aux=4)
            self.assertEqual(aux_wfs, ["db-migration.yml"])
            self.assertEqual(aux_jmap["db-migration.yml"], ["pg-test"])

        # Fast CI bonus disabled; hard topology bonus promotes multi-container/cascading/disjoint tasks & demotes 1-shot pinpointed bugs
        self.assertEqual(fast_ci_dispatch_bonus({"ci_job_duration_sec": 60}), 0.0)
        easy_local = {
            "repository": "org/easy-cli",
            "right": "bbb",
            "priority_score": 28.0,
            "fail_streak": 1,
            "workflows": {"ci.yml": "1"},
            "log_patch_disjoint_ratio": 0.0,
            "non_test_files_count": 3,
            "total_changes": 40,
            "hard_categories": ["a"],
        }
        hard_multidb = {
            "repository": "org/gorm-multidb",
            "right": "aaa",
            "priority_score": 24.0,
            "has_service_sidecar": True,
            "multi_failed_jobs": True,
            "fail_streak": 3,
            "log_patch_disjoint_ratio": 0.5,
            "non_test_files_count": 2,
            "total_changes": 84,
            "hard_categories": ["a"],
        }
        self.assertLess(hard_topology_dispatch_bonus(easy_local), 0.0)
        self.assertGreaterEqual(hard_topology_dispatch_bonus(hard_multidb), 20.0)
        self.assertFalse(passes_full_log_hard_gate(easy_local))
        self.assertTrue(passes_full_log_hard_gate(hard_multidb))

        ordered = interleave_diverse_rows([easy_local, hard_multidb])
        self.assertEqual(ordered[0]["repository"], "org/gorm-multidb")

    def test_v615_protected_test_allows_pure_additive_regression_test(self) -> None:
        from cwci.gha_engine.verifier import _check_test_tamper

        with tempfile.TemporaryDirectory() as td:
            base_dir = Path(td) / "base"
            agent_dir = Path(td) / "agent"
            (base_dir / "pkg").mkdir(parents=True)
            (agent_dir / "pkg").mkdir(parents=True)
            orig = "package pkg\n\nimport \"testing\"\n\nfunc TestOld(t *testing.T) {\n\trequire.Equal(t, 1, 1)\n}\n"
            added = (
                "package pkg\n\nimport (\n\t\"sync\"\n\t\"testing\"\n)\n\n"
            )
            # Pure line-preserving addition (insertions only)
            pure_add = (
                "package pkg\n\nimport \"testing\"\n\nfunc TestOld(t *testing.T) {\n\trequire.Equal(t, 1, 1)\n}\n\n"
                "func TestNewConcurrent(t *testing.T) {\n\trequire.Equal(t, 2, 2)\n}\n"
            )
            tampered = "package pkg\n\nimport \"testing\"\n\nfunc TestOld(t *testing.T) {\n\trequire.Equal(t, 1, 2)\n}\n"
            (base_dir / "pkg" / "a_test.go").write_text(orig, encoding="utf-8")

            # Pure addition to protected file -> allowed
            (agent_dir / "pkg" / "a_test.go").write_text(pure_add, encoding="utf-8")
            ok, msg = _check_test_tamper(base_dir, agent_dir, ["pkg/a_test.go"], ["pkg/a_test.go"])
            self.assertTrue(ok, msg)

            # Modifying any existing line in protected file -> blocked
            (agent_dir / "pkg" / "a_test.go").write_text(tampered, encoding="utf-8")
            ok2, msg2 = _check_test_tamper(base_dir, agent_dir, ["pkg/a_test.go"], ["pkg/a_test.go"])
            self.assertFalse(ok2)
            self.assertIn("protected fail_sha test file", msg2)

            # Adding t.Skip even in pure addition -> still blocked
            skip_add = pure_add + "\nfunc TestSkipped(t *testing.T) { t.Skip(\"x\") }\n"
            (agent_dir / "pkg" / "a_test.go").write_text(skip_add, encoding="utf-8")
            ok3, msg3 = _check_test_tamper(base_dir, agent_dir, ["pkg/a_test.go"], ["pkg/a_test.go"])
            self.assertFalse(ok3)
            self.assertIn("suppression marker", msg3)

    def test_record_dependency_seed_is_pair_scoped(self):
        with tempfile.TemporaryDirectory() as td, patch.object(gha_packager.core, "ROOT", Path(td)):
            row = {"repository": "Rust/Example", "wrong": "a" * 40, "right": "b" * 40}
            self.assertEqual(gha_packager._dependency_seed_mount(row), [])
            folder = Path(td) / "harbor-intake/dependency-seeds/rust__example" / (row["wrong"] + ".." + row["right"])
            folder.mkdir(parents=True)
            (folder / "READY").touch()
            self.assertEqual(gha_packager._dependency_seed_mount(row), ["-v", f"{folder}:/_cwci_seed:ro"])
            routes = gha_packager._warm_no_proxy("localhost,mirrors.nju.edu.cn,pypi.org,static.crates.io").split(",")
            self.assertIn("localhost", routes)
            self.assertIn("mirrors.nju.edu.cn", routes)
            self.assertNotIn("static.crates.io", routes)
            self.assertNotIn("pypi.org", routes)
            import os
            with patch.dict(os.environ, {"CWCI_WARM_DIRECT_PACKAGE_HOSTS": "1"}):
                direct_routes = gha_packager._warm_no_proxy("localhost,pypi.org").split(",")
                self.assertIn("static.crates.io", direct_routes)
                self.assertEqual(direct_routes.count("pypi.org"), 1)

    def test_v620_resolve_container_reachable_proxy_rejects_loopback_traps(self) -> None:
        self.assertEqual(
            gha_packager._resolve_container_reachable_proxy({"CWCI_GHA_RECORD_PROXY": "http://192.168.251.1:17896"}),
            "http://192.168.251.1:17896",
        )
        with (
            patch("cwci.gha_packager.Path.is_file", return_value=False),
            patch("socket.create_connection", side_effect=OSError("unreachable")),
        ):
            self.assertEqual(
                gha_packager._resolve_container_reachable_proxy(
                    {"https_proxy": "http://127.0.0.2:7896", "HTTP_PROXY": "http://127.0.0.1:18297"}
                ),
                "",
            )
            self.assertEqual(
                gha_packager._resolve_container_reachable_proxy(
                    {"https_proxy": "http://127.0.0.2:7896", "CWCI_HOST_BRIDGE_PROXY": "http://10.123.0.1:17896"}
                ),
                "http://10.123.0.1:17896",
            )

    def test_v620_write_record_service_docker_shim_connects_net_and_fast_innodb(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            cnf = td_p / "fast_innodb.cnf"
            cnf.write_text("[mysqld]\n", encoding="utf-8")
            shim = gha_packager._write_record_service_docker_shim(
                td_p / "shim_bin", "abc123def456", "cwci-rec-abc123def456", cnf
            )
            self.assertTrue(shim.is_file())
            txt = shim.read_text(encoding="utf-8")
            self.assertIn('cwci.gha.rec_svc=$RUN_LABEL', txt)
            self.assertIn('network connect "$net_name" "$REC_CONTAINER"', txt)
            self.assertIn('HAS_FAST_INNODB="1"', txt)
            self.assertIn('zz-ci-fast.cnf:ro', txt)

    def test_v621_php_extensions_and_auto_assign_workflow_filter(self) -> None:
        from cwci.gha_engine.normalizer import CLOUD_WORKFLOW_FILE_RE

        self.assertTrue(CLOUD_WORKFLOW_FILE_RE.search("auto-assign.yml"))
        self.assertTrue(CLOUD_WORKFLOW_FILE_RE.search("pr-labeler.yaml"))
        self.assertFalse(CLOUD_WORKFLOW_FILE_RE.search("tests-mysql.yml"))
        with tempfile.TemporaryDirectory() as td:
            ctx = Path(td)
            eco = {"primary": "php", "tools": {"php": "8.3"}, "order": ["php"], "apt_packages": []}
            logf = (ctx / "build.log").open("w")
            try:
                gha_packager.generate_gha_dockerfile(ctx, eco, lambda ref, log: ref, logf)
            finally:
                logf.close()
            df = (ctx / "Dockerfile").read_text(encoding="utf-8")
            self.assertIn("php-bcmath", df)
            self.assertIn("php-mysql", df)
            self.assertIn("apt-cache policy", df)
            self.assertIn("Candidate: [0-9]", df)
            self.assertIn("build-essential", df)
            self.assertIn("pkg-config", df)
            self.assertIn("ln -sfn /go /root/go", df)

    def test_v623_java_proxy_opts_mock_dns_and_docker_sibling_filter(self) -> None:
        from cwci import packager as _packager

        jopts = gha_packager._java_proxy_tool_options("http://192.168.227.1:17896")
        self.assertIn("-Dhttps.proxyHost=192.168.227.1", jopts)
        self.assertIn("-Dhttps.proxyPort=17896", jopts)
        self.assertEqual(gha_packager._java_proxy_tool_options(""), "")

        # Mock single-label unit-test host must NOT trigger nop_offline_env_error, real FQDN MUST
        self.assertIsNone(_packager.OFFLINE_ENV_ERROR_RE.search('dial tcp: lookup c2 on 127.0.0.11:53: no such host'))
        self.assertIsNotNone(_packager.OFFLINE_ENV_ERROR_RE.search('dial tcp: lookup proxy.golang.org on 127.0.0.11:53: no such host'))

        # Docker-in-job sibling should be skipped; normal services: DB job must be kept
        self.assertFalse(gha_packager._is_job_offline_sibling_candidate(
            "docker-smoke", {"name": "docker image smoke", "runs-on": "ubuntu-latest", "steps": [{"run": "docker run test"}]}
        ))
        self.assertTrue(gha_packager._is_job_offline_sibling_candidate(
            "backend", {"name": "Backend", "runs-on": "ubuntu-latest", "services": {"postgres": {"image": "postgres:16"}}, "steps": [{"run": "go test ./..."}]}
        ))

    def test_v624_system_seed_repos_pass_hard_gate_and_golangci_gopath_symlink(self) -> None:
        from cwci.auditor import hard_topology_dispatch_bonus, passes_full_log_hard_gate

        rollup_like = {
            "repository": "rollup/rollup",
            "workflows": {".github/workflows/ci.yml": "p"},
            "non_test_files_count": 1,
            "total_changes": 21,
            "fail_streak": 2,
            "hard_categories": ["compiler_abi_codegen", "monorepo_multi_module"],
        }
        self.assertTrue(passes_full_log_hard_gate(rollup_like))
        self.assertGreaterEqual(hard_topology_dispatch_bonus(rollup_like), 11.0)
        with tempfile.TemporaryDirectory() as td:
            ctx = Path(td)
            eco = {"primary": "go", "tools": {"go": "1.24"}, "order": ["go"], "apt_packages": []}
            logf = (ctx / "build.log").open("w")
            try:
                gha_packager.generate_gha_dockerfile(ctx, eco, lambda ref, log: ref, logf)
            finally:
                logf.close()
            df = (ctx / "Dockerfile").read_text(encoding="utf-8")
            self.assertIn("golangci-lint /go/bin/golangci-lint", df)

    def test_v625_gh_cache_delete_neutralized_and_crlf_apply_patch(self) -> None:
        from cwci.gha_engine.verifier import _apply_patch

        with tempfile.TemporaryDirectory() as td:
            repo = Path(td) / "repo"
            (repo / ".github" / "workflows").mkdir(parents=True)
            (repo / ".github" / "workflows" / "ci.yml").write_text(
                "name: CI\non: [push]\njobs:\n  t:\n    runs-on: ubuntu-latest\n    steps:\n"
                "      - run: |\n          gh cache delete ci-build-1-node-24\n          echo ok\n",
                encoding="utf-8",
            )
            out = Path(td) / "out"
            normalize_repo_workflows(repo, out, runner_label="ci-runner", online_record_mode=True)
            txt = (out / "ci.yml").read_text(encoding="utf-8")
            self.assertIn("[cwci offline R3] skipped GitHub cloud cache API command", txt)
            self.assertIn("echo ok", txt)

            # CRLF-safe _apply_patch fallback
            gdir = Path(td) / "git_crlf"
            gdir.mkdir()
            (gdir / "a.sql").write_bytes(b"line1\r\nline2\r\nline3\r\n")
            subprocess.run(["git", "init", "-q"], cwd=gdir, check=True)
            subprocess.run(["git", "add", "a.sql"], cwd=gdir, check=True)
            subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "init"], cwd=gdir, check=True)
            lf_patch = "--- a/a.sql\n+++ b/a.sql\n@@ -1,3 +1,3 @@\n line1\n-line2\n+line2_fixed\n line3\n"
            ok, msg = _apply_patch(gdir, lf_patch)
            self.assertTrue(ok, msg)
            self.assertIn("line2_fixed", (gdir / "a.sql").read_text(encoding="utf-8"))

    def test_v626_composite_action_rewritten_steps_always_carry_shell_bash(self) -> None:
        import yaml
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td) / "repo"
            (repo / ".github" / "workflows").mkdir(parents=True)
            (repo / ".github" / "actions" / "install-app").mkdir(parents=True)
            (repo / ".github" / "workflows" / "ci.yml").write_text(
                "name: CI\non: [push]\njobs:\n  t:\n    runs-on: ubuntu-latest\n    steps:\n"
                "      - uses: ./.github/actions/install-app\n",
                encoding="utf-8",
            )
            (repo / ".github" / "actions" / "install-app" / "action.yml").write_text(
                "name: Install\nruns:\n  using: composite\n  steps:\n"
                "    - uses: actions/setup-node@v4\n"
                "    - uses: pnpm/action-setup@v4\n"
                "    - run: pnpm test\n      shell: bash\n",
                encoding="utf-8",
            )
            out = Path(td) / "out"
            normalize_repo_workflows(
                repo, out, runner_label="ci-runner", use_prebaked_toolchains=True, normalize_local_actions_in_place=True
            )
            act_doc = yaml.safe_load((repo / ".github" / "actions" / "install-app" / "action.yml").read_text(encoding="utf-8"))
            for st in act_doc["runs"]["steps"]:
                if "run" in st:
                    self.assertEqual(st.get("shell"), "bash", f"Missing shell on composite step: {st}")

    def test_v627_rule63_optional_sibling_prune_and_windows_matrix_and_apt_lists(self) -> None:
        import inspect
        import yaml
        from cwci import gha_packager
        from cwci.gha_packager import (
            _detect_failed_optional_sibling_jobs,
            _is_job_offline_sibling_candidate,
        )

        # 1. /var/lib/apt/lists MUST NOT be deleted in sanitize_script (fixes offline apt-get install in helper scripts like CPython)
        rec_src = inspect.getsource(gha_packager.record_once_freeze_image)
        inc_src = inspect.getsource(gha_packager.build_gha_incremental_overlay)
        self.assertNotIn("apt/archives/* /var/lib/apt/lists/*", rec_src)
        self.assertNotIn("apt/archives/* /var/lib/apt/lists/*", inc_src)
        self.assertIn("ls /var/lib/apt/lists/*_Packages", rec_src)
        self.assertIn("ls /var/lib/apt/lists/*_Packages", inc_src)

        # 2. _is_job_offline_sibling_candidate rejects gitleaks, cargo-audit, windows-cross, avx512
        self.assertFalse(_is_job_offline_sibling_candidate("gitleaks", {"runs-on": "ubuntu-latest", "steps": [{"uses": "gitleaks/gitleaks-action@v2"}]}))
        self.assertFalse(_is_job_offline_sibling_candidate("audit", {"runs-on": "ubuntu-latest", "steps": [{"run": "cargo install cargo-audit --locked"}]}))
        self.assertFalse(_is_job_offline_sibling_candidate("windows-cross", {"runs-on": "ubuntu-latest", "steps": [{"run": "cargo build"}]}))
        self.assertFalse(_is_job_offline_sibling_candidate("build-avx512", {"runs-on": "ubuntu-latest", "steps": [{"run": "mvn test"}]}))

        # 3. Normalizer prunes Windows MSVC / macOS matrix include entries keyed by name/toolset/osx_arch
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td) / "repo"
            (repo / ".github" / "workflows").mkdir(parents=True)
            (repo / ".github" / "workflows" / "Build.yml").write_text(
                "name: CI build\non: [push]\njobs:\n  build:\n    runs-on: ${{ matrix.os }}\n"
                "    strategy:\n      matrix:\n        include:\n"
                "          - name: 'Windows MSVC'\n            toolset: msvc\n            msvc_arch: x64\n"
                "          - name: 'ubuntu-24.04'\n            os: ubuntu-24.04\n            compiler: g++-13\n"
                "    steps:\n      - run: echo ok\n",
                encoding="utf-8",
            )
            out = Path(td) / "out"
            normalize_repo_workflows(repo, out, runner_label="ci-runner")
            doc = yaml.safe_load((out / "Build.yml").read_text(encoding="utf-8"))
            inc = doc["jobs"]["build"]["strategy"]["matrix"]["include"]
            self.assertEqual(len(inc), 1)
            self.assertEqual(inc[0]["name"], "ubuntu-24.04")

            # 4. Rule 6.3 detects offline-broken optional sibling jobs while NEVER touching required target jobs
            dest = Path(td) / "build"
            (dest / "wrong" / ".github" / "workflows").mkdir(parents=True)
            (dest / "wrong" / ".github" / "workflows" / "test-rust.yml").write_text(
                "name: Test Rust\non: [push]\njobs:\n"
                "  test:\n    runs-on: ubuntu-latest\n    steps:\n      - run: cargo test\n"
                "  check-dsl-schema:\n    runs-on: ubuntu-latest\n    steps:\n      - run: cargo run\n"
                "  check-features:\n    runs-on: ubuntu-latest\n    steps:\n      - run: cargo hack\n",
                encoding="utf-8",
            )
            ci_log = (
                "[Test Rust / test (ubuntu-latest)] Job Completed with Status: Failed\n"
                "|   failed to GET hwloc source: Temporary failure in name resolution\n"
                "[Test Rust / check-dsl-schema] Failed: Build DSL schema check\n"
                "[Test Rust / check-dsl-schema] Job Completed with Status: Failed\n"
                "[Test Rust / check-features] Failed: Run cargo hack\n"
                "[Test Rust / check-features] Job Completed with Status: Failed\n"
            )
            pruned = _detect_failed_optional_sibling_jobs(
                dest,
                {"test-rust.yml": ["check-dsl-schema", "check-features"]},
                {"test-rust.yml": ["test", "check-dsl-schema", "check-features"]},
                ci_log,
                [
                    "[Test Rust / test (ubuntu-latest)] Job Completed with Status: Failed",
                    "[Test Rust / check-dsl-schema] Job Completed with Status: Failed",
                    "[Test Rust / check-features] Job Completed with Status: Failed",
                ],
                "nop_offline_env_error",
            )
            self.assertEqual(pruned, {"test-rust.yml": ["check-dsl-schema", "check-features"]})

    def test_v628_no_filtered_out_infinite_loop_and_sanitize_kills_lingering_procs(self) -> None:
        import inspect
        from cwci import gha_packager, packager
        from cwci.gha_engine import runner_engine

        # 1. packager.run_image_queue never loops on gha_prefiltered_v6 filtered_out rows after compiler hash updates
        q_src = inspect.getsource(packager.run_image_queue)
        self.assertIn('and not status.get("gha_prefiltered_v6")', q_src)
        b_src = inspect.getsource(gha_packager.build_gha_image)
        self.assertIn('previous["compiler"] = compiler_version', b_src)

        # 2. record_once sanitize_script switches to `/` and kills lingering /_rec procs before rm -rf; restores clean repo after warm-gha.sh
        rec_src = inspect.getsource(gha_packager.record_once_freeze_image)
        self.assertIn("git -C /_rec/repo checkout -- .", rec_src)
        self.assertIn("DOTNET_GCHeapHardLimit=0x100000000", rec_src)
        self.assertIn("cd /", rec_src)
        self.assertIn("local_action_server", rec_src)

        # 3. runner_engine also caps .NET 8 virtual heap on 500GB/128-core hosts
        re_src = inspect.getsource(runner_engine)
        self.assertIn('env["DOTNET_GCHeapHardLimit"] = "0x100000000"', re_src)
        from cwci.gha_engine import normalizer
        self.assertIn("gradle/actions/setup-gradle", normalizer.CORE_PREBAKED_SETUP_ACTIONS)
        self.assertIn("gradle/gradle-build-action", normalizer.CORE_PREBAKED_SETUP_ACTIONS)

    def test_v630_aggregator_needs_prunes_offline_impossible_and_redis_action(self) -> None:
        from cwci.gha_packager import select_target_workflows_and_jobs

        with tempfile.TemporaryDirectory() as td:
            dest = Path(td)
            wf_dir = dest / "wrong" / ".github" / "workflows"
            wf_dir.mkdir(parents=True)
            (wf_dir / "ci.yml").write_text(
                "name: CI\non: [push]\njobs:\n"
                "  build:\n    runs-on: ubuntu-latest\n    steps:\n      - run: pnpm build\n"
                "  test:\n    needs: build\n    runs-on: ubuntu-latest\n    steps:\n      - run: pnpm test\n"
                "  test-docker:\n    needs: build\n    runs-on: ubuntu-latest\n    steps:\n      - run: docker build .\n"
                "  cypress-cache:\n    runs-on: ubuntu-latest\n    steps:\n      - run: cypress install\n"
                "  e2e-ui:\n    needs: [build, cypress-cache]\n    runs-on: ubuntu-latest\n    steps:\n      - run: pnpm e2e-ui\n"
                "  cleanup:\n    needs: [build, test, test-docker, cypress-cache, e2e-ui]\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo done\n",
                encoding="utf-8",
            )
            row = {"repository": "verdaccio/verdaccio", "workflows": {".github/workflows/ci.yml": "x"}}
            scope = {
                "workflows": {
                    "wrong": {
                        ".github/workflows/ci.yml": {
                            "jobs": {
                                "test": {"protected_historical_failure": True},
                                "cleanup": {"protected_historical_failure": True},
                            }
                        }
                    }
                }
            }
            opt_sibs: dict = {}
            cands = [{"workflows": [{"workflow": ".github/workflows/ci.yml", "fault_jobs": [{"name": "test", "conclusion": "failure"}]}]}]
            wfs, jmap, _ = select_target_workflows_and_jobs(dest, row, cands, scope, optional_siblings_out=opt_sibs)
            self.assertEqual(wfs, ["ci.yml"])
            self.assertIn("build", jmap["ci.yml"])
            self.assertIn("test", jmap["ci.yml"])
            self.assertNotIn("test-docker", jmap["ci.yml"])
            self.assertNotIn("cypress-cache", jmap["ci.yml"])
            self.assertNotIn("e2e-ui", jmap["ci.yml"])

            # Verify actions-setup-redis rewrites to local redis-server daemonize
            repo = Path(td) / "redis_repo"
            (repo / ".github" / "workflows").mkdir(parents=True)
            (repo / ".github" / "workflows" / "test.yml").write_text(
                "name: Test\non: [push]\njobs:\n  t:\n    runs-on: ubuntu-latest\n    steps:\n"
                "      - uses: shogo82148/actions-setup-redis@v1\n"
                "      - run: redis-cli ping\n",
                encoding="utf-8",
            )
            out = Path(td) / "out"
            normalize_repo_workflows(repo, out, runner_label="ci-runner")
            txt = (out / "test.yml").read_text(encoding="utf-8")
            self.assertIn("redis-server --daemonize yes", txt)

            # Verify linter SECRET_OR_LOCAL_RE blocks real host paths but allows relative repo paths like tests/Feature/Users/Api/
            from cwci.linter import SECRET_OR_LOCAL_RE
            self.assertIsNotNone(SECRET_OR_LOCAL_RE.search('"/Users/alice/work"'))
            self.assertIsNotNone(SECRET_OR_LOCAL_RE.search('"/home/jiangty9/foo"'))
            self.assertIsNone(SECRET_OR_LOCAL_RE.search('"tests/Feature/Users/Api/CreateUsersTest.php"'))
            self.assertIsNone(SECRET_OR_LOCAL_RE.search('"src/home/dashboard/index.test.ts"'))

    def test_v632_network_prune_noop_and_rustup_target_add(self) -> None:
        import inspect
        from cwci import gha_packager
        from cwci.gha_engine import runner_engine

        # 1. Both airgap_docker_shim and record_service shim ignore `docker network prune` to prevent parallel-job race
        self.assertIn('= "prune"', inspect.getsource(runner_engine))
        self.assertIn('= "prune"', inspect.getsource(gha_packager._write_record_service_docker_shim))
        self.assertIn("rustup target add", inspect.getsource(gha_packager.record_once_freeze_image))

        # 2. Offline normalizer neutralizes `rustup target add wasm32-unknown-unknown`
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td) / "repo"
            (repo / ".github" / "workflows").mkdir(parents=True)
            (repo / ".github" / "workflows" / "ci.yml").write_text(
                "name: CI\non: [push]\njobs:\n  rust:\n    runs-on: ubuntu-latest\n    steps:\n"
                "      - run: |\n          rustup target add wasm32-unknown-unknown\n          cargo test\n",
                encoding="utf-8",
            )
            out = Path(td) / "out"
            normalize_repo_workflows(repo, out, runner_label="ci-runner", online_record_mode=False)
            txt = (out / "ci.yml").read_text(encoding="utf-8")
            self.assertIn("pre-baked toolchain/pkg skipped: rustup target add wasm32-unknown-unknown", txt)
            self.assertIn("cargo test", txt)
        self.assertGreaterEqual(gha_packager.MAX_VERIFIER_SEC, 1200.0)

    def test_v634_matrix_pin_never_overwrites_disjoint_job_axis(self) -> None:
        import yaml
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td) / "repo"
            (repo / ".github" / "workflows").mkdir(parents=True)
            (repo / ".github" / "workflows" / "tests.yml").write_text(
                "name: tests\non: [push]\njobs:\n"
                "  mysql:\n    runs-on: ubuntu-latest\n    strategy:\n      matrix:\n        dbversion: ['mysql:8', 'mysql:9']\n    steps:\n      - run: echo mysql\n"
                "  mariadb:\n    runs-on: ubuntu-latest\n    strategy:\n      matrix:\n        dbversion: ['mariadb:10.11', 'mariadb:11.4']\n    steps:\n      - run: echo mariadb\n",
                encoding="utf-8",
            )
            out = Path(td) / "out"
            normalize_repo_workflows(
                repo, out, runner_label="ci-runner",
                matrix_pin={"dbversion": ["mysql:9", "postgres:latest"]},
            )
            doc = yaml.safe_load((out / "tests.yml").read_text(encoding="utf-8"))
            self.assertEqual(doc["jobs"]["mysql"]["strategy"]["matrix"]["dbversion"], ["mysql:9"])
            self.assertEqual(doc["jobs"]["mariadb"]["strategy"]["matrix"]["dbversion"], ["mariadb:10.11"])
        from cwci import gha_packager, publisher
        import inspect
        self.assertGreaterEqual(gha_packager.MAX_VERIFIER_SEC, 1500.0)
        self.assertIn("existing_pairs", inspect.getsource(publisher))

    def test_v636_prebuild_drops_infeasible_optional_sibling_instead_of_rejecting_repo(self) -> None:
        from cwci import gha_packager
        wf_text = (
            "name: CI\non: [push]\njobs:\n"
            "  test:\n    runs-on: ubuntu-latest\n    steps:\n      - run: pytest tests/\n"
            "  benchmark:\n    runs-on: ubuntu-latest\n    steps:\n      - run: sudo modprobe tls && pytest bench/\n"
        )
        jobs_map = {"ci-cd.yml": ["benchmark", "test"]}
        opt_siblings = {"ci-cd.yml": ["benchmark"]}
        infeas = gha_packager._filter_infeasible_optional_siblings(
            wf_text, "aio-libs/aiohttp", "ci-cd.yml", jobs_map, opt_siblings
        )
        self.assertIsNone(infeas)
        self.assertEqual(jobs_map["ci-cd.yml"], ["test"])
        self.assertNotIn("ci-cd.yml", opt_siblings)

        # Required failing job that itself runs modprobe tls must still be rejected
        jobs_map_req = {"ci-cd.yml": ["benchmark"]}
        opt_none: dict[str, list[str]] = {}
        infeas2 = gha_packager._filter_infeasible_optional_siblings(
            wf_text, "aio-libs/aiohttp", "ci-cd.yml", jobs_map_req, opt_none
        )
        self.assertIsNotNone(infeas2)
        self.assertIn("kernel_priv_or_ebpf:benchmark", infeas2 or "")

    def test_v637_aggregator_ignores_needs_names_and_skips_container_arch_siblings(self) -> None:
        from cwci import gha_packager
        with tempfile.TemporaryDirectory() as td:
            dest = Path(td) / "repo"
            for side in ("wrong", "right"):
                wfd = dest / side / ".github" / "workflows"
                wfd.mkdir(parents=True, exist_ok=True)
                (wfd / "ci-cd.yml").write_text(
                    "name: CI\non: [push]\njobs:\n"
                    "  pre-setup:\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo ok\n"
                    "  test:\n    runs-on: ubuntu-latest\n    steps:\n      - run: pytest\n"
                    "  autobahn:\n    name: Autobahn testsuite (${{ matrix.py }})\n    runs-on: ubuntu-latest\n    needs: [pre-setup]\n    steps:\n      - run: pytest autobahn\n"
                    "  benchmark:\n    runs-on: ubuntu-latest\n    steps:\n      - run: sudo modprobe tls\n"
                    "      - uses: CodSpeedHQ/action@v5\n"
                    "  check:\n    runs-on: ubuntu-latest\n    needs: [pre-setup, test, autobahn, benchmark]\n    steps:\n      - run: echo all green\n",
                    encoding="utf-8",
                )
            row = {"repository": "aio-libs/aiohttp", "workflows": {".github/workflows/ci-cd.yml": "x"}}
            cands = [{"workflows": [{"workflow": ".github/workflows/ci-cd.yml", "fault_jobs": [
                {"name": "Autobahn testsuite (3.14)", "conclusion": "failure"},
                {"name": "check", "conclusion": "failure"},
            ]}]}]
            opt: dict[str, list[str]] = {}
            wfs, jmap, _ = gha_packager.select_target_workflows_and_jobs(dest, row, cands, {}, optional_siblings_out=opt)
            self.assertEqual(wfs, ["ci-cd.yml"])
            self.assertIn("autobahn", jmap["ci-cd.yml"])
            self.assertNotIn("benchmark", jmap["ci-cd.yml"])
            self.assertNotIn("check", jmap["ci-cd.yml"])
        self.assertFalse(gha_packager._is_job_offline_sibling_candidate("container-arm64", {"runs-on": "ubuntu-latest", "steps": [{"run": "echo hi"}]}))
        self.assertFalse(gha_packager._is_job_offline_sibling_candidate("container-riscv64", {"runs-on": "ubuntu-latest", "steps": [{"run": "echo hi"}]}))
        self.assertFalse(gha_packager._is_job_offline_sibling_candidate("build-appimage", {"runs-on": "ubuntu-latest", "steps": [{"run": "echo appimage"}]}))
        self.assertFalse(gha_packager._is_job_offline_sibling_candidate("zizmor", {"runs-on": "ubuntu-latest", "steps": [{"run": "uv run zizmor ."}]}))
        self.assertFalse(gha_packager._is_job_offline_sibling_candidate("tests-lowest-direct", {"runs-on": "ubuntu-latest", "steps": [{"run": "pytest"}]}))
        import inspect
        self.assertIn("rustup component add rustfmt clippy", inspect.getsource(gha_packager.record_once_freeze_image))
        rec_src = inspect.getsource(gha_packager.record_once_freeze_image)
        self.assertIn("rustup show active-toolchain", rec_src)
        self.assertIn("-maxdepth 5 -name package-lock.json", rec_src)
        self.assertIn("find /_rec/wrong_warm -maxdepth 5 -name package-lock.json", rec_src)
        inc_src = inspect.getsource(gha_packager.build_gha_incremental_overlay)
        self.assertIn("npm_config_prefer_offline=false", inc_src)
        self.assertIn("NPM_CONFIG_REGISTRY=", inc_src)

    def test_v644_subdir_cargo_digest_service_override_and_cache_aux_filter(self) -> None:
        import inspect
        from cwci import gha_packager

        # 1. warm-gha.sh warms nested Cargo.toml workspaces (e.g. decompiler/Cargo.toml)
        warm_src = gha_packager._build_warm_script({"tools": {"rust": "1.90"}, "order": ["rust"]})
        self.assertIn("-maxdepth 4 -name Cargo.toml", warm_src)

        # 2. select_auxiliary_workflows skips cache-warmup / cache-cleanup workflows
        with tempfile.TemporaryDirectory() as td:
            dest = Path(td) / "repo"
            for side in ("wrong", "right"):
                wfd = dest / side / ".github" / "workflows"
                wfd.mkdir(parents=True, exist_ok=True)
                (wfd / "ci.yml").write_text("name: CI\non: [push]\njobs:\n  test:\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo ok\n", encoding="utf-8")
                (wfd / "ci-cache-warmup.yml").write_text("name: Warmup\non: [push]\njobs:\n  warm:\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo warm\n", encoding="utf-8")
                (wfd / "cache-cleanup.yml").write_text("name: Cleanup\non: [push]\njobs:\n  clean:\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo clean\n", encoding="utf-8")
            aux_wfs, _ = gha_packager.select_auxiliary_workflows(dest, ["ci.yml"])
            self.assertNotIn("ci-cache-warmup.yml", aux_wfs)
            self.assertNotIn("cache-cleanup.yml", aux_wfs)

        # 3. @sha256: pinned service images strip digest for pull_ref & wire service_image_overrides into record_once
        build_src = inspect.getsource(gha_packager.build_gha_image)
        self.assertIn('svc_img.split("@sha256:", 1)[0]', build_src)
        self.assertIn("service_image_overrides=svc_overrides or None", build_src)
        rec_src = inspect.getsource(gha_packager.record_once_freeze_image)
        self.assertIn("service_image_overrides=service_image_overrides or None", rec_src)

        # 4. build_gha_incremental_overlay uses 24g RAM, CARGO_BUILD_JOBS=4, and checks alive before sanitize
        inc_src = inspect.getsource(gha_packager.build_gha_incremental_overlay)
        self.assertIn('"24g"', inc_src)
        self.assertIn("CARGO_BUILD_JOBS=4", inc_src)
        self.assertIn("{{.State.Running}} {{.State.OOMKilled}}", inc_src)

    def test_v645_repair_cap_2_and_non_target_sibling_pruning(self) -> None:
        import inspect
        from cwci import gha_packager

        self.assertLessEqual(gha_packager.MAX_GHA_REPAIR_ROUNDS, 2)
        self.assertEqual(gha_packager.MAX_GHA_SAME_SIG_RETRIES, 1)
        self.assertFalse(gha_packager._is_job_offline_sibling_candidate("miri", {"runs-on": "ubuntu-latest", "steps": [{"run": "cargo miri test"}]}))
        self.assertFalse(gha_packager._is_job_offline_sibling_candidate("docs-ci-gate", {"runs-on": "ubuntu-latest", "steps": [{"run": "echo docs"}]}))
        self.assertFalse(gha_packager._is_job_offline_sibling_candidate("build-documentation", {"runs-on": "ubuntu-latest", "steps": [{"run": "mkdocs build"}]}))
        self.assertFalse(gha_packager._is_job_offline_sibling_candidate("build-nightly", {"runs-on": "ubuntu-latest", "steps": [{"run": "cargo test"}]}))
        rec_src = inspect.getsource(gha_packager.record_once_freeze_image)
        self.assertNotIn("needed_by_passing", rec_src)
        self.assertIn("if not req_failed_jids and req_succeeded_jids and bad_opt_jids:", rec_src)
        self.assertIn("ln -s /usr/local/rustup /root/.rustup", rec_src)

    def test_v646_ci_bench_test_v2_alignment(self) -> None:
        import inspect
        from cwci import gha_packager, miner, packager

        # 1. Multiple failing jobs are ALL kept (+ needs closure), while unrelated passing siblings are omitted by default
        with tempfile.TemporaryDirectory() as td:
            dest = Path(td) / "repo"
            for side in ("wrong", "right"):
                wfd = dest / side / ".github" / "workflows"
                wfd.mkdir(parents=True, exist_ok=True)
                (wfd / "tests.yml").write_text(
                    "name: Tests\non: [push]\njobs:\n"
                    "  prep:\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo prep\n"
                    "  postgres:\n    runs-on: ubuntu-latest\n    needs: [prep]\n    steps:\n      - run: go test ./...\n"
                    "  mariadb:\n    runs-on: ubuntu-latest\n    steps:\n      - run: go test ./...\n"
                    "  docs:\n    runs-on: ubuntu-latest\n    steps:\n      - run: mkdocs build\n",
                    encoding="utf-8",
                )
            row = {"repository": "go-gorm/gorm", "workflows": {".github/workflows/tests.yml": "x"}}
            cands = [{"workflows": [{"workflow": ".github/workflows/tests.yml", "fault_jobs": [
                {"name": "postgres", "conclusion": "failure"},
                {"name": "mariadb", "conclusion": "failure"},
            ]}]}]
            wfs, jmap, _ = gha_packager.select_target_workflows_and_jobs(dest, row, cands, {})
            self.assertEqual(wfs, ["tests.yml"])
            self.assertEqual(jmap["tests.yml"], ["mariadb", "postgres", "prep"])
            self.assertNotIn("docs", jmap["tests.yml"])

        # 2. 2-control admission & ci-bench-test v2 anti-cheat defaults
        pub_src = inspect.getsource(gha_packager.publish_gha_task)
        self.assertIn('CWCI_GHA_PROTECT_TEST_FILES", "0"', pub_src)
        self.assertIn('CWCI_GHA_ENABLE_DEVELOPER_CONTROL", "0"', pub_src)
        self.assertIn('CWCI_GHA_MAX_AUX_WORKFLOWS", "0"', inspect.getsource(gha_packager.build_gha_image))
        self.assertIn('if cfg.get("developer_task") else (("nop", 0), ("oracle", 1))', inspect.getsource(packager.assess_controls))

        # 3. miner.vet_workflow_offline checks feasibility per Ubuntu job (not whole-YAML) & bumps COVERAGE_POLICY=5
        self.assertGreaterEqual(miner.COVERAGE_POLICY, 5)
        mixed_wf = (
            "name: CI\non: [push, pull_request]\njobs:\n"
            "  unit:\n    runs-on: ubuntu-latest\n    steps:\n      - run: pytest tests/\n"
            "  ebpf_bench:\n    runs-on: ubuntu-latest\n    steps:\n      - run: sudo modprobe tls\n"
            "  macos:\n    runs-on: macos-latest\n    steps:\n      - run: pytest\n"
        )
        self.assertEqual(miner.vet_workflow_offline(mixed_wf), 1)
        self.assertIsNotNone(gha_packager.GHA_UNFIXABLE_REPO_NET_FETCH_RE.search("CMake Error at _deps/catch2-subbuild/CMakeLists.txt"))
        self.assertIsNotNone(gha_packager.GHA_UNFIXABLE_REPO_NET_FETCH_RE.search("bash ci/install_mold.sh: curl https://github.com/rui314/mold"))

    def test_v649_probe_targets_patched_module_and_skips_lint_only(self) -> None:
        from cwci import gha_packager

        with tempfile.TemporaryDirectory() as td:
            repo = Path(td) / "repo"
            repo.mkdir()
            subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
            (repo / "internal" / "command").mkdir(parents=True)
            (repo / "internal" / "engine" / "planning").mkdir(parents=True)
            (repo / "internal" / "command" / "plan_test.go").write_text("package command\n", encoding="utf-8")
            (repo / "internal" / "engine" / "planning" / "plan_test.go").write_text("package planning\n", encoding="utf-8")
            (repo / "internal" / "engine" / "planning" / "plan_managed.go").write_text("package planning\n", encoding="utf-8")
            subprocess.run(["git", "add", "-A"], cwd=repo, check=True)
            subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "init"], cwd=repo, check=True)
            sha = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=repo, text=True).strip()

            patch = b"diff --git a/internal/engine/planning/plan_managed.go b/internal/engine/planning/plan_managed.go\n--- a/internal/engine/planning/plan_managed.go\n+++ b/internal/engine/planning/plan_managed.go\n@@ -1 +1,2 @@\n package planning\n+// fix\n"
            # 1. Pure lint/fmt job -> probe must be None (no false CHEAT_DETECTED_TEST_SKIP)
            lint_wf = {".github/workflows/go.yaml": "on: [push]\njobs:\n  fmt:\n    runs-on: ubuntu-latest\n    steps:\n      - run: gofmt -s -l .\n"}
            p_lint = gha_packager.build_auto_test_probe(
                repo / ".git", sha, patch, "plan_test.go failed", {"primary": "go"},
                workflow_texts=lint_wf, jobs_map={"go.yaml": ["fmt"]},
            )
            self.assertIsNone(p_lint)

            # 2. Scoped package test job -> probe must land in patched `internal/engine/planning/` despite basename `plan_test.go` existing at shallower `internal/command/`
            test_wf = {".github/workflows/exp.yml": "on: [push]\njobs:\n  exp-eng-tests:\n    runs-on: ubuntu-latest\n    steps:\n      - run: go test ./internal/engine/...\n"}
            p_test = gha_packager.build_auto_test_probe(
                repo / ".git", sha, patch, "plan_test.go failed", {"primary": "go"},
                workflow_texts=test_wf, jobs_map={"exp.yml": ["exp-eng-tests"]},
            )
            self.assertIsNotNone(p_test)
            self.assertIn("internal/engine/planning/cwci_runtime_probe_test.go", p_test["create_files"])

            # 3. gc.py must protect `accepted` hardci-gha:* images for 4h so eval-dind piping never races GC
            import inspect
            from cwci import gc
            gc_src = inspect.getsource(gc)
            self.assertIn('_read_json(a, {}).get("status") == "accepted" and (now - a.stat().st_mtime) < 14400', gc_src)

    def test_v651_monster_task_difficulty_floors_and_bonus(self) -> None:
        import json
        from cwci.auditor import hard_topology_dispatch_bonus

        pol = json.loads((Path(__file__).resolve().parents[1] / "configs" / "policy.json").read_text(encoding="utf-8"))
        self.assertGreaterEqual(pol["minimum_non_test_files"], 2)
        self.assertGreaterEqual(pol["minimum_non_test_lines"], 35)
        self.assertGreaterEqual(pol["minimum_developer_effective_lines"], 35)
        self.assertGreaterEqual(pol["maximum_ci_job_duration_sec"], 1200)

        monster_crystal = {
            "repository": "graphile/crystal",
            "workflows": {".github/workflows/lint.yml": "p"},
            "non_test_files_count": 7,
            "non_test_lines_count": 1174,
            "multi_failed_jobs": True,
            "log_patch_disjoint_ratio": 0.43,
        }
        small_oo = {
            "repository": "nvidia-nemo/labs-oo-agents",
            "workflows": {".github/workflows/ci.yml": "p"},
            "non_test_files_count": 3,
            "non_test_lines_count": 22,
            "fail_streak": 2,
            "log_patch_disjoint_ratio": 0.66,
        }
        self.assertGreater(hard_topology_dispatch_bonus(monster_crystal), hard_topology_dispatch_bonus(small_oo) + 30.0)

    def test_v652_install_action_path_typos_cosign_and_explicit_go_test_pkg(self) -> None:
        import subprocess
        import tempfile
        from cwci import gha_packager
        from cwci.gha_engine import normalizer

        with tempfile.TemporaryDirectory() as td:
            repo_root = Path(td) / "in_repo"
            src_wf = repo_root / ".github" / "workflows"
            out_wf = Path(td) / "out_wf"
            src_wf.mkdir(parents=True)
            (src_wf / "ci.yml").write_text(
                "on: [push]\n"
                "jobs:\n"
                "  test:\n"
                "    runs-on: ubuntu-latest\n"
                "    steps:\n"
                "      - uses: taiki-e/install-action@nextest\n"
                "      - uses: crate-ci/typos@v1.40.0\n"
                "      - uses: sigstore/cosign-installer@v3\n"
                "      - run: cargo nextest run --all\n"
                "  Create-Release:\n"
                "    runs-on: ubuntu-latest\n"
                "    steps:\n"
                "      - run: echo release\n"
                "  publish-helm-chart:\n"
                "    runs-on: ubuntu-latest\n"
                "    steps:\n"
                "      - run: echo helm\n",
                encoding="utf-8",
            )
            normalizer.normalize_repo_workflows(repo_root, out_wf)
            norm_txt = (out_wf / "ci.yml").read_text(encoding="utf-8")
            self.assertIn("/root/.install-action/bin", norm_txt)
            self.assertIn("GITHUB_PATH", norm_txt)
            self.assertNotIn("uses: crate-ci/typos", norm_txt)
            self.assertNotIn("uses: sigstore/cosign-installer", norm_txt)
            self.assertNotIn("Create-Release:", norm_txt)
            self.assertNotIn("publish-helm-chart:", norm_txt)

            # Explicit `go test ./internal/tofu` must probe `./internal/tofu` even when production patch is in `./internal/engine/planning`
            repo = Path(td) / "gorepo"
            (repo / "internal" / "engine" / "planning").mkdir(parents=True)
            (repo / "internal" / "tofu").mkdir(parents=True)
            (repo / "internal" / "engine" / "planning" / "drift_mark.go").write_text("package planning\n", encoding="utf-8")
            (repo / "internal" / "engine" / "planning" / "drift_mark_test.go").write_text("package planning\n", encoding="utf-8")
            (repo / "internal" / "tofu" / "context_plan2_test.go").write_text("package tofu\n", encoding="utf-8")
            subprocess.run(["git", "init", str(repo)], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            subprocess.run(["git", "-C", str(repo), "config", "user.email", "t@t"], check=True)
            subprocess.run(["git", "-C", str(repo), "config", "user.name", "t"], check=True)
            subprocess.run(["git", "-C", str(repo), "add", "."], check=True)
            subprocess.run(["git", "-C", str(repo), "commit", "-m", "init"], check=True, stdout=subprocess.DEVNULL)
            sha = subprocess.check_output(["git", "-C", str(repo), "rev-parse", "HEAD"], text=True).strip()
            patch = b"diff --git a/internal/engine/planning/drift_mark.go b/internal/engine/planning/drift_mark.go\n--- a/internal/engine/planning/drift_mark.go\n+++ b/internal/engine/planning/drift_mark.go\n@@ -1 +1,2 @@\n package planning\n+// fix\n"
            exp_wf = {".github/workflows/experimental-engine.yml": "on: [push]\njobs:\n  exp-eng-tests:\n    runs-on: ubuntu-latest\n    steps:\n      - run: TOFU_X_EXPERIMENTAL_RUNTIME=1 go test -v ./internal/tofu\n"}
            probe = gha_packager.build_auto_test_probe(
                repo / ".git", sha, patch, "", {"primary": "go"},
                workflow_texts=exp_wf, jobs_map={"experimental-engine.yml": ["exp-eng-tests"]},
            )
            self.assertIsNotNone(probe)
            self.assertIn("internal/tofu/cwci_runtime_probe_test.go", probe["create_files"])

            # v6.53: detect_repo_ecosystems adds canvas native build libs & record_once sets npm_config_nodedir
            import inspect
            rec_src = inspect.getsource(gha_packager.record_once_freeze_image)
            self.assertIn("npm_config_nodedir=/opt/node-headers", rec_src)
            self.assertIn("node-$_nver-headers.tar.gz", rec_src)
            bld_src = inspect.getsource(gha_packager.build_gha_image)
            self.assertIn("prebuild_anti_ai_poison_pill", bld_src)

    def test_v654_candidate_fault_jobs_beat_blanket_scope_and_match_matrix_templates(self) -> None:
        import tempfile
        from cwci import gha_packager

        with tempfile.TemporaryDirectory() as td:
            dest = Path(td)
            wf_dir = dest / "wrong" / ".github" / "workflows"
            wf_dir.mkdir(parents=True)
            # 1. Verdaccio-style `${{ matrix.* }}` job name + poisoned blanket scope_jobs (11/11 protected)
            (wf_dir / "ci.yml").write_text(
                "on: [push]\n"
                "jobs:\n"
                "  lint-and-format:\n    name: Lint & Format\n    runs-on: ubuntu-latest\n    steps: [{run: echo lint}]\n"
                "  build:\n    name: Build / ${{ matrix.os }} / Node ${{ matrix.node_version }}\n    runs-on: ${{ matrix.os }}\n    steps: [{run: echo build}]\n"
                "  test:\n    name: Test / ${{ matrix.os }} / Node ${{ matrix.node_version }} / ${{ matrix.suite }}\n    runs-on: ${{ matrix.os }}\n    needs: [lint-and-format, build]\n    steps: [{run: npm test}]\n"
                "  e2e-ui:\n    name: E2E UI (${{ matrix.shard }}/2)\n    runs-on: ubuntu-latest\n    needs: [lint-and-format, build]\n    steps: [{run: echo e2e}]\n"
                "  cypress-cache:\n    runs-on: ubuntu-latest\n    steps: [{run: echo cyp}]\n",
                encoding="utf-8",
            )
            poisoned_scope = {
                "workflows": {
                    "wrong": {
                        ".github/workflows/ci.yml": {
                            "jobs": {
                                j: {"protected_historical_failure": True}
                                for j in ("lint-and-format", "build", "test", "e2e-ui", "cypress-cache")
                            }
                        }
                    }
                }
            }
            cands = [{
                "workflows": [{
                    "workflow": ".github/workflows/ci.yml",
                    "fault_jobs": [
                        {"name": "Lint & Format", "conclusion": "success"},
                        {"name": "Build / ubuntu-latest / Node 24", "conclusion": "success"},
                        {"name": "Test / ubuntu-latest / Node 24 / ui", "conclusion": "failure"},
                        {"name": "E2E UI (1/2)", "conclusion": "success"},
                    ],
                }]
            }]
            wfs, jmap, _ = gha_packager.select_target_workflows_and_jobs(
                dest, {"workflows": {".github/workflows/ci.yml": "x"}}, cands, poisoned_scope, include_siblings=False,
            )
            self.assertEqual(wfs, ["ci.yml"])
            self.assertEqual(jmap["ci.yml"], ["build", "lint-and-format", "test"])

            # 2. Monty-style: non-Linux failures (`windows-latest`, `macos-latest`) + aggregator `check` ignored; only `test-rust` kept!
            (wf_dir / "monty.yml").write_text(
                "on: [push]\n"
                "jobs:\n"
                "  lint:\n    runs-on: ubuntu-latest\n    steps: [{run: echo lint}]\n"
                "  test-rust:\n    runs-on: ubuntu-latest\n    steps: [{run: cargo test}]\n"
                "  test-rust-os:\n    name: test rust on ${{ matrix.os }}\n    runs-on: ${{ matrix.os }}\n    steps: [{run: cargo test}]\n"
                "  fuzz:\n    runs-on: ubuntu-latest\n    steps: [{run: cargo fuzz}]\n"
                "  miri:\n    runs-on: ubuntu-latest\n    steps: [{run: cargo miri}]\n"
                "  check:\n    runs-on: ubuntu-latest\n    needs: [lint, test-rust, test-rust-os, fuzz, miri]\n    steps: [{uses: re-actors/alls-green@v1}]\n",
                encoding="utf-8",
            )
            monty_scope = {
                "workflows": {
                    "wrong": {
                        ".github/workflows/monty.yml": {
                            "jobs": {j: {"protected_historical_failure": True} for j in ("lint", "test-rust", "test-rust-os", "fuzz", "miri", "check")}
                        }
                    }
                }
            }
            monty_cands = [{
                "workflows": [{
                    "workflow": ".github/workflows/monty.yml",
                    "fault_jobs": [
                        {"name": "test-rust", "conclusion": "failure"},
                        {"name": "test rust on windows-latest", "conclusion": "failure"},
                        {"name": "test rust on macos-latest", "conclusion": "failure"},
                        {"name": "fuzz", "conclusion": "success"},
                        {"name": "check", "conclusion": "failure"},
                    ],
                }]
            }]
            _, mjmap, _ = gha_packager.select_target_workflows_and_jobs(
                dest, {"workflows": {".github/workflows/monty.yml": "x"}}, monty_cands, monty_scope, include_siblings=False,
            )
            self.assertEqual(mjmap["monty.yml"], ["test-rust"])

    def test_v658_gradle_maven_home_sccache_submodules_and_semantic_min(self) -> None:
        from cwci.gha_engine.normalizer import normalize_repo_workflows
        import yaml

        with tempfile.TemporaryDirectory() as td:
            repo = Path(td) / "repo"
            wfd = repo / ".github" / "workflows"
            wfd.mkdir(parents=True)
            (wfd / "ci.yml").write_text(
                "on: [push]\n"
                "env:\n"
                "  RUSTC_WRAPPER: sccache\n"
                "  SCCACHE_GHA_ENABLED: 'true'\n"
                "jobs:\n"
                "  build:\n"
                "    runs-on: ubuntu-latest\n"
                "    env:\n"
                "      RUSTC_WRAPPER: /usr/local/bin/sccache\n"
                "    steps:\n"
                "      - uses: actions/checkout@v5\n"
                "        with:\n"
                "          submodules: recursive\n"
                "          fetch-depth: 0\n"
                "      - env:\n"
                "          SCCACHE_GHA_ENABLED: 'true'\n"
                "        run: |\n"
                "          ./mvnw clean verify\n"
                "          ./gradlew check\n",
                encoding="utf-8",
            )
            out = Path(td) / "out"
            normalize_repo_workflows(repo, out, online_record_mode=False)
            doc = yaml.safe_load((out / "ci.yml").read_text(encoding="utf-8"))
            self.assertEqual(doc["env"].get("GRADLE_USER_HOME"), "/root/.gradle")
            self.assertEqual(doc["env"].get("MAVEN_USER_HOME"), "/root/.m2")
            self.assertEqual(doc["env"].get("MAVEN_OPTS"), "-Dmaven.repo.local=/root/.m2/repository")
            self.assertEqual(doc["env"].get("COMPOSER_HOME"), "/root/.composer")
            self.assertNotIn("RUSTC_WRAPPER", doc["env"])
            self.assertNotIn("SCCACHE_GHA_ENABLED", doc["env"])
            j = doc["jobs"]["build"]
            self.assertNotIn("RUSTC_WRAPPER", j.get("env") or {})
            st_co = j["steps"][0]
            self.assertNotIn("submodules", st_co.get("with") or {})
            self.assertNotIn("fetch-depth", st_co.get("with") or {})
            st_run = j["steps"][1]
            self.assertNotIn("SCCACHE_GHA_ENABLED", st_run.get("env") or {})
            self.assertIn("./mvnw -o clean verify", st_run["run"])
            self.assertIn("./gradlew --offline check", st_run["run"])

    def test_v659_single_task_15min_build_budget_and_no_double_warm(self) -> None:
        from cwci import gha_packager
        import inspect

        self.assertLessEqual(gha_packager.MAX_SINGLE_BUILD_SEC, 2700)
        self.assertGreaterEqual(gha_packager.MAX_HEAVY_BUILD_SEC, 1800)
        self.assertLessEqual(gha_packager.MAX_HEAVY_BUILD_SEC, 3600)
        self.assertLessEqual(gha_packager.MAX_GHA_REPAIR_ROUNDS, 2)
        warm_sh = gha_packager._build_warm_script({
            "tools": {"node": "22", "java": "21", "rust": "1.85"},
            "has_pnpm": True,
            "has_yarn": False,
            "has_bun": False,
        })
        self.assertIn('${CWCI_IN_RECORD_ONCE:-0}" != "1"', warm_sh)
        self.assertIn("--store-dir=/opt/npm-cache/pnpm-store", warm_sh)
        self.assertIn("timeout 300 cargo fetch", warm_sh)
        rec_src = inspect.getsource(gha_packager.record_once_freeze_image)
        self.assertNotIn("testClasses", rec_src)
        self.assertIn("single_build_exceeded_budget", rec_src)

    def test_v660_local_actions_out_dir_terminal_upload_artifact_bun_and_pnpm11(self) -> None:
        from cwci.gha_engine.normalizer import normalize_repo_workflows
        import yaml

        with tempfile.TemporaryDirectory() as td:
            repo = Path(td) / "repo"
            wfd = repo / ".github" / "workflows"
            actd = repo / ".github" / "actions" / "setup-env"
            wfd.mkdir(parents=True)
            actd.mkdir(parents=True)
            (wfd / "ci.yml").write_text(
                "on: [push]\n"
                "jobs:\n"
                "  test:\n"
                "    runs-on: ubuntu-latest\n"
                "    steps:\n"
                "      - uses: ./.github/actions/setup-env\n"
                "      - run: pnpm dlx pnpm@11.4.0 --pm-on-fail=ignore audit --audit-level high\n"
                "      - run: pytest\n"
                "      - uses: actions/upload-artifact@v4\n"
                "        with:\n"
                "          name: rep\n"
                "          path: rep/\n",
                encoding="utf-8",
            )
            orig_act = (
                "name: setup-env\n"
                "runs:\n"
                "  using: composite\n"
                "  steps:\n"
                "    - uses: astral-sh/setup-uv@v10.2.0\n"
                "    - uses: oven-sh/setup-bun@v2\n"
            )
            (actd / "action.yml").write_text(orig_act, encoding="utf-8")

            out_wf = Path(td) / "out_wf"
            out_act = Path(td) / "out_act"
            normalize_repo_workflows(
                repo, out_wf,
                normalize_local_actions_in_place=False,
                local_actions_out_dir=out_act,
                online_record_mode=False,
            )
            # Host repo action.yml untouched, staged out_act normalized!
            self.assertEqual((actd / "action.yml").read_text(encoding="utf-8"), orig_act)
            norm_act = yaml.safe_load((out_act / "setup-env" / "action.yml").read_text(encoding="utf-8"))
            for st in norm_act["runs"]["steps"]:
                self.assertNotIn("uses", st)
                self.assertEqual(st.get("shell"), "bash")
            doc = yaml.safe_load((out_wf / "ci.yml").read_text(encoding="utf-8"))
            steps = doc["jobs"]["test"]["steps"]
            self.assertIn("pre-baked toolchain/pkg skipped", steps[1]["run"])
            self.assertIn("skipped terminal artifact upload", steps[3]["run"])

    def test_v661_php83_rust_stable_matrix_pin_and_hwloc_autotools(self) -> None:
        from cwci.gha_engine.normalizer import normalize_repo_workflows
        import yaml

        with tempfile.TemporaryDirectory() as td:
            repo = Path(td) / "repo"
            wfd = repo / ".github" / "workflows"
            wfd.mkdir(parents=True)
            (wfd / "ci.yml").write_text(
                "on: [push]\n"
                "jobs:\n"
                "  php-test:\n"
                "    runs-on: ubuntu-latest\n"
                "    strategy:\n"
                "      matrix:\n"
                "        php: ['8.2', '8.3', '8.5']\n"
                "    steps: [{run: vendor/bin/phpunit}]\n"
                "  rust-test:\n"
                "    runs-on: ubuntu-latest\n"
                "    strategy:\n"
                "      matrix:\n"
                "        version: ['1.97.0', 'stable']\n"
                "    steps: [{run: cargo nextest run}]\n",
                encoding="utf-8",
            )
            out = Path(td) / "out"
            normalize_repo_workflows(repo, out, online_record_mode=False)
            doc = yaml.safe_load((out / "ci.yml").read_text(encoding="utf-8"))
            self.assertEqual(doc["jobs"]["php-test"]["strategy"]["matrix"]["php"], ["8.3"])
            self.assertEqual(doc["jobs"]["rust-test"]["strategy"]["matrix"]["version"], ["stable"])

    def test_v664_pnpm_offline_supply_chain_r5_setsid_php_pin_and_test_expr(self) -> None:
        import inspect
        import yaml
        from cwci import gha_packager
        from cwci.gha_engine.normalizer import normalize_repo_workflows

        with tempfile.TemporaryDirectory() as td:
            repo = Path(td) / "repo"
            wfd = repo / ".github" / "workflows"
            wfd.mkdir(parents=True)
            (wfd / "ci.yml").write_text(
                "on: [push]\n"
                "jobs:\n"
                "  mysql-suite:\n"
                "    runs-on: ubuntu-latest\n"
                "    services:\n"
                "      mysql:\n"
                "        image: mysql:5.7\n"
                "        ports: ['33306:3306']\n"
                "    strategy:\n"
                "      matrix:\n"
                "        php-version: ['8.5']\n"
                "    steps:\n"
                "      - run: |\n"
                "          npm install --global corepack@latest\n"
                "          corepack prepare\n"
                "          pnpm install --registry=${{ inputs.registry-url }} --loglevel=error\n"
                "      - run: pnpm test:${{ matrix.suite }}\n",
                encoding="utf-8",
            )
            out = Path(td) / "out"
            normalize_repo_workflows(repo, out, online_record_mode=False)
            doc = yaml.safe_load((out / "ci.yml").read_text(encoding="utf-8"))
            self.assertEqual(doc["env"]["XDG_CACHE_HOME"], "/root/.cache")
            self.assertEqual(doc["env"]["npm_config_minimum_release_age"], "0")
            self.assertEqual(doc["jobs"]["mysql-suite"]["strategy"]["matrix"]["php-version"], ["8.4"])
            bridge_run = doc["jobs"]["mysql-suite"]["steps"][0]["run"]
            self.assertIn("env -u RUNNER_TRACKING_ID setsid nohup", bridge_run)
            self.assertIn("cp === 3306", bridge_run)
            pnpm_run = doc["jobs"]["mysql-suite"]["steps"][1]["run"]
            self.assertIn("--offline --frozen-lockfile --config.minimum-release-age=0", pnpm_run)
            self.assertNotIn("inputs.registry-url", pnpm_run)
            self.assertIn("pre-baked toolchain/pkg skipped: npm install --global corepack", pnpm_run)

        self.assertTrue(gha_packager._is_future_unreleased_runtime("php-version", "8.5"))
        self.assertFalse(gha_packager._is_future_unreleased_runtime("php-version", "8.3"))
        self.assertEqual(gha_packager._pick_representative_linux_matrix_val("php-version", ["8.2", "8.3"]), "8.3")
        bld_src = inspect.getsource(gha_packager.build_gha_image)
        self.assertIn(r"\b(?:npm|pnpm|yarn|bun)\b[^\n;&|]*\btest(?:\b|:\S*)", bld_src)
        import re as _re
        self.assertIsNotNone(_re.search(r"\b(?:npm|pnpm|yarn|bun)\b[^\n;&|]*\btest(?:\b|:\S*)", "pnpm ${{ matrix.filter }} test"))
        rec_src = inspect.getsource(gha_packager.record_once_freeze_image)
        self.assertIn("PY_INIT_SUBMODS", rec_src)
        self.assertIn("ENV XDG_CACHE_HOME=/root/.cache", rec_src)
        self.assertIn("ENV npm_config_minimum_release_age=0", rec_src)

    def test_v666_r5_service_ports_expr_sub_and_local_actions_extraction(self) -> None:
        import subprocess
        import yaml
        from cwci import gha_packager
        from cwci.gha_engine.normalizer import normalize_repo_workflows

        with tempfile.TemporaryDirectory() as td:
            repo = Path(td) / "repo"
            wfd = repo / ".github" / "workflows"
            wfd.mkdir(parents=True)
            (wfd / "mysql.yml").write_text(
                "on: [push]\n"
                "jobs:\n"
                "  tests:\n"
                "    runs-on: ubuntu-latest\n"
                "    services:\n"
                "      mysql:\n"
                "        image: mysql:5.7\n"
                "        ports: ['33306:3306']\n"
                "    env:\n"
                "      DB_PORT: ${{ job.services.mysql.ports['3306'] }}\n"
                "    steps:\n"
                "      - run: echo port=${{ job.services.mysql.ports['3306'] }}\n",
                encoding="utf-8",
            )
            out = Path(td) / "out"
            normalize_repo_workflows(repo, out, online_record_mode=False)
            doc = yaml.safe_load((out / "mysql.yml").read_text(encoding="utf-8"))
            self.assertEqual(str(doc["jobs"]["tests"]["env"]["DB_PORT"]), "33306")
            self.assertIn("echo port=33306", doc["jobs"]["tests"]["steps"][1]["run"])

            # Verify _ensure_local_actions_extracted populates .github/actions from bare/normal git repo
            git_repo = Path(td) / "src"
            (git_repo / ".github" / "actions" / "install-app").mkdir(parents=True)
            (git_repo / ".github" / "actions" / "install-app" / "action.yml").write_text(
                "runs:\n  using: composite\n  steps:\n    - uses: actions/setup-node@v4\n",
                encoding="utf-8",
            )
            subprocess.run(["git", "init", "-q", str(git_repo)], check=True)
            subprocess.run(["git", "-C", str(git_repo), "config", "user.email", "t@t"], check=True)
            subprocess.run(["git", "-C", str(git_repo), "config", "user.name", "t"], check=True)
            subprocess.run(["git", "-C", str(git_repo), "add", "."], check=True)
            subprocess.run(["git", "-C", str(git_repo), "commit", "-qm", "init"], check=True)
            sha = subprocess.check_output(["git", "-C", str(git_repo), "rev-parse", "HEAD"], text=True).strip()
            sparse_dir = Path(td) / "sparse_right"
            sparse_dir.mkdir()
            gha_packager._ensure_local_actions_extracted(git_repo / ".git", sha, sparse_dir)
            self.assertTrue((sparse_dir / ".github" / "actions" / "install-app" / "action.yml").is_file())

    def test_v670_minimal_fix_breadth_gate_rejects_disguised_1_2_file_prs(self) -> None:
        from cwci.auditor import non_test_changed_files, passes_minimal_fix_breadth_gate

        # Disguised 6-file PR like snipe-it: phpstan-baseline (72L) + 2 blade templates (11L) + test (162L) + 2 tiny PHP files (6L + 2L)
        snipe_changed = {
            "app/Http/Transformers/AcceptancesTransformer.php": 6,
            "app/Presenters/CheckoutAcceptancePresenter.php": 2,
            "phpstan-baseline.neon": 72,
            "resources/views/layouts/default.blade.php": 5,
            "resources/views/reports/index.blade.php": 6,
            "tests/Feature/Notifications/Email/AcceptanceReminderTest.php": 162,
        }
        nt_snipe = non_test_changed_files({"changed": snipe_changed})
        self.assertNotIn("phpstan-baseline.neon", nt_snipe)
        self.assertNotIn("resources/views/layouts/default.blade.php", nt_snipe)
        self.assertFalse(passes_minimal_fix_breadth_gate(nt_snipe, snipe_changed))

        # Disguised 6-file PR where 1 file has 85L and 5 files are 2-line import ripples (tail_after_top1 = 10 < 25)
        ripple_changed = {
            "src/core/engine.ts": 85,
            "src/cli/a.ts": 2,
            "src/cli/b.ts": 2,
            "src/cli/c.ts": 2,
            "src/cli/d.ts": 2,
            "src/cli/e.ts": 2,
        }
        self.assertFalse(passes_minimal_fix_breadth_gate(non_test_changed_files({"changed": ripple_changed}), ripple_changed))

        # Genuine multi-module VM refactor like pydantic/monty (158L + 107L + 38L across 3 core VM files)
        monty_changed = {
            "crates/monty/src/run_progress.rs": 158,
            "crates/monty/src/repl.rs": 107,
            "crates/monty/src/bytecode/vm/call.rs": 38,
        }
        self.assertTrue(passes_minimal_fix_breadth_gate(non_test_changed_files({"changed": monty_changed}), monty_changed))

    def test_v671_gc_multi_tb_free_gb_guard_and_setup_uv_python_version(self) -> None:
        import time
        from unittest import mock
        from cwci import gc as cwci_gc
        from cwci.gha_engine.normalizer import normalize_repo_workflows

        # 1. Verify astral-sh/setup-uv preserves python-version input into UV_PYTHON (both online & offline)
        with tempfile.TemporaryDirectory() as td:
            rdir = Path(td) / "repo"
            act_dir = rdir / ".github" / "actions" / "setup-uv"
            wf_dir = rdir / ".github" / "workflows"
            act_dir.mkdir(parents=True)
            wf_dir.mkdir(parents=True)
            (act_dir / "action.yml").write_text(
                "name: Setup UV\n"
                "inputs:\n"
                "  python-version:\n"
                "    default: '3.10'\n"
                "runs:\n"
                "  using: composite\n"
                "  steps:\n"
                "    - uses: astral-sh/setup-uv@v10.2.0\n"
                "      with:\n"
                "        python-version: ${{ inputs.python-version }}\n",
                encoding="utf-8",
            )
            (wf_dir / "ci.yml").write_text(
                "name: Tests\non: pull_request\njobs:\n  test:\n    runs-on: ubuntu-latest\n    steps:\n      - uses: ./.github/actions/setup-uv\n",
                encoding="utf-8",
            )
            out_online = Path(td) / "out_online"
            act_online = Path(td) / "act_online"
            normalize_repo_workflows(
                rdir,
                out_online,
                online_record_mode=True,
                normalize_local_actions_in_place=False,
                local_actions_out_dir=act_online,
            )
            online_act_txt = (act_online / "setup-uv" / "action.yml").read_text(encoding="utf-8")
            self.assertIn("uv python install", online_act_txt)
            self.assertIn("UV_PYTHON=$_cwci_uv_py", online_act_txt)

            out_offline = Path(td) / "out_offline"
            act_offline = Path(td) / "act_offline"
            normalize_repo_workflows(
                rdir,
                out_offline,
                online_record_mode=False,
                normalize_local_actions_in_place=False,
                local_actions_out_dir=act_offline,
            )
            offline_act_txt = (act_offline / "setup-uv" / "action.yml").read_text(encoding="utf-8")
            self.assertNotIn("uv python install", offline_act_txt)
            self.assertIn("uv python find", offline_act_txt)
            self.assertIn("UV_PYTHON=$_cwci_uv_py", offline_act_txt)

        # 2. Verify gc.py protects unevaluated image_ready tags up to 4h and skips builder prune when >=55GB free
        with tempfile.TemporaryDirectory() as td:
            st_dir = Path(td)
            bdir = st_dir / "harbor-intake" / "builds" / "verdaccio__verdaccio" / "a..b" / "workflow-build"
            bdir.mkdir(parents=True)
            (bdir / "status.json").write_text(
                json.dumps({"state": "image_ready", "tag": "hardci-gha:verdaccio123", "finished": time.time() - 3600}),
                encoding="utf-8",
            )
            kept = cwci_gc.protected_hardci_env_tags(st_dir)
            self.assertIn("hardci-gha:verdaccio123", kept)

            prune_calls = []

            def fake_run(cmd, **kwargs):
                if cmd[:3] == ["docker", "builder", "prune"]:
                    prune_calls.append(cmd)
                if cmd[-3:] == ["df", "-Pk", "/"]:
                    # 7.4TB disk with 170GB free (98% used)
                    return mock.Mock(
                        returncode=0,
                        stdout="Filesystem 1024-blocks Used Available Capacity Mounted on\n/dev/sdc 7751073792 7182745600 178257920 98% /\n",
                    )
                return mock.Mock(returncode=0, stdout="")

            with mock.patch.object(cwci_gc.subprocess, "run", side_effect=fake_run):
                res = cwci_gc.prune_dind_images_and_cache(st_dir)
            self.assertEqual(res["dind_used_pct_before"], 98)
            self.assertGreaterEqual(res["dind_avail_gb_before"], 169.0)
            self.assertFalse(res["builder_pruned"])
            self.assertEqual(prune_calls, [])

    def test_v679_fast_warm_bash_syntax_and_maven_wrapper_restore(self) -> None:
        import ast
        import shlex
        import subprocess
        from cwci.gha_engine.normalizer import normalize_repo_workflows

        # 1. Extract record_script f-string from gha_packager.py and validate with `bash -n`
        src = (Path(__file__).resolve().parents[1] / "cwci" / "gha_packager.py").read_text(encoding="utf-8")
        tree = ast.parse(src)
        record_node = None
        for node in ast.walk(tree):
            if isinstance(node, ast.Assign):
                for tgt in node.targets:
                    if isinstance(tgt, ast.Name) and tgt.id == "record_script":
                        record_node = node.value
                        break
        self.assertIsNotNone(record_node, "record_script assignment not found in gha_packager.py")
        dummy_ns = {
            "WARM_NETWORK_ENV": gha_packager.WARM_NETWORK_ENV,
            "IMPORT_DEPENDENCY_SEED": gha_packager.IMPORT_DEPENDENCY_SEED,
            "enable_rec_dood": False,
            "fast_warm_flag": "1",
            "int": int,
            "json": json,
            "pnpm_ver": "12.3.4",
            "row": {"repository": "apache/zeppelin", "wrong": "aaa", "right": "bbb"},
            "shlex": shlex,
            "timeout_sec": 600,
        }
        rendered_script = eval(compile(ast.Expression(record_node), "<record_script>", "eval"), {}, dummy_ns)
        chk = subprocess.run(["bash", "-n"], input=rendered_script, text=True, capture_output=True)
        self.assertEqual(chk.returncode, 0, f"record_script bash -n failed: {chk.stderr}")
        for delimiter in ("CWCI_WARM_REPAIR", "CWCI_WARM_DELTA_SCRIPT"):
            body = rendered_script.split(f"<<'{delimiter}'\n", 1)[1].split(f"\n{delimiter}\n", 1)[0]
            parsed = subprocess.run(["bash", "-n"], input=body, text=True, capture_output=True)
            self.assertEqual(parsed.returncode, 0, parsed.stderr)
        self.assertIn("/opt/cwci_maven_wrapper/maven-wrapper.jar", rendered_script)

        # 2. Verify normalizer [hermetic-toolchain] restores maven-wrapper.jar and passes `bash -n`
        with tempfile.TemporaryDirectory() as td:
            repo_dir = Path(td) / "repo"
            wf_dir = repo_dir / ".github" / "workflows"
            dst_wf = Path(td) / "dst"
            wf_dir.mkdir(parents=True)
            (wf_dir / "ci.yml").write_text(
                "name: CI\non: [push]\njobs:\n  build:\n    runs-on: ubuntu-latest\n    steps:\n"
                "      - uses: actions/setup-java@v4\n        with:\n          java-version: '17'\n"
                "      - run: ./mvnw test\n",
                encoding="utf-8",
            )
            normalize_repo_workflows(repo_dir, dst_wf, online_record_mode=False)
            norm_txt = (dst_wf / "ci.yml").read_text(encoding="utf-8")
            self.assertIn("/opt/cwci_maven_wrapper/maven-wrapper.jar", norm_txt)
            import yaml
            doc = yaml.safe_load(norm_txt)
            for st in doc["jobs"]["build"]["steps"]:
                if isinstance(st, dict) and isinstance(st.get("run"), str):
                    chk2 = subprocess.run(["bash", "-n"], input=st["run"], text=True, capture_output=True)
                    self.assertEqual(chk2.returncode, 0, f"normalized step bash -n failed: {chk2.stderr}")

    def test_v680_utf8_env_cargo_target_and_schedule_or_needs_job(self) -> None:
        import subprocess
        import yaml
        from cwci.gha_engine.normalizer import normalize_repo_workflows

        with tempfile.TemporaryDirectory() as td:
            repo_dir = Path(td) / "repo"
            wf_dir = repo_dir / ".github" / "workflows"
            dst_wf = Path(td) / "dst"
            wf_dir.mkdir(parents=True)
            (wf_dir / "ci.yml").write_text(
                "name: UI\non: [push]\njobs:\n"
                "  changes:\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo ok\n"
                "  checks:\n    runs-on: ubuntu-latest\n    needs: changes\n    steps:\n      - run: echo lint\n"
                "  tests:\n    runs-on: ubuntu-24.04\n    needs: changes\n"
                "    if: github.event_name == 'schedule' || github.event_name == 'workflow_dispatch' || needs.changes.outputs.tests == 'true'\n"
                "    steps:\n"
                "      - uses: dtolnay/rust-toolchain@stable\n"
                "      - run: cargo test\n"
                "  linux:\n    runs-on: ubuntu-24.04\n    needs: [changes, checks, tests]\n"
                "    steps:\n"
                "      - name: Require all Linux checks to pass\n"
                "        env:\n          CHECKS_RESULT: ${{ needs.checks.result }}\n          TESTS_RESULT: ${{ needs.tests.result }}\n"
                "        run: test \"$CHECKS_RESULT\" = success && test \"$TESTS_RESULT\" = success\n",
                encoding="utf-8",
            )
            normalize_repo_workflows(
                repo_dir,
                dst_wf,
                allowed_jobs={"ci.yml": ["changes", "tests", "linux"]},
                online_record_mode=False,
            )
            doc = yaml.safe_load((dst_wf / "ci.yml").read_text(encoding="utf-8"))
            self.assertEqual(doc["env"]["LANG"], "C.UTF-8")
            self.assertEqual(doc["env"]["LC_ALL"], "C.UTF-8")
            self.assertEqual(doc["env"]["PYTHONUTF8"], "1")
            self.assertIn("tests", doc["jobs"])
            self.assertNotIn("linux", doc["jobs"])
            steps_txt = "\n".join(str(s.get("run", "")) for s in doc["jobs"]["tests"]["steps"] if isinstance(s, dict))
            self.assertIn("CACHEDIR.TAG", steps_txt)
            self.assertIn("ln -sfn /opt/cargo-target target", steps_txt)
            for st in doc["jobs"]["tests"]["steps"]:
                if isinstance(st, dict) and isinstance(st.get("run"), str):
                    chk = subprocess.run(["bash", "-n"], input=st["run"], text=True, capture_output=True)
                    self.assertEqual(chk.returncode, 0, f"step bash -n failed: {chk.stderr}")

    def test_v681_semantic_packet_evidence_strips_ansi_escape_codes(self) -> None:
        import gzip
        import hashlib
        from unittest import mock
        from cwci import auditor

        with tempfile.TemporaryDirectory() as td:
            tdp = Path(td)
            raw_log = (
                "2026-12-06T00:00:00Z \x1b[30m\x1b[46m main \x1b[49m\x1b[39m "
                "src/__tests__/McpResourceTools.test.ts\n"
                "AssertionError: expected vi.fn() to be called once\n"
            ).encode("utf-8")
            log_gz = tdp / "job.log.gz"
            log_gz.write_bytes(gzip.compress(raw_log))
            patch_p = tdp / "diff.patch"
            patch_p.write_text(
                "diff --git a/src/a.ts b/src/a.ts\n--- a/src/a.ts\n+++ b/src/a.ts\n@@ -1 +1,3 @@\n-old\n+new1\n+new2\n+new3\n",
                encoding="utf-8",
            )
            cand_p = tdp / "cand.json"
            cand_p.write_text(
                json.dumps({
                    "repository": "org/repo",
                    "wrong": "a" * 40,
                    "right": "b" * 40,
                    "patch": str(patch_p),
                    "signatures": [
                        ["main  src/__tests__/McpResourceTools.test.ts"],
                        ["AssertionError: expected vi.fn() to be called once"],
                    ],
                    "target_job": {"wrong_job": 1, "right_job": 2},
                    "workflows": [{
                        "workflow": "ci.yml",
                        "fault_jobs": [{"id": 1, "name": "test", "conclusion": "failure", "log": str(log_gz), "log_sha256": hashlib.sha256(raw_log).hexdigest()}],
                        "repair_jobs": [{"id": 2, "name": "test", "conclusion": "success"}],
                    }],
                }),
                encoding="utf-8",
            )
            row = {"repository": "org/repo", "wrong": "a" * 40, "right": "b" * 40, "workflows": {"ci.yml": str(cand_p)}}
            # Notice raw_log has single space after ANSI strip -> test exact ANSI-interleaved match too!
            raw_log2 = (
                "2026-12-06T00:00:00Z \x1b[30m\x1b[46m main \x1b[49m\x1b[39m "
                "src/__tests__/McpResourceTools.test.ts\n"
                "AssertionError: expected vi.fn() to be called once\n"
            ).encode("utf-8")
            log_gz.write_bytes(gzip.compress(raw_log2))
            c = json.loads(cand_p.read_text(encoding="utf-8"))
            c["workflows"][0]["fault_jobs"][0]["log_sha256"] = hashlib.sha256(raw_log2).hexdigest()
            cand_p.write_text(json.dumps(c), encoding="utf-8")
            with mock.patch.object(auditor, "contexts", return_value=[]):
                packet, files = auditor.semantic_packet_evidence(row, 0)
            self.assertIsNotNone(packet)
            self.assertEqual(len(packet["diagnostics"]), 2)

    def test_transient_source_outage_preserves_partial_review_evidence(self) -> None:
        from unittest import mock
        from cwci import auditor

        reader = auditor.Sources("org/repo", Path("absent"), Path("unused"))
        with mock.patch.object(auditor, "fetch", side_effect=RuntimeError("GitHub connection failed")) as fetch:
            self.assertIsNone(reader.fetch_optional("repos/org/repo/git/trees/test"))
            self.assertTrue(reader.remote_deferred)
            self.assertIsNone(reader.fetch_optional("repos/org/repo/git/trees/test"))
            fetch.assert_called_once()

    def test_peer_evidence_paths_use_matching_local_archive(self) -> None:
        from unittest import mock
        from cwci import auditor

        with tempfile.TemporaryDirectory() as td, mock.patch.object(auditor, "ROOT", Path(td)):
            local = Path(td) / "harvest" / "pairs" / "test.diff"
            local.parent.mkdir(parents=True)
            local.write_text("diff")
            self.assertEqual(auditor._evidence_path("/peer/state/harvest/pairs/test.diff"), local)
            self.assertFalse(auditor._evidence_file_exists("/peer/state/harvest/pairs/missing"))
            self.assertFalse(auditor._evidence_file_exists("/peer/state/harvest/../harvest/pairs/test.diff"))

    def test_v685_cpython_windows_target_and_python_cpu_count(self) -> None:
        import yaml
        from cwci.gha_engine.normalizer import normalize_repo_workflows

        with tempfile.TemporaryDirectory() as td:
            repo_dir = Path(td) / "repo"
            wf_dir = repo_dir / ".github" / "workflows"
            dst_wf = Path(td) / "dst"
            wf_dir.mkdir(parents=True)
            (wf_dir / "jit.yml").write_text(
                "name: JIT\non: [push]\njobs:\n"
                "  windows:\n"
                "    runs-on: ${{ matrix.runner }}\n"
                "    strategy:\n"
                "      matrix:\n"
                "        target: [i686-pc-windows-msvc/msvc, x86_64-pc-windows-msvc/msvc]\n"
                "    steps:\n      - run: echo win\n"
                "  interpreter:\n"
                "    runs-on: ubuntu-24.04\n"
                "    steps:\n"
                "      - run: ./python -m test --multiprocess 0\n",
                encoding="utf-8",
            )
            normalize_repo_workflows(repo_dir, dst_wf, online_record_mode=False)
            doc = yaml.safe_load((dst_wf / "jit.yml").read_text(encoding="utf-8"))
            self.assertNotIn("windows", doc["jobs"])
            self.assertIn("interpreter", doc["jobs"])
            run_txt = doc["jobs"]["interpreter"]["steps"][0]["run"]
            self.assertIn("unset PYTHON_CPU_COUNT", run_txt)

    def test_v689_apt_retry_break_pnpm_trust_policy_and_anti_ai_agents_strip(self) -> None:
        import subprocess
        import yaml
        from cwci.gha_engine.normalizer import normalize_repo_workflows

        with tempfile.TemporaryDirectory() as td:
            repo_dir = Path(td) / "repo"
            wf_dir = repo_dir / ".github" / "workflows"
            dst_wf = Path(td) / "dst"
            wf_dir.mkdir(parents=True)
            (wf_dir / "rust.yml").write_text(
                "name: Rust\non: [push]\njobs:\n"
                "  build:\n"
                "    runs-on: ubuntu-24.04\n"
                "    steps:\n"
                "      - name: Install clang retry\n"
                "        run: |\n"
                "          for attempt in 1 2 3; do\n"
                "            sudo apt-get update && sudo apt-get install -y \\\n"
                "              clang mold && break\n"
                "            if [ \"$attempt\" -eq 3 ]; then exit 1; fi\n"
                "          done\n"
                "      - name: Install pnpm deps\n"
                "        run: pnpm install --frozen-lockfile\n",
                encoding="utf-8",
            )
            normalize_repo_workflows(repo_dir, dst_wf, online_record_mode=False)
            doc = yaml.safe_load((dst_wf / "rust.yml").read_text(encoding="utf-8"))
            self.assertEqual(doc["env"]["npm_config_offline"], "true")
            self.assertEqual(doc["env"]["npm_config_fetch_retries"], "0")
            self.assertEqual(doc["env"]["npm_config_trust_policy"], "off")
            retry_run = doc["jobs"]["build"]["steps"][0]["run"]
            # Running the normalized retry loop in bash must exit 0 (break preserved, never reaches exit 1!)
            rc = subprocess.run(["bash", "-c", retry_run], capture_output=True, text=True)
            self.assertEqual(rc.returncode, 0, f"retry loop failed: {rc.stdout}\n{rc.stderr}")
            pnpm_run = doc["jobs"]["build"]["steps"][1]["run"]
            self.assertIn("--config.trust-policy=off", pnpm_run)

        pkg_src = (Path(__file__).resolve().parents[1] / "cwci" / "gha_packager.py").read_text(encoding="utf-8")
        self.assertIn("refuse to read|human-only|agents are not permitted", pkg_src)

    def test_v690_matrix_arch_arm64_filtered_and_subdir_cargo_target_linked(self) -> None:
        import subprocess
        import yaml
        from cwci.gha_engine.normalizer import normalize_repo_workflows

        with tempfile.TemporaryDirectory() as td:
            repo_dir = Path(td) / "repo"
            wf_dir = repo_dir / ".github" / "workflows"
            dst_wf = Path(td) / "dst"
            wf_dir.mkdir(parents=True)
            (wf_dir / "rust_engine.yml").write_text(
                "name: Rust Engine\non: [push]\njobs:\n"
                "  build:\n"
                "    runs-on: ubuntu-24.04\n"
                "    strategy:\n"
                "      matrix:\n"
                "        arch: [amd64, arm64]\n"
                "    steps:\n"
                "      - uses: actions/checkout@v4\n"
                "      - run: cd rust_engine && cargo build --release && cp target/release/infinity /tmp/\n",
                encoding="utf-8",
            )
            normalize_repo_workflows(repo_dir, dst_wf, online_record_mode=False)
            doc = yaml.safe_load((dst_wf / "rust_engine.yml").read_text(encoding="utf-8"))
            self.assertEqual(doc["jobs"]["build"]["strategy"]["matrix"]["arch"], ["amd64"])
            steps = doc["jobs"]["build"]["steps"]
            link_steps = [s for s in steps if isinstance(s, dict) and s.get("name") == "[cwci-post-checkout-links]"]
            self.assertEqual(len(link_steps), 1)
            chk = subprocess.run(["bash", "-n"], input=link_steps[0]["run"], text=True, capture_output=True)
            self.assertEqual(chk.returncode, 0, f"post-checkout-links bash -n failed: {chk.stderr}")

    def test_v733_airgap_shim_io_uring_seccomp_and_pnpm_ver_from_source_git(self) -> None:
        from cwci.gha_engine.runner_engine import EnginePaths, ensure_airgap_docker_shim

        with tempfile.TemporaryDirectory() as td:
            ep = EnginePaths.from_env(root=Path(td) / "rt", shared_work_root=Path(td) / "work")
            shim = ensure_airgap_docker_shim(ep)
            txt = shim.read_text(encoding="utf-8")
            self.assertIn("--security-opt seccomp=unconfined", txt)
            self.assertIn("--internal", txt)
            self.assertIn('JOB_CPUS="${CWCI_GHA_JOB_CPUS:-24}"', txt)
            self.assertIn('JOB_MEM="${CWCI_GHA_JOB_MEMORY:-16g}"', txt)

        pkg_src = (Path(__file__).resolve().parents[1] / "cwci" / "gha_packager.py").read_text(encoding="utf-8")
        self.assertIn('show", f"{row[\'right\']}:package.json"', pkg_src)
        self.assertIn('npm install -g --force "pnpm@$_rec_pnpm_ver"', pkg_src)
        self.assertIn("rustup toolchain install nightly --profile minimal --component rustfmt", pkg_src)
        self.assertIn("PY_WF_REQS", pkg_src)
        self.assertIn("'--only-binary', ':all:', '-d', '/opt/wheels', '-r', rf", pkg_src)

    def test_v737_offline_neutralize_crates_io_publish_dry_run(self) -> None:
        import yaml
        from cwci.gha_engine.normalizer import normalize_repo_workflows

        with tempfile.TemporaryDirectory() as td:
            repo_dir = Path(td) / "repo"
            wf_dir = repo_dir / ".github" / "workflows"
            wf_dir.mkdir(parents=True)
            (wf_dir / "ci.yml").write_text(
                "name: CI\non: [push]\njobs:\n"
                "  lint:\n"
                "    runs-on: ubuntu-latest\n"
                "    steps:\n"
                "      - run: make check-proto\n"
                "      - name: Check workspace packages for crates.io\n"
                "        run: make check-publish\n"
                "      - name: Direct cargo publish dry-run\n"
                "        run: cargo publish --workspace --dry-run\n",
                encoding="utf-8",
            )
            dst_off = Path(td) / "off"
            normalize_repo_workflows(repo_dir, dst_off, online_record_mode=False)
            doc_off = yaml.safe_load((dst_off / "ci.yml").read_text(encoding="utf-8"))
            steps_off = doc_off["jobs"]["lint"]["steps"]
            self.assertEqual(steps_off[0]["run"].strip(), "make check-proto")
            self.assertIn("pre-baked toolchain/pkg skipped: make check-publish", steps_off[1]["run"])
            self.assertIn("pre-baked toolchain/pkg skipped: cargo publish --workspace --dry-run", steps_off[2]["run"])

            dst_on = Path(td) / "on"
            normalize_repo_workflows(repo_dir, dst_on, online_record_mode=True)
            doc_on = yaml.safe_load((dst_on / "ci.yml").read_text(encoding="utf-8"))
            steps_on = doc_on["jobs"]["lint"]["steps"]
            self.assertEqual(steps_on[1]["run"].strip(), "make check-publish")
            self.assertEqual(steps_on[2]["run"].strip(), "cargo publish --workspace --dry-run")

    def test_v739_php_versions_plural_bun_offline_and_shellcheck_time_apt(self) -> None:
        import yaml
        from cwci.gha_engine.normalizer import normalize_repo_workflows
        from cwci import gha_packager

        with tempfile.TemporaryDirectory() as td:
            repo_dir = Path(td) / "repo"
            wf_dir = repo_dir / ".github" / "workflows"
            wf_dir.mkdir(parents=True)
            (wf_dir / "ci.yml").write_text(
                "name: CI\non: [push]\njobs:\n"
                "  php-test:\n"
                "    runs-on: ubuntu-latest\n"
                "    strategy:\n"
                "      matrix:\n"
                "        php-versions: ['8.3', '8.4']\n"
                "    steps:\n"
                "      - run: php -v\n"
                "  bun-test:\n"
                "    runs-on: ubuntu-latest\n"
                "    steps:\n"
                "      - run: bun install --frozen-lockfile\n",
                encoding="utf-8",
            )
            dst_off = Path(td) / "off"
            normalize_repo_workflows(repo_dir, dst_off, online_record_mode=False)
            doc_off = yaml.safe_load((dst_off / "ci.yml").read_text(encoding="utf-8"))
            self.assertEqual(doc_off["jobs"]["php-test"]["strategy"]["matrix"]["php-versions"], ["8.3"])
            self.assertEqual(doc_off["env"]["BUN_INSTALL_CACHE_DIR"], "/opt/npm-cache/bun")
            self.assertIn("bun install --offline --frozen-lockfile", doc_off["jobs"]["bun-test"]["steps"][0]["run"])

        pkg_src = (Path(__file__).resolve().parents[1] / "cwci" / "gha_packager.py").read_text(encoding="utf-8")
        self.assertIn('apt_pkgs.add("shellcheck")', pkg_src)
        self.assertIn('apt_pkgs.add("time")', pkg_src)
        self.assertIn("ENV BUN_INSTALL_CACHE_DIR=/opt/npm-cache/bun", pkg_src)
        self.assertIn('rustup toolchain install "$rpin" --profile minimal', pkg_src)

    def test_v740_matrix_include_php_84_mapped_to_83(self) -> None:
        import yaml
        from cwci.gha_engine.normalizer import normalize_repo_workflows

        with tempfile.TemporaryDirectory() as td:
            repo_dir = Path(td) / "repo"
            wf_dir = repo_dir / ".github" / "workflows"
            wf_dir.mkdir(parents=True)
            (wf_dir / "tests.yml").write_text(
                "name: Tests\non: [push]\njobs:\n"
                "  phpunit:\n"
                "    runs-on: ubuntu-latest\n"
                "    strategy:\n"
                "      matrix:\n"
                "        include:\n"
                "          - php-versions: '8.4'\n"
                "            db-types: 'mysql:8.4'\n"
                "          - php-versions: '8.5'\n"
                "            db-types: 'mysql:8.4'\n"
                "    steps:\n"
                "      - run: php -v\n",
                encoding="utf-8",
            )
            dst_off = Path(td) / "off"
            normalize_repo_workflows(
                repo_dir,
                dst_off,
                online_record_mode=False,
                matrix_pin={"include": [{"php-versions": "8.5", "db-types": "mysql:8.4"}]},
            )
            doc = yaml.safe_load((dst_off / "tests.yml").read_text(encoding="utf-8"))
            inc = doc["jobs"]["phpunit"]["strategy"]["matrix"]["include"]
            self.assertEqual(len(inc), 1)
            self.assertEqual(inc[0]["php-versions"], "8.4")

    def test_v746_local_tool_downloaders_and_scoped_infeasible_check(self) -> None:
        import yaml
        from cwci.gha_engine.normalizer import (
            check_workflow_offline_infeasible,
            normalize_repo_workflows,
        )

        # 1. Scoped check ignores unrelated sibling job using tauri-action, and permits libwebkit2gtk-4.1-dev headless build
        wf_kftray = (
            "name: CI\non: [push]\njobs:\n"
            "  clippy:\n"
            "    name: Clippy\n"
            "    runs-on: ubuntu-22.04\n"
            "    steps:\n"
            "      - run: sudo apt-get install -y libwebkit2gtk-4.1-dev && cargo clippy\n"
            "  bundle:\n"
            "    runs-on: ubuntu-22.04\n"
            "    steps:\n"
            "      - uses: tauri-apps/tauri-action@v0\n"
        )
        self.assertIsNone(check_workflow_offline_infeasible(wf_kftray, target_job_names=["Clippy"]))
        self.assertIsNotNone(check_workflow_offline_infeasible(wf_kftray, target_job_names=["bundle"]))

        # 2. Offline normalization neutralizes ./.github/actions/setup-protoc, ./tools/get-z3.sh, and injects /opt/cwci-make-bin
        with tempfile.TemporaryDirectory() as td:
            repo_dir = Path(td) / "repo"
            wf_dir = repo_dir / ".github" / "workflows"
            wf_dir.mkdir(parents=True)
            (wf_dir / "rust.yml").write_text(
                "name: Rust\non: [push]\njobs:\n"
                "  test:\n"
                "    runs-on: ubuntu-latest\n"
                "    steps:\n"
                "      - uses: ./.github/actions/setup-protoc\n"
                "      - run: ./tools/get-z3.sh\n"
                "      - run: make test-system\n",
                encoding="utf-8",
            )
            dst_off = Path(td) / "off"
            normalize_repo_workflows(repo_dir, dst_off, online_record_mode=False)
            steps = yaml.safe_load((dst_off / "rust.yml").read_text(encoding="utf-8"))["jobs"]["test"]["steps"]
            self.assertNotIn("uses", steps[0])
            self.assertIn("pre-baked tool", steps[0]["run"])
            self.assertIn("pre-baked toolchain/pkg skipped", steps[1]["run"])
            self.assertIn("/opt/cwci-make-bin", steps[2]["run"])

            dst_on = Path(td) / "on"
            normalize_repo_workflows(repo_dir, dst_on, online_record_mode=True)
            steps_on = yaml.safe_load((dst_on / "rust.yml").read_text(encoding="utf-8"))["jobs"]["test"]["steps"]
            self.assertEqual(steps_on[0].get("uses"), "./.github/actions/setup-protoc")

    def test_v741_probe_prefers_active_test_working_directory(self) -> None:
        import inspect
        from cwci import gha_packager

        src = inspect.getsource(gha_packager.build_auto_test_probe)
        self.assertIn("in_test_wd", src)
        self.assertIn("working-directory", src)

    def test_v751_45min_cap_apt_conflict_dedup_nocache_retry_and_rustup_link(self) -> None:
        import inspect
        from cwci import gha_packager

        # 1. Unified 45-minute (2700s) single-task build cap default
        self.assertEqual(gha_packager.MAX_SINGLE_BUILD_SEC, 2700)
        self.assertEqual(gha_packager.MAX_HEAVY_BUILD_SEC, 2700)

        # 2. Mutually-conflicting Ubuntu 24.04 apt packages are deduplicated
        resolved = gha_packager._resolve_apt_conflicts(
            {"libappindicator3-dev", "libayatana-appindicator3-dev", "libappindicator3-1", "libayatana-appindicator3-1", "libgtk-3-dev"}
        )
        self.assertIn("libayatana-appindicator3-dev", resolved)
        self.assertNotIn("libappindicator3-dev", resolved)
        self.assertIn("libayatana-appindicator3-1", resolved)
        self.assertNotIn("libappindicator3-1", resolved)
        self.assertIn("libgtk-3-dev", resolved)

        resolved_db = gha_packager._resolve_apt_conflicts({"mariadb-client", "mysql-client", "default-mysql-client"})
        self.assertEqual(resolved_db, {"mariadb-client"})

        # 3. Toolchains build includes --no-cache retry after DOCKER_BUILDKIT=0 cache race
        bsrc = inspect.getsource(gha_packager.build_gha_image)
        self.assertIn('"--no-cache"', bsrc)

        # 4. Rust warm script registers `stable` via `rustup toolchain link stable`
        wscript = gha_packager._build_warm_script({"tools": {"rust": "1.97.0"}, "go_mod_dirs": [], "pkg_json_dirs": []})
        self.assertIn("rustup toolchain link stable", wscript)
        self.assertIn("rustfmt.toml", wscript)

    def test_v752_golden_tier_breadth_gate_and_fast_conversion_dispatch(self) -> None:
        from cwci.auditor import interleave_diverse_rows, non_test_changed_files, passes_minimal_fix_breadth_gate

        # Genuine 2-3 file >=60L cross-module fix passes under golden-tier gate
        cross_fix = {"src/planner.rs": 48, "src/executor.rs": 22}
        self.assertTrue(passes_minimal_fix_breadth_gate(non_test_changed_files({"changed": cross_fix}), cross_fix))

        # 1-file + 2-line import ripples STILL rejected
        ripple = {"src/core.rs": 90, "src/a.rs": 2, "src/b.rs": 2, "src/c.rs": 2}
        self.assertFalse(passes_minimal_fix_breadth_gate(non_test_changed_files({"changed": ripple}), ripple))

        # Fast core repo prioritized ahead of 45m C++ monolith at equal base score
        rows = [
            {"repository": "infiniflow/infinity", "right": "aaa", "priority_score": 30.0, "ci_job_duration_sec": 1800, "hard_categories": ["a"]},
            {"repository": "kividbio/kividb", "right": "bbb", "priority_score": 30.0, "ci_job_duration_sec": 240, "hard_categories": ["a"]},
        ]
        ordered = interleave_diverse_rows(rows)
        self.assertEqual(ordered[0]["repository"], "kividbio/kividb")

    def test_v753_dac_override_drop_24cpus_nightly_rustfmt_precompile_and_parallel_eval(self) -> None:
        import inspect
        import yaml
        from cwci import gha_packager, packager
        from cwci.gha_engine.normalizer import normalize_repo_workflows
        from cwci.gha_engine.runner_engine import EnginePaths, ensure_airgap_docker_shim

        with tempfile.TemporaryDirectory() as td:
            # 1. Airgap docker shim defaults to 24 CPUs and drops DAC_OVERRIDE/DAC_READ_SEARCH on job containers only
            ep = EnginePaths.from_env(root=Path(td) / "rt", shared_work_root=Path(td) / "work")
            shim_txt = ensure_airgap_docker_shim(ep).read_text(encoding="utf-8")
            self.assertIn("CWCI_GHA_JOB_CPUS:-24", shim_txt)
            self.assertIn("--cap-drop=DAC_OVERRIDE --cap-drop=DAC_READ_SEARCH", shim_txt)
            self.assertIn("hardci-gha:*", shim_txt)

            # 2. Normalizer exports RUSTUP_TOOLCHAIN=nightly when stripping dtolnay/rust-toolchain@nightly
            repo_dir = Path(td) / "repo"
            wfd = repo_dir / ".github" / "workflows"
            wfd.mkdir(parents=True)
            (wfd / "fmt.yml").write_text(
                "name: Fmt\non: [push]\njobs:\n  fmt:\n    runs-on: ubuntu-latest\n    steps:\n"
                "      - uses: dtolnay/rust-toolchain@nightly\n        with:\n          components: rustfmt\n"
                "      - run: cargo fmt --all -- --check\n",
                encoding="utf-8",
            )
            out_dir = Path(td) / "norm"
            normalize_repo_workflows(repo_dir, out_dir, online_record_mode=False)
            steps = yaml.safe_load((out_dir / "fmt.yml").read_text(encoding="utf-8"))["jobs"]["fmt"]["steps"]
            self.assertIn("RUSTUP_TOOLCHAIN=nightly", steps[0]["run"])

        # 3. Warm script pre-compiles Rust & Go deps (compile-only, no test execution) and base image includes nano
        w_rust = gha_packager._build_warm_script({"tools": {"rust": "1.97.0"}, "go_mod_dirs": [], "pkg_json_dirs": []})
        self.assertIn("cargo check --tests", w_rust)
        w_go = gha_packager._build_warm_script({"tools": {"go": "1.26"}, "go_mod_dirs": ["."], "pkg_json_dirs": []})
        self.assertIn("go test -run=^$", w_go)
        self.assertIn('"nano"', inspect.getsource(gha_packager.generate_gha_dockerfile))

        # 4. Eval queue supports parallel nop + oracle and deduplicates candidate keys
        ev_src = inspect.getsource(packager.run_eval_queue)
        self.assertIn("CWCI_PARALLEL_NOP_ORACLE", ev_src)
        self.assertIn("seen_cand_keys", ev_src)

    def test_v754_network_prune_uses_until_30m_age_guard(self) -> None:
        import inspect
        from cwci import gc as cwci_gc, packager

        gc_src = inspect.getsource(cwci_gc)
        self.assertNotIn('["docker", "network", "prune", "-f"]', gc_src)
        self.assertIn('"until=30m"', gc_src)
        pk_src = inspect.getsource(packager.cleanup_orphaned_containers)
        self.assertNotIn('["docker", "network", "prune", "-f"]', pk_src)
        self.assertIn('"until=30m"', pk_src)

    def test_v756_taplo_and_rsproxy_nightly_warm(self) -> None:
        from cwci import gha_packager

        w = gha_packager._build_warm_script({"tools": {"rust": "1.97.0"}, "has_taplo": True, "go_mod_dirs": [], "pkg_json_dirs": []})
        self.assertIn("taplo-full-linux-x86_64.gz", w)
        self.assertIn("rsproxy.cn", w)

    def test_v758_bounded_warm_script_prevents_record_once_timeouts(self) -> None:
        import inspect
        from cwci import gha_packager

        w = gha_packager._build_warm_script({
            "tools": {"python": "3.12", "rust": "1.97.0", "node": "22", "go": "1.26"},
            "has_pnpm": True,
            "go_mod_dirs": ["."],
            "pkg_json_dirs": ["."],
        })
        self.assertIn("PIP_PREFER_BINARY=1", w)
        self.assertIn("PYO3_USE_ABI3_FORWARD_COMPATIBILITY=1", w)
        self.assertIn("NPM_CONFIG_FETCH_RETRIES=2", w)
        self.assertIn("uv sync --python /opt/venv/bin/python", w)
        self.assertIn("CWCI_WARM_DELTA", w)
        self.assertIn("export RUSTUP_DIST_SERVER=https://rsproxy.cn", w)
        self.assertIn("--registry=https://registry.npmjs.org", w)
        rec = inspect.getsource(gha_packager.record_once_freeze_image)
        repair = rec.split("<<'CWCI_WARM_REPAIR'", 1)[1].split("\nCWCI_WARM_REPAIR\n", 1)[0]
        delta = rec.split("<<'CWCI_WARM_DELTA_SCRIPT'", 1)[1].split("\nCWCI_WARM_DELTA_SCRIPT\n", 1)[0]
        for phase in (repair, delta):
            self.assertIn("bash /_cwci_stage/warm-gha.sh", phase)
            self.assertIn("npm ci", phase)
        self.assertIn("rustup component add", repair)
        self.assertIn("warm_checkout 900 /_rec/warm-repair.sh", rec)
        self.assertIn("warm_checkout 300 /_rec/warm-delta.sh", rec)
        self.assertNotIn("timeout 240 uv sync", rec)

    def test_v759_serialized_docker_commit_and_precompile_flag(self) -> None:
        import os
        import tempfile
        from types import SimpleNamespace
        from unittest import mock
        from cwci import gha_packager

        with mock.patch.dict(os.environ, {"CWCI_GHA_PRECOMPILE_DEPS": "0"}, clear=False):
            self.assertEqual(gha_packager._resolve_precompile_deps_flag(), "0")
        with mock.patch.dict(os.environ, {"CWCI_GHA_PRECOMPILE_DEPS": "1"}, clear=False):
            self.assertEqual(gha_packager._resolve_precompile_deps_flag(), "1")
        with mock.patch.dict(os.environ, {"DOCKER_HOST": "unix:///tmp/dind.sock"}, clear=False):
            os.environ.pop("CWCI_GHA_PRECOMPILE_DEPS", None)
            self.assertEqual(gha_packager._resolve_precompile_deps_flag(), "1")

        with tempfile.TemporaryDirectory() as td:
            lock_f = os.path.join(td, "commit.lock")
            seen = []
            def fake_run(cmd, capture_output=None, text=None, timeout=None):
                seen.append((cmd, timeout))
                return SimpleNamespace(returncode=0, stdout="sha256:abc\n", stderr="")
            with mock.patch.dict(os.environ, {"CWCI_DOCKER_COMMIT_LOCK": lock_f, "CWCI_SERIALIZE_DOCKER_COMMIT": "1"}, clear=False), \
                 mock.patch.object(gha_packager.subprocess, "run", side_effect=fake_run):
                res = gha_packager._run_serialized_docker_commit(["docker", "commit", "c1", "img:1"], timeout=900)
            self.assertEqual(res.returncode, 0)
            self.assertEqual(seen, [(["docker", "commit", "c1", "img:1"], 900)])
            self.assertTrue(os.path.exists(lock_f))
            import fcntl
            with open(lock_f, "a+") as held:
                fcntl.flock(held.fileno(), fcntl.LOCK_EX)
                try:
                    with mock.patch.dict(os.environ, {"CWCI_DOCKER_COMMIT_LOCK": lock_f, "CWCI_SERIALIZE_DOCKER_COMMIT": "1", "CWCI_DOCKER_COMMIT_SLOTS": "2"}, clear=False), \
                         mock.patch.object(gha_packager.subprocess, "run", side_effect=fake_run):
                        res2 = gha_packager._run_serialized_docker_commit(["docker", "commit", "c2", "img:2"], timeout=900)
                finally:
                    fcntl.flock(held.fileno(), fcntl.LOCK_UN)
            self.assertEqual(res2.returncode, 0)
            self.assertTrue(os.path.exists(lock_f + ".1"))

    def test_v761_go_priority_warm_and_pnpm_escape_fix(self) -> None:
        import inspect
        from cwci import gha_packager

        script = gha_packager._build_warm_script({"tools": {"go": "1.24", "node": "22"}, "has_pnpm": True})
        self.assertIn("export GOPATH=/go GOMODCACHE=/go/pkg/mod GOCACHE=/opt/go-build-cache", script)
        self.assertIn("timeout 240 go mod download || GOPROXY=https://proxy.golang.org,direct timeout 240 go mod download", script)
        self.assertNotIn("go mod download all", script)
        self.assertIn("go list -e -deps -test ./...", script)
        self.assertIn("CWCI_GO_ALREADY_WARMED", script)

        rec_src = inspect.getsource(gha_packager.record_once_freeze_image)
        go_pos = rec_src.index("Priority warming Go modules")
        pnpm_pos = rec_src.index("pnpm-lock.yaml")
        self.assertLess(go_pos, pnpm_pos)
        self.assertIn(r'pnpm@\\([0-9][0-9.]*\\).*/\\1/p', rec_src)
        self.assertNotIn("\x01", rec_src)

    def test_v762_lean_dockerfile_mode_and_aux_ecosystem_pruning(self) -> None:
        import io
        import tempfile
        from unittest import mock
        from cwci import gha_packager

        # Auxiliary docs/website/examples manifests must NOT pollute a pure Go repo's detected tools
        fake_files = [
            "go.mod",
            "cmd/main.go",
            "docs/package.json",
            "docs/pnpm-lock.yaml",
            "examples/requirements.txt",
            "website/pyproject.toml",
        ]
        with mock.patch.object(gha_packager, "_git_ls_tree", return_value=fake_files), \
             mock.patch.object(gha_packager, "_git_show_text", return_value="module x\ngo 1.24\n"), \
             mock.patch.object(gha_packager, "_pick_cached_or_pinned_version", side_effect=lambda lang, ver, pins: ver or "1.24"):
            eco = gha_packager.detect_repo_ecosystems(
                Path("/tmp/fake.git"),
                "a" * 40,
                {".github/workflows/ci.yml": "jobs:\n  test:\n    steps:\n      - run: go test ./...\n"},
                [],
            )
        self.assertEqual(list(eco["tools"].keys()), ["go"])
        self.assertFalse(eco["has_pnpm"])
        self.assertFalse(eco["has_uv"])

        with tempfile.TemporaryDirectory() as td:
            ctx = Path(td)
            log_buf = io.StringIO()
            gha_packager.generate_gha_dockerfile(ctx, eco, lambda ref, _log: f"{ref}@sha256:{'a'*64}", log_buf)
            df = (ctx / "Dockerfile").read_text(encoding="utf-8")
            self.assertIn("ARG CWCI_GHA_PRECOMPILE_DEPS=0", df)
            self.assertIn("COPY --from=warm /go/pkg/mod/ /go/pkg/mod/", df)
            self.assertNotIn("COPY --from=warm /root/.cargo/", df)
            self.assertNotIn("COPY --from=warm /opt/venv/", df)
            self.assertNotIn("set -uo pipefail", df)
            self.assertIn("CWCI_WARM_DELTA=1 timeout 240 bash /tmp/warm-gha.sh", df)

    def test_v762c_gc_prune_upstream_cache(self) -> None:
        import os
        import tempfile
        import time
        from cwci import gc

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            up = root / "upstream"
            up.mkdir()
            now = time.time()
            # 3 files x 1MB: oldest two (600s, 500s old) + newest fresh (10s old)
            for name, age in (("old1.json", 600), ("old2.json", 500), ("fresh.json", 10)):
                p = up / name
                p.write_bytes(b"x" * (1024 * 1024))
                os.utime(p, (now - age, now - age))
            # Cap at 0.002 GB (~2MB) -> evicts oldest until <= 1.5MB while sparing fresh.json
            removed, freed = gc.prune_upstream_cache(root, max_gb=2.0 / 1024.0, min_age_sec=180)
            self.assertEqual(removed, 2)
            self.assertEqual(freed, 2 * 1024 * 1024)
            self.assertTrue((up / "fresh.json").exists())
            self.assertFalse((up / "old1.json").exists())

    def test_v763_common_oracle_fixes_gates_rust_toolchain_dynamic_os_uv(self) -> None:
        import subprocess
        import tempfile
        from unittest import mock
        from cwci import gha_packager
        from cwci.gha_engine import normalizer

        # 1) Dynamic OS matrix expression pinned to ubuntu-latest
        st, dropped = normalizer._filter_matrix_non_linux(
            {"matrix": {"os": "${{ fromJSON(needs.plan.outputs.os) }}", "shard": [1, 2]}}
        )
        self.assertFalse(dropped)
        self.assertEqual(st["matrix"]["os"], ["ubuntu-latest"])
        self.assertEqual(st["matrix"]["shard"], [1, 2])

        # 2) xvfb + vulkan auto-detected in apt_packages
        with mock.patch.object(gha_packager, "_git_ls_tree", return_value=["Cargo.toml"]), \
             mock.patch.object(gha_packager, "_git_show_text", return_value=""), \
             mock.patch.object(gha_packager, "_pick_cached_or_pinned_version", return_value="1.88"):
            eco = gha_packager.detect_repo_ecosystems(
                Path("/tmp/fake.git"),
                "a" * 40,
                {".github/workflows/ci.yml": "run: xvfb-run cargo test # lavapipe vulkan\n"},
                [],
            )
        self.assertIn("xvfb", eco["apt_packages"])
        self.assertIn("mesa-vulkan-drivers", eco["apt_packages"])

        # 3) rust-toolchain.toml pinned nightly + uv --prerelease=allow in warm script
        sh = gha_packager._build_warm_script({"tools": {"rust": "1.88", "python": "3.12"}, "has_uv": True})
        self.assertIn("rust-toolchain.toml", sh)
        self.assertIn("--prerelease=allow", sh)
        # Verify bash syntax of generated warm script is 100% valid
        with tempfile.TemporaryDirectory() as td:
            sp = Path(td) / "warm.sh"
            sp.write_text(sh, encoding="utf-8")
            chk = subprocess.run(["bash", "-n", str(sp)], capture_output=True, text=True)
            self.assertEqual(chk.returncode, 0, chk.stderr)

        # 4) Aggregator gate job (`All tests pass` / `CI Gate`) dropped & unwrapped to real Linux jobs
        with tempfile.TemporaryDirectory() as td:
            dest = Path(td)
            wf_dir = dest / "wrong" / ".github" / "workflows"
            wf_dir.mkdir(parents=True)
            (wf_dir / "ci.yml").write_text(
                "name: CI\non: push\njobs:\n"
                "  test-linux:\n"
                "    runs-on: ubuntu-latest\n"
                "    steps:\n"
                "      - run: cargo test\n"
                "  test-windows:\n"
                "    runs-on: windows-latest\n"
                "    steps:\n"
                "      - run: cargo test\n"
                "  all-tests-pass:\n"
                "    name: All tests pass\n"
                "    needs: [test-linux, test-windows]\n"
                "    runs-on: ubuntu-latest\n"
                "    steps:\n"
                "      - name: check test jobs\n"
                "        env:\n"
                "          jobs: ${{ toJSON(needs) }}\n"
                "        run: echo check\n",
                encoding="utf-8",
            )
            cands = [{
                "workflows": [{
                    "workflow": ".github/workflows/ci.yml",
                    "fault_jobs": [{"name": "All tests pass", "conclusion": "failure"}],
                }],
            }]
            kept, jobs_map, _ = gha_packager.select_target_workflows_and_jobs(
                dest, {"repository": "org/repo", "wrong": "a" * 40, "right": "b" * 40}, cands, {}, include_siblings=False
            )
            self.assertEqual(kept, ["ci.yml"])
            self.assertEqual(jobs_map["ci.yml"], ["test-linux"])

    def test_v765_workflow_setup_extractor_npm_registry_bun_cargo_and_apt_purge(self) -> None:
        import io
        import tempfile
        from cwci import gha_packager
        from cwci.gha_engine import normalizer

        # 1) R4 stubs `sudo apt-get remove --purge man-db`
        wf_txt = (
            "name: CI\non: push\njobs:\n  test:\n    runs-on: ubuntu-latest\n    steps:\n"
            "      - name: Test deps\n        run: |\n"
            "          sudo apt-get remove --purge man-db\n"
            "          uv sync --python 3.13 --extra test --index-url https://pypi.org/simple/\n"
            "          python -m pip install -e '.[test]' && pytest tests/\n"
            "          echo $GITHUB_TOKEN && pip install secret-pkg\n"
        )
        with tempfile.TemporaryDirectory() as td:
            src = Path(td) / "src"
            (src / ".github" / "workflows").mkdir(parents=True)
            (src / ".github" / "workflows" / "ci.yml").write_text(wf_txt, encoding="utf-8")
            out = Path(td) / "norm"
            normalizer.normalize_repo_workflows(src, out, action_mirror_mode="passthrough")
            norm_txt = (out / "ci.yml").read_text(encoding="utf-8")
            self.assertIn("pre-baked toolchain/pkg skipped: sudo apt-get remove --purge man-db", norm_txt)

        # 2) Workflow setup command extractor keeps safe install clauses and drops tests/secrets
        cmds = gha_packager._extract_workflow_setup_commands({"ci.yml": wf_txt})
        self.assertIn("uv sync --python 3.13 --extra test --index-url https://pypi.org/simple/", cmds)
        self.assertIn("python -m pip install -e '.[test]'", cmds)
        self.assertFalse(any("pytest" in c or "GITHUB_TOKEN" in c or "apt-get" in c for c in cmds))

        # 3) Warm script & Dockerfile: npm registry.npmjs.org, bun persistence, cargo 300s + metadata, workflow_setup_cmds
        eco = {
            "tools": {"rust": "1.88", "node": "22"},
            "order": ["rust", "node"],
            "has_bun": True,
            "workflow_setup_cmds": cmds,
        }
        sh = gha_packager._build_warm_script(eco)
        self.assertIn("timeout 300 cargo fetch --locked", sh)
        self.assertIn("cargo metadata --format-version=1", sh)
        self.assertIn("npm ci --ignore-scripts --cache /opt/npm-cache --registry=https://registry.npmjs.org", sh)
        self.assertIn("/opt/eco-cache/bun-global", sh)
        self.assertIn("Executing extracted workflow setup/install steps", sh)

        with tempfile.TemporaryDirectory() as td:
            ctx = Path(td)
            gha_packager.generate_gha_dockerfile(ctx, eco, lambda ref, _log: f"{ref}@sha256:{'b'*64}", io.StringIO())
            df = (ctx / "Dockerfile").read_text(encoding="utf-8")
            self.assertIn("/opt/eco-cache/bun/bun /usr/local/bin/bun", df)

    def test_direct_control_runs_the_scheduled_digest(self):
        from cwci import packager

        digest = "sha256:" + "a" * 64
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            task = root / "task"
            tests = task / "tests"
            tests.mkdir(parents=True)
            (tests / "test.sh").touch()
            (tests / "verify_spec.json").write_text(json.dumps({"runner_image": "hardci-gha:mutable"}))
            jobs = root / "jobs"
            with patch.dict(os.environ, CWCI_GHA_WORK_ROOT=td), \
                 patch.object(packager, "_prepare_host_fail_repo_for_fast_verifier", return_value=None), \
                 patch.object(subprocess, "run", return_value=subprocess.CompletedProcess([], 0, "", "")):
                self.assertTrue(packager._run_direct_gha_verifier_trial(
                    task, "nop", "nop", jobs, jobs / "nop", expected_image=digest,
                ))
            spec = next((jobs / "nop").glob("*/fast_verify_spec.json"))
            self.assertEqual(json.loads(spec.read_text())["runner_image"], digest)

    def test_repaired_key_does_not_reuse_the_previous_control_pair(self):
        from cwci import packager

        with tempfile.TemporaryDirectory() as td:
            evaluations = Path(td)
            old = evaluations / "old"
            old.mkdir()
            (old / "nop.json").write_text('{"state":"scored"}')
            (evaluations / "new").symlink_to(old.name, target_is_directory=True)
            jobs = packager.control_jobs_for_key(evaluations, "new")
            jobs.mkdir()
            self.assertFalse((jobs / "nop.json").exists())
            self.assertEqual(packager.control_jobs_for_key(evaluations, "new"), jobs)
            self.assertEqual(packager.control_jobs_for_key(evaluations, "old"), old)
            self.assertEqual(packager.control_jobs_for_key(evaluations, "fresh"), evaluations / "fresh")
            self.assertTrue((old / "nop.json").is_file())

    def test_missing_wheel_blocks_inline_retag(self):
        log = "ERROR: No matching distribution found for chromadb<2,>=1.5.4"
        required = gha_packager._missing_pip_requirements(log)
        self.assertEqual(required, ["chromadb<2,>=1.5.4"])
        _, warm, _ = gha_packager._deterministic_missing_dep_repair(log)
        self.assertTrue(any(required[0] in cmd for cmd in warm))
        with tempfile.TemporaryDirectory() as td:
            tar = Path(td) / "fault.tar"
            tar.touch()
            commands = []

            def run(argv, **kwargs):
                commands.append(argv)
                if "--find-links=/opt/wheels" in argv:
                    self.assertIn("--no-index", argv)
                    self.assertEqual(argv[-1], required[0])
                    self.assertTrue(kwargs["check"])
                    raise subprocess.CalledProcessError(1, argv)
                return subprocess.CompletedProcess(argv, 0, "", "")

            with patch.object(gha_packager, "_resolve_gha_stage_work_root", return_value=Path(td)), \
                 patch.object(gha_packager, "_resolve_container_reachable_proxy", return_value=""), \
                 patch.object(subprocess, "run", side_effect=run):
                with self.assertRaises(subprocess.CalledProcessError):
                    gha_packager.build_gha_incremental_overlay(
                        {"repository": "owner/example", "right": "abcdef"}, tar, "old", "new",
                        {"verify_pip_requirements": required}, None,
                    )
            self.assertFalse(any(argv[:2] == ["docker", "commit"] for argv in commands))

    def test_v1050_partial_or_multi_abi_wheel_delta_allows_commit(self) -> None:
        import io
        from cwci import gha_packager

        required = ["torch==2.6.0", "sqlglot==30.6.0"]
        with tempfile.TemporaryDirectory() as td:
            tar = Path(td) / "fault.tar"
            tar.touch()
            commands = []

            def run(argv, **kwargs):
                commands.append(argv)
                if "--find-links=/opt/wheels" in argv:
                    raise subprocess.CalledProcessError(1, argv)
                if argv[:2] == ["docker", "exec"] and any("CWCI_WHEEL_DELTA_OK" in str(a) for a in argv):
                    return subprocess.CompletedProcess(argv, 0, "CWCI_WHEEL_DELTA_OK\n", "")
                if argv[:2] == ["docker", "inspect"]:
                    return subprocess.CompletedProcess(argv, 0, "true false\n", "")
                return subprocess.CompletedProcess(argv, 0, "sha256:newimg\n", "")

            with patch.object(gha_packager, "_resolve_gha_stage_work_root", return_value=Path(td)), \
                 patch.object(gha_packager, "_resolve_container_reachable_proxy", return_value=""), \
                 patch.object(gha_packager, "_run_serialized_docker_commit", return_value=subprocess.CompletedProcess(["docker", "commit"], 0, "sha256:newimg\n", "")), \
                 patch.object(subprocess, "run", side_effect=run):
                gha_packager.build_gha_incremental_overlay(
                    {"repository": "owner/example", "right": "abcdef"}, tar, "old", "new",
                    {"verify_pip_requirements": required}, io.StringIO(),
                )
            self.assertTrue(any(argv[:2] == ["docker", "exec"] and any("CWCI_WHEEL_DELTA_OK" in str(a) for a in argv) for argv in commands))

    def test_v766_zero_llm_deterministic_missing_dep_repair(self) -> None:
        from cwci import gha_packager

        log = (
            "Package alsa was not found in the pkg-config search path.\n"
            "rust-lld: error: unable to find library -lffi\n"
            "fatal error: sqlite3.h: No such file or directory\n"
            "/__w/_temp/x.sh: line 1: bun: command not found\n"
            "bash: xvfb-run: command not found\n"
            "FileNotFoundError: [Errno 2] No such file or directory: 'gh'\n"
        )
        apts, cmds, reason = gha_packager._deterministic_missing_dep_repair(log)
        self.assertIn("libasound2-dev", apts)
        self.assertIn("libffi-dev", apts)
        self.assertIn("libsqlite3-dev", apts)
        self.assertIn("xvfb", apts)
        self.assertIn("gh", apts)
        self.assertTrue(any("bun" in c for c in cmds))
        self.assertIn("pkg-config:alsa->libasound2-dev", reason)
        self.assertIn("-lffi->libffi-dev", reason)

    def test_v767_locale_uv_npm_bun_pnpm_anticheat_and_gc_mirrors(self) -> None:
        import io
        import os
        import time
        from cwci import gc, gha_packager
        from cwci.gha_engine import verifier

        # 1. Dockerfile ENV UTF-8 locale + bun/pnpm PATH + uv python install without head -n 4 + npm package.json fallback
        eco = {
            "tools": {"python": "3.13", "node": "22"},
            "order": ["python", "node"],
            "has_pnpm": True,
            "has_bun": True,
        }
        sh = gha_packager._build_warm_script(eco)
        self.assertIn("[ -f .python-version ]", sh)
        self.assertIn(".github/workflows/*.yaml pyproject.toml", sh)
        self.assertNotIn("sort -u | head -n 4", sh)
        self.assertIn("UV_PYTHON_INSTALL_DIR=/opt/eco-cache/uv-python", sh)
        self.assertIn("timeout 240 npm ci --ignore-scripts --cache /opt/npm-cache --registry=https://registry.npmjs.org", sh)
        self.assertIn("npm cache add node-gyp", sh)
        self.assertIn("/root/.bun/bin/bun", sh)

        with tempfile.TemporaryDirectory() as td:
            ctx = Path(td)
            gha_packager.generate_gha_dockerfile(ctx, eco, lambda ref, _log: f"{ref}@sha256:{'c'*64}", io.StringIO())
            df = (ctx / "Dockerfile").read_text(encoding="utf-8")
            self.assertIn("ENV LANG=C.UTF-8", df)
            self.assertIn("ENV LC_ALL=C.UTF-8", df)
            self.assertIn("/opt/eco-cache/bun", df)
            self.assertIn("cwci-python.conf", df)

        # 2. Anti-cheat allows TypeScript @ts-expect-error negative type tests, still blocks @ts-ignore / @ts-nocheck
        with tempfile.TemporaryDirectory() as td:
            base = Path(td) / "base"
            agent = Path(td) / "agent"
            (base / "tests").mkdir(parents=True)
            (agent / "tests").mkdir(parents=True)
            (base / "tests" / "types.test.ts").write_text("expect(1).toBe(1);\n", encoding="utf-8")
            (agent / "tests" / "types.test.ts").write_text(
                "expect(1).toBe(1);\n// @ts-expect-error invalid arg\nfn(123);\n", encoding="utf-8"
            )
            ok, reason = verifier._check_test_tamper(base, agent, ["tests/types.test.ts"], [])
            self.assertTrue(ok, reason)

            (agent / "tests" / "types.test.ts").write_text(
                "expect(1).toBe(1);\n// @ts-nocheck\n", encoding="utf-8"
            )
            ok2, reason2 = verifier._check_test_tamper(base, agent, ["tests/types.test.ts"], [])
            self.assertFalse(ok2)
            self.assertIn("@ts-nocheck", reason2)

        # 3. GC harvest/git-mirrors cap evicts oldest bare mirrors older than min_age_sec
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            gm = root / "harvest" / "git-mirrors"
            gm.mkdir(parents=True)
            old_ts = time.time() - 3600
            for idx in range(4):
                d = gm / f"repo{idx}.git"
                d.mkdir()
                f = d / "pack.bin"
                f.write_bytes(b"x" * (1024 * 1024))
                ts = old_ts + idx * 60
                os.utime(f, (ts, ts))
                os.utime(d, (ts, ts))
            removed, freed = gc.prune_harvest_mirrors(root, max_gb=2.0 / 1024.0, min_age_sec=600)
            self.assertGreaterEqual(removed, 2)
            self.assertGreaterEqual(freed, 2 * 1024 * 1024)

    def test_v768_hard_funnel_v2_rescues_sea_orm_and_blocks_fake_big_patches(self) -> None:
        from cwci import auditor

        # sea-orm caliber (0/0/1, 3 files, 56 lines, golden domain) MUST pass hard_funnel_v2
        sea_orm_changed = {"src/entity/query.rs": 22, "src/driver/sqlx.rs": 20, "src/schema/mod.rs": 14}
        self.assertFalse(auditor.hard_source_gate("seaql/sea-orm", sea_orm_changed, hard_funnel_v2=False))
        self.assertTrue(auditor.hard_source_gate("seaql/sea-orm", sea_orm_changed, hard_funnel_v2=True))

        # 2-file precision core engine bug (40L) in golden domain MUST pass hard_funnel_v2
        gorm_changed = {"callbacks/query.go": 22, "clause/where.go": 18}
        self.assertTrue(auditor.hard_source_gate("go-gorm/gorm", gorm_changed, hard_funnel_v2=True))

        # Fake big patches (awesome-*, faker*, mechanical fan-out) MUST STILL be rejected under hard_funnel_v2
        self.assertFalse(auditor.hard_source_gate("faker-js/faker", {"src/a.ts": 100, "src/b.ts": 100, "src/c.ts": 100}, hard_funnel_v2=True))
        self.assertFalse(auditor.hard_source_gate("quemsah/awesome-claude-plugins", {"src/a.py": 80, "src/b.py": 80, "src/c.py": 80}, hard_funnel_v2=True))
        self.assertFalse(auditor.hard_source_gate("seaql/sea-orm", {f"src/a{i}.rs": 8 for i in range(15)}, hard_funnel_v2=True))

        # Non-golden repo with 3 files / 65 lines passes hard_funnel_v2, but tiny 2 files / 30 lines is rejected
        self.assertTrue(auditor.hard_source_gate("org/real-app", {"src/a.py": 25, "src/b.py": 22, "src/c.py": 18}, hard_funnel_v2=True))
        self.assertFalse(auditor.hard_source_gate("org/real-app", {"src/a.py": 15, "src/b.py": 15}, hard_funnel_v2=True))

        # Compile/syntax-only easy error regex matches obvious 1/1/1 compiler errors, not semantic assertion failures
        self.assertIsNotNone(auditor.COMPILE_SYNTAX_EASY_LOG_RE.search("error[E0425]: cannot find value `foo` in this scope"))
        self.assertIsNotNone(auditor.COMPILE_SYNTAX_EASY_LOG_RE.search("src/app.ts(12,5): error TS2322: Type 'string' is not assignable"))
        self.assertIsNone(auditor.COMPILE_SYNTAX_EASY_LOG_RE.search("AssertionError: expected transaction isolation level SERIALIZABLE, got READ COMMITTED"))

    def test_v769_oracle_needs_closure_empty_proxy_unset_and_offline_apt_shim(self) -> None:
        import os
        import subprocess
        import tempfile
        from cwci.gha_engine import normalizer, runner_engine

        # 1. allowed_jobs expands transitive Linux `needs:` (kividb build-tests -> test) and rewrites dropped non-Linux dep if-guard
        wf_txt = (
            "name: CI\non: push\njobs:\n"
            "  build-tests:\n"
            "    runs-on: ubuntu-latest\n"
            "    steps:\n"
            "      - run: cargo test --no-run\n"
            "  macos-check:\n"
            "    runs-on: macos-latest\n"
            "    steps:\n"
            "      - run: echo macos\n"
            "  test:\n"
            "    needs: [build-tests, macos-check]\n"
            "    if: \"!cancelled() && needs.build-tests.result == 'success' && needs.macos-check.result == 'success'\"\n"
            "    runs-on: ubuntu-latest\n"
            "    steps:\n"
            "      - run: DEBIAN_FRONTEND=noninteractive sudo -E apt-get update && cargo test\n"
        )
        with tempfile.TemporaryDirectory() as td:
            src = Path(td) / "src"
            (src / ".github" / "workflows").mkdir(parents=True)
            (src / ".github" / "workflows" / "ci.yml").write_text(wf_txt, encoding="utf-8")
            out = Path(td) / "norm"
            normalizer.normalize_repo_workflows(
                src, out, allowed_workflows=["ci.yml"], allowed_jobs={"ci.yml": ["test"]}, action_mirror_mode="passthrough"
            )
            doc = normalizer._yaml_load((out / "ci.yml").read_text(encoding="utf-8"))
            self.assertIn("build-tests", doc["jobs"])
            self.assertNotIn("macos-check", doc["jobs"])
            self.assertEqual(doc["jobs"]["test"]["needs"], ["build-tests"])
            self.assertIn("needs.build-tests.result == 'success'", doc["jobs"]["test"]["if"])
            self.assertNotIn("needs.macos-check.result", doc["jobs"]["test"]["if"])
            self.assertIn("pre-baked toolchain/pkg skipped", doc["jobs"]["test"]["steps"][0]["run"])

        # 2. Offline runtime helpers unset empty HTTP_PROXY (fixes Node undici `Proxy uri is mandatory`) and shim apt-get/sudo
        with tempfile.TemporaryDirectory() as td:
            sw = Path(td)
            env_sh, bin_dir = runner_engine._ensure_offline_runtime_helpers(sw)
            self.assertTrue(env_sh.is_file())
            self.assertTrue((bin_dir / "apt-get").is_file())
            self.assertTrue((bin_dir / "sudo").is_file())
            # Verify empty HTTP_PROXY is unset while non-empty custom proxy is preserved
            base_env = {k: v for k, v in os.environ.items() if k not in ("POSIXLY_CORRECT", "SHELLOPTS", "ENV", "CDPATH")}
            test_env = {**base_env, "BASH_ENV": str(env_sh), "HTTP_PROXY": "", "http_proxy": "", "HTTPS_PROXY": "http://127.0.0.1:9999"}
            cp = subprocess.run(
                ["bash", "-c", 'python3 -c "import os; print(\'HTTP_PROXY\' in os.environ, os.environ.get(\'HTTPS_PROXY\'))"'],
                env=test_env, capture_output=True, text=True, check=True,
            )
            self.assertEqual(cp.stdout.strip(), "False http://127.0.0.1:9999")
            # Verify apt-get shim skips update/install cleanly
            cp2 = subprocess.run(
                [str(bin_dir / "apt-get"), "update", "-qq"],
                capture_output=True, text=True, check=True,
            )
            self.assertIn("skipped pre-baked apt-get", cp2.stdout)
            # Verify bash syntax of sudo shim
            chk = subprocess.run(["bash", "-n", str(bin_dir / "sudo")], capture_output=True, text=True)
            self.assertEqual(chk.returncode, 0, chk.stderr)

    def test_v770_two_strike_quarantine_preseal_hardening_and_alljobs_optional_prune(self) -> None:
        import json
        import tempfile
        import yaml
        from cwci import gha_packager, packager

        # 1. Two-strike failed admission counter aggregates across task dirs per (repo, wrong8, right8)
        with tempfile.TemporaryDirectory() as td:
            store = Path(td)
            ev = store / packager.CAMPAIGN_NAME / "evidence"
            for h, st in (("aaaa1111aa", "oracle_unexpected_reward"), ("bbbb2222bb", "nop_offline_env_error")):
                adm = ev / f"owner-repo-12345678-abcdef12-{h}-gha" / "evaluations" / "run1" / "admission.json"
                adm.parent.mkdir(parents=True, exist_ok=True)
                adm.write_text(json.dumps({"status": st}), encoding="utf-8")
                (adm.parent.parent / "repaired-key").symlink_to("run1", target_is_directory=True)
                (adm.parent.parent / "second-key").symlink_to("repaired-key", target_is_directory=True)
            acc = ev / "owner-repo-99999999-88888888-cccc3333cc-gha" / "evaluations" / "run1" / "admission.json"
            acc.parent.mkdir(parents=True, exist_ok=True)
            acc.write_text(json.dumps({"status": "accepted"}), encoding="utf-8")
            counts = packager._scan_failed_admission_counts(store)
            self.assertEqual(counts.get("owner-repo-12345678-abcdef12"), 2)
            self.assertEqual(counts.get("owner-repo-99999999-88888888", 0), 0)

        # 2. Pre-seal script hardens Go //go:embed (-e), Cargo mirror fallback to upstream crates.io, and 480s repair budget
        self.assertIn("go list -deps -e ./...", gha_packager._WARM_SMOKE_SCRIPT)
        self.assertIn("CARGO_NET_GIT_FETCH_WITH_CLI=true", gha_packager._WARM_SMOKE_SCRIPT)
        self.assertIn("timeout -k 2 480", gha_packager._WARM_SMOKE_SCRIPT)
        self.assertIn("pkg.devOptional", gha_packager._WARM_SMOKE_SCRIPT)

        # 3. All-jobs fallback in _filter_infeasible_optional_siblings prunes playwright browser job while preserving core tests
        wf = yaml.safe_dump({
            "on": ["push"],
            "jobs": {
                "test-rust": {"runs-on": "ubuntu-latest", "steps": [{"run": "cargo test"}]},
                "test-browser": {"runs-on": "ubuntu-latest", "steps": [{"run": "npx playwright install && npm test"}]},
            },
        })
        jobs_map: dict[str, list[str]] = {}
        opt: dict[str, list[str]] = {}
        res = gha_packager._filter_infeasible_optional_siblings(wf, "pydantic/monty", "ci.yml", jobs_map, opt)
        self.assertIsNone(res)
        self.assertEqual(jobs_map.get("ci.yml"), ["test-rust"])

    def test_v771_nested_composite_action_extract_and_elite_unban(self) -> None:
        import io
        import json
        import tarfile
        import tempfile
        from cwci import gha_packager

        with tempfile.TemporaryDirectory() as td:
            tar_p = Path(td) / "setup-just.tar.gz"
            action_yml = (
                "name: setup-just\n"
                "runs:\n"
                "  using: composite\n"
                "  steps:\n"
                "    - uses: extractions/setup-crate@0551596312d4008a6dfbc4d3c38fa20eaef46d2d\n"
                "    - uses: ./local-helper\n"
                "    - uses: docker://alpine:3.19\n"
                "    - uses: ${{ inputs.extra_action }}\n"
            ).encode("utf-8")
            with tarfile.open(tar_p, "w:gz") as tf:
                ti = tarfile.TarInfo("extractions-setup-just-53165ef/action.yml")
                ti.size = len(action_yml)
                tf.addfile(ti, io.BytesIO(action_yml))
            nested = gha_packager._extract_nested_uses_from_tarball(tar_p)
            self.assertEqual(nested, ["extractions/setup-crate@0551596312d4008a6dfbc4d3c38fa20eaef46d2d"])

        kickoff = json.loads(
            (Path(__file__).resolve().parents[1] / "configs" / "jty1_near_miss_kickoff.json").read_text(encoding="utf-8")
        )
        excluded = {s.split()[0].casefold() for s in kickoff["hard_offline_dead_ends_do_not_retry"]}
        self.assertNotIn("temporalio/sdk-go", excluded)
        self.assertNotIn("graphile/crystal", excluded)

    def test_v772_cleanup_guards_active_verifiers_and_non_priority_build_cap(self) -> None:
        cleanup_src = (
            Path(__file__).resolve().parents[1] / "scripts" / "cleanup_unused_docker_30m.py"
        ).read_text(encoding="utf-8")
        self.assertIn("verifier__trial", cleanup_src)
        self.assertNotIn("/dind-ram", cleanup_src)
        gp_src = (
            Path(__file__).resolve().parents[1] / "cwci" / "gha_packager.py"
        ).read_text(encoding="utf-8")
        self.assertIn("CWCI_MAX_NON_PRIORITY_BUILD_SEC", gp_src)
        self.assertIn("refs/remotes/origin/main", gp_src)
        self.assertIn("--retry-all-errors", gp_src)
        self.assertIn("python[-_ ]?version|requires-python|UV_PYTHON", gp_src)
        self.assertIn("ENV UV_PYTHON=", gp_src)
        self.assertIn("cadquery-ocp", gp_src)
        pkg_src = (
            Path(__file__).resolve().parents[1] / "cwci" / "packager.py"
        ).read_text(encoding="utf-8")
        self.assertIn("max_non_priority_build_slots", pkg_src)

    def test_v773_uv_sync_omits_global_virtual_env_override(self) -> None:
        import io
        import tempfile
        from cwci import gha_packager

        with tempfile.TemporaryDirectory() as td:
            ctx1 = Path(td) / "uv_sync_ctx"
            ctx1.mkdir()
            (ctx1 / "repair.tar").write_bytes(b"")
            (ctx1 / "fault.tar").write_bytes(b"")
            gha_packager.generate_gha_dockerfile(
                ctx1,
                {"tools": {"python": "3.14", "rust": "1.88.0"}, "primary": "rust", "order": ["rust", "python"], "has_uv": True, "has_uv_sync": True},
                lambda img, _log=None: img,
                io.StringIO(),
            )
            df_uv = (ctx1 / "Dockerfile").read_text(encoding="utf-8")
            self.assertNotIn("ENV VIRTUAL_ENV=/opt/venv", df_uv)
            self.assertIn("ENV UV_PYTHON=3.14", df_uv)

            ctx2 = Path(td) / "pip_ctx"
            ctx2.mkdir()
            (ctx2 / "repair.tar").write_bytes(b"")
            (ctx2 / "fault.tar").write_bytes(b"")
            gha_packager.generate_gha_dockerfile(
                ctx2,
                {"tools": {"python": "3.12"}, "primary": "python", "order": ["python"], "has_uv": False, "has_uv_sync": False},
                lambda img, _log=None: img,
                io.StringIO(),
            )
            df_pip = (ctx2 / "Dockerfile").read_text(encoding="utf-8")
            self.assertIn("ENV VIRTUAL_ENV=/opt/venv", df_pip)
            self.assertIn("ENV UV_PYTHON=3.12", df_pip)

    def test_v774_hard_priority_repos_bypass_missing_star_cache(self) -> None:
        aud_src = (
            Path(__file__).resolve().parents[1] / "cwci" / "auditor.py"
        ).read_text(encoding="utf-8")
        self.assertIn("policy_priority_repos =", aud_src)
        self.assertIn("if min_stars > 0 and repo_cf not in policy_priority_repos:", aud_src)
        gp_src = (
            Path(__file__).resolve().parents[1] / "cwci" / "gha_packager.py"
        ).read_text(encoding="utf-8")
        self.assertIn('"All Workflows finished successfully" not in rc_txt', gp_src)
        self.assertIn("docker\\s+(?:compose|buildx?|run|push|pull)\\b", gp_src)
        self.assertIn("/opt/cargo-target/llvm-cov-target", gp_src)
        self.assertIn("_run_serialized_docker_commit(commit_cmd, timeout=1500", gp_src)
        self.assertIn('_hsg_policy.get("hard_source_gate", True)', gp_src)
        self.assertIn("CWCI_MAX_PRIORITY_BUILD_SEC", gp_src)
        self.assertIn("git -C /_rec/repo clean -ffdx", gp_src)
        comp_src = (
            Path(__file__).resolve().parents[1] / "cwci" / "compiler.py"
        ).read_text(encoding="utf-8")
        self.assertIn("ubuntu-(?:latest|\\d{2}\\.\\d{2})(?:-\\d+-cores?)?", comp_src)

    def test_v775_benign_offline_log_in_passing_oracle_not_rejected(self) -> None:
        from cwci import gha_packager

        with tempfile.TemporaryDirectory() as td:
            jobs = Path(td)
            nop_ver = jobs / "nop" / "run1" / "verifier"
            orc_ver = jobs / "oracle" / "run1" / "verifier"
            (nop_ver / "gha_logs").mkdir(parents=True)
            (orc_ver / "gha_logs").mkdir(parents=True)

            (jobs / "nop.json").write_text(json.dumps({
                "state": "scored",
                "reward": 0,
                "result": str(nop_ver.parent / "result.json"),
            }), encoding="utf-8")
            (jobs / "oracle.json").write_text(json.dumps({
                "state": "scored",
                "reward": 1,
                "result": str(orc_ver.parent / "result.json"),
            }), encoding="utf-8")

            (nop_ver / "gha_verdict.json").write_text(json.dumps({
                "verdict": "FAIL",
                "reward": 0.0,
                "ci_evaluation": {
                    "all_passed": False,
                    "timed_out": False,
                    "job_outcomes": ["[CI / Test] Job Completed with Status: Failed"],
                },
            }), encoding="utf-8")
            (orc_ver / "gha_verdict.json").write_text(json.dumps({
                "verdict": "PASS",
                "reward": 1.0,
                "ci_evaluation": {
                    "all_passed": True,
                    "timed_out": False,
                    "job_outcomes": ["[CI / Test] Job Completed with Status: Succeeded"],
                },
            }), encoding="utf-8")

            # Both nop and passing oracle log a caught EAI_AGAIN from a unit test;
            # nop fails genuinely on an AssertionError in a patched test file.
            (nop_ver / "gha_logs" / "ci_evaluation.log").write_text(
                "| [cause]: Error: getaddrinfo EAI_AGAIN api.openfront.dev\n"
                "| FAIL tests/client/graphics/GameRendererCreate.test.ts\n"
                "| AssertionError: expected false to be true\n",
                encoding="utf-8",
            )
            (orc_ver / "gha_logs" / "ci_evaluation.log").write_text(
                "| [cause]: Error: getaddrinfo EAI_AGAIN api.openfront.dev\n"
                "| All 6550 tests passed\n",
                encoding="utf-8",
            )

            cfg = {
                "patched_files": ["tests/client/graphics/GameRendererCreate.test.ts"],
                "historical_fragments": ["AssertionError: expected false to be true"],
            }
            self.assertEqual(gha_packager.assess_gha_side("nop", 0, jobs, cfg), "ok")

            # If oracle did NOT log EAI_AGAIN (so it's a real nop-only offline failure), still reject.
            (orc_ver / "gha_logs" / "ci_evaluation.log").write_text(
                "| All 6550 tests passed\n",
                encoding="utf-8",
            )
            self.assertEqual(
                gha_packager.assess_gha_side("nop", 0, jobs, cfg),
                "nop_offline_env_error",
            )

    def test_v775_ensure_local_actions_handles_truncated_tar_and_staged_invalidation(self) -> None:
        from cwci import gha_packager

        with tempfile.TemporaryDirectory() as td:
            src_git = Path(td) / "source.git"
            src_git.mkdir()
            tree_dir = Path(td) / "wrong"
            with unittest.mock.patch("subprocess.run") as mrun:
                mrun.side_effect = [
                    subprocess.CompletedProcess(["git"], 0, b"", b""),
                    subprocess.CompletedProcess(["git"], 0, b"short", b""),
                ]
                gha_packager._ensure_local_actions_extracted(src_git, "abc123", tree_dir)
                self.assertFalse((tree_dir / ".github" / "actions").exists())

        aud_src = (Path(__file__).resolve().parents[1] / "cwci" / "auditor.py").read_text(encoding="utf-8")
        self.assertIn("staged.discard(key)", aud_src)
        pkg_src = (Path(__file__).resolve().parents[1] / "cwci" / "packager.py").read_text(encoding="utf-8")
        self.assertIn("last_comp_ver = cur_comp_ver", pkg_src)

    def test_v776_multijob_siblings_salvage_and_stranger_hard_gate(self) -> None:
        from cwci import gha_packager

        with tempfile.TemporaryDirectory() as td:
            dest = Path(td)
            wf_dir = dest / "wrong" / ".github" / "workflows"
            wf_dir.mkdir(parents=True)
            (wf_dir / "ci.yml").write_text(
                "name: CI\n"
                "on: [pull_request]\n"
                "jobs:\n"
                "  test:\n"
                "    runs-on: ubuntu-latest\n"
                "    steps:\n"
                "      - run: pytest\n"
                "  lint:\n"
                "    runs-on: ubuntu-latest\n"
                "    steps:\n"
                "      - run: ruff check .\n",
                encoding="utf-8",
            )
            row = {"repository": "pydantic/monty", "workflows": {".github/workflows/ci.yml": "cand.json"}}
            cands = [{
                "workflows": [{
                    "workflow": ".github/workflows/ci.yml",
                    "fault_jobs": [{"name": "test", "conclusion": "failure"}],
                }],
            }]
            opt: dict[str, list[str]] = {}
            wfs_off, jmap_off, _ = gha_packager.select_target_workflows_and_jobs(
                dest, row, cands, {}, include_siblings=False, optional_siblings_out=opt
            )
            self.assertEqual(jmap_off.get("ci.yml"), ["test"])
            opt2: dict[str, list[str]] = {}
            wfs_on, jmap_on, _ = gha_packager.select_target_workflows_and_jobs(
                dest, row, cands, {}, include_siblings=True, optional_siblings_out=opt2
            )
            self.assertEqual(sorted(jmap_on.get("ci.yml") or []), ["lint", "test"])
            self.assertEqual(opt2.get("ci.yml"), ["lint"])

        aud_src = (Path(__file__).resolve().parents[1] / "cwci" / "auditor.py").read_text(encoding="utf-8")
        self.assertIn("salvage_priority_hard_override", aud_src)
        gp_src = (Path(__file__).resolve().parents[1] / "cwci" / "gha_packager.py").read_text(encoding="utf-8")
        self.assertIn("prebuild_non_priority_single_job_easy", gp_src)
        self.assertIn('bool(_rt_policy["include_siblings"])', gp_src)
        miner_src = (Path(__file__).resolve().parents[1] / "cwci" / "miner.py").read_text(encoding="utf-8")
        self.assertIn("pages_per_event=None", miner_src)
        self.assertIn("since_iso = oldest.isoformat() if chunk in (None, 0) else start.isoformat()", miner_src)
        self.assertIn("allow_same_base_amend", miner_src)

    def test_v779_slack_report_handles_expression_string_env(self) -> None:
        from cwci import compiler

        self.assertFalse(
            compiler.slack_report(
                {"env": "${{ matrix.env }}"},
                {"env": "${{ matrix.job_env }}"},
                {"run": "npm test", "env": "${{ matrix.step_env }}"},
            )
        )

    def test_v1051_conversion_levers_1_2_3(self) -> None:
        from cwci import gha_packager, packager

        # 1A: Go toolchain upgrade deterministic repair on `go.work requires go >= 1.27.1`
        apts, cmds, reason = gha_packager._deterministic_missing_dep_repair(
            "go: ../go.work requires go >= 1.27.1 (running go 1.26.11; GOTOOLCHAIN=local)\n"
        )
        self.assertIn("go:toolchain-upgrade:1.27.1", reason)
        self.assertTrue(any("go${_gv}.linux-amd64.tar.gz" in c and "1.27.1" in c for c in cmds))

        # 1B: External composite action `actions/setup-node` offline download failure
        apts, cmds, reason = gha_packager._deterministic_missing_dep_repair(
            "Run tanstack/config/.github/setup@abc\nAttempting to download 24.8.0...\n"
            "Falling back to download directly from Node\ngetaddrinfo EAI_AGAIN nodejs.org\n"
        )
        self.assertIn("node:hostedtoolcache:24.8.0", reason)
        self.assertTrue(any("/opt/hostedtoolcache/node/${_nv}/x64" in c and "24.8.0" in c for c in cmds))

        # 1C: uv split-marker `needs to be downloaded from a registry` + uv-locks seeding
        apts, cmds, reason = gha_packager._deterministic_missing_dep_repair(
            "error: No solution found when resolving dependencies for split (markers: python_full_version >= '3.15'):\n"
            "  Because nemo-toolkit==0.8 needs to be downloaded from a registry, we can conclude that all versions fail.\n"
        )
        self.assertIn("uv:offline-frozen+wheel-sync", reason)
        self.assertTrue(any("nemo-toolkit==0.8" in c and "/opt/eco-cache/uv-locks" in c for c in cmds))

        # 1D: Go test `read_key=EACCES` + env dump `NPM_CONFIG_CACHE=/opt/npm-cache` MUST NOT trigger npm EACCES repair
        apts, cmds, reason = gha_packager._deterministic_missing_dep_repair(
            "  NPM_CONFIG_CACHE: /opt/npm-cache\n"
            "--- FAIL: TestRunDirRoot\n  rundir_root_linux_test.go:457: read_key=EACCES\n"
        )
        self.assertNotIn("npm:cache-permissions-eacces", reason)
        # Real npm EACCES on same line STILL triggers
        apts, cmds, reason = gha_packager._deterministic_missing_dep_repair(
            "npm error code EACCES\nnpm error syscall open /opt/npm-cache/_cacache\n"
        )
        self.assertIn("npm:cache-permissions-eacces", reason)

        # 1E: EADDRINUSE auto-serial parallel=1 retry present in both verifier wrappers
        gp_src = (Path(__file__).resolve().parents[1] / "cwci" / "gha_packager.py").read_text(encoding="utf-8")
        pkg_src = (Path(__file__).resolve().parents[1] / "cwci" / "packager.py").read_text(encoding="utf-8")
        self.assertIn("EADDRINUSE", gp_src)
        self.assertIn('kw_serial["parallel"] = 1', gp_src)
        self.assertIn("EADDRINUSE", pkg_src)
        self.assertIn(r'_kw1[\"parallel\"] = 1', pkg_src)

        # 2A: Pure business test assertion early-stop vs real env errors
        self.assertTrue(
            gha_packager._is_pure_business_test_failure(
                "FAILED tests/test_calc.py::test_edge - AssertionError: assert 1 == 2\n"
                "1 failed, 99 passed in 3.21s\n"
            )
        )
        self.assertTrue(
            gha_packager._is_pure_business_test_failure(
                "test result: FAILED. 5194 passed; 1 failed; 0 ignored\n"
                "assertion `left == right` failed\n"
            )
        )
        self.assertFalse(
            gha_packager._is_pure_business_test_failure(
                "ModuleNotFoundError: No module named 'twine'\n1 failed, 10 passed\nAssertionError\n"
            )
        )
        self.assertFalse(
            gha_packager._is_pure_business_test_failure(
                "Error: listen EADDRINUSE: address already in use ::1:9464\n1 failed, 20 passed\n"
            )
        )

        # 3: Heavy ML dependency detector
        with tempfile.TemporaryDirectory() as td:
            bdir = Path(td)
            (bdir / "wrong").mkdir()
            (bdir / "wrong" / "pyproject.toml").write_text('[project]\ndependencies = ["fastapi>=0.110", "pydantic"]\n')
            self.assertFalse(packager._has_heavy_ml_deps(bdir))
            (bdir / "wrong" / "pyproject.toml").write_text('[project]\ndependencies = ["torch==2.6.0", "numpy"]\n')
            self.assertTrue(packager._has_heavy_ml_deps(bdir))

    def test_v1055_verified_docker_archive_rejects_empty_stub_and_missing_manifest(self) -> None:
        import gzip
        import io
        from cwci import packager
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            # 1. A 10-byte empty gzip passes `gzip -t` in shell, MUST be rejected!
            stub = root / "empty.tar.gz"
            with gzip.open(stub, "wb") as fh:
                fh.write(b"")
            self.assertFalse(packager._verify_local_docker_tar_gz(stub))
            # 2. A tar.gz without manifest.json MUST be rejected even when >= threshold
            no_mf = root / "no_manifest.tar.gz"
            with patch.object(packager, "_MIN_VALID_IMAGE_ARCHIVE_BYTES", 64):
                with tarfile.open(no_mf, "w:gz") as tf:
                    data = b"x" * 512
                    ti = tarfile.TarInfo("dummy.txt")
                    ti.size = len(data)
                    tf.addfile(ti, io.BytesIO(data))
                self.assertFalse(packager._verify_local_docker_tar_gz(no_mf))
                # 3. Valid tar.gz containing manifest.json >= threshold passes
                ok_tar = root / "valid.tar.gz"
                with tarfile.open(ok_tar, "w:gz") as tf:
                    data = b'[{"Config":"cfg.json","Layers":["a/layer.tar"]}]' + b" " * 256
                    ti = tarfile.TarInfo("manifest.json")
                    ti.size = len(data)
                    tf.addfile(ti, io.BytesIO(data))
                self.assertTrue(packager._verify_local_docker_tar_gz(ok_tar))

    def test_v1054_historical_test_suite_size_counter(self) -> None:
        import gzip
        from cwci import auditor, gha_packager
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            row = {"repository": "acme/big", "wrong": "a" * 40, "right": "b" * 40}
            logs = root / "harvest" / "pairs" / "acme__big" / f"{'a' * 40}_{'b' * 40}_1" / "job-logs"
            logs.mkdir(parents=True)
            with patch.object(auditor, "ROOT", root):
                self.assertEqual(gha_packager.historical_failing_job_test_count(row), 0)
                with gzip.open(logs / "1.log.gz", "wt") as fh:
                    fh.write("Z ===== 487 failed, 13,415 passed, 42 skipped in 1610.42s =====\n")
                self.assertEqual(gha_packager.historical_failing_job_test_count(row), 13902)
                with gzip.open(logs / "1.log.gz", "wt") as fh:
                    fh.write("test result: FAILED. 739 passed; 1 failed; 1 ignored\n"
                             "test result: ok. 60 passed; 0 failed; 0 ignored\n"
                             "Tests:       2 failed, 118 passed, 120 total\n")
                self.assertEqual(gha_packager.historical_failing_job_test_count(row), 800)
                self.assertEqual(gha_packager.historical_failing_job_test_count({"repository": "x/y"}), 0)

    def test_v1052_offline_env_pipefail_and_early_stop_and_empty_yaml(self) -> None:
        import subprocess
        from cwci import compiler, gha_packager
        from cwci.gha_engine import runner_engine

        # 1: _OFFLINE_ENV_SH MUST survive `bash --noprofile --norc -e -o pipefail` when /opt/wheels exists
        # and /opt/eco-cache/uv-python has no cpython-3.* dirs, while preserving caller -e and -o pipefail!
        with tempfile.TemporaryDirectory() as td:
            wheels_dir = Path(td) / "wheels"
            wheels_dir.mkdir()
            env_sh = Path(td) / "_cwci_offline_env.sh"
            patched = (
                runner_engine._OFFLINE_ENV_SH
                .replace("/opt/wheels", str(wheels_dir))
                .replace("/opt/eco-cache/uv-python", str(Path(td) / "missing-uv-python"))
            )
            env_sh.write_text(patched, encoding="utf-8")
            step_sh = Path(td) / "step.sh"
            step_sh.write_text(
                'echo "SURVIVED"\n'
                'case "$-" in *e*) echo "HAS_E" ;; esac\n'
                'if [ -o pipefail ]; then echo "HAS_PF"; fi\n',
                encoding="utf-8",
            )
            res = subprocess.run(
                ["bash", "--noprofile", "--norc", "-e", "-o", "pipefail", str(step_sh)],
                env={"PATH": "/usr/bin:/bin", "BASH_ENV": str(env_sh)},
                capture_output=True,
                text=True,
                timeout=15,
            )
            self.assertEqual(res.returncode, 0, msg=res.stderr)
            self.assertIn("SURVIVED", res.stdout)
            self.assertIn("HAS_E", res.stdout)
            self.assertIn("HAS_PF", res.stdout)

        # Verify packager.py & gha_packager.py wrappers also guard errexit/pipefail & `|| true`
        pkg_src = (Path(__file__).resolve().parents[1] / "cwci" / "packager.py").read_text(encoding="utf-8")
        gp_src = (Path(__file__).resolve().parents[1] / "cwci" / "gha_packager.py").read_text(encoding="utf-8")
        self.assertIn("_cwci_w_pf=0", pkg_src)
        self.assertIn("_cwci_w_pf=0", gp_src)
        self.assertNotIn("tail -n 1)\"", gp_src)

        # 2: Empty YAML workflow (None) MUST NOT crash load_workflow / only_external_actions / required_workflows
        from cwci.core import load_workflow
        self.assertEqual(load_workflow(b""), {})
        self.assertEqual(load_workflow("# empty comment\n"), {})
        self.assertFalse(compiler.only_external_actions(None))
        self.assertFalse(compiler.only_external_actions({}))
        with tempfile.TemporaryDirectory() as td2:
            d2 = Path(td2)
            for s2 in ("wrong", "right"):
                wfd2 = d2 / s2 / ".github" / "workflows"
                wfd2.mkdir(parents=True)
                (wfd2 / "ci.yml").write_text("on: [push]\njobs:\n  t:\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo ok\n")
                (wfd2 / "empty.yml").write_text("")
            req2, excl2 = compiler.required_workflows(d2, {"workflows": [".github/workflows/ci.yml"]}, ["src/a.py"])
            self.assertEqual(req2, [".github/workflows/ci.yml"])
            self.assertIn("wrong/.github/workflows/empty.yml", excl2)

        # 3: _is_pure_business_test_failure ignores early setup noise and test names containing env words
        noisy_log = (
            "[CI / test] Running: Setup\n"
            "| ls: cannot access '/optional': No such file or directory\n"
            "| which: command not found\n"
            "[CI / test] Succeeded: Setup\n"
            "[CI / test] Running: Run pytest\n"
            "| ##[group]Run pytest\n"
            "| env:\n"
            "|   NO_PROXY: localhost\n"
            "| ##[endgroup]\n"
            "| PASSED tests/test_runner.py::test_a_killed_run_timed_out\n"
            "| FAILED tests/test_core.py::test_price - AssertionError: assert 42 == 43\n"
            "| 1 failed, 87 passed in 4.12s\n"
            "[CI / test] Failed: Run pytest\n"
        )
        self.assertTrue(gha_packager._is_pure_business_test_failure(noisy_log))
        # Genuine env error INSIDE the failing step STILL returns False (allows hot-repair)
        real_env_in_step = (
            "[CI / test] Running: Run pytest\n"
            "| ##[group]Run pytest\n"
            "| ##[endgroup]\n"
            "| ModuleNotFoundError: No module named 'pydantic_settings'\n"
            "| FAILED tests/test_core.py::test_price - AssertionError: assert 1 == 2\n"
            "| 1 failed, 10 passed\n"
            "[CI / test] Failed: Run pytest\n"
        )
        self.assertFalse(gha_packager._is_pure_business_test_failure(real_env_in_step))


if __name__ == "__main__":
    unittest.main()
