# CrossWorkFlowCI-Factory

**CrossWorkFlowCI-Factory** is an automated mining, zero-invalid-task ("零错题") synthesis, and offline environment compilation framework for **high-difficulty, pure-Linux-container-reproducible GitHub Actions CI/CD repair benchmarks** built on **Harbor (`schema_version = "1.4"`)**.

This repository includes:
1. **End-to-End Real-CI Collection & Compilation Pipeline** (`cwci/`, `configs/`, `scripts/`, `tests/`): Declarative multi-path GitHub Actions mining (`Path A` PR/feature-branch single & cascading first-fail streaks, `Path B` `fix(ci)/build/docker/workflow` PRs, `Path C` cross-workflow seesaws), extensible 13+ category registry & two-axis quota-aware priority scoring, citation-verified Gemini 4 Neon causal review, multi-workflow offline Docker compilation (with pre-installed Node/curl/git, orphan baseline, Rust/Go build-cache pre-warming, and 10 service backends incl. MinIO & Kafka), 3-layer anti-cheat + static `cwci lint-tasks` hygiene gate, 3-control Harbor admission (`nop=0, oracle=1, developer=1`), and adaptive resource GC.
2. **12 QA-Verified Real GitHub Actions CI Tasks** ([`harbor_tasks/`](harbor_tasks)): Pure real upstream CI failures (`new_upstream_actions`, zero synthetic/constructed backports) across **11** public repositories, each verified under `network_mode = "no-network"`.
3. **Archived Legacy Collector** ([`old/`](old)): Previous repository snapshot preserved untouched for reference.

---

## Key Properties

- **Dual-Tier High-Difficulty Acquisition**:
  - **Tier 1 (Multi-Workflow Actions Commit-Pairs)**: Strict PR/feature-branch `failure -> fix -> success` pairs (`Path A`), multi-attempt failure streaks (`Path B`), and cross-workflow seesaw regressions (`Path C`).
  - **Tier 2 (6-Gate Zero-Invalid-Task PR Synthesis)**: Partitions merged bugfix PRs (`pr_test_gate_backport`) and toolchain/dependency upgrades (`pr_toolchain_bump`) with exact Git tree commutativity (`wrong ⊕ Δ_fix == right^{tree}`), zero leaked symbols/flags, offline dual-tree Docker probing, and multi-hop causal chain verification (`len(dependency_chain) >= 3`).
- **Repository-Wide Multi-Workflow Compilation**: Compiles all applicable `.github/workflows/*.yml` into deterministic Linux execution plans (`workflow_scope.py`, `workflow_plan.py`) with `@sha256:` pinned runtime digests and pre-warmed offline dependency caches.
- **3-Layer Anti-Cheat Verifiers**: Combines Protected-Zone Rollback (`protected-zone.tar` + runner-config guards), full multi-job offline CI execution (`MAX_VERIFIER_SEC = 900s`), and assertion-floor / suppression-ceiling checks (`protected-tests.z`).
- **Mandatory 3-Control Admission Gate**: Every accepted task passes `nop == 0` (matching the normalized historical failure signature at the exact failing step), `oracle == 1`, and `developer == 1` offline.
- **Bounded Resource Governance**: Automatic campaign stop at `HARDCI_TARGET_ACCEPTED` (default `100`) plus `harbor_resource_gc.py` for reaping orphaned trial/probe containers, runaway `git fetch` process groups, and redundant BuildKit/base image layers.

---

## Repository Structure

```text
CrossWorkFlowCI-Factory/
├── pyproject.toml                   # Package metadata & unified `cwci` CLI entrypoint
├── requirements.txt                 # Minimal Python dependencies (PyYAML, Jinja2)
├── run.sh                           # Multi-worker Harbor pipeline supervisor
├── README.md                        # Overview, architecture & quickstart
├── SKILL.md                         # Operational agent skill (also mirrored in .agents/skills/cwci-mine/)
├── cwci/                            # Unified Python package (14 modules)
│   ├── cli.py                       # Unified CLI (`cwci <subcommand>` / `python3 -m cwci`)
│   ├── config.py                    # Declarative config, category registry & two-axis scoring
│   ├── core.py                      # State, GitHub API, patch/range checks, runner classifier & signatures
│   ├── miner.py                     # Real GitHub Actions multi-workflow scanner (Path A / B / C)
│   ├── auditor.py                   # Quota-aware router, citations & agy+Neon causal reviewer
│   ├── runtimes.py                  # Multiarch Linux, PHP, WASM/musl & 10 service backends (incl. MinIO/Kafka)
│   ├── compiler.py                  # Multi-workflow scope analyzer, sibling cap & Dockerfile synthesizer
│   ├── packager.py                  # Zero-spoiler Harbor 1.4 packager, 3-layer anti-cheat & 3-control eval
│   ├── linter.py                    # Post-packaging static compliance & anti-leak linter (`cwci lint-tasks`)
│   ├── publisher.py                 # Immediate GitHub auto-publisher for accepted real-CI tasks
│   ├── backport.py                  # Legacy optional Tier-2 PR backport module (disabled by default)
│   └── gc.py                        # Adaptive container, git-fetch & BuildKit cache GC daemon
├── configs/
│   ├── mining.default.json          # Default mining pool, regex filters & scoring weights
│   ├── mining.systems_60d.json      # 60-day deep systems/DB/compiler preset
│   ├── categories.json              # Extensible 13+ hard-category registry & quota targets
│   └── policy.json                  # Real-CI-only intake policy (>=2 files, >=25 eff. lines, score >=10)
├── scripts/
│   ├── start_harbor_pipeline.sh     # End-to-end collection & evaluation daemon launcher
│   ├── start_resource_gc.sh         # Low-CPU/IO container & BuildKit garbage collector daemon
│   ├── start_auto_publish.sh        # Continuous GitHub auto-publisher for newly accepted real-CI tasks
│   ├── build_harbor_images.sh       # Rebuilds `hardci-env:<hash>` base images from task recipes
│   ├── verify_harbor_tasks.sh       # Runs mandatory Harbor `nop=0` & `oracle=1` verification
│   ├── egress_bridge_override.yaml  # Docker 20.10.x Harbor egress-sidecar bridge compatibility override
│   └── eval_agent_allowlist.sh      # Live agent evaluation wrapper (allowlist + verifier no-network)
├── templates/harbor/                # Jinja2 zero-spoiler Harbor instruction templates
├── tests/                           # 7 domain test suites (115 unit tests)
├── harbor_tasks/                    # 12 QA-verified pure real-CI offline Harbor 1.4 tasks
├── docs/
│   ├── MINING_CRITERIA.md           # Acquisition rules, hard categories & anti-flake gates
│   ├── HARBOR_PACKAGING_AND_EVAL.md # Multi-workflow compiler, anti-cheat, egress & 3-control spec
│   └── BENCHMARK_CATALOG.md         # Catalog of all accepted real-CI Harbor tasks
└── old/                             # Archived legacy version of CrossWorkFlowCI-Factory
```

---

## Quickstart

### 1. Setup & Unit Tests

Requires Linux, Bash, Docker, Git, Python 3.10+, authenticated `gh` CLI, and `harbor` CLI.

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e .
cwci --help

# Run the full 115-test unit test suite
python3 -m unittest discover -s tests -q
```

### 2. Run the Automated Collection & Synthesis Pipeline

By default, the pipeline collects continuously into `HARDCI_STATE_DIR` (default `./state`) and **automatically halts all workers** (`user-hold.json` + `campaign-100/target-reached.json`) once accepted tasks reach `HARDCI_TARGET_ACCEPTED` (default `100`):

```bash
# Launch the full pipeline (stops automatically at 100 accepted tasks)
HARDCI_TARGET_ACCEPTED=100 bash scripts/start_harbor_pipeline.sh

# Launch the low-CPU/IO Docker & temp-directory garbage collector alongside it
bash scripts/start_resource_gc.sh
```

### 3. Rebuild Base Images & Verify Packaged Tasks in `harbor_tasks/`

Each task in [`harbor_tasks/`](harbor_tasks) ships its complete Harbor 1.4 definition plus `environment/base_recipe/` (`Dockerfile`, `warm-wrong.sh`, `dependency-preflight.sh`) so frozen `hardci-env:<hash>` base images can be reconstructed on any Docker host:

```bash
# Rebuild base image(s) from upstream repair commit + reverse reference patch
bash scripts/build_harbor_images.sh <task-slug>

# Verify nop == 0.0 and oracle == 1.0 under Harbor (`network_mode = "no-network"`)
bash scripts/verify_harbor_tasks.sh <task-slug>
```

---

## Benchmark Tasks Overview (12 Real CI Tasks Across 11 Repositories)

- **Real Upstream GitHub Actions CI Failures (`new_upstream_actions`)**: `12` tasks (all synthetic/constructed Tier-2 backport tasks removed; collection continues strictly on real CI episodes)

See [`docs/BENCHMARK_CATALOG.md`](docs/BENCHMARK_CATALOG.md) for the full catalog:

| # | Task Slug | 仓库 & 架构拓扑 | 失败 → 修复范围 | GitHub Actions 失败 Run & Compare | QA (`nop`/`oracle`/`developer`) |
|---|---|---|---|---|---|
| 1 | `fyne-io-fyne-2f356175-54999eb5-2bbd6347a9-5de83c718f` | `fyne-io/fyne`<br>Go 1.22.0 + Go 1.27.2 + **2 Workflows / 3 Jobs** | **4 files / 21L** | [Fail Run](https://github.com/fyne-io/fyne/actions/runs/38071475677) · [Compare](https://github.com/fyne-io/fyne/compare/2f35617573df...54999eb5f1e8) | `0.0` / `1.0` / `1.0` |
| 2 | `gravitl-netmaker-091a4a8a-54697ba8-f131da4502-5b72c7f866` | `gravitl/netmaker`<br>Go 1.26.0 + 3 Jobs | **6 files / 109L** | [Fail Run](https://github.com/gravitl/netmaker/actions/runs/37571721634) · [Compare](https://github.com/gravitl/netmaker/compare/091a4a8aeff2...54697ba89a9a) | `0.0` / `1.0` / `1.0` |
| 3 | `infisical-gateway` | `Infisical/infisical`<br>Linux Offline CI | **4 files / 21L** | [Fail Run](https://github.com/Infisical/infisical/actions/runs/34163729813) · [Compare](https://github.com/Infisical/infisical/compare/b2c403e3264f...1d1bb13e10fa) | `0.0` / `1.0` / `1.0` |
| 4 | `jnosql-807` | `eclipse-jnosql/jnosql`<br>Linux Offline CI | **1 files / 16L** | [Fail Run](https://github.com/eclipse-jnosql/jnosql/actions/runs/38084743110) · [Compare](https://github.com/eclipse-jnosql/jnosql/compare/61eb6bb2618e...f9bdf9cea2f2) | `0.0` / `1.0` / `1.0` |
| 5 | `linuxfoundation-insights-76481363-e8a7f055-2c7dc34ac2-c1f42506e0` | `linuxfoundation/insights`<br>Node 24 + **4 Workflows / 4 Jobs** | **9 files / 57L** | [Fail Run](https://github.com/linuxfoundation/insights/actions/runs/46642606734) · [Compare](https://github.com/linuxfoundation/insights/compare/76481363cd2c...e8a7f055518f) | `0.0` / `1.0` / `1.0` |
| 6 | `mng-dev-ai-agentrove-648724a1-75614505-fe832da422-9b906c4d0c` | `Mng-dev-ai/agentrove`<br>Python 3.12 + 2 Jobs | **5 files / 59L** | [Fail Run](https://github.com/Mng-dev-ai/agentrove/actions/runs/42457580122) · [Compare](https://github.com/Mng-dev-ai/agentrove/compare/648724a14e42...756145052929) | `0.0` / `1.0` / `1.0` |
| 7 | `mng-dev-ai-agentrove-a34f0b00-c016e573-4ac9ceaba4-1c0a40bdf9` | `Mng-dev-ai/agentrove`<br>Node 20 + 3 Jobs | **4 files / 53L** | [Fail Run](https://github.com/Mng-dev-ai/agentrove/actions/runs/40588247517) · [Compare](https://github.com/Mng-dev-ai/agentrove/compare/a34f0b00eb42...c016e573a9ee) | `0.0` / `1.0` / `1.0` |
| 8 | `openfrontio-openfrontio-2135e26a-4f9d37ff-a80574b822-9946f81a2f` | `openfrontio/OpenFrontIO`<br>Node 24 + 2 Jobs | **7 files / 97L** | [Fail Run](https://github.com/openfrontio/OpenFrontIO/actions/runs/35416209591) · [Compare](https://github.com/openfrontio/OpenFrontIO/compare/2135e26ae6fc...4f9d37ffecbd) | `0.0` / `1.0` / `1.0` |
| 9 | `opentofu-opentofu-088ccd28-8e309ee7-c7c2cfadf3-9803a00294` | `opentofu/opentofu`<br>Go 1.27.1 | **6 commits / 7 files / 197L** | [Fail Run](https://github.com/opentofu/opentofu/actions/runs/35895999134) · [Compare](https://github.com/opentofu/opentofu/compare/088ccd28d5eb...8e309ee757e6) | `0.0` / `1.0` / `1.0` |
| 10 | `sei-protocol-sei-chain-0ada2eba-6d8f4ad5-abaa57bda2-ad4d14144b` | `sei-protocol/sei-chain`<br>Go 1.27.4 | **5 files / 59L** | [Fail Run](https://github.com/sei-protocol/sei-chain/actions/runs/44114842784) · [Compare](https://github.com/sei-protocol/sei-chain/compare/0ada2eba9c83...6d8f4ad549f1) | `0.0` / `1.0` / `1.0` |
| 11 | `tencentcloud-cubesandbox-fa21ae21-ff813eef-8ebbf832e3-63927c8754` | `TencentCloud/CubeSandbox`<br>Node 22 + **2 Workflows / 2 Jobs** | **13 files / 103L** | [Fail Run](https://github.com/TencentCloud/CubeSandbox/actions/runs/43697272425) · [Compare](https://github.com/TencentCloud/CubeSandbox/compare/fa21ae21262f...ff813eef8a4f) | `0.0` / `1.0` / `1.0` |
| 12 | `tornadoweb-tornado-271542a3-a3e5ef67-30a092ade8-36a52c907e` | `tornadoweb/tornado`<br>Python 3.13 + **2 Workflows / 3 Jobs** | **3 files / 3L** | [Fail Run](https://github.com/tornadoweb/tornado/actions/runs/45422068277) · [Compare](https://github.com/tornadoweb/tornado/compare/271542a3e438...a3e5ef6754a2) | `0.0` / `1.0` / `1.0` |
