---
name: cwci-build-doctor
description: Continuous closed-loop diagnostics, root-cause classification, code hardening, and candidate rebuild workflow for CrossWorkFlowCI-Factory Engine B (local 108.205 and remote jiangty9-156-15). Activate whenever monitoring image-build or Harbor verifier failures, improving hard-task image build rate, fixing low-level engineering build bugs, or resetting affected candidates to rebuild.
---

# CWCI Build-Doctor (`Engine B` Closed-Loop Image & Verifier Repair)

> **MANDATORY FIRST STEP ON EVERY 15-MIN PATROL**: Always read and verify every item in `docs/MANDATORY_15MIN_PATROL_CHECKLIST.md` (`ci-bench-test` v2 5-rule alignment + 8 anti-regression checks) BEFORE reporting or modifying state!

Use this skill on every monitoring cycle or whenever local (`108.205`, Shard `1/2`) or remote (`jiangty9-156-15`, Shard `0/2`) Engine B (`gha-runner`) builds or Harbor 2-control (`nop` / `oracle`) admissions fail.

## Core Loop & User-Mandated Standing Rules

> **STANDING RULE A — Saturate Genuine Hard-Task Collection & Build Concurrency Non-Stop (难题收集构建随时拉满，不要停下)**:
> Both servers (local `108.205` and remote `jiangty9-156-15`) must keep `scan -> packets -> semantic -> difficulty -> intake -> image-build` saturated continuously without stalling or idling. Whenever active build containers drop low or unbuilt `build_ready` `< 10` on either server, immediately inspect `packets` / `semantic` / `difficulty` / `scan` liveness, clear stale `incomplete_evidence` records written before `sources_ready`, enable cross-shard consumption (`HARDCI_SHARD_TOTAL=1`) when one shard runs dry, and feed high-star multi-module repos so genuine hard tasks (`passes_minimal_fix_breadth_gate`) build at full concurrency non-stop.
>
> **STANDING RULE B — Fast Incremental Reinstall on `nop_offline_env_error` (断网缺包报错既绝不放残次题混入，也不轻弃真难题——薄层重装补包即可)**:
> Never allow broken offline environments (`nop_offline_env_error`) into `harbor_tasks/`. However, when a genuine multi-module hard task hits `nop_offline_env_error` (missing offline tarball/wheel/crate/apt pkg, store path mismatch like `pnpm v12` `/opt/npm-cache/pnpm-store/v11`, or local `actions/cache` transfer), **do NOT discard the hard task and do NOT rerun a 30-min scratch build**: run a 1–2 min incremental overlay (`FROM <existing_hardci_gha_tag>`) to fetch/reinstall the missing package or fix the normalizer/cache mount, smoke-test under `--network none`, `docker commit`, and immediately re-run Harbor `nop=0 / oracle=1` admission!

1. **Inspect** recent `build_failed` / `filtered_out` `workflow-build/status.json` receipts and non-accepted `evaluations/*/admission.json` verdicts on both servers.
2. **Classify** each failure into either:
   - **True Infeasible / Fairly Rejected Candidate** (do NOT hack around): requires GPU/CUDA/KVM/eBPF, macOS/Windows-only runner, paid external SaaS secret, upstream `right_sha` primary test genuinely broken, flaky/non-deterministic test, or single-point easy bug rejected by `passes_full_log_hard_gate`.
   - **Low-Level Engineering Bug** (MUST fix in `cwci/` code!): container proxy reachability (`ECONNREFUSED`), missing DooD `docker` shim for `services:` containers (`mysql`/`postgres`/`redis`), `apt` comment/`${{...}}`/stale-lists (`exit 100`), `npm`/`pnpm` cache/registry offline mismatch (`ENOTCACHED`), BuildKit mirror `401`, optional sibling lint/aux job killing a passing primary test job, or cross-shard `image_ready` orphan.
3. **Fix & Test** in `/home/huangy956/CrossWorkFlowCI-Factory-publish/cwci/`, add a regression unit test under `tests/`, and run `unittest` (`100%` green required).
4. **Sync & Rebuild**: commit & push to `origin/main`, fast-forward remote, selectively remove stale `workflow-build/status.json` (and `gha-model-repair.json` if poisoned by the old bug) ONLY for affected candidates so `image-build` immediately rebuilds them, and append the new failure pattern to the **Known Engineering Failure Signatures** catalog below.

---

## 1. Exact Store & Runtime Locations (Dual Server)

| Item | Local (`108.205`, Shard `1/2`) | Remote (`jiangty9-156-15`, Shard `0/2`) |
|---|---|---|
| Publish Repo | `/home/huangy956/CrossWorkFlowCI-Factory-publish` | `/mnt/sda/home/jiangty9/CrossWorkflowCIBench/CrossWorkFlowCI-Factory-publish` |
| Python 3.11+ | `/home/huangy956/swebench-pro-v2-runtime/bin/python3` | `/mnt/sda/home/jiangty9/CrossWorkflowCIBench/swebench-pro-v2-runtime/bin/python3` |
| `HARDCI_STATE_DIR` | `/var/tmp/huangy956-cwci-state` (`STORE = .../harbor-intake`) | `/mnt/sda/home/jiangty9/CrossWorkflowCIBench/HardCI-300` (`STORE = .../harbor-intake`) |
| Collection Docker | Host `/var/run/docker.sock` | `unix:///mnt/sda/home/jiangty9/CrossWorkflowCIBench/dind/sock/docker.sock` (`hardci-dind`) |
| Isolated Eval Docker | *(never run GLM eval locally)* | `unix:///mnt/sda/home/jiangty9/CrossWorkflowCIBench/eval-dind/sock/docker.sock` (`hardci-eval-dind`) |
| Bridge-Reachable Proxy | `http://192.168.251.1:17896` (**NEVER** `127.0.0.1:18297` or `127.0.0.2:7896` inside bridge containers!) | `http://192.168.227.1:17896` |

---

## 2. Fast Diagnostic One-Liner (Run on Local & Remote)

Scan the latest 15 non-`image_ready` builds and latest 10 failed admissions without heavy disk scans:

```bash
python3 - <<'PY'
import glob, json, os, time
store = os.path.join(os.environ.get("HARDCI_STATE_DIR", "/mnt/sda/home/jiangty9/CrossWorkflowCIBench/HardCI-300"), "harbor-intake")
rows = []
for p in glob.glob(f"{store}/builds/*/*/workflow-build/status.json"):
    try:
        st = os.stat(p)
        if time.time() - st.st_mtime > 7200:
            continue
        d = json.load(open(p))
        if d.get("state") in ("build_failed", "filtered_out"):
            rows.append((st.st_mtime, d.get("state"), d.get("pair"), str(d.get("reason") or d.get("error") or "")[:180], d.get("log", "")))
    except Exception:
        pass
for ts, state, pair, msg, lp in sorted(rows, reverse=True)[:15]:
    print(f"[{time.strftime('%H:%M:%S', time.localtime(ts))}] {state:12s} {pair} -> {msg} | {lp}")
PY
```

For `evaluations/*/admission.json`:
```bash
python3 - <<'PY'
import glob, json, os, time
camp = os.path.join(os.environ.get("HARDCI_STATE_DIR", "/mnt/sda/home/jiangty9/CrossWorkflowCIBench/HardCI-300"), "harbor-intake", "campaign-100")
rows = []
for p in glob.glob(f"{camp}/evidence/*-gha/evaluations/*/admission.json"):
    try:
        st = os.stat(p)
        if time.time() - st.st_mtime > 7200:
            continue
        d = json.load(open(p))
        if d.get("status") != "accepted":
            rows.append((st.st_mtime, d.get("status"), os.path.basename(os.path.dirname(os.path.dirname(os.path.dirname(p)))), str(d.get("reason") or "")[:160]))
    except Exception:
        pass
for ts, status, slug, msg in sorted(rows, reverse=True)[:10]:
    print(f"[{time.strftime('%H:%M:%S', time.localtime(ts))}] {status:30s} {slug} -> {msg}")
PY
```

---

## 3. Known Engineering Failure Signatures & Canonical Fixes

Whenever you see one of these signatures (or a close variant), fix it structurally in `cwci/` rather than patching individual tasks:

1. **`ECONNREFUSED 127.0.0.1:...` / `127.0.0.2:7896` inside `cwci-rec-*` (`record_once`)**:
   - **Cause**: Host loopback proxy env (`http_proxy=http://127.0.0.2:7896` or `127.0.0.1:18297`) leaked into a bridge-networked container where `127.0.0.0/8` is the container's own `lo`.
   - **Fix**: `_resolve_container_reachable_proxy()` in `cwci/gha_packager.py` rejects any `127.*`/`localhost`/`[::1]` URL and resolves `CWCI_GHA_RECORD_PROXY` / `daemon.json` / `192.168.251.1:17896`. Ensure `CWCI_GHA_RECORD_PROXY` is set in `tmux` worker environments.

2. **`Set up job -> ##[error]docker: command not found` or `Timed out waiting for service <db>:<port>` in `record_once`**:
   - **Cause**: Workflows with `services:` (`postgres`, `mysql`, `mariadb`, `redis`) invoke `docker network create` + `docker create` via `Runner.Client`. In `-self-hosted` `record_once` mode, `cwci-rec-*` lacks `docker` CLI, `/var/run/docker.sock`, and membership in `github_network_<guid>`.
   - **Fix**: `_ensure_static_docker_cli()` + `_write_record_service_docker_shim()` in `cwci/gha_packager.py` bind-mounts `/var/run/docker.sock` and a temporary `/_cwci_stage/shim_bin/docker` wrapper (auto-attaching `cwci-rec-*` to `github_network_<guid>` and reaping `cwci.gha.rec_svc=<run_id>` before `docker commit` so zero socket/binary leaks into the frozen image).

3. **`apt-get install` `exit code 100` / `E: Unable to locate package ...`**:
   - **Cause A (Dockerfile stage)**: Regex scraped `#` comment words (`is`, `needed`), `${{ matrix.pkg }}` tokens, or Ubuntu PPA-only packages (`php8.5-*`) from workflow YAML. Fixed in `detect_repo_ecosystems` + `apt-cache show "$p"` guard (`v6.19`).
   - **Cause B (`record_once` stage)**: Base image wiped `/var/lib/apt/lists/*` at Dockerfile build end, and a workflow script ran `apt-get install` without `apt-get update`. Fixed by running `apt-get -o Acquire::Retries=3 update -qq` before `Runner.Client` when workflows reference `apt(-get)? install` (`v6.20`), then wiping `/var/lib/apt/lists/*` in `sanitize_script`.

4. **`npm error code ENOTCACHED` / `pnpm ERR_PNPM_NO_OFFLINE_TARBALL` in offline `Verifier`**:
   - **Cause**: Nested `package-lock.json` / `pnpm-lock.yaml` subdirectories (depth 2–3) were not pre-warmed, or `docker commit` forced `ENV npm_config_registry=https://registry.npmmirror.com` when lockfile tarballs pointed to `registry.npmjs.org` cache keys.
   - **Fix**: Pre-warm `maxdepth 3` lockfiles in `record_script` and never overwrite `npm_config_registry` during `docker commit` (`v6.18.1`).

5. **BuildKit base image pull `401 Unauthorized` (`m.daocloud.io`) despite image existing locally**:
   - **Cause**: BuildKit checks registry metadata even when `--pull=false` on some multi-stage builds.
   - **Fix**: Catch `CalledProcessError` on `DOCKER_BUILDKIT=1` and retry once with `DOCKER_BUILDKIT=0 --pull=false` (`v6.19`).

6. **Primary test job succeeded on `right_sha`, but an optional sibling job (`lint` / `staticcheck` / `branchtest`) failed**:
   - **Cause**: Widening sibling jobs for difficulty brought in an uncached linter or token-dependent sibling check.
   - **Fix**: `optional_siblings` auto-pruning in `record_once_freeze_image` (`v6.19`) drops only the failing optional sibling job when all `required_jobs` pass on `right_sha`.

7. **`codex-stepcap-wrapper` `exit 127` (`/usr/bin/env: 'python3': No such file or directory`) during GLM-5.3 eval**:
   - **Cause**: Pure Go/Rust task images may not ship `/usr/bin/python3`.
   - **Fix**: Keep `codex-stepcap-wrapper.py` as a pure `/usr/bin/env bash` FIFO line-reader with zero Python dependency.

8. **`image_ready` orphan across shards (`fast_hard` / targeted builds)**:
   - **Cause**: `packager.py` `eval` loop skipped `not core.repo_in_shard(repo)` before checking if `workflow-build/status.json` (`state == "image_ready"`) was already built locally.
   - **Fix**: Check resident `status.json` (`state == "image_ready"`) before applying shard filter in `run_evaluation_queue` (`v6.20`).

9. **Gradle offline `java.net.UnknownHostException: services.gradle.org` in Verifier (`openrocket/openrocket`)**:
   - **Cause**: `gradle/actions/setup-gradle` tarball pre-cache timed out or was neutralized, leaving `/root/.gradle/wrapper/dists` empty when `oracle` ran offline.
   - **Fix**: Pre-warm `./gradlew --version --no-daemon` and `./gradlew testClasses --no-daemon` directly inside `record_script` (`v6.21`) so wrapper dists and module caches are baked into `/root/.gradle`.

10. **PHP `composer install` fails with `requires ext-bcmath * -> it is missing from your system` (`grokability/snipe-it`)**:
    - **Cause**: `shivammathur/setup-php` is neutralized as pre-baked, so PHP extensions beyond the minimal 8 (`php-bcmath`, `php-mysql`, `php-pgsql`, `php-ldap`, `php-soap`, `php-gmp`, `php-redis`, `php-imagick`) were absent.
    - **Fix**: Include standard PHP extensions via `apt-cache show`-guarded `extra_pkgs` in `generate_gha_dockerfile` whenever `"php" in tools` (`v6.21`).

11. **Non-CI GitHub bot workflows (`auto-assign.yml`, `triage.yml`, `welcome.yml`) selected as auxiliary workflows**:
    - **Fix**: Filter them out in `CLOUD_WORKFLOW_FILE_RE` (`cwci/gha_engine/normalizer.py`, `v6.21`).

12. **Overnight queue starvation (`unbuilt build_ready < 10` per shard while `excluded_slow_ci > 100`)**:
    - **Cause**: Overly tight `minimum_developer_effective_lines=40` / `maximum_ci_job_duration_sec=900` starved `build_ready` while rejecting 25–39 line multi-file regression bugs (like `rollup-config-reload`) and heavy multi-module CI suites (GitHub 2-core 900–1200s runs in ~5–9m on our 8-core runners).
    - **Fix**: Keep `require_hard_topology_under_full_log=true` + `minimum_non_test_files=2` while setting `minimum_developer_effective_lines=25`, `minimum_non_test_lines=20`, `minimum_priority_score=12`, `minimum_ci_signal_score=2`, `maximum_ci_job_duration_sec=1200` (`v6.21`).

13. **Go CGO / `go-sqlite3` / `-race` fails with `C compiler "gcc" not found` + `~/go/bin/<tool>: No such file or directory` (`gravitl/netmaker`)**:
    - **Cause**: Base `ubuntu:24.04` image lacked `build-essential` (`gcc`/`g++`/`libc6-dev`) and `pkg-config`, causing Go to fall back to `CGO_ENABLED=0` and break `go-sqlite3`/`-race`. Meanwhile `GOPATH=/go` put `go install` binaries in `/go/bin` while GitHub workflows hardcoded `~/go/bin/<tool>` (`/root/go/bin`).
    - **Fix**: Include `build-essential` + `pkg-config` in `core_pkgs` and add `RUN ln -sfn /go /root/go` in `generate_gha_dockerfile` (`v6.22`).

14. **Unit-test mock DNS (`lookup c2 on 127.0.0.11:53: no such host`) false-triggers `nop_offline_env_error` (`skyhook-io/radar`)**:
    - **Cause**: `OFFLINE_ENV_ERROR_RE` matched bare `no such host`, misclassifying unit tests intentionally probing unreachable single-label mock hostnames (`c2`).
    - **Fix**: Require an FQDN with a dot (`lookup <host>.<tld>...: no such host`) in `cwci/packager.py` (`v6.23`).

15. **Java/Gradle ignores `http_proxy`/`https_proxy` during `record_once` (`openrocket/openrocket`)**:
    - **Cause**: JVM `HttpsURLConnection` ignores shell `http_proxy`/`https_proxy`, so `./gradlew --version` failed to download the wrapper distribution into `/root/.gradle/wrapper/dists`.
    - **Fix**: Inject `JAVA_TOOL_OPTIONS=-Dhttp.proxyHost=... -Dhttps.proxyHost=...` during `record_once` and clear `ENV JAVA_TOOL_OPTIONS=` in `docker commit` (`v6.23`).

16. **Python PEP 517 build-isolation fails offline (`No matching distribution found for setuptools==83.0.0`, `loopx-project/loopx`)**:
    - **Cause**: Modern `pip` caches downloads under `/opt/pip-cache/http-v2/<sha256>` (no `.whl` suffix), leaving `/opt/wheels` without exact `[build-system].requires` wheels.
    - **Fix**: Parse `[build-system].requires` from `pyproject.toml` (`maxdepth 3`) and `requirements*.txt` and run `python3 -m pip download -d /opt/wheels ...` in `record_script` (`v6.23`).

17. **Optional sibling jobs running `docker run` / `docker image smoke` break air-gapped Verifier (`ossrs/srs`, `akitaonrails/ai-memory`) & Rust `hwlocality-sys` HTTP fetch (`pola-rs/polars`)**:
    - **Fix**: Filter `docker build/run/push/image/smoke` optional siblings in `_is_job_offline_sibling_candidate` (preserving `services:` jobs) and auto-add `libhwloc-dev` when `hwlocality`/`hwloc` appears in `Cargo.lock`/`Cargo.toml` (`v6.23`).

18. **Go `Makefile` checks `$(GOPATH)/bin/golangci-lint` (`/go/bin/golangci-lint`) and tries to `curl` offline (`goadesign/goa`)**:
    - **Fix**: Copy `golangci-lint` for all Go images and symlink `/go/bin/golangci-lint -> /usr/local/bin/golangci-lint` (`v6.24`).

19. **Flagship `SYSTEM_SEED_REPOS` (`go-gorm/gorm`, `rollup/rollup`, `qdrant/qdrant`, `valkey-io/valkey`, `pola-rs/polars`) dropped by generic line/duration floors**:
    - **Cause**: High-difficulty bugs in flagship DB/compiler/bundler repos often change 4–21 production lines (e.g. `rollup-config-reload`, `gorm` migrator) or run 1200–1700s on GitHub's 2-core cold runner (but only 3–6m on our 8-core Warm-Snapshot runner).
    - **Fix**: Raise `CWCI_MAX_CI_JOB_DURATION_SEC` / `maximum_ci_job_duration_sec` to `1800s`, allow curated `SYSTEM_SEED_REPOS` down to 1 non-test file / 4 lines when carrying structural hardness, and boost their dispatch bonus by `+8.0` (`v6.24`).

20. **`.NET 8` `Runner.Client` instant `Out of memory.` crash on 128-core host (`loopx`, `xilinx/brevitas`) & `rc_out.log` `:ro` mount bug**:
    - **Cause**: `.NET` Server GC allocates 1 heap per host CPU core (`128` heaps on `108.205`!), crashing immediately inside 16g cgroups. Separately, `tee /_cwci_stage/rc_out.log` failed silently because `/_cwci_stage` is mounted `:ro`.
    - **Fix**: Export `DOTNET_gcServer=0`, `DOTNET_GCHeapCount=4`, `DOTNET_EnableDiagnostics=0` in both `record_once` and `runner_engine.py`, and read `/_rec/rc_out.log` directly (`v6.25`).

21. **`Runner.Client` rejects `services:` inside `cwci-rec` with `Container feature is not supported when runner is already running inside container` (`mautic/mautic`)**:
    - **Cause**: `record_once` passed `--var system.runner.server.allow_dind=false` even when `enable_rec_dood=True`.
    - **Fix**: Pass BOTH `-e SYSTEM_RUNNER_SERVER_ALLOW_DIND=true` and `--var system.runner.server.allow_dind=true` whenever `enable_rec_dood=True` (`v6.25`).

22. **`gh cache delete` / `gh api .../actions/caches` fails with `HTTP 401: Bad credentials` (`verdaccio/verdaccio`)**:
    - **Fix**: Neutralize GitHub Cloud cache API cleanup commands under Rule R3 in `normalizer.py` (`v6.25`).

23. **CRLF patch mismatch causes `oracle` / `developer` `git apply failed` on Windows-authored files (`owasp/securityshepherd` `coreSchema.sql`)**:
    - **Fix**: Use `git -c core.autocrlf=false apply --whitespace=nowarn` with `--ignore-space-change --ignore-whitespace` fallback in `verifier.py:_apply_patch` (`v6.25`).

24. **Composite actions (`.github/actions/*/action.yml`) fail Verifier with `Required property is missing: shell` (`verdaccio`, `polars`, `fastgpt`, `prisma`, `vitest`)**:
    - **Cause**: `normalizer.py` rewrote `uses: actions/setup-node` / `pnpm/action-setup` inside composite actions into `run: echo ...` without explicit `shell: bash` (mandatory in GitHub Actions composite actions!).
    - **Fix**: Enforce `st["shell"] = "bash"` on every `run:` step inside normalized `.github/actions/**/action.y*ml` files (`v6.26`).

25. **Toolcache flat binaries (`helm`, `kubectl`, `buf`) & C++ `g++-14` missing + `docker commit` transient failures (`kwatch`, `vvenc`, `goa`)**:
    - **Fix**: Include `/opt/cwci-toolcache/*/*/*` in PATH symlinking, auto-install `g++-14`/`gcc-14` when referenced in workflow YAML, and log stderr + retry `docker commit` once (`v6.26`).

26. **Failing optional sibling jobs inside a primary workflow poison admission (`polars` `check-dsl-schema`/`check-features`, `ai-memory` `gitleaks`/`cargo-audit`/`windows-cross`, `jvector` `build-avx512`, `verdaccio` `test-docker`)**:
    - **Cause**: Rule 6.2 only auto-pruned failing auxiliary workflows; optional sibling jobs inside the primary workflow had no post-Verifier auto-prune rule and caused LLM repair to mark the entire task `offline_feasible=false`.
    - **Fix**: Persist `optional_siblings` in `status.json`, filter obvious secret-scanner/audit/non-Linux/avx512/E2E-browser optional siblings in `_is_job_offline_sibling_candidate`, and add **Rule 6.3** (`_detect_failed_optional_sibling_jobs` -> `prune_sibling_jobs`) in `plan_gha_incremental_repair` + `build_gha_image` to deterministically prune ONLY offline-broken optional sibling jobs (0 LLM cost, 0 burned rounds, thin `incremental_overlay`, NEVER touching required target jobs) (`v6.27`).

27. **Offline `apt-get install` fails with `E: Unable to locate package` even when packages are already installed (`python/cpython` `posix-deps-apt.sh`)**:
    - **Cause**: `sanitize_script` in both `record_once_freeze_image` and `build_gha_incremental_overlay` deleted `/var/lib/apt/lists/*` right before `docker commit`, erasing the apt index needed by offline helper scripts.
    - **Fix**: Stop deleting `/var/lib/apt/lists/*` in `sanitize_script` (keep `/var/cache/apt/archives/*` deletion) and unconditionally ensure `/var/lib/apt/lists/*_Packages` exists in both `record_once` and `incremental_overlay` (`v6.27`).

28. **Windows MSVC / macOS matrix `include` rows leak into Linux verifier (`fraunhoferhhi/vvenc` `Windows MSVC: +Test`)**:
    - **Cause**: `_normalize_matrix` only checked `os`/`platform`/`runner`/`runs-on`/`host`/`target`/`package` keys in `matrix.include` dicts, missing rows keyed by `name`, `toolset`, `compiler`, `msvc_arch`, `osx_arch`, `xcode`, `arch`.
    - **Fix**: Inspect those additional keys in `_normalize_matrix` (`cwci/gha_engine/normalizer.py`, `v6.27`).

29. **`image-build` / `image-build-v2` infinite-loop starvation on `filtered_out` rows after any `core.py` edit (starved 6/6 remote slots & 4/6 local slots!)**:
    - **Cause**: When `core.py`/`compiler.py` changed `cur_comp_ver`, `run_image_queue` saw `status["compiler"] != cur_comp_ver` and re-dispatched high-score `gha_prefiltered_v6` `filtered_out` rows every 2s, while `build_gha_image` early-returned `previous` without updating `status["compiler"]`.
    - **Fix**: Stamp `previous["compiler"] = compiler_version` on early-return in `build_gha_image` AND skip `gha_prefiltered_v6` `filtered_out` rows unconditionally in `run_image_queue` (`v6.28`).

30. **`grokability/snipe-it` (MySQL `services:`) fails `FATAL ZERO-LEAK ASSERTION: forbidden recording dir still exists: /_rec` & `getkin/kin-openapi` fails `git diff --exit-code`**:
    - **Cause**: `sanitize_script` deleted `/app` without `cd /` first and ran `rm -rf /_rec` while lingering background processes (`local_action_server`, `Runner.Worker`, `phpunit`) held open handles/CWDs under `/_rec`; `warm-gha.sh` dirtied `go.sum` inside `/_rec/repo` before `Runner.Client` ran.
    - **Fix**: `cd /` first, kill lingering recording/worker procs before `rm -rf` with 1s retry, bump default `HARDCI_GHA_RECORD_TIMEOUT` to `1200s`, and run `git -C /_rec/repo checkout -- .` right after `warm-gha.sh` (`v6.28`).

31. **`.NET 8` `Runner.Client` still OOM-cores on 503GB/128-core hosts (`verdaccio`) & `incremental_overlay` container exits during slow `pip download` (`loopx`)**:
    - **Fix**: Export `DOTNET_GCHeapHardLimit=0x100000000` (4GB) + `DOTNET_EnableWriteXorExecute=0` in both `record_once` and `runner_engine.py`, extend `incremental_overlay` `sleep` to `max(1800, timeout_sec + 600)`, and add `timeout 300` per `extra_build_cmds` command (`v6.28`).

32. **`gradle/actions/setup-gradle@v5` skipped as `>8MB` tarball yet left active in `online_record_mode=True` (`openrocket/openrocket`)**:
    - **Cause**: `gradle/actions/setup-gradle` & `gradle/gradle-build-action` were in `OFFLINE_ONLY_SETUP_ACTIONS`, so `Runner.Client` tried to download `v5.tar.gz` from `LocalActionServer` and failed 404 even though `record_script` already pre-warms `./gradlew --version` + `testClasses`.
    - **Fix**: Move both into `CORE_PREBAKED_SETUP_ACTIONS` in `cwci/gha_engine/normalizer.py` (`v6.29`).

33. **Final aggregator/cleanup jobs (`cleanup`, `all-checks`, `ci-pass`) drag `test-docker`, `cypress-cache`, `e2e-ui`, `gitleaks` into `req_closure` via `needs:` (`verdaccio`, `ai-memory`, `scriptc`)**:
    - **Cause**: When `scope` marked a fan-in aggregator/cleanup job as `protected_historical_failure`, `select_target_workflows_and_jobs` walked its full transitive `needs:` closure without filtering offline-impossible jobs, leaving `optional_siblings={}` so Rule 6.3 could never prune them.
    - **Fix**: Drop pure aggregator/cleanup jobs from `matched_ids` when real target jobs exist, skip offline-impossible transitive `needs:` dependencies (relying on `normalizer.py`'s `needs:` pruning), and tag wide fan-in (`>=4`) & fallback sibling jobs as `optional_siblings` (`v6.30`).

34. **`shogo82148/actions-setup-redis` / `supercharge/redis-github-action` neutralized to no-op `echo` without starting `redis-server` (`livekit/livekit`)**:
    - **Fix**: Add `redis-server` alongside `redis-tools` in `detect_repo_ecosystems` and rewrite Redis setup actions to `redis-server --daemonize yes && redis-cli ping` in `normalizer.py`; also bump `build_gha_incremental_overlay` container memory `12g -> 16g` (`v6.30`).

35. **`linter.py` `SECRET_OR_LOCAL_RE` false-positives on relative repo paths containing `/Users/` or `/home/` (`grokability/snipe-it` `tests/Feature/Users/Api/...`)**:
    - **Cause**: Unanchored `/Users/[A-Za-z0-9._-]+/` matched the substring `/Users/Api/` inside `protected_test_files` in `verify_spec.json`, silently blocking `publish_gha_task` from ever dispatching `snipe-it` (`mysql:5.7` + `sqlite`) to Harbor Verifier!
    - **Fix**: Prefix host-path patterns with negative lookbehind `(?<![A-Za-z0-9._/-])` in `cwci/linter.py` (`v6.31`).

36. **Parallel-job `docker network prune` race deletes another job's freshly created `github_network_*` before `docker start` (`paperless-ngx` `Docker start fail with exit code 1: network github_network_... not found`)**:
    - **Cause**: Fast detector jobs (`Detect Backend Changes`) share the same `--label` hash with parallel sibling jobs and run `docker network prune --force --filter label=...` on exit, deleting any sibling's newly created network whose container hasn't called `docker start` yet.
    - **Fix**: Intercept `docker network prune` as a safe no-op (`exit 0`) in both `airgap_docker_shim` (`runner_engine.py`) and `_write_record_service_docker_shim` (`gha_packager.py`), since `finally:` deterministically reaps all `cwci.gha.run=$RUN_LABEL` / `cwci.gha.rec_svc=$RUN_LABEL` networks (`v6.32`).

37. **`rustup target add wasm32-unknown-unknown` fails offline in Verifier (`foxglove/mcap`)**:
    - **Fix**: Pre-install any `rustup target add <target>` referenced in `.github/workflows` online during `record_script` and add `target add` to offline Rule R4 `rustup` neutralization in `normalizer.py` (`v6.32`).

38. **Heavy multi-workflow DB `services:` suites cut off at 85–90% completion by 840s/900s Verifier cap (`grokability/snipe-it` `mysql:5.7` + `sqlite` reached `6,344 / 7,169` PHPUnit tests at 840s!)**:
    - **Fix**: Raise Engine B `gha_packager.MAX_VERIFIER_SEC` from `900.0 -> 1200.0` (20m) and `verify_spec.json` `timeout_sec` from `840 -> 1140` (19m), wired via `eff_max_ver_sec` in `packager.py` without changing legacy Engine A `MAX_VERIFIER_SEC` (`v6.33`).

39. **`matrix_pin` overwrites disjoint sibling-job matrix axes with foreign DB images (`go-gorm/gorm` `mariadb` & `tidb` given `postgres:latest` and `mysql:9`!)**:
    - **Cause**: `_normalize_matrix` did `matrix[pk] = inter if inter else copy.deepcopy(pv)`. When `mysql` & `postgres` jobs shared the axis name `dbversion` with `mariadb` & `tidb`, empty intersection replaced `mariadb`/`tidb`'s images with `mysql:9` & `postgres:latest`.
    - **Fix**: When `inter` is empty, NEVER overwrite with foreign `pv`; keep `[matrix[pk][0]]` (the job's own first valid value) (`v6.34`).

40. **`grokability/snipe-it` (`tests-mysql.yml` finished + `tests-sqlite.yml` reached `6,954/7,169 = 97%`) missed by 30s at `1140s` + Harbor overhead pushed `verifier_duration_sec` to `1241s > 1200s`; `go-gorm/gorm` `record_once` container OOMed at `16g`**:
    - **Fix**: Raise Engine B `MAX_VERIFIER_SEC` to `1500.0` (25m) with `timeout_sec = MAX_VERIFIER_SEC - 120` (`1380s`, leaving 120s for Harbor startup/tarball overhead) and raise `record_once` container default memory to `24g` (`v6.35`).

41. **Cross-shard duplicate publish of identical `(repo, wrong, right)` pair under two fingerprints (`tencentcloud-cubesandbox-fa21ae21-ff813eef-{10ea937fa1,65a5f5a733}`) & legacy Engine A `unsupported` rows starving Engine B**:
    - **Fix**: Deduplicate `harbor_tasks/` by `(repository.casefold(), wrong[:12], right[:12])` in `cwci/publisher.py` (`v6.35`), and wipe legacy Engine A `state=="unsupported"` (`recipe!="gha-runner"`) `status.json` files so Engine B builds them fresh.

42. **`prebuild_offline_infeasible` rejects entire repo when only an optional non-target sibling job triggers kernel/GUI/GPU/secret filter (`aio-libs/aiohttp` `benchmark:modprobe tls`)**:
    - **Cause**: `build_gha_image` passed the full `jobs_map[wf_base]` (which includes both required target jobs AND `optional_siblings`) into `check_workflow_offline_infeasible`, which returns infeasible if ANY job in `target_job_names` matches.
    - **Fix**: Add `_filter_infeasible_optional_siblings` in `cwci/gha_packager.py` to test each optional sibling job individually, silently drop offline-infeasible optional siblings from `jobs_map`/`optional_siblings`, and only reject the repo if the repo itself or a **required** target job is infeasible (`v6.36`).

43. **Fan-in aggregator check searched `needs:` names (`test`) instead of `steps:`, `container-arm64`/`container-riscv64`/`codspeed` leaked into aux/sibling jobs, and `record_once` sibling auto-drop missed matrix job names (`Unit-Tests (1-4)`) (`aio-libs/aiohttp`, `go-gitea/gitea`)**:
    - **Cause**: (a) `select_target_workflows_and_jobs` ran `re.search(r"\btest\b", yaml.safe_dump(jdef))`, matching `needs: [test, ...]` on `aiohttp`'s fan-in `check` job so `check` was never dropped; (b) `_is_job_offline_sibling_candidate` didn't filter `container-arm64`/`container-riscv64`/`codspeed`; (c) `record_once` checked `f"/ {jid}]"` which missed matrix suffixes like `[CI / Unit-Tests (1-4)]`.
    - **Fix**: Inspect only `jdef.get("steps")` in the fan-in aggregator heuristic, filter `container-{arm64,riscv64,s390x,ppc64le,amd64,build,push}` and `codspeed` in `_is_job_offline_sibling_candidate`, and match matrix job suffixes `f"/ {jid} ("` / `${{` prefixes in `record_once` auto-drop (`v6.37`).

44. **Rust `oracle` fails `cargo fmt --check` (`help: run rustup component add rustfmt`) after `dtolnay/rust-toolchain` neutralization (`foxglove/mcap`), and `flatpak`/`AppImage` packaging jobs leak into sibling/aux workflows (`VocaHQ/vocalinux`)**:
    - **Cause**: `rust:*-bookworm` images ship without `rustfmt`/`clippy`, and `record_script` only pre-installed `rustup target add` without `rustup component add rustfmt clippy`.
    - **Fix**: Always run `rustup component add rustfmt clippy` + workflow-referenced `rustup component add <comp>` online in `record_script`, and exclude `flatpak`/`appimage` from `_is_job_offline_sibling_candidate` & `select_auxiliary_workflows` (`v6.38`).

45. **Monorepo nested `package-lock.json` (`src/Umbraco.Web.UI.Client/package-lock.json`, depth 4) skipped by `-maxdepth 3` AND `incremental_overlay` leaves `npm_config_prefer_offline=true` / misses `NPM_CONFIG_REGISTRY`, causing `ENOTCACHED` circuit-breaker loop (`umbraco/Umbraco-CMS`)**:
    - **Fix**: Bump `find /_rec/repo -maxdepth 3` -> `-maxdepth 5` for `package-lock.json` and `pnpm-lock.yaml` in `record_script`, and explicitly override `npm_config_offline=false`, `npm_config_prefer_offline=false`, `NPM_CONFIG_PREFER_OFFLINE=false`, `NPM_CONFIG_CACHE=/opt/npm-cache`, `npm_config_cache=/opt/npm-cache`, `YARN_ENABLE_NETWORK=true`, and `NPM_CONFIG_REGISTRY` in `build_gha_incremental_overlay` (`v6.39`).

46. **`zizmor` GHA security linter sibling job (`PyO3/pyo3`) and `lowest-direct` / `minimum-direct` dependency-resolution sibling jobs (`PrefectHQ/fastmcp`) poison offline builds**:
    - **Fix**: Exclude `zizmor`, `lowest[-_ ]?direct`, and `minimum[-_ ]?direct` in `_is_job_offline_sibling_candidate` and `zizmor` in `select_auxiliary_workflows` (`cwci/gha_packager.py`, `v6.40`).

47. **Lockfile diff between `wrong_sha` (`fault.tar`) and `right_sha` (`repair.tar`) causes guaranteed `npm ci ENOTCACHED` on `nop` (`umbraco/Umbraco-CMS` `diff@9.0.0`), and `emscripten`/`pyodide` WASM aux workflows poison Python builds (`sympy/sympy`)**:
    - **Cause**: `record_script` ran `npm ci --cache /opt/npm-cache` and `pnpm fetch` only on `/_rec/repo` (`right_sha`), never on `/_rec/wrong_warm` (`wrong_sha`), leaving any package version unique to `wrong_sha`'s lockfile absent from `/opt/npm-cache`.
    - **Fix**: Also warm `package-lock.json` and `pnpm-lock.yaml` (up to `-maxdepth 5`) inside `/_rec/wrong_warm` in `record_script`, and exclude `emscripten|pyodide` from `select_auxiliary_workflows` (`cwci/gha_packager.py`, `v6.41`).

48. **`rustup could not choose a version of cargo to run, because one wasn't specified explicitly, and no default is configured` (`seaql/sea-orm` Postgres+MySQL+MariaDB!) & `dependency-review` cloud sibling job**:
    - **Fix**: In `record_script`, ensure `rustup show active-toolchain` succeeds by defaulting to the first installed toolchain (`rustup default "$_rt"`) before `rustup component add` / `Runner.Client`, and filter `dependency-review` in `_is_job_offline_sibling_candidate` (`cwci/gha_packager.py`, `v6.42`).

49. **Docs spellchecker aux workflows (`vale.yml` on `graphile/crystal`) fail `oracle`, and `max_aux=3, max_jobs_per_aux=4` crams up to 12 extra aux jobs into an 8-CPU container causing 1140s Verifier timeouts (`narwhals`, `snipe-it`, `langbot`)**:
    - **Fix**: Exclude `vale|spell|typos|link[-_ ]?check` in `select_auxiliary_workflows` and restore balanced `max_aux=2, max_jobs_per_aux=2` (retaining 100% of primary sibling jobs + all `services:` DB/cache containers + up to 2 offline-safe aux workflows) (`cwci/gha_packager.py`, `v6.43`).

50. **Digest-pinned `services:` images (`postgres:14@sha256:...`, `bitnamilegacy/mysql:8.4@sha256:...` in `go-gitea/gitea`) fail pre-pull & `docker tag` AND are not forwarded into `record_once`**:
    - **Cause**: `docker tag mirror/ref postgres:14@sha256:...` fails because Docker cannot tag with a `@sha256:` digest, causing `docker image inspect` to fail and leaving `svc_overrides` empty; `record_once_freeze_image` also did not accept `service_image_overrides`.
    - **Fix**: Strip `@sha256:` to `pull_ref` when pre-pulling `norm_report | online_norm_rep` service images, map `re.escape(svc_img) -> pull_ref` in `svc_overrides`, and wire `service_image_overrides` directly into `record_once_freeze_image` (`cwci/gha_packager.py`, `v6.44`, without touching `packager.py` or `IMAGE_COMPILER_VERSION`).

51. **Subdirectory Rust workspaces (`decompiler/Cargo.toml` in `Noelo-Lab/kuna`, `server/Cargo.toml` in `yyjeqhc/webcodex`) missed by root-only `cargo fetch` in `warm-gha.sh`**:
    - **Fix**: Scan `find . -maxdepth 4 -name Cargo.toml` (for root, `Cargo.lock` dirs, or `[workspace]` manifests) in `generate_warm_script` (`cwci/gha_packager.py`, `v6.44`).

52. **`build_gha_incremental_overlay` OOM-kills during heavy `cargo install` (`cargo-semver-checks` on `PyO3/pyo3`) and falls through to `sanitize_script` with `container ... is not running`**:
    - **Fix**: Bump `build_gha_incremental_overlay` container from `4 CPU / 16g` to `6 CPU / 24g` with `CARGO_BUILD_JOBS=4`, and explicitly inspect `{{.State.Running}} {{.State.OOMKilled}}` before running `sanitize_script` (`cwci/gha_packager.py`, `v6.44`).

53. **Cache-maintenance workflows (`ci-cache-warmup.yml`, `cache-cleanup.yml` in `PyO3/pyo3`) mistakenly attached as auxiliary workflows**:
    - **Fix**: Exclude `cache[-_ ]?warmup|cache[-_ ]?cleanup|cleanup[-_ ]?cache` in `select_auxiliary_workflows` (`cwci/gha_packager.py`, `v6.44`).

54. **`record_once` rejects entire repositories (54/99 builds overnight!) when a non-core sibling job (`Docs-CI-Gate`, `Build-Documentation`, `miri`, `nightly`, `codegen`, `npMin`) fails online even though historically-failing required test job(s) PASSED**:
    - **Fix**: Filter `miri|build-documentation|docs-ci-gate|check-docs|cargo-semver-checks|nightly|npmin` in `_is_job_offline_sibling_candidate` and extend `_AGG_JOB_RE`; inside `record_once_freeze_image`, when `req_succeeded_jids` is non-empty, automatically prune failing sibling/secondary jobs that no passing required job depends on via `needs:` while preserving 100% of passing sibling & `services:` DB jobs (`cwci/gha_packager.py`, `v6.45`).

55. **Multi-round `nop_offline_env_error` repair loops consume 71% (118/167) of Verifier capacity across dead repos (`MAX_GHA_REPAIR_ROUNDS=3`, `MAX_GHA_SAME_SIG_RETRIES=2`)**:
    - **Fix**: Tighten defaults to `MAX_GHA_REPAIR_ROUNDS=2` and `MAX_GHA_SAME_SIG_RETRIES=1` so identical error signatures fail fast after 1 failed repair attempt (`cwci/gha_packager.py`, `v6.45`).

56. **Full `ci-bench-test` v2 Alignment (`v6.46`) + `RUSTUP_HOME=/usr/local/rustup` Runner.Worker fix**:
    - **Only keep failing target jobs (1 or many) + `needs:` closure**: `include_siblings=False` (`CWCI_GHA_INCLUDE_SIBLINGS=0`) and `max_aux=0` (`CWCI_GHA_MAX_AUX_WORKFLOWS=0`) by default—never stuff unrelated passing sibling jobs or extra auxiliary workflows, while preserving all failing workflows/jobs.
    - **2-Control Gate (`nop=0.0` + `oracle=1.0`)**: Disable stripped-patch 3rd `developer-task` control by default (`CWCI_GHA_ENABLE_DEVELOPER_CONTROL=0`) and wire 2-control `finalize` in `packager.py` so legitimate test updates alongside code (`go-gorm/gorm` 5-DB, etc.) are admitted cleanly.
    - **Layered Anti-Cheat (`test_execution_probe` + `workflow_tamper_check`)**: Set `protected_test_files=[]` by default (`CWCI_GHA_PROTECT_TEST_FILES=0`) with `always_run_test_probe=True`.
    - **Per-Job `miner.py:vet_workflow_offline` + `COVERAGE_POLICY=5`**: Check `check_workflow_offline_infeasible` per hosted-Ubuntu job instead of rejecting the entire YAML when a single sibling job uses Docker/e2e/ebpf; symlink `/root/.rustup -> /usr/local/rustup` and pass `RUSTUP_HOME=/usr/local/rustup` into `record_once` (`seaql/sea-orm`).

57. **`taiki-e/install-action` `/root/.install-action/bin` PATH loss (`ntex-rs/ntex`), `crate-ci/typos` offline exit 127 (`longbridge/gpui-kit`), `sigstore/cosign-installer` & `Create-Release`/`publish-helm-chart` jobs (`keycloak-config-cli`), Gradle wrapper 10s socket timeout (`openrocket`), and explicit `go test ./pkg` probe target (`opentofu` `v6.52`)**:
    - **Fix**: Export `/root/.install-action/bin`, `/root/.cargo-binstall/bin`, `/root/.foundry/bin`, `/root/.bun/bin`, `/root/.local/bin`, `/root/.mise/shims`, `/root/.local/share/mise/shims` into `$GITHUB_PATH` in `normalizer.py` R4 AND symlink into `/usr/local/bin` in `record_script`; add `crate-ci/typos`, `sigstore/cosign-installer`, `goreleaser/goreleaser-action`, `helm/chart-releaser-action`, `docker/build-push-action` to `CLOUD_ONLY_ACTIONS` and widen `CLOUD_JOB_NAME_RE` to catch `Create-Release`/`publish-helm-chart`; pre-download Gradle wrapper zip via Tencent mirror + `networkTimeout=180000`; and rank explicit `go test ./<pkg>` directories first in `build_auto_test_probe`.

58. **`node-gyp` C++ addon headers (`capricorn86/happy-dom` `canvas`), anti-AI poison-pill `AGENTS.md` (`uiua`), legacy `scope_jobs` blanket-protection bloat (`monty` 27->1 job, `verdaccio` 11->3 jobs), and live bridge proxy relay `18896` (`v6.53`–`v6.55`)**:
    - **Fix**: Pre-bake `/opt/node-headers` (`npm_config_nodedir=/opt/node-headers`) + Cairo/Pango libs (`v6.53`); pre-filter anti-AI refusal `AGENTS.md`/`CLAUDE.md`; match `candidate.json`'s `conclusion == "failure"` `fault_jobs` (including `${{ matrix.* }}` templates) BEFORE `workflow-scope.json` (`v6.54`); and probe live bridge proxy relays `10.123.0.1:18896` / `192.168.227.1:18896` + bypass domestic mirrors (`pypi.tuna.tsinghua.edu.cn`, `mirrors.cloud.tencent.com`, `npmmirror.com`, `rsproxy.cn`) in `no_proxy` (`v6.55`).

59. **pnpm v11/v12 offline `ERR_PNPM_NO_OFFLINE_META` (`verdaccio` `minimumReleaseAge`), `Runner.Worker` killing R5 service port-bridge via `RUNNER_TRACKING_ID` + MySQL entrypoint bootstrap race (`snipe-it`), and `.gitmodules` needed inside `/_rec/repo` before `Runner.Client` (`openrocket`) (`v6.64`)**:
    - **Fix**: Inject `XDG_CACHE_HOME=/root/.cache`, `npm_config_minimum_release_age=0`, and `--config.minimum-release-age=0` on offline `pnpm install`, plus widen behavioral test gate to `test(?:\b|:\S*)` (`pnpm ${{ matrix.filter }} test`); launch `/tmp/_cwci_svc_bridge.js` with `env -u RUNNER_TRACKING_ID setsid nohup` and wait for MySQL 3306 server greeting + 2.5s stability check; shallow-clone `.gitmodules` into `/_rec/repo` BEFORE `git commit -qm rec` so `actions/checkout@v4` checks out populated submodules during `Record-Once`.

60. **Sparse `dest/right` missing `.github/actions` preventing composite action normalization during `Record-Once` (`verdaccio`, `monty`, `fastmcp`) & Rule R5 popping `services.*.ports` causing `${{ job.services.<svc>.ports['<port>'] }}` to evaluate to empty `Port: 0` (`snipe-it`) (`v6.66`)**:
    - **Fix**: Add `_ensure_local_actions_extracted(source.git, sha, tree_dir)` in `gha_packager.py` to extract `.github/actions` into `dest/wrong` and `dest/right` before `normalize_repo_workflows`; substitute `${{ job.services.<svc>.ports['<cport>'] }}` -> `<hport>` across `env`/`steps`/`container` in `normalizer.py` R5 right after collecting `service_port_forwards`; pre-warm `composer install` with retry in `record_script`.

61. **O(N³) ReDoS GIL freeze in `miner.py:is_suspected_test_skip_patch()` (`21.18s` on a single 12KB line freezing 64-worker scan for hours) + `COVERAGE_POLICY=5` & `WORKERS=32` cap (`v7.00`–`v7.02`)**:
    - **Fix**: Rewrote `is_suspected_test_skip_patch()` as strict linear per-line regex skipping lines `> 2000` chars; bumped `COVERAGE_POLICY = 6`, strict monotonic LRU round-robin across 19 tokens, and `WORKERS` cap to `64` (`128` workers across dual servers).

62. **Unmirrored patch base images (`rust:1.97.1/1.98.1-bookworm`), unbounded `npm install -g bun` 480s timeout (`d2lang/d2`), missing `llvm-tools-preview` (`pydantic/monty`), and `/opt/wheels` cache-format mismatch (`v7.03`–`v7.06`)**:
    - **Fix**: Fall back to `rust:1-bookworm`/`golang:1-bookworm`/`node:22-bookworm` when exact patch base tag fails; add `timeout 90` + mirror `no_proxy` on `npm install -g bun`; pre-install `llvm-tools-preview` when workflows mention `llvm-cov|grcov|tarpaulin`; flatten all `.whl`/`.tar.gz` from `/opt/pip-cache`, `/root/.cache/pip`, `/opt/eco-cache/uv` into `/opt/wheels/` via `pip download -d /opt/wheels` + `ln -sf`.

63. **`CWCI_IN_RECORD_ONCE=1` silently skipping `pnpm fetch` & `npm ci` in `warm-gha.sh` under `CWCI_GHA_FAST_WARM=1` (`tamery`, `nanobot`, `DocsGPT`) (`v7.08`)**:
    - **Fix**: Removed `if [ "${CWCI_IN_RECORD_ONCE:-0}" != "1" ]` guard around `pnpm fetch`/`npm ci` and unified `/root/.npm -> /opt/npm-cache` with explicit `--cache /opt/npm-cache`.

64. **Offline `rustup default stable` download failure + PyO3 `libpython3.14.so.1.0` missing (`pydantic/monty` ×3), PEP 668 `EXTERNALLY-MANAGED` (`sentence-transformers`), matrix-Python `uv sync` missing `cp313` wheels (`experiential`) & `--no-extra` (`NVIDIA-NeMo`), `packager.py` 180s unconditional `docker builder prune --keep-storage 4GB` locking `dockerd`, and `runtimes.py:tool_pins()` crashing on cross-machine log paths (`v7.09`)**:
    - **Fix**: Symlink installed Rust toolchain -> `/usr/local/rustup/toolchains/stable-x86_64-unknown-linux-gnu`; `rm -f /usr/lib/python*/EXTERNALLY-MANAGED` + `PIP_BREAK_SYSTEM_PACKAGES=1 UV_BREAK_SYSTEM_PACKAGES=1`; register `/opt/eco-cache/uv-python/*/lib` via `/etc/ld.so.conf.d/cwci-python.conf && ldconfig`; warm matrix Python `3.10–3.14` wheels with `UV_PROJECT_ENVIRONMENT=/tmp/_cwci_uv_$_mpv` + workflow `uv sync --(no-extra|extra)` commands; guard `packager.py` builder prune by `free_gb < 55` + `timeout=45`; gracefully rebase/skip missing cross-host log paths in `runtimes.py:tool_pins()`.

65. **Structural fast-track overriding LLM `excluded_simple` & fake `has_service_sidecar` via PR file paths (`#17/#18` `1/1/1` easy-task leaks) + `prompt_packet()` truncating 100% of `diff` (`D` IDs) under unbounded `source_context` (`v7.10`–`v7.12`)**:
    - **Fix**: Deleted `structural_hard` bypass and stale `excluded_simple` resurrection completely (`build_ready` is strictly 100% LLM `decision == "hard"`); removed `*paths` from `miner.py:service_blob`; capped `max_accepted_per_repo = 2`; upgraded `RUBRIC` to explicit Triple-Zero `0/0/0` frontier bar; rewrote `Citations.prompt_packet()` to serialize `metadata -> diagnostics -> logs (<=18KB) -> diff (<=52KB FIRST!) -> source_context (strictly remaining bytes <= 104KB)` so zero monster PRs lose their `diff`.

66. **GitHub API multi-token under-utilization caused by `gh api` subprocess fork/TLS overhead (116 concurrent Go binaries) + per-request `budget.json` `fsync` lock convoy (`v7.13`–`v7.15`)**:
    - **Fix**: Added 50 high-velocity DB/ORM/compiler/query-engine/monorepo `seed_repos` (`165` total); added `CWCI_FAST_GH_HTTP=1` persistent `requests.Session` HTTP/1.1 keep-alive 128-conn pool in `core.py`/`miner.py` (0 `gh` forks); added lock-free batched in-memory `reserve_request()` fast-path flushing every 25 reqs / 2s while strictly falling back to disk-locked refresh whenever `remaining <= RESERVE + 64` (100% preserving `4800` stop / `5000` resume invariant); raised `service_images` direct `docker pull` timeout to `240s` and added workflow `uv pip install` pre-warming.

67. **70% GitHub API waste fetching `jobs`/`job-logs` on `<2` non-test-file / `<80L` PRs (`excluded_few_files=3,341`, `excluded_test_only=587`), dormant/Objective-C discovery ranking, cross-host `difficulty_route` `evidence` path mismatch, and Java JNI `UnsatisfiedLinkError: libX11.so.6` (`v7.16`–`v7.17`)**:
    - **Fix**: Skip dormant (`>120d`) & non-Linux mobile/doc languages in `_rank_discovered_repos()` and expanded `seed_repos` to 234 elite DB/ORM/compiler/infra repos; added lossless pre-job filter in `miner.inspect_pair()` before `jobs(bad)`/`jobs(good)`/`job-logs` to skip 0-file, 1-file, and `<80L` non-test patches; added cross-host `/harvest/` & `/harbor-intake/` path remapping in `auditor.difficulty_route()`; added Java `UnsatisfiedLinkError: Failed to locate library: lib*.so` to `GHA_MISSING_LIB_OR_TOOL_RE`.

68. **`j178/prek-action` (`raw.githubusercontent.com` manifest fetch) poisoning `pydantic/monty` offline verification + `SLACK_WEBHOOK` notification step causing `prebuild_failfast_live_secret` false-rejection on `mautic/mautic` (`389L/25F`) (`v7.18`)**:
    - **Fix**: Added `j178/prek-action`, `pre-commit/action`, and Slack/Discord notification actions to `CLOUD_ONLY_ACTIONS` in `cwci/gha_engine/normalizer.py` (and rebuilt `cwci/gha-verifier:v1` across all 3 Docker daemons); removed `SLACK_|DISCORD_|TELEGRAM_` notification webhooks from `_live_secret_re` in `cwci/gha_packager.py`.

69. **GitHub anti-abuse suspension (`HTTP 403: Sorry. Your account was suspended`) triggered by `HARDCI_SCAN_WORKERS=128` bursting through a single proxy IP + missing `file` CLI (`file: command not found`) on `infiniflow/infinity` (`v7.19`)**:
    - **Fix**: Never run `HARDCI_SCAN_WORKERS=128` through one IP; throttle `scan` to gentle concurrency (`<= 1–2` workers per healthy token) with `CWCI_GH_PER_TOKEN_MIN_INTERVAL_SEC=0.75` (`<= 1.3 req/s/token` smooth pacing) in `cwci/miner.py`, immediately quarantine `suspended` tokens for 24h (`suspended=True, retry_after=now+86400`), and include `file` in `apt_pkgs` for C++/Rust/Python builds in `cwci/gha_packager.py`.

70. **pnpm v11/v12 ignores `npm_config_*` and `Runner.Worker` overrides `HOME=/github/home` (`faker-js/faker` `ERR_PNPM_NO_OFFLINE_META: pnpm@12.14.0` + `locale-gen: not found`) + orphaned cross-OS artifact-assembler jobs (`assemble-js-packages` / `test-js-packages`) poisoning `pydantic/monty` `oracle` even after all 5 real suites pass (`v7.20`–`v7.23`)**:
    - **Fix**: Set `pnpm_config_manage_package_manager_versions=false`, `PNPM_CONFIG_MANAGE_PACKAGE_MANAGER_VERSIONS=false`, `pnpm_config_store_dir=/opt/npm-cache/pnpm-store` in `normalizer.py` & `warm-gha.sh`/`record_once`; bake `/etc/cwci-xdg/pnpm/rc` + `ENV XDG_CONFIG_HOME=/etc/cwci-xdg` so pnpm v12 works under `HOME=/github/home`; auto-install `locales` when workflow uses `locale-gen`; cascade-drop orphaned `download-artifact` packaging/assembly jobs (`assemble-js-packages` -> `test-js-packages`) when their upstream `needs:` producer was dropped by R2/scope (never emptying a workflow).

71. **Locale/i18n/snapshot hunks consuming 52KB diff budget before core source code (`phantomptr__ps5upload`), `target -> /opt/cargo-target` symlink breaking `cargo nextest` / `cargo-nextest nextest run --archive-file` (`trying to unpack outside of destination path`, `exit 96` on `kividbio/kividb`), and blocked DashScope API key cached in `auto_eval_wfonly_gha.py` causing `AgentAuthenticationError (401)` (`v7.24`–`v7.26`)**:
    - **Fix**: Prioritize core source diff hunks ahead of `locales/`/`i18n/`/`*.snap`/`*.md`/lockfiles in `Citations.prompt_packet()` (`cwci/auditor.py`); skip `target -> /opt/cargo-target` symlink injection on `--archive-file` jobs AND prepend `[ -L target ] && rm -f target;` for both `cargo nextest run` and hyphenated `cargo-nextest nextest run` (`cwci/gha_engine/normalizer.py`), rebuild all 3 `cwci/gha-verifier:v1` images, and always clear stale `gha-model-repair.json` + old `campaign-100/evidence/*` when resetting a fixed candidate; whenever any `runs_*` trial fails with `AgentAuthenticationError`, delete the invalid trial directory and respawn the watcher so `load_working_keys()` drops blocked DashScope keys immediately.

72. **Matrix expressions in `services.*.image` (`image: ${{ matrix.db-types }}` on `mautic/mautic`) skipped by `discovered_service_images` (`BLOCKED online docker pull mariadb:10.11 / mysql:8.4`), missing `mysqldump`/`psql` CLI (`exit 127`), and `gc.py` deleting freshly rebuilt `image_ready` tags within 45s whenever an older `admission.json` existed for the same deterministic tag (`v7.27`–`v7.28`)**:
    - **Fix**: Expand `${{ matrix.<var> }}` (including `matrix.include`) inside `services.*.image` into concrete `discovered_service_images` (`cwci/gha_engine/normalizer.py`); auto-add `default-mysql-client` (for `mysqldump`/`mysql`/`mysql:`/`mariadb:`) and `postgresql-client` (for `psql`/`pg_dump`/`pg_isready`) in `detect_repo_ecosystems` (`cwci/gha_packager.py`); track `completed_tag_mtime` in `cwci/gc.py:protected_hardci_env_tags()` so any `image_ready` tag with `status.json` `finished/updated > completed_tag_mtime[tag]` is protected for 4h (and hot-reload both local & remote `gc` daemons).

73. **Untracked compiled binary artifacts (`.whl`/`.so`/`.node`) left by agents in `/app` causing `git diff` without `--binary` to emit `Binary files ... differ` stubs that abort `git apply` (`v7.29`)**:
    - **Fix**: Added `_strip_unapplicable_binary_sections()` before `git apply` in `cwci/gha_engine/verifier.py` to drop stub `Binary files ... differ` diffs lacking a `GIT binary patch` payload while preserving 100% of real source/test text edits, and rebuilt all 3 `cwci/gha-verifier:v1` Docker daemons.

74. **Upstream scanner drifting into 20K low-complexity discovered repos after exhausting seed windows + `CARGO_TARGET_DIR=/opt/cargo-target` breaking `env!("CARGO_BIN_EXE_*")` across `cargo nextest archive` -> `nextest run --archive-file --extract-to "$GITHUB_WORKSPACE"` (`kividbio/kividb` 161 integration tests `NotFound`) (`v7.30`–`v7.31`)**:
    - **Fix**: Expanded `configs/mining.systems_60d.json` to 274 elite compiler/VM/DB/storage/query-engine seed repos and reloaded both `scan` daemons (maintaining gentle per-token pacing); prepended `unset CARGO_TARGET_DIR; [ -L target ] && rm -f target;` to both `cargo nextest archive --archive-file` and `cargo nextest / cargo-nextest nextest run --archive-file` in `cwci/gha_engine/normalizer.py` so compile-time `env!("CARGO_BIN_EXE_*")` paths match `--extract-to "$GITHUB_WORKSPACE"` identically, and rebuilt all 3 `cwci/gha-verifier:v1` Docker daemons.

75. **Embedded CPython / PyO3 repos (`pydantic/monty@c00058ac`) missing PEP 735 `[dependency-groups]` (`ModuleNotFoundError: No module named 'pydantic'` in `bench-test`) because `uv sync` installs into repo-local `.venv` which is stripped during zero-leak sanitization (`v7.32`)**:
    - **Fix**: Sync `uv.lock` PEP 735 dependency groups directly into `UV_PROJECT_ENVIRONMENT=/opt/venv` (`uv sync --all-extras --all-groups --frozen --no-install-project`) inside `cwci/gha_packager.py:generate_warm_script()` so dev/bench dependencies survive `.venv` cleanup.

76. **Docker default `seccomp` blocking `io_uring_setup` (`EPERM` -> 28 `kividb::uring` / `blocked_client_gone` integration tests hanging 15s) + `dest/right/package.json` missing in sparse checkouts causing 100% of `pnpm@11`/`pnpm@12` repos (`faker-js/faker` `282L/11F`) to build with `pnpm@10` (`ERR_PNPM_NO_OFFLINE_TARBALL`) (`v7.33`)**:
    - **Fix**: Pass `--security-opt seccomp=unconfined` on `Runner.Client`'s air-gapped `--internal` job containers in `cwci/gha_engine/runner_engine.py:ensure_airgap_docker_shim()` (verified `io_uring_setup` `r=3, errno=0` across all 3 Docker daemons); read `package.json` via `git -C source.git show <right>:package.json` (and `/_rec/repo/package.json` inside `record_script`) in `cwci/gha_packager.py` so `pnpm fetch` always uses the exact `packageManager` major/minor version (immediately unlocked `faker-js/faker` `nop == 0.0` in 4 minutes!).

77. **`airgap_docker_shim` capping job containers at `--cpus 4` on 128-CPU hosts causing latency/coverage throttling flakes (`kividb` 1,095/1,096 passed, 1 test `PING waited 50.50ms > 50ms`; `faker` `Codecov` 1/56,008 test hit 5000ms vitest timeout) + local 4-token `scan` wasting quota on random repos under `HARDCI_SHARD_TOTAL=2` (`v7.34`–`v7.35`)**:
    - **Fix**: Expanded `configs/mining.systems_60d.json` to 297 elite compiler/VM/DB/storage seeds and set local `scan` to `HARDCI_SHARD_TOTAL=1` (`v7.34`); raised `ensure_airgap_docker_shim()` defaults from `4 CPUs / 12g` -> `12 CPUs / 16g` in `cwci/gha_engine/runner_engine.py` and rebuilt all 3 `cwci/gha-verifier:v1` daemons (`v7.35`).

78. **Rust workflows invoking `cargo +nightly fmt` (`pydantic/monty@c00058ac`, `dtolnay/rust-toolchain` `toolchain: nightly`) failing offline with DNS error fetching `channel-rust-nightly.toml.sha256` (`v7.36`)**:
    - **Fix**: In `cwci/gha_packager.py` (`generate_warm_script` & `record_script`), automatically detect `toolchain: nightly` / `+nightly` in `.github/workflows`, `Makefile`, or `justfile` and pre-install `rustup toolchain install nightly --profile minimal --component rustfmt` online while keeping `stable` as the default toolchain.

79. **Rust `lint` jobs running `cargo publish --workspace --dry-run` / `make check-publish` failing offline under `CARGO_NET_OFFLINE=true` (`pydantic/monty@c00058ac`: `error: attempting to make an HTTP request, but --offline was specified`) (`v7.37`)**:
    - **Fix**: In `cwci/gha_engine/normalizer.py` (R4 offline neutralization, `not online_record_mode`), neutralize `cargo publish ... --dry-run` and `make check-publish` lines alongside `cargo audit` / `cargo deny check advisories` so air-gapped evaluation keeps all real lint/proto/typeshed/fmt/unit/integration jobs intact while skipping live `crates.io` HTTP registry dry-run checks.

80. **Non-Python (Rust/Node/Go) repos invoking `python3 -m venv ... && pip install --require-hashes --only-binary :all: -r <nested/requirements.txt>` failing offline (`BytePioneer-AI/codex-host@05f57d1b`: `cargo-zigbuild==0.23.4` missing from `/opt/wheels`) (`v7.38`)**:
    - **Fix**: In `cwci/gha_packager.py` (`record_script` `PY_WF_REQS`), scan all workflow files for `-r` / `--requirement` `.txt` paths regardless of whether the repo has a root `pyproject.toml`, and pre-download exact binary wheels (`--only-binary :all: -d /opt/wheels -r <file>`, falling back to temporary `python3 -m venv` when system pip is absent) into `/opt/wheels`.

81. **Multi-task conversion blockers: plural `php-versions` matrix key (`mautic@5100441c`), offline `bun install` (`quemsah@2efe10bf`), and missing `shellcheck` / `/usr/bin/time` CLI tools (`ds-harness-remote@bdff1bf4`, `agent-foundation@28b9a020`) (`v7.39`)**:
    - **Fix**: (1) Extend `normalizer.py` PHP matrix pinning to plural `php-versions`/`php_versions` (`8.3`); (2) Set `BUN_INSTALL_CACHE_DIR=/opt/npm-cache/bun` in image + offline workflow env and rewrite `bun install`/`bun i` -> `bun \1 --offline` in `normalizer.py`; (3) Auto-detect `shellcheck` and `/usr/bin/time` in `gha_packager.py` `detect_repo_ecosystems` (`apt_packages`).

82. **Date-pinned `rustup toolchain install nightly-YYYY-MM-DD` (`pydantic/monty@c00058ac`: `nightly-2026-08-31`) & PHP `8.4`/`8.5` inside `matrix.include:` (`mautic@5100441c`) (`v7.40`)**:
    - **Fix**: (1) In `cwci/gha_packager.py` (`record_script`), scan workflow files for `rustup toolchain install <pin>` and pre-install each exact pinned toolchain (`--profile minimal`) online alongside `component add` / `target add`; (2) In `cwci/gha_engine/normalizer.py`, rewrite PHP `8.4+` entries inside `matrix.include:` dicts to `"8.3"` and deduplicate identical `include` rows.

83. **Monorepo `test_execution_probe` picking sibling package mentioned in `paths-filter` (`quemsah@2efe10bf`: `ui/` instead of `crawler/`) & `matrix_pin` overwriting `matrix.include` PHP 8.3 normalization (`mautic@5100441c`) (`v7.41`)**:
    - **Fix**: (1) In `cwci/gha_packager.py` (`_build_test_execution_probe`), extract explicit `working-directory`/`cd`/`--cwd` dirs from kept test jobs and rank `in_test_wd` above `in_patch` and `depth`; (2) In `cwci/gha_engine/normalizer.py`, run `matrix.include` PHP `8.4+ -> 8.3` normalization AFTER `matrix_pin` is applied.

---

## 4. Safe Reset & Rebuild Procedure (After Deploying a Code Fix)

Never bump `IMAGE_COMPILER_VERSION` globally if avoidable (bumping invalidates all healthy `image_ready` images!). Instead:

1. Run unit tests locally:
   ```bash
   cd /home/huangy956/CrossWorkFlowCI-Factory-publish && /home/huangy956/swebench-pro-v2-runtime/bin/python3 -m unittest discover -s tests -q
   ```
2. Commit & push `/home/huangy956/CrossWorkFlowCI-Factory-publish` to `origin/main`, then pull on `jiangty9-156-15`.
3. Selectively delete ONLY the `workflow-build/status.json` (and `workflow-build/gha-model-repair.json` if marked `offline_feasible: false` due to the fixed bug) for candidates whose `reason`/`error`/`log` matches the fixed bug signature:
   ```python
   # Example targeted reset (never touch state == "image_ready" or "building"!)
   if d.get("state") in ("build_failed", "filtered_out") and MATCHES_FIXED_BUG(d):
       os.unlink(status_json_path)
       if os.path.exists(repair_json_path):
           os.unlink(repair_json_path)
   ```
4. Never kill active `cwci-rec-*`, Harbor verifier, or `hardci-eval-dind` containers. `image-build` automatically picks up newly code-changed modules on each child `image-build-one` spawn (thanks to dynamic `cur_comp_ver` in `v6.18.2`); only restart `eval` / `intake` if `packager.py` or `auditor.py` queue logic changed and no active Harbor control is mid-flight (or let `eval` reload safely between controls).

---

## 5. Safe Dual-Server Cache & Temp Hygiene (Run Every 30 Min or When Disk Tight)

Run whenever local `/mnt/sdc < 80G` or remote `/dev/shm < 100G` (and routinely every 30 min):
- **Protect** all images referenced in `harbor_tasks/*/tests/verify_spec.json`, active `status.json` (`image_ready`/`building`/`preparing_image`), running/paused containers, `cwci/gha-verifier:v1`, `debian:bookworm`, and Harbor `egress-control` sidecar images.
- **Prune safely** on **local host Docker**, **remote collection `dind` (`94G /dind-ram` tmpfs!)**, and **remote `eval-dind` (`/dev/shm`)**:
  - **CRITICAL on remote collection `dind`**: `/dind-ram` is only `94GB`! Always check `docker run --rm --entrypoint df debian:bookworm -h /` against collection `dind`; if `< 25G` free, immediately prune duplicate unused minor toolchain images (`rust:1.9x`, `node:18/20/26`, `python:3.10/3.13/3.14`, old `hardci-env:*` / retired `hardci-gha:*`) and keep remote `throttle.json` at `{"build_workers": 4}` (`4+4=8` max concurrent builds) so `/dind-ram` never hits `ENOSPC` during `docker commit`.
  - Exited `cwci-rec-*` / `verifier__trial` / `hb__*` containers;
  - Unreferenced retired `hardci-env:*`, `hb__*`, `*__env-main:*`, `*__verifier__*`, and orphaned `hardci-gha*` / `<none>` layers (`docker image prune -f`);
  - BuildKit cache older than 30 min (`docker builder prune -f --filter "until=30m" --keep-storage 4GB` local / `8GB` remote / `2GB` eval-dind);
  - Stale `cwci_gha_*` & `rec_stage_*` temp directories older than 2 hours in `/tmp` and `gha-work`.
- **Never** run `du -sh /mnt/sdc/*` or unfiltered `docker system df` on the 7TB HDD.

