# Harbor 1.4 Packaging, Multi-Workflow Compilation, Anti-Cheat & Auto-Publish

Every accepted benchmark task in [`harbor_tasks/`](../harbor_tasks) is compiled from a real GitHub Actions failure into a self-contained **Harbor `schema_version = "1.4"`** package verified offline under `network_mode = "no-network"`.

---

## 1. Multi-Workflow Scope, Sibling Cap & Job Pruning (`cwci/compiler.py`)

1. **Repository-Wide Workflow Scope**: Evaluates all `.github/workflows/*.yml` on both `wrong` and `right`:
   - **Historically failing workflow(s)** are always protected and retained.
   - **Non-failing sibling regression workflows** are ranked by regression relevance (matching `paths:` triggers, test/build/integration role, changed directory/language overlap, and job count) and capped at **at most 3 sibling workflows** (`HARDCI_MAX_SIBLING_WORKFLOWS=3`) so multi-workflow regression protection never blows the 15-minute verifier budget. Single-workflow hard tasks are fully retained.
2. **Automatic Irrelevant / Unrunnable Job Pruning**:
   - Excludes jobs whose `if:` repository/event conditions evaluate to false, `continue-on-error: true` jobs, release/publish/Slack/CodeQL/labeler jobs, non-Linux (`windows-*`/`macos-*`) and optional `pypy` matrix variants, non-failing trivial `lint/format/docs/spell/changelog` sibling jobs (`is_trivial_sibling_job`), and non-failing sibling jobs requiring custom/GPU containers or external cloud actions.
   - Blocks target failing jobs requiring nested `docker:dind`, `/var/run/docker.sock`, `testcontainers` (unless bypassed via `USE_DOCKER=false` / `TESTCONTAINERS_DISABLED=true`), Android SDK, heavy browser GUI suites, or live runtime dependency upgrades (`go get -u`, `pip install --upgrade`, `cargo update`).

---

## 2. Offline Environment Compilation (`cwci/compiler.py`, `cwci/runtimes.py`)

1. **Immutable Digest Pinning + Universal Agent Runtime**:
   - Resolves Python, Node, Go, Rust, PHP, Java, `uv`, `pnpm`, `composer`, `golangci-lint`, and multiarch `:i386` packages to immutable `@sha256:` digests.
   - **Pre-installed Coding-Agent Toolchain**: Every image installs `procps`, `curl`, `git`, `ca-certificates`, `jq`, `zip`, `unzip`, plus a pinned `node:20-bookworm-slim` (`node`/`npm`/`npx`) stage for non-Node repositories so Harbor `claude-code` setup never times out under offline/allowlist networks.
2. **Clean `orphan baseline` Git Repo & Read-Only CI Logs**:
   - Extracts `wrong` via `git archive` (`ADD fault.tar /app/`) and initializes a single-commit `orphan baseline` repository (`git init && git add -A && git commit -qm baseline`) with zero upstream history, zero `pass_sha`, and zero remote URLs.
   - Ships raw historical failure logs under `/ci_context/logs/<job_id>.log` with `chmod -R a-w /ci_context` (strictly read-only).
3. **Offline Dependency & Build-Cache Pre-Warming**:
   - Pre-warms `npm ci --ignore-scripts`, `pip download/wheel` (`/opt/wheels`), `go mod download all` (`/opt/go-mod`), `cargo fetch --locked`, `composer`, and Maven `.m2` into frozen image layers (`DOCKER_BUILDKIT=1`).
   - **Incremental Build-Cache Pre-Warming**: Best-effort pre-compiles Go packages (`GOCACHE=/opt/go-build-cache go test -run=^$ ./...`) and Rust test targets (`CARGO_TARGET_DIR=/opt/cargo-target cargo test --no-run --offline`) so offline verifier runs reuse compiled artifacts across disposable temp copies.
4. **10 Offline Service Backends (`cwci/runtimes.py`)**:
   - Supports Postgres (incl. `pgvector`, `postgis`, `timescaledb`), Redis, Valkey, MySQL, MariaDB, ClickHouse, RabbitMQ, Memcached, **MinIO**, and **Kafka / Redpanda** via digest-pinned PRoot runners (zero nested Docker) plus `render_compose_sidecars()` for optional Harbor `docker-compose.yaml` sidecars without explicit `networks:`.

---

## 3. Three-Layer Anti-Cheat Verifier (`tests/test.sh`) & Static Linter (`cwci/linter.py`)

Each task's `tests/test.sh` enforces three layers using host-side `/tests/` baselines (invisible to the agent during solving):
1. **Layer 1 — Protected-Zone SHA-256 Integrity Check & Rollback**:
   - Unchanged test files, `.github/workflows/*.yml`, runner configs, and architecture/dependency-boundary scripts (`architecture*`, `dependency-cruiser*`, `dep-graph*`, `boundaries.*`) are archived in `tests/protected-zone.tar` with gate hashes in `tests/protected-zone.sha256`.
   - Before running CI checks, `sha256sum -c` fails hard (`reward = 0`) if any protected gate/config file was tampered with, then restores `protected-zone.tar` and deletes agent-fabricated runner configs (`absent-runner-configs.z`).
2. **Layer 2 — Full Multi-Workflow Offline CI Execution**:
   - Runs all retained workflow jobs and Linux matrix variants under `network_mode = "no-network"` within `MAX_VERIFIER_SEC = 900s`, exporting `PIP_NO_INDEX=1`, `npm_config_offline=true`, `CARGO_NET_OFFLINE=true`, `GOPROXY=off`, `GOSUMDB=off`.
3. **Layer 3 — Baseline `git diff` Audit, Assertion Floor & Zero-Test Execution Probe**:
   - Audits `git -C /app diff HEAD` relative to `baseline` to reject newly introduced `continue-on-error: true`, `|| true`, `#[ignore]`, `t.Skip(`, `--no-verify`, and unauthorized removal of `--locked` / `--frozen-lockfile`.
   - Enforces non-empty protected test files, baseline assertion floor (`min_assertions`), suppression ceiling (`max_suppressions`), and an aggregate **zero-test execution probe** rejecting vacuous `collected 0 items` / `Ran 0 tests` passes.
4. **Post-Packaging Static Compliance Linter (`cwci lint-tasks`)**:
   - Automatically executed at packaging time (`lint-report.json`) and via `python3 -m cwci lint-tasks harbor_tasks --strict`: verifies Harbor 1.4 schema, `+x` scripts, zero `.git` directory leaks, zero `pass_sha`/patch spoilers in `instruction.md`, zero host-path or token/secret leaks, and presence of anti-tamper guards.

---

## 4. Mandatory 3-Control Admission, Egress Isolation & Auto-Publish

- **3-Control Gate (`cwci/packager.py`)**: Every task must pass `nop == 0` (matching exact historical failing step & normalized diagnostic signature), followed by **parallel** `oracle == 1` and `developer == 1` offline trials.
- **Kernel-Level Agent Egress Isolation**: For live coding-agent evaluation, run [`scripts/eval_agent_allowlist.sh`](../scripts/eval_agent_allowlist.sh) with [`scripts/egress_bridge_override.yaml`](../scripts/egress_bridge_override.yaml) (`--extra-docker-compose`) to enforce `[agent] network_mode = "allowlist"` (allowing only the inference API domain while blocking `github.com` / `raw.githubusercontent.com` / `api.github.com`) and `[verifier] network_mode = "no-network"`, including on Docker 20.10.x.
- **Immediate GitHub Auto-Publish (`cwci publish-accepted`, `scripts/start_auto_publish.sh`)**: Continuously watches `campaign-100/accepted`, filters strictly for real-CI tasks (`new_upstream_actions`), copies the task + `environment/base_recipe/`, scrubs host paths, runs `cwci/linter.py`, regenerates `docs/BENCHMARK_CATALOG.md` + `README.md`, and commits & pushes to `origin main` (never touching `old/`).
