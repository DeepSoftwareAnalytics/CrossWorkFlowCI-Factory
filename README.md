# CrossWorkFlowCI-Factory

**CrossWorkFlowCI-Factory** is an automated mining, zero-invalid-task ("零错题") synthesis, and offline environment compilation framework for **high-difficulty, pure-Linux-container-reproducible GitHub Actions CI/CD repair benchmarks** built on **Harbor (`schema_version = "1.4"`)**.

This repository includes:
1. **End-to-End Hard-Only Real-CI Collection & Compilation Pipeline** (`cwci/`, `configs/`, `scripts/`, `tests/`): Declarative multi-path GitHub Actions mining (`Path A` PR/feature-branch single & cascading first-fail streaks, `Path B` `fix(ci)/build/docker/workflow` PRs, `Path C` cross-workflow seesaws) targeting **high-star industrial repositories (`>= 1000★`; curated systems/compiler kernels `>= 500★`)**, extensible 13+ category registry & two-axis quota-aware priority scoring, citation-verified Codex causal review with Hard-Only `RUBRIC` & `no_piggyback_feature` filtering, multi-workflow offline Docker compilation (Warm-Snapshot offline caches for Node/Corepack/Yarn Berry/pnpm, Go, Rust, Python/`uv`, PHP, Java, Make, plus 10 digest-pinned service backends incl. MinIO & Kafka), two-phase `official_tests.tar` + 3-layer anti-cheat + runtime `.db`/`.sqlite*` sandbox cleanup + static `cwci lint-tasks` hygiene gate, 3-control Harbor admission (`nop=0, oracle=1, developer=1`), and TTL-bounded `/dind-ram` resource GC.
2. **102 QA-Verified Real GitHub Actions CI Tasks** ([`harbor_tasks/`](harbor_tasks)): Pure real upstream CI failures (`new_upstream_actions`, zero synthetic/constructed backports) across **80** public repositories, each verified under `network_mode = "no-network"` and passing `cwci lint-tasks` with 0 errors.
3. **Archived Legacy Collector** ([`old/`](old)): Previous repository snapshot preserved untouched for reference.

---

## Key Properties

- **100% Real-CI Hard-Only Industrial Acquisition (`cwci/miner.py`, `cwci/auditor.py`)**:
  - **High-Star Industrial Floor**: Real GitHub `stargazers_count` resolved O(1) from `upstream/` metadata (`min_stars >= 1000` default; `>= 500` exclusively for curated systems/compiler/DB kernel seed repos) with hard `excluded_low_stars` intake routing.
  - **Substantive Hard-Only Gates**: Enforces `minimum_non_test_files >= 2`, `minimum_non_test_lines >= 25`, and `minimum_developer_effective_lines >= 25` (with a narrow single-file deep-core exception at `>= 60L` and causal chain `>= 3` hops). Upgraded `RUBRIC` explicitly rejects compiler-guided interface forwarding, 1–10L local nil guards, pure type narrowing, and lint refactors (`no-nested-ternary`).
  - **First-Fail Cascading Streaks & Multi-Workflow Seesaws**: Prefers `first_fail_sha -> pass_sha` (`path_b_streak_span`) over last-hop pairs, plus `fix(ci)/build/docker` PRs (`Path B`) and cross-workflow seesaws (`Path C`). Synthetic Tier-2 backports are disabled by default (`exclude_tier2_backport: true`).
- **3-Tier Funnel for New Requirements (`cwci/auditor.py`, `cwci/packager.py`, `cwci/linter.py`)**:
  1. **Tier 1 (`no_piggyback_feature`)**: Rejects candidates that tack unrelated new features or brittle white-box internal mocks (e.g. `redis.multi().exec()`) onto an unrelated CI failure.
  2. **Tier 2 (Private-Symbol Static Ban)**: Scans `official_tests.tar` diffs and blocks tests binding newly added unexported/private helpers (Go lowercase funcs, Python `_helper`, Rust non-`pub fn`, TS non-`export`, Java `private`).
  3. **Tier 3 (Zero-Spoiler `## Behavioral Requirements`)**: When same-root-cause black-box invariants are stated in `instruction.md`, strictly enforces the zero-spoiler rule (no file paths, no internal function names, no implementation/library hints, no repair steps; optional bare exported identifier declarations only).
- **Repository-Wide Multi-Workflow Offline Compilation (`cwci/compiler.py`, `cwci/runtimes.py`)**:
  - Compiles all applicable `.github/workflows/*.yml` into deterministic Linux execution plans with `@sha256:` pinned runtime digests, 10 offline PRoot/compose service backends, and Warm-Snapshot offline caches (Corepack + Yarn v1/Berry `YARN_GLOBAL_FOLDER`, `pnpm fetch && install`, `uv` managed Python `UV_PYTHON_INSTALL_DIR`, `make <install/deps>`, Go/Rust build caches).
- **Two-Phase `official_tests.tar` + 3-Layer Anti-Cheat & Sandbox Cleanup (`cwci/packager.py`, `cwci/linter.py`, `cwci/publisher.py`)**:
  - Phase 1 runs full multi-job offline CI on `/app` (after `_cwci_clean_runtime_artifacts` strips agent self-test `.db`/`.sqlite*`/`.wal`/`.shm`/`.pid` debris without touching warm caches or baseline fixtures); anti-tamper guards verify `protected-zone.sha256`, `git diff HEAD`, assertion floors, and zero-test probes; Phase 2 overlays authoritative `tests/official_tests.tar` and re-runs the suite (gated by `_plan_executes_tests()` against compile-only bypasses).
  - `cwci lint-tasks` enforces self-contained `Dockerfile` `ADD`/`COPY` context files (e.g. `source.tar`), non-empty `tests/historical-tracked.z`, zero-spoiler `instruction.md`, and secret hygiene; `cwci/publisher.py` force-tracks all required task archives.
- **Mandatory 3-Control Admission Gate & Bounded `/dind-ram` GC (`cwci/packager.py`, `cwci/gc.py`)**:
  - Every accepted task passes `nop == 0` (exact failing step + guarded historical diagnostic matching with strict `OFFLINE_ENV_ERROR_RE` rejection), `oracle == 1`, and `developer == 1` offline.
  - Automatic campaign stop at `HARDCI_TARGET_ACCEPTED` plus `cwci/gc.py` with TTL-bounded `protected_hardci_env_tags()` and 55% BuildKit cache pruning to prevent `/dind-ram` `ENOSPC`.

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
│   ├── auditor.py                   # Quota-aware router, citations & Codex causal reviewer
│   ├── runtimes.py                  # Multiarch Linux, PHP, WASM/musl & 10 service backends (incl. MinIO/Kafka)
│   ├── compiler.py                  # Multi-workflow scope analyzer, sibling cap & Dockerfile synthesizer
│   ├── packager.py                  # Zero-spoiler Harbor 1.4 packager, 3-layer anti-cheat & 3-control eval
│   ├── linter.py                    # Post-packaging static compliance & anti-leak linter (`cwci lint-tasks`)
│   ├── publisher.py                 # Immediate GitHub auto-publisher for accepted real-CI tasks
│   ├── backport.py                  # Legacy optional Tier-2 PR backport module (disabled by default)
│   └── gc.py                        # Adaptive container, git-fetch & BuildKit cache GC daemon
├── configs/
│   ├── mining.default.json          # Default high-star (>=1000★) mining pool, filters & scoring weights
│   ├── mining.systems_60d.json      # 60-day deep systems/DB/compiler preset (>=500★ seed repos)
│   ├── categories.json              # Extensible 13+ hard-category registry & quota targets
│   └── policy.json                  # Hard-Only intake policy (>=1000★, >=2 non-test files, >=25L, score >=10)
├── scripts/
│   ├── start_harbor_pipeline.sh     # End-to-end collection & evaluation daemon launcher
│   ├── start_resource_gc.sh         # Low-CPU/IO container & BuildKit garbage collector daemon
│   ├── start_auto_publish.sh        # Continuous GitHub auto-publisher for newly accepted real-CI tasks
│   ├── build_harbor_images.sh       # Rebuilds `hardci-env:<hash>` base images from task recipes
│   ├── verify_harbor_tasks.sh       # Runs mandatory Harbor `nop=0` & `oracle=1` verification
│   ├── egress_bridge_override.yaml  # Docker 20.10.x Harbor egress-sidecar bridge compatibility override
│   └── eval_agent_allowlist.sh      # Live agent evaluation wrapper (allowlist + verifier no-network)
├── templates/harbor/                # Jinja2 zero-spoiler Harbor instruction templates
├── tests/                           # 7 domain test suites (151 unit tests)
├── harbor_tasks/                    # 102 QA-verified pure real-CI offline Harbor 1.4 tasks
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

# Run the full 151-test unit test suite
python3 -W error::SyntaxWarning -m unittest discover -s tests -p "test_*.py"

# Lint all packaged Harbor 1.4 tasks
python3 -m cwci lint-tasks harbor_tasks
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

## Benchmark Tasks Overview (102 Real CI Tasks Across 80 Repositories)

- **Real Upstream GitHub Actions CI Failures (`new_upstream_actions`)**: `102` tasks (all synthetic/constructed Tier-2 backport tasks removed; collection continues strictly on real CI episodes)

See [`docs/BENCHMARK_CATALOG.md`](docs/BENCHMARK_CATALOG.md) for the full catalog:

| # | Task Slug | 仓库 & 架构拓扑 | 失败 → 修复范围 | GitHub Actions 失败 Run & Compare | QA (`nop`/`oracle`/`developer`) |
|---|---|---|---|---|---|
| 1 | `actor-framework-actor-framework-75e9aaa1-77946852-6858acc1dc-gha` | `actor-framework/actor-framework`<br>Runner.Client (Separate-Verifier) | **6 files / 706L** | [Fail Run](https://github.com/actor-framework/actor-framework/actions/runs/49137777793) · [Compare](https://github.com/actor-framework/actor-framework/compare/75e9aaa1ee8d...779468528889) | `0.0` / `1.0` / `1.0` |
| 2 | `agentscope-ai-agentteams-4e829062-6ee1d442-9695f647e8-gha` | `agentscope-ai/AgentTeams`<br>Runner.Client (Separate-Verifier) | **6 commits / 27 files / 478L**（`streak=3`） | [Fail Run](https://github.com/agentscope-ai/AgentTeams/actions/runs/47952824012) · [Compare](https://github.com/agentscope-ai/AgentTeams/compare/4e829062c1cb...6ee1d4426751) | `0.0` / `1.0` / `1.0` |
| 3 | `arcreel-arcreel-65e19a15-90c55547-b658c2127e-gha` | `ArcReel/ArcReel`<br>Runner.Client (Separate-Verifier) + 2 Jobs | **43 files / 1172L** | [Fail Run](https://github.com/ArcReel/ArcReel/actions/runs/47835264342) · [Compare](https://github.com/ArcReel/ArcReel/compare/65e19a15b011...90c555471890) | `0.0` / `1.0` / `1.0` |
| 4 | `automatic-ripping-machine-automatic-ripping-machine-4a232d62-bbb7c93e-b27e49031a-gha` | `automatic-ripping-machine/automatic-ripping-machine`<br>Runner.Client (Separate-Verifier) | **29 files / 335L** | [Fail Run](https://github.com/automatic-ripping-machine/automatic-ripping-machine/actions/runs/49458067539) · [Compare](https://github.com/automatic-ripping-machine/automatic-ripping-machine/compare/4a232d6236a0...bbb7c93e8f3b) | `0.0` / `1.0` / `1.0` |
| 5 | `beclab-olares-5e4f9b11-f82c07dc-edf3b318a9-gha` | `beclab/Olares`<br>Runner.Client (Separate-Verifier) | **7 files / 36L** | [Fail Run](https://github.com/beclab/Olares/actions/runs/34451315547) · [Compare](https://github.com/beclab/Olares/compare/5e4f9b115603...f82c07dc1fe2) | `0.0` / `1.0` / `1.0` |
| 6 | `cherryhq-cherry-studio-6dbd1456-59b35234-ac46a96acf-gha` | `CherryHQ/cherry-studio`<br>Runner.Client (Separate-Verifier) + 3 Jobs | **18 files / 634L** | [Fail Run](https://github.com/CherryHQ/cherry-studio/actions/runs/35509424703) · [Compare](https://github.com/CherryHQ/cherry-studio/compare/6dbd1456f34e...59b35234084f) | `0.0` / `1.0` / `1.0` |
| 7 | `cisco-ai-defense-mcp-scanner-1fe9902c-4f614749-302cb3bf65-gha` | `cisco-ai-defense/mcp-scanner`<br>Runner.Client (Separate-Verifier) | **6 files / 144L** | [Fail Run](https://github.com/cisco-ai-defense/mcp-scanner/actions/runs/44402791769) · [Compare](https://github.com/cisco-ai-defense/mcp-scanner/compare/1fe9902cb092...4f614749b898) | `0.0` / `1.0` / `1.0` |
| 8 | `classroomio-classroomio-4b3c8f70-43df073f-4780848afd-gha` | `classroomio/classroomio`<br>Runner.Client (Separate-Verifier) | **15 files / 149L** | [Fail Run](https://github.com/classroomio/classroomio/actions/runs/42241986999) · [Compare](https://github.com/classroomio/classroomio/compare/4b3c8f706727...43df073f5f89) | `0.0` / `1.0` / `1.0` |
| 9 | `cloudflare-mcp-e6e933ba-5c51843b-b4a98a4688-gha` | `cloudflare/mcp`<br>Runner.Client (Separate-Verifier) | **10 files / 163L** | [Fail Run](https://github.com/cloudflare/mcp/actions/runs/47253430972) · [Compare](https://github.com/cloudflare/mcp/compare/e6e933ba16b8...5c51843ba3bd) | `0.0` / `1.0` / `1.0` |
| 10 | `community-shaders-skyrim-community-shaders-9d6e14d1-0232a2ac-092e9bf1f5-gha` | `community-shaders/skyrim-community-shaders`<br>Runner.Client (Separate-Verifier) | **25 files / 1888L** | [Fail Run](https://github.com/community-shaders/skyrim-community-shaders/actions/runs/43586762831) · [Compare](https://github.com/community-shaders/skyrim-community-shaders/compare/9d6e14d12e53...0232a2ace634) | `0.0` / `1.0` / `1.0` |
| 11 | `community-shaders-skyrim-community-shaders-c52f0035-96f32d4f-09232aa3e9-gha` | `community-shaders/skyrim-community-shaders`<br>Runner.Client (Separate-Verifier) | **26 files / 1890L** | [Fail Run](https://github.com/community-shaders/skyrim-community-shaders/actions/runs/43558060014) · [Compare](https://github.com/community-shaders/skyrim-community-shaders/compare/c52f00356df4...96f32d4f507a) | `0.0` / `1.0` / `1.0` |
| 12 | `crbnos-carbon-b380b699-040029de-3574887e60-gha` | `crbnos/carbon`<br>Runner.Client (Separate-Verifier) + 2 Jobs | **24 files / 352L** | [Fail Run](https://github.com/crbnos/carbon/actions/runs/41159241249) · [Compare](https://github.com/crbnos/carbon/compare/b380b6990094...040029de2983) | `0.0` / `1.0` / `1.0` |
| 13 | `crbnos-carbon-fd3670b1-58380a80-7057bdb9ba-gha` | `crbnos/carbon`<br>Runner.Client (Separate-Verifier) + 2 Jobs | **33 files / 232L** | [Fail Run](https://github.com/crbnos/carbon/actions/runs/42072573598) · [Compare](https://github.com/crbnos/carbon/compare/fd3670b11223...58380a8078d3) | `0.0` / `1.0` / `1.0` |
| 14 | `cuga-project-cuga-agent-3e539e23-ef0a2c22-9b70052991-gha` | `cuga-project/cuga-agent`<br>Runner.Client (Separate-Verifier) + 2 Jobs | **17 files / 723L** | [Fail Run](https://github.com/cuga-project/cuga-agent/actions/runs/40748011125) · [Compare](https://github.com/cuga-project/cuga-agent/compare/3e539e236106...ef0a2c22e592) | `0.0` / `1.0` / `1.0` |
| 15 | `dagucloud-dagu-f8a2a321-6889691b-7baa21d933-gha` | `dagucloud/dagu`<br>Runner.Client (Separate-Verifier) | **14 files / 484L** | [Fail Run](https://github.com/dagucloud/dagu/actions/runs/47782151703) · [Compare](https://github.com/dagucloud/dagu/compare/f8a2a32103e0...6889691be629) | `0.0` / `1.0` / `1.0` |
| 16 | `damongolding-immich-kiosk-6ce98c56-49f64650-8ac1e498e5-gha` | `damongolding/immich-kiosk`<br>Runner.Client (Separate-Verifier) | **3 commits / 7 files / 148L** | [Fail Run](https://github.com/damongolding/immich-kiosk/actions/runs/47345644468) · [Compare](https://github.com/damongolding/immich-kiosk/compare/6ce98c560eb4...49f646503458) | `0.0` / `1.0` / `1.0` |
| 17 | `dingminhua-dsh-connect-workbuddy-566ad430-96ff34eb-4829a25fe2-gha` | `dingminhua/dsh-connect-workbuddy`<br>Runner.Client (Separate-Verifier) + 2 Jobs | **9 files / 143L** | [Fail Run](https://github.com/dingminhua/dsh-connect-workbuddy/actions/runs/39780005201) · [Compare](https://github.com/dingminhua/dsh-connect-workbuddy/compare/566ad430ca12...96ff34eb9046) | `0.0` / `1.0` / `1.0` |
| 18 | `dominikwilkowski-cfonts-99e6960f-87761408-4afba60c9b-gha` | `dominikwilkowski/cfonts`<br>Runner.Client (Separate-Verifier) + 2 Jobs | **5 commits / 7 files / 135L**（`streak=2`） | [Fail Run](https://github.com/dominikwilkowski/cfonts/actions/runs/47393181348) · [Compare](https://github.com/dominikwilkowski/cfonts/compare/99e6960fe398...877614086419) | `0.0` / `1.0` / `1.0` |
| 19 | `doobidoo-mcp-memory-service-0f56df3e-2e0885a4-45e349ecdc-gha` | `doobidoo/mcp-memory-service`<br>Runner.Client (Separate-Verifier) | **3 commits / 11 files / 262L**（`streak=2`） | [Fail Run](https://github.com/doobidoo/mcp-memory-service/actions/runs/46347915657) · [Compare](https://github.com/doobidoo/mcp-memory-service/compare/0f56df3ece43...2e0885a4b85f) | `0.0` / `1.0` / `1.0` |
| 20 | `elaine-lynn-gentv-7304fd75-3b5ce516-a53f59ec18-gha` | `Elaine-Lynn/GenTV`<br>Runner.Client (Separate-Verifier) | **2 commits / 26 files / 323L**（`streak=2`） | [Fail Run](https://github.com/Elaine-Lynn/GenTV/actions/runs/46806156897) · [Compare](https://github.com/Elaine-Lynn/GenTV/compare/7304fd75997c...3b5ce51648ea) | `0.0` / `1.0` / `1.0` |
| 21 | `faker-js-faker-6f4b9b18-f9afdb20-031d8a5f28-gha` | `faker-js/faker`<br>Runner.Client (Separate-Verifier) + 3 Jobs | **11 files / 282L** | [Fail Run](https://github.com/faker-js/faker/actions/runs/40779408837) · [Compare](https://github.com/faker-js/faker/compare/6f4b9b181b6b...f9afdb208ebd) | `0.0` / `1.0` / `1.0` |
| 22 | `fei-craft-ds-bot-9c0ffe0d-a9383aad-f5c9fc675e-gha` | `Fei-Craft/DS-Bot`<br>Runner.Client (Separate-Verifier) + 2 Jobs | **8 files / 218L** | [Fail Run](https://github.com/Fei-Craft/DS-Bot/actions/runs/47607028195) · [Compare](https://github.com/Fei-Craft/DS-Bot/compare/9c0ffe0dc87d...a9383aada685) | `0.0` / `1.0` / `1.0` |
| 23 | `flant-shell-operator-d94d7959-998ca8e4-21cb974205-gha` | `flant/shell-operator`<br>Runner.Client (Separate-Verifier) | **10 files / 187L** | [Fail Run](https://github.com/flant/shell-operator/actions/runs/47860289554) · [Compare](https://github.com/flant/shell-operator/compare/d94d795915c0...998ca8e4b374) | `0.0` / `1.0` / `1.0` |
| 24 | `flock-php-flock-e2ccba20-507faded-03facee5b4-gha` | `flock-php/flock`<br>Runner.Client (Separate-Verifier) | **2 commits / 7 files / 159L**（`streak=2`） | [Fail Run](https://github.com/flock-php/flock/actions/runs/45504034351) · [Compare](https://github.com/flock-php/flock/compare/e2ccba20c096...507faded2b96) | `0.0` / `1.0` / `1.0` |
| 25 | `fossasia-veditor-2df0c24d-c806fbf7-0853f6cb5b-gha` | `fossasia/veditor`<br>Runner.Client (Separate-Verifier) | **3 commits / 7 files / 72L**（`streak=3`） | [Fail Run](https://github.com/fossasia/veditor/actions/runs/39314781586) · [Compare](https://github.com/fossasia/veditor/compare/2df0c24d65da...c806fbf7aad7) | `0.0` / `1.0` / `1.0` |
| 26 | `fossasia-veditor-c3742064-48ba8959-b65337e1bc-gha` | `fossasia/veditor`<br>Runner.Client (Separate-Verifier) | **6 commits / 23 files / 421L**（`streak=2`） | [Fail Run](https://github.com/fossasia/veditor/actions/runs/43866752164) · [Compare](https://github.com/fossasia/veditor/compare/c37420646fcc...48ba89598816) | `0.0` / `1.0` / `1.0` |
| 27 | `get-concord-ai-concord-mcp-944d422a-01f37f51-879164c7cc-gha` | `Get-Concord-AI/concord-mcp`<br>Runner.Client (Separate-Verifier) | **12 files / 473L** | [Fail Run](https://github.com/Get-Concord-AI/concord-mcp/actions/runs/39488626024) · [Compare](https://github.com/Get-Concord-AI/concord-mcp/compare/944d422ad1b7...01f37f51da4f) | `0.0` / `1.0` / `1.0` |
| 28 | `gnolang-gno-ae92badc-5f478585-392c4213d5-gha` | `gnolang/gno`<br>Runner.Client (Separate-Verifier) | **12 files / 50L** | [Fail Run](https://github.com/gnolang/gno/actions/runs/44673356472) · [Compare](https://github.com/gnolang/gno/compare/ae92badc96c8...5f478585d0f9) | `0.0` / `1.0` / `1.0` |
| 29 | `go-gorm-gorm-a40a670a-ce74a586-6b37cd55fb-gha` | `go-gorm/gorm`<br>Runner.Client (Separate-Verifier) | **5 files / 100L** | [Fail Run](https://github.com/go-gorm/gorm/actions/runs/42789583524) · [Compare](https://github.com/go-gorm/gorm/compare/a40a670a7835...ce74a586190f) | `0.0` / `1.0` / `1.0` |
| 30 | `graphile-crystal-2fb81e11-1f4f6efe-61831d3825-gha` | `graphile/crystal`<br>Runner.Client (Separate-Verifier) + 4 Jobs | **8 files / 1256L** | [Fail Run](https://github.com/graphile/crystal/actions/runs/40502503525) · [Compare](https://github.com/graphile/crystal/compare/2fb81e11d3b8...1f4f6efe28df) | `0.0` / `1.0` / `1.0` |
| 31 | `graphistry-pygraphistry-01f8b0ff-70d90a8d-361b9b04b0-gha` | `graphistry/pygraphistry`<br>Runner.Client (Separate-Verifier) + 4 Jobs | **10 files / 546L** | [Fail Run](https://github.com/graphistry/pygraphistry/actions/runs/48549194867) · [Compare](https://github.com/graphistry/pygraphistry/compare/01f8b0ffe700...70d90a8de70c) | `0.0` / `1.0` / `1.0` |
| 32 | `gravitl-netmaker-221fb5dc-b18c1be4-3370fec48e-gha` | `gravitl/netmaker`<br>Runner.Client (Separate-Verifier) + 3 Jobs | **3 files / 35L** | [Fail Run](https://github.com/gravitl/netmaker/actions/runs/38750863677) · [Compare](https://github.com/gravitl/netmaker/compare/221fb5dc2cbb...b18c1be4f1bf) | `0.0` / `1.0` / `1.0` |
| 33 | `gravitl-netmaker-c68064e7-54697ba8-cc5eb04ca2-gha` | `gravitl/netmaker`<br>Runner.Client (Separate-Verifier) + 3 Jobs | **9 files / 259L** | [Fail Run](https://github.com/gravitl/netmaker/actions/runs/37571721634) · [Compare](https://github.com/gravitl/netmaker/compare/c68064e7407e...54697ba89a9a) | `0.0` / `1.0` / `1.0` |
| 34 | `hail-is-hail-faefc313-65b256fc-73c52bc909-gha` | `hail-is/hail`<br>Runner.Client (Separate-Verifier) | **8 commits / 11 files / 162L**（`streak=2`） | [Fail Run](https://github.com/hail-is/hail/actions/runs/49322591758) · [Compare](https://github.com/hail-is/hail/compare/faefc313d524...65b256fc6098) | `0.0` / `1.0` / `1.0` |
| 35 | `haivision-srt-dacf3845-c25a91f5-35e3033a06-gha` | `Haivision/srt`<br>Runner.Client (Separate-Verifier) | **7 files / 44L** | [Fail Run](https://github.com/Haivision/srt/actions/runs/47329549789) · [Compare](https://github.com/Haivision/srt/compare/dacf384556cc...c25a91f565da) | `0.0` / `1.0` / `1.0` |
| 36 | `halo-dev-halo-eabd7bbf-a168a6ca-29ed6149d2-gha` | `halo-dev/halo`<br>Runner.Client (Separate-Verifier) + 2 Jobs | **7 commits / 24 files / 470L**（`streak=6`） | [Fail Run](https://github.com/halo-dev/halo/actions/runs/42498129512) · [Compare](https://github.com/halo-dev/halo/compare/eabd7bbfcdea...a168a6ca2fd8) | `0.0` / `1.0` / `1.0` |
| 37 | `hyperglass-community-hyperglass-d0d65722-a744cf4d-25f4b4b7e8-gha` | `hyperglass-community/hyperglass`<br>Runner.Client (Separate-Verifier) | **2 files / 177L**（`streak=7`） | [Fail Run](https://github.com/hyperglass-community/hyperglass/actions/runs/46370557327) · [Compare](https://github.com/hyperglass-community/hyperglass/compare/d0d65722edba...a744cf4dcef7) | `0.0` / `1.0` / `1.0` |
| 38 | `kividbio-kividb-57787119-9773d214-a60991fcc9-gha` | `kividbio/kividb`<br>Runner.Client (Separate-Verifier) + **2 Workflows / 9 Jobs** | **16 files / 394L** | [Fail Run](https://github.com/kividbio/kividb/actions/runs/46237867107) · [Compare](https://github.com/kividbio/kividb/compare/57787119e4ab...9773d214a8b6) | `0.0` / `1.0` / `1.0` |
| 39 | `langbot-app-langbot-2e44d882-461a5316-825a37fe72-gha` | `langbot-app/LangBot`<br>Runner.Client (Separate-Verifier) + **2 Workflows / 4 Jobs** | **18 files / 319L** | [Fail Run](https://github.com/langbot-app/LangBot/actions/runs/35894045954) · [Compare](https://github.com/langbot-app/LangBot/compare/2e44d8827713...461a5316a0f4) | `0.0` / `1.0` / `1.0` |
| 40 | `langbot-app-langbot-467a7215-1df36a3b-5c951fd7c1-gha` | `langbot-app/LangBot`<br>Runner.Client (Separate-Verifier) + 2 Jobs | **42 files / 444L** | [Fail Run](https://github.com/langbot-app/LangBot/actions/runs/41823088319) · [Compare](https://github.com/langbot-app/LangBot/compare/467a7215ea48...1df36a3bfd99) | `0.0` / `1.0` / `1.0` |
| 41 | `langbot-app-langbot-489d94c5-d67d59ac-855020d2f6-gha` | `langbot-app/LangBot`<br>Runner.Client (Separate-Verifier) + 2 Jobs | **7 files / 243L** | [Fail Run](https://github.com/langbot-app/LangBot/actions/runs/46279404771) · [Compare](https://github.com/langbot-app/LangBot/compare/489d94c5c22b...d67d59ac8ef1) | `0.0` / `1.0` / `1.0` |
| 42 | `langbot-app-langbot-49e2db83-afc3480d-1200ea1536-gha` | `langbot-app/LangBot`<br>Runner.Client (Separate-Verifier) + 2 Jobs | **13 files / 547L** | [Fail Run](https://github.com/langbot-app/LangBot/actions/runs/38102468443) · [Compare](https://github.com/langbot-app/LangBot/compare/49e2db8331ce...afc3480d0c4d) | `0.0` / `1.0` / `1.0` |
| 43 | `langbot-app-langbot-6189b06d-ce3f10a3-a318fe8e7f-gha` | `langbot-app/LangBot`<br>Runner.Client (Separate-Verifier) | **28 files / 230L** | [Fail Run](https://github.com/langbot-app/LangBot/actions/runs/34561625346) · [Compare](https://github.com/langbot-app/LangBot/compare/6189b06dfc37...ce3f10a3eaa6) | `0.0` / `1.0` / `1.0` |
| 44 | `langbot-app-langbot-6981b664-a4f89cf2-5f1ca71dfc-gha` | `langbot-app/LangBot`<br>Runner.Client (Separate-Verifier) | **27 files / 454L** | [Fail Run](https://github.com/langbot-app/LangBot/actions/runs/36179396085) · [Compare](https://github.com/langbot-app/LangBot/compare/6981b6643fdc...a4f89cf28fe9) | `0.0` / `1.0` / `1.0` |
| 45 | `langbot-app-langbot-6a43b909-1ba1cc46-9046f7de2a-gha` | `langbot-app/LangBot`<br>Runner.Client (Separate-Verifier) + 3 Jobs | **44 files / 1053L** | [Fail Run](https://github.com/langbot-app/LangBot/actions/runs/48558231850) · [Compare](https://github.com/langbot-app/LangBot/compare/6a43b909eab1...1ba1cc46626d) | `0.0` / `1.0` / `1.0` |
| 46 | `langbot-app-langbot-b264d46d-e77acfa3-bc724a2b7c-gha` | `langbot-app/LangBot`<br>Runner.Client (Separate-Verifier) + 2 Jobs | **25 files / 777L** | [Fail Run](https://github.com/langbot-app/LangBot/actions/runs/35237999331) · [Compare](https://github.com/langbot-app/LangBot/compare/b264d46d77e1...e77acfa3abd0) | `0.0` / `1.0` / `1.0` |
| 47 | `langbot-app-langbot-f3169586-6283d213-19ac901165-gha` | `langbot-app/LangBot`<br>Runner.Client (Separate-Verifier) + **2 Workflows / 4 Jobs** | **5 files / 360L** | [Fail Run](https://github.com/langbot-app/LangBot/actions/runs/36095817799) · [Compare](https://github.com/langbot-app/LangBot/compare/f31695861974...6283d21311c2) | `0.0` / `1.0` / `1.0` |
| 48 | `lazyagi-lazymind-65abcf12-d7a3ded0-634c28bea9-gha` | `LazyAGI/LazyMind`<br>Runner.Client (Separate-Verifier) + 3 Jobs | **21 files / 619L** | [Fail Run](https://github.com/LazyAGI/LazyMind/actions/runs/35577737896) · [Compare](https://github.com/LazyAGI/LazyMind/compare/65abcf120265...d7a3ded06cb7) | `0.0` / `1.0` / `1.0` |
| 49 | `longbridge-gpui-kit-15e69d58-bce64391-33459779f2-gha` | `longbridge/gpui-kit`<br>Runner.Client (Separate-Verifier) + 2 Jobs | **13 files / 612L** | [Fail Run](https://github.com/longbridge/gpui-kit/actions/runs/35422505372) · [Compare](https://github.com/longbridge/gpui-kit/compare/15e69d58ce2a...bce64391c1ec) | `0.0` / `1.0` / `1.0` |
| 50 | `longbridge-gpui-kit-ea7d8401-7a9b0f99-381683b556-gha` | `longbridge/gpui-kit`<br>Runner.Client (Separate-Verifier) + 2 Jobs | **8 files / 98L** | [Fail Run](https://github.com/longbridge/gpui-kit/actions/runs/35356447176) · [Compare](https://github.com/longbridge/gpui-kit/compare/ea7d84017808...7a9b0f996b36) | `0.0` / `1.0` / `1.0` |
| 51 | `marker-inc-korea-autorag-e0546ba0-6a94b80e-77ef2a232a-gha` | `Marker-Inc-Korea/AutoRAG`<br>Runner.Client (Separate-Verifier) | **9 files / 743L** | [Fail Run](https://github.com/Marker-Inc-Korea/AutoRAG/actions/runs/45943387814) · [Compare](https://github.com/Marker-Inc-Korea/AutoRAG/compare/e0546ba018de...6a94b80ee39d) | `0.0` / `1.0` / `1.0` |
| 52 | `mhsanaei-3x-ui-da5d923c-d24945e6-acde7d19f6-gha` | `MHSanaei/3x-ui`<br>Runner.Client (Separate-Verifier) + 2 Jobs | **7 files / 191L** | [Fail Run](https://github.com/MHSanaei/3x-ui/actions/runs/47485289886) · [Compare](https://github.com/MHSanaei/3x-ui/compare/da5d923cf17b...d24945e639f4) | `0.0` / `1.0` / `1.0` |
| 53 | `microsoft-markitdown-17e3f026-1bd990f7-b6c18748e2-gha` | `microsoft/markitdown`<br>Runner.Client (Separate-Verifier) | **7 files / 409L**（`streak=8`） | [Fail Run](https://github.com/microsoft/markitdown/actions/runs/46780167054) · [Compare](https://github.com/microsoft/markitdown/compare/17e3f0262d60...1bd990f73535) | `0.0` / `1.0` / `1.0` |
| 54 | `mingzi206-gh-gembridge-3d8fc41b-b9a537d4-b9a6052802-gha` | `mingzi206-gh/GemBridge`<br>Runner.Client (Separate-Verifier) | **17 files / 802L** | [Fail Run](https://github.com/mingzi206-gh/GemBridge/actions/runs/48469430856) · [Compare](https://github.com/mingzi206-gh/GemBridge/compare/3d8fc41ba5f7...b9a537d47a5a) | `0.0` / `1.0` / `1.0` |
| 55 | `modelengine-group-nexent-8b81661a-61c392d7-e959f4430c-gha` | `ModelEngine-Group/nexent`<br>Runner.Client (Separate-Verifier) + **2 Workflows / 2 Jobs** | **8 files / 265L** | [Fail Run](https://github.com/ModelEngine-Group/nexent/actions/runs/48027583922) · [Compare](https://github.com/ModelEngine-Group/nexent/compare/8b81661a0d84...61c392d794d9) | `0.0` / `1.0` / `1.0` |
| 56 | `moggieuk-happy-hare-e5870a77-b9406fd9-81a76ea2e8-gha` | `moggieuk/Happy-Hare`<br>Runner.Client (Separate-Verifier) + 2 Jobs | **23 files / 333L** | [Fail Run](https://github.com/moggieuk/Happy-Hare/actions/runs/43504482181) · [Compare](https://github.com/moggieuk/Happy-Hare/compare/e5870a77f6f4...b9406fd930fe) | `0.0` / `1.0` / `1.0` |
| 57 | `montferret-ferret-55e1a47a-6ebae083-56a97f0c76-gha` | `MontFerret/ferret`<br>Runner.Client (Separate-Verifier) | **28 files / 283L** | [Fail Run](https://github.com/MontFerret/ferret/actions/runs/34665946289) · [Compare](https://github.com/MontFerret/ferret/compare/55e1a47ae131...6ebae08341c9) | `0.0` / `1.0` / `1.0` |
| 58 | `nats-io-nats-server-03ec3e85-f8659e9d-eedc52772b-gha` | `nats-io/nats-server`<br>Runner.Client (Separate-Verifier) + 5 Jobs | **11 files / 322L** | [Fail Run](https://github.com/nats-io/nats-server/actions/runs/48202486950) · [Compare](https://github.com/nats-io/nats-server/compare/03ec3e855c43...f8659e9db94a) | `0.0` / `1.0` / `1.0` |
| 59 | `ng-packagr-ng-packagr-427920ab-72de2f3b-dc0c3efb49-gha` | `ng-packagr/ng-packagr`<br>Runner.Client (Separate-Verifier) | **12 files / 164L**（`streak=2`） | [Fail Run](https://github.com/ng-packagr/ng-packagr/actions/runs/37051626918) · [Compare](https://github.com/ng-packagr/ng-packagr/compare/427920aba75d...72de2f3b72a2) | `0.0` / `1.0` / `1.0` |
| 60 | `nteract-semiotic-b9c261ce-2fce1663-7daf0a7ffd-gha` | `nteract/semiotic`<br>Runner.Client (Separate-Verifier) + 2 Jobs | **30 files / 363L** | [Fail Run](https://github.com/nteract/semiotic/actions/runs/34812114623) · [Compare](https://github.com/nteract/semiotic/compare/b9c261ce27ec...2fce16639962) | `0.0` / `1.0` / `1.0` |
| 61 | `nvidia-nemo-labs-oo-agents-99650089-e7ed62e2-df37af6cd5-gha` | `NVIDIA-NeMo/labs-OO-Agents`<br>Runner.Client (Separate-Verifier) + 2 Jobs | **21 files / 921L** | [Fail Run](https://github.com/NVIDIA-NeMo/labs-OO-Agents/actions/runs/38457386347) · [Compare](https://github.com/NVIDIA-NeMo/labs-OO-Agents/compare/99650089d30e...e7ed62e2af62) | `0.0` / `1.0` / `1.0` |
| 62 | `nvidia-nemo-labs-oo-agents-a7a616fc-c2ced3e8-54c9ba027f-gha` | `NVIDIA-NeMo/labs-OO-Agents`<br>Runner.Client (Separate-Verifier) + 2 Jobs | **6 files / 46L** | [Fail Run](https://github.com/NVIDIA-NeMo/labs-OO-Agents/actions/runs/40705229734) · [Compare](https://github.com/NVIDIA-NeMo/labs-OO-Agents/compare/a7a616fc5459...c2ced3e8aa12) | `0.0` / `1.0` / `1.0` |
| 63 | `open-inspect-background-agents-66d1bff4-c61eeda6-2da9bbecd7-gha` | `open-inspect/background-agents`<br>Runner.Client (Separate-Verifier) | **25 files / 160L** | [Fail Run](https://github.com/open-inspect/background-agents/actions/runs/46706285735) · [Compare](https://github.com/open-inspect/background-agents/compare/66d1bff4d560...c61eeda6a7d0) | `0.0` / `1.0` / `1.0` |
| 64 | `open-telemetry-opentelemetry-go-119ac161-0d3ce8ee-5273fbee8d-gha` | `open-telemetry/opentelemetry-go`<br>Runner.Client (Separate-Verifier) + 2 Jobs | **30 files / 1031L** | [Fail Run](https://github.com/open-telemetry/opentelemetry-go/actions/runs/35730730603) · [Compare](https://github.com/open-telemetry/opentelemetry-go/compare/119ac1612100...0d3ce8ee845b) | `0.0` / `1.0` / `1.0` |
| 65 | `openbkn-ai-bkn-foundry-7d16121d-32afd122-9382a6e6f1-gha` | `openbkn-ai/bkn-foundry`<br>Runner.Client (Separate-Verifier) | **17 files / 271L** | [Fail Run](https://github.com/openbkn-ai/bkn-foundry/actions/runs/35760926028) · [Compare](https://github.com/openbkn-ai/bkn-foundry/compare/7d16121dae64...32afd122d19a) | `0.0` / `1.0` / `1.0` |
| 66 | `openfrontio-openfrontio-156cb083-17a46b1b-6ca0ed2d89-gha` | `openfrontio/OpenFrontIO`<br>Runner.Client (Separate-Verifier) + 4 Jobs | **3 commits / 8 files / 127L**（`streak=2`） | [Fail Run](https://github.com/openfrontio/OpenFrontIO/actions/runs/35391469532) · [Compare](https://github.com/openfrontio/OpenFrontIO/compare/156cb083c20a...17a46b1b97fb) | `0.0` / `1.0` / `1.0` |
| 67 | `openfrontio-openfrontio-2135e26a-4f9d37ff-5b6661f2b9-gha` | `openfrontio/OpenFrontIO`<br>Runner.Client (Separate-Verifier) | **7 files / 97L** | [Fail Run](https://github.com/openfrontio/OpenFrontIO/actions/runs/35416209591) · [Compare](https://github.com/openfrontio/OpenFrontIO/compare/2135e26ae6fc...4f9d37ffecbd) | `0.0` / `1.0` / `1.0` |
| 68 | `opentofu-opentofu-088ccd28-8e309ee7-0568d12013-gha` | `opentofu/opentofu`<br>Runner.Client (Separate-Verifier) | **6 commits / 7 files / 197L** | [Fail Run](https://github.com/opentofu/opentofu/actions/runs/35895999134) · [Compare](https://github.com/opentofu/opentofu/compare/088ccd28d5eb...8e309ee757e6) | `0.0` / `1.0` / `1.0` |
| 69 | `opentofu-opentofu-d54ac27b-b1ee70bf-62bdbbfb04-gha` | `opentofu/opentofu`<br>Runner.Client (Separate-Verifier) | **4 files / 115L** | [Fail Run](https://github.com/opentofu/opentofu/actions/runs/40941253743) · [Compare](https://github.com/opentofu/opentofu/compare/d54ac27b2f72...b1ee70bfff18) | `0.0` / `1.0` / `1.0` |
| 70 | `prefecthq-fastmcp-88699377-e59eff38-c088277db6-gha` | `PrefectHQ/fastmcp`<br>Runner.Client (Separate-Verifier) + 3 Jobs | **7 files / 345L** | [Fail Run](https://github.com/PrefectHQ/fastmcp/actions/runs/37411436217) · [Compare](https://github.com/PrefectHQ/fastmcp/compare/88699377c440...e59eff383987) | `0.0` / `1.0` / `1.0` |
| 71 | `pydantic-monty-cabd50c2-1c570305-2094c43a7e-gha` | `pydantic/monty`<br>Runner.Client (Separate-Verifier) + 2 Jobs | **6 commits / 17 files / 121L**（`streak=6`） | [Fail Run](https://github.com/pydantic/monty/actions/runs/45175644096) · [Compare](https://github.com/pydantic/monty/compare/cabd50c268e0...1c5703053726) | `0.0` / `1.0` / `1.0` |
| 72 | `pydantic-monty-cf8c2906-35c85599-9408105a19-gha` | `pydantic/monty`<br>Runner.Client (Separate-Verifier) + 8 Jobs | **3 commits / 29 files / 274L**（`streak=3`） | [Fail Run](https://github.com/pydantic/monty/actions/runs/41882511058) · [Compare](https://github.com/pydantic/monty/compare/cf8c29060958...35c8559964b2) | `0.0` / `1.0` / `1.0` |
| 73 | `pydantic-monty-e27653de-f6dca442-8c9cba9f28-gha` | `pydantic/monty`<br>Runner.Client (Separate-Verifier) + 2 Jobs | **2 commits / 7 files / 82L**（`streak=2`） | [Fail Run](https://github.com/pydantic/monty/actions/runs/37377575219) · [Compare](https://github.com/pydantic/monty/compare/e27653de57c9...f6dca442ca16) | `0.0` / `1.0` / `1.0` |
| 74 | `qdrant-qdrant-1cce9ff1-a7ae0d8f-6722299228-gha` | `qdrant/qdrant`<br>Runner.Client (Separate-Verifier) + 2 Jobs | **5 files / 679L** | [Fail Run](https://github.com/qdrant/qdrant/actions/runs/35713828598) · [Compare](https://github.com/qdrant/qdrant/compare/1cce9ff19767...a7ae0d8f64c0) | `0.0` / `1.0` / `1.0` |
| 75 | `qdrant-qdrant-43c68cf8-6e150cf3-f3d2c7267d-gha` | `qdrant/qdrant`<br>Runner.Client (Separate-Verifier) + 3 Jobs | **7 files / 123L** | [Fail Run](https://github.com/qdrant/qdrant/actions/runs/46041625530) · [Compare](https://github.com/qdrant/qdrant/compare/43c68cf80888...6e150cf35a9d) | `0.0` / `1.0` / `1.0` |
| 76 | `quemsah-awesome-claude-plugins-2efe10bf-f8e2b6ef-4b38cf03c9-gha` | `quemsah/awesome-claude-plugins`<br>Runner.Client (Separate-Verifier) + 2 Jobs | **3 commits / 15 files / 576L**（`streak=3`） | [Fail Run](https://github.com/quemsah/awesome-claude-plugins/actions/runs/41589733464) · [Compare](https://github.com/quemsah/awesome-claude-plugins/compare/2efe10bf36a3...f8e2b6efea9e) | `0.0` / `1.0` / `1.0` |
| 77 | `quickwit-oss-tantivy-b24af9e5-8567fd30-a5258175fe-gha` | `quickwit-oss/tantivy`<br>Runner.Client (Separate-Verifier) | **9 files / 114L** | [Fail Run](https://github.com/quickwit-oss/tantivy/actions/runs/34349876727) · [Compare](https://github.com/quickwit-oss/tantivy/compare/b24af9e5141a...8567fd30710a) | `0.0` / `1.0` / `1.0` |
| 78 | `railwayapp-cli-6821a6d7-d6306681-c5934c786d-gha` | `railwayapp/cli`<br>Runner.Client (Separate-Verifier) | **3 files / 103L** | [Fail Run](https://github.com/railwayapp/cli/actions/runs/46469518359) · [Compare](https://github.com/railwayapp/cli/compare/6821a6d735b2...d6306681e2bf) | `0.0` / `1.0` / `1.0` |
| 79 | `raphamorim-rio-36e07adf-f2fba58f-d3dacd1b73-gha` | `raphamorim/rio`<br>Runner.Client (Separate-Verifier) | **7 files / 496L** | [Fail Run](https://github.com/raphamorim/rio/actions/runs/43877508160) · [Compare](https://github.com/raphamorim/rio/compare/36e07adf99e7...f2fba58f01a9) | `0.0` / `1.0` / `1.0` |
| 80 | `raskrebs-sonar-7a1a378d-9bcf9757-d944ec8bf0-gha` | `raskrebs/sonar`<br>Runner.Client (Separate-Verifier) + 2 Jobs | **11 files / 167L** | [Fail Run](https://github.com/raskrebs/sonar/actions/runs/47801487622) · [Compare](https://github.com/raskrebs/sonar/compare/7a1a378d4004...9bcf97579948) | `0.0` / `1.0` / `1.0` |
| 81 | `redis-redis-a59e391b-deb0b34f-90f84352ba-gha` | `redis/redis`<br>Runner.Client (Separate-Verifier) | **5 files / 102L** | [Fail Run](https://github.com/redis/redis/actions/runs/40314745804) · [Compare](https://github.com/redis/redis/compare/a59e391b60ab...deb0b34fb2b9) | `0.0` / `1.0` / `1.0` |
| 82 | `rimsort-rimsort-4f00a96b-a24419d1-aa8af09b82-gha` | `RimSort/RimSort`<br>Runner.Client (Separate-Verifier) | **5 files / 123L** | [Fail Run](https://github.com/RimSort/RimSort/actions/runs/42990973181) · [Compare](https://github.com/RimSort/RimSort/compare/4f00a96b2dc2...a24419d15942) | `0.0` / `1.0` / `1.0` |
| 83 | `riverqueue-river-21f62407-21881d66-3147c51783-gha` | `riverqueue/river`<br>Runner.Client (Separate-Verifier) + **3 Workflows / 4 Jobs** | **7 files / 154L** | [Fail Run](https://github.com/riverqueue/river/actions/runs/37711749911) · [Compare](https://github.com/riverqueue/river/compare/21f62407b0e0...21881d66f1c3) | `0.0` / `1.0` / `1.0` |
| 84 | `riverqueue-river-59586cc2-7930c2d0-74e6749a8c-gha` | `riverqueue/river`<br>Runner.Client (Separate-Verifier) | **11 files / 427L** | [Fail Run](https://github.com/riverqueue/river/actions/runs/38895624694) · [Compare](https://github.com/riverqueue/river/compare/59586cc28e51...7930c2d08526) | `0.0` / `1.0` / `1.0` |
| 85 | `seaql-sea-orm-aa9067e4-258375d2-e4e7066a46-gha` | `SeaQL/sea-orm`<br>Runner.Client (Separate-Verifier) + 3 Jobs | **16 files / 307L**（`streak=2`） | [Fail Run](https://github.com/SeaQL/sea-orm/actions/runs/36547414922) · [Compare](https://github.com/SeaQL/sea-orm/compare/aa9067e45f1b...258375d2c720) | `0.0` / `1.0` / `1.0` |
| 86 | `seaql-sea-orm-c0b55455-96cfd0b6-9dcd308fe9-gha` | `seaql/sea-orm`<br>Runner.Client (Separate-Verifier) + 3 Jobs | **3 files / 22L** | [Fail Run](https://github.com/SeaQL/sea-orm/actions/runs/43740856223) · [Compare](https://github.com/seaql/sea-orm/compare/c0b55455e652...96cfd0b6438a) | `0.0` / `1.0` / `1.0` |
| 87 | `shelf-nu-shelf.nu-d0aa0302-6486e685-8d544eaf59-gha` | `Shelf-nu/shelf.nu`<br>Runner.Client (Separate-Verifier) | **3 commits / 14 files / 223L**（`streak=2`） | [Fail Run](https://github.com/Shelf-nu/shelf.nu/actions/runs/48850415134) · [Compare](https://github.com/Shelf-nu/shelf.nu/compare/d0aa03027034...6486e685b71f) | `0.0` / `1.0` / `1.0` |
| 88 | `shudesu-line-harness-oss-3a50ff42-92046fd1-b5e5ebe824-gha` | `Shudesu/line-harness-oss`<br>Runner.Client (Separate-Verifier) | **12 files / 170L** | [Fail Run](https://github.com/Shudesu/line-harness-oss/actions/runs/46608727595) · [Compare](https://github.com/Shudesu/line-harness-oss/compare/3a50ff4202e5...92046fd1d7a3) | `0.0` / `1.0` / `1.0` |
| 89 | `spack-spack-a3a67c26-5a003d57-c54de4f2bd-gha` | `spack/spack`<br>Runner.Client (Separate-Verifier) + 2 Jobs | **9 files / 668L** | [Fail Run](https://github.com/spack/spack/actions/runs/38279093116) · [Compare](https://github.com/spack/spack/compare/a3a67c268c64...5a003d579cec) | `0.0` / `1.0` / `1.0` |
| 90 | `tecnagamer-beamng.earth-f42f395b-35c7368b-390fa6e716-gha` | `TecnaGamer/BeamNG.Earth`<br>Runner.Client (Separate-Verifier) | **41 files / 613L** | [Fail Run](https://github.com/TecnaGamer/BeamNG.Earth/actions/runs/48744797492) · [Compare](https://github.com/TecnaGamer/BeamNG.Earth/compare/f42f395ba99a...35c7368bcb0a) | `0.0` / `1.0` / `1.0` |
| 91 | `tencentcloud-cubesandbox-fa21ae21-ff813eef-10ea937fa1-gha` | `TencentCloud/CubeSandbox`<br>Runner.Client (Separate-Verifier) + **4 Workflows / 4 Jobs** | **13 files / 103L** | [Fail Run](https://github.com/TencentCloud/CubeSandbox/actions/runs/43697272425) · [Compare](https://github.com/TencentCloud/CubeSandbox/compare/fa21ae21262f...ff813eef8a4f) | `0.0` / `1.0` / `1.0` |
| 92 | `tensorly-tensorly-288f1897-44a71dad-2657e6f815-gha` | `tensorly/tensorly`<br>Runner.Client (Separate-Verifier) | **2 commits / 7 files / 97L**（`streak=2`） | [Fail Run](https://github.com/tensorly/tensorly/actions/runs/47686187824) · [Compare](https://github.com/tensorly/tensorly/compare/288f18976d5b...44a71dad8933) | `0.0` / `1.0` / `1.0` |
| 93 | `tiann-hapi-cd6ed358-e58ff26d-99a0267587-gha` | `tiann/hapi`<br>Runner.Client (Separate-Verifier) | **13 files / 181L** | [Fail Run](https://github.com/tiann/hapi/actions/runs/46285783446) · [Compare](https://github.com/tiann/hapi/compare/cd6ed35843ed...e58ff26d70ef) | `0.0` / `1.0` / `1.0` |
| 94 | `truefoundry-trueforge-89b6c4e3-500859db-6f6dceed89-gha` | `truefoundry/trueforge`<br>Runner.Client (Separate-Verifier) + 3 Jobs | **3 commits / 14 files / 187L** | [Fail Run](https://github.com/truefoundry/trueforge/actions/runs/43231966974) · [Compare](https://github.com/truefoundry/trueforge/compare/89b6c4e3ca2e...500859db8704) | `0.0` / `1.0` / `1.0` |
| 95 | `uiua-lang-uiua-2cc8f585-fa6a2565-e51c1919f8-gha` | `uiua-lang/uiua`<br>Runner.Client (Separate-Verifier) | **5 files / 119L** | [Fail Run](https://github.com/uiua-lang/uiua/actions/runs/45730757171) · [Compare](https://github.com/uiua-lang/uiua/compare/2cc8f585e1c0...fa6a256509ec) | `0.0` / `1.0` / `1.0` |
| 96 | `verdaccio-verdaccio-785e58fb-0a7e99ce-549a4f625c-gha` | `verdaccio/verdaccio`<br>Runner.Client (Separate-Verifier) + 3 Jobs | **17 files / 405L** | [Fail Run](https://github.com/verdaccio/verdaccio/actions/runs/46825566958) · [Compare](https://github.com/verdaccio/verdaccio/compare/785e58fb12fc...0a7e99ce63f0) | `0.0` / `1.0` / `1.0` |
| 97 | `volcengine-openviking-2385b6f0-59f4a4ef-6755c8c631-gha` | `volcengine/OpenViking`<br>Runner.Client (Separate-Verifier) | **4 files / 66L** | [Fail Run](https://github.com/volcengine/OpenViking/actions/runs/47338174194) · [Compare](https://github.com/volcengine/OpenViking/compare/2385b6f0a737...59f4a4efd530) | `0.0` / `1.0` / `1.0` |
| 98 | `workhold-doca-4dc74cbd-85b54a7c-d090daa449-gha` | `workhold/doca`<br>Runner.Client (Separate-Verifier) | **16 files / 506L** | [Fail Run](https://github.com/workhold/doca/actions/runs/39931692390) · [Compare](https://github.com/workhold/doca/compare/4dc74cbda4e5...85b54a7c20e6) | `0.0` / `1.0` / `1.0` |
| 99 | `yuriplanet-vera20k-d9f72ebb-04bed0f8-2ab9607332-gha` | `YuriPlanet/vera20k`<br>Runner.Client (Separate-Verifier) + 2 Jobs | **10 files / 76L**（`streak=2`） | [Fail Run](https://github.com/YuriPlanet/vera20k/actions/runs/48530341729) · [Compare](https://github.com/YuriPlanet/vera20k/compare/d9f72ebba30a...04bed0f81db6) | `0.0` / `1.0` / `1.0` |
| 100 | `yyjeqhc-webcodex-77a44e6d-1a3141b6-885bffa3a7-gha` | `yyjeqhc/webcodex`<br>Runner.Client (Separate-Verifier) | **15 files / 274L** | [Fail Run](https://github.com/yyjeqhc/webcodex/actions/runs/35194958654) · [Compare](https://github.com/yyjeqhc/webcodex/compare/77a44e6ddc1e...1a3141b68208) | `0.0` / `1.0` / `1.0` |
| 101 | `yyjeqhc-webcodex-aa697a46-fbb83ca9-3803c49b58-gha` | `yyjeqhc/webcodex`<br>Runner.Client (Separate-Verifier) | **2 commits / 16 files / 257L**（`streak=2`） | [Fail Run](https://github.com/yyjeqhc/webcodex/actions/runs/35615995721) · [Compare](https://github.com/yyjeqhc/webcodex/compare/aa697a46f876...fbb83ca9610b) | `0.0` / `1.0` / `1.0` |
| 102 | `zellij-org-zellij-033e6bc7-cb27407e-53e88cf680-gha` | `zellij-org/zellij`<br>Runner.Client (Separate-Verifier) + 2 Jobs | **9 files / 63L** | [Fail Run](https://github.com/zellij-org/zellij/actions/runs/38236121662) · [Compare](https://github.com/zellij-org/zellij/compare/033e6bc783c3...cb27407e44a3) | `0.0` / `1.0` / `1.0` |
