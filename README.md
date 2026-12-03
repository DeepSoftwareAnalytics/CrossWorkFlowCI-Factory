# CrossWorkFlowCI-Factory

**CrossWorkFlowCI-Factory** is an automated mining, zero-invalid-task ("零错题") synthesis, and offline environment compilation framework for **high-difficulty, pure-Linux-container-reproducible GitHub Actions CI/CD repair benchmarks** built on **Harbor (`schema_version = "1.4"`)**.

This repository includes:
1. **End-to-End Collection & Synthesis Pipeline** (`*.py`, `scripts/`, `configs/`, `tests/`): Dual-tier acquisition combining multi-workflow Actions commit-pair mining (`Path A / B / C`) with a 6-gate PR backport & toolchain-bump constructor (`pr_backport_harvester.py`), offline multi-runtime Docker synthesis, 3-control Harbor admission (`nop=0, oracle=1, developer=1`), automatic campaign target stopping (`HARDCI_TARGET_ACCEPTED=100`), and a low-overhead DinD resource garbage collector (`harbor_resource_gc.py`).
2. **55 QA-Verified Harbor Tasks** ([`harbor_tasks/`](harbor_tasks)): Spanning **34** distinct open-source repositories across Python, Go, TypeScript/Node.js, Rust, and PHP, each verified under `network_mode = "no-network"`.
3. **Archived Legacy Collector** ([`old/`](old)): Previous repository snapshot preserved for reference.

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
├── README.md                        # Framework overview, quickstart & benchmark summary
├── requirements.txt                 # Minimal Python dependencies (PyYAML, Jinja2)
├── run.sh                           # Unified multi-worker Harbor pipeline supervisor
├── configs/
│   └── policy.json                  # Intake policy (Path-A strictness & >=20 effective lines)
├── scripts/
│   ├── start_harbor_pipeline.sh     # End-to-end collection & synthesis daemon launcher
│   ├── start_backport_only.sh       # Dedicated Tier-2 6-gate PR backport worker launcher
│   ├── start_image_only.sh          # Dedicated offline Docker image compiler launcher
│   ├── start_eval_only.sh           # Dedicated 3-control Harbor evaluation worker launcher
│   ├── start_scan_sem.sh            # Dedicated multi-hop causal semantic review launcher
│   ├── start_resource_gc.sh         # Low-CPU/IO container & BuildKit garbage collector daemon
│   ├── build_harbor_images.py       # Rebuilds `hardci-env:<hash>` base images from task recipes
│   └── verify_harbor_tasks.sh       # Runs mandatory Harbor `nop=0` & `oracle=1` verification
├── Core Pipeline Modules (*.py)
│   ├── scan_workflow_runs.py        # GitHub Actions history scanner with core quota guard
│   ├── index_history.py             # Path-A / Streak / Cross-workflow seesaw pair indexer
│   ├── harvest.py                   # Log diagnostic extractor & flake/triviality filter
│   ├── pr_backport_harvester.py     # Tier-2 6-gate PR test-backport & bump-shock constructor
│   ├── harbor_intake.py             # Queue router & `HARDCI_TARGET_ACCEPTED` auto-stop guard
│   ├── harbor_semantic_queue.py     # Citation-verified multi-hop causal difficulty reviewer
│   ├── workflow_scope.py            # Multi-workflow & transitive sibling-job scope compiler
│   ├── workflow_plan.py             # GitHub Actions matrix/step-to-offline-Linux planner
│   ├── workflow_environment.py      # `@sha256:` pinned multi-toolchain Dockerfile synthesizer
│   ├── harbor_image_queue.py        # Bounded Docker image builder & offline preflight runner
│   ├── harbor_matrix_images.py      # Zero-spoiler Harbor 1.4 packager & protected-zone builder
│   ├── harbor_admission.py          # 3-control (`nop`/`oracle`/`developer`) diagnostic gate
│   ├── harbor_eval_queue.py         # Parallel Harbor trial scheduler & image archiver
│   └── harbor_resource_gc.py        # Adaptive container, temp-dir & BuildKit cache GC daemon
├── templates/harbor/                # Jinja2 zero-spoiler Harbor instruction templates
├── tests/                           # 97 unit tests covering gates, compilers, queues & GC
├── harbor_tasks/                    # 55 QA-verified pure-Linux offline Harbor 1.4 tasks
├── docs/
│   ├── MINING_CRITERIA.md           # Dual-tier acquisition & 6 anti-invalid-task gates
│   ├── HARBOR_PACKAGING_AND_EVAL.md # Multi-workflow compiler, anti-cheat & 3-control spec
│   └── BENCHMARK_CATALOG.md         # Full catalog of all 55 accepted Harbor tasks
└── old/                             # Archived previous version of CrossWorkFlowCI-Factory
```

---

## Quickstart

### 1. Setup & Unit Tests

Requires Linux, Bash, Docker, Git, Python 3.10+, authenticated `gh` CLI, and `harbor` CLI.

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

# Run the full 97-test unit test suite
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
python3 scripts/build_harbor_images.py <task-slug>

# Verify nop == 0.0 and oracle == 1.0 under Harbor (`network_mode = "no-network"`)
bash scripts/verify_harbor_tasks.sh <task-slug>
```

---

## Benchmark Tasks Overview (55 Tasks Across 34 Repositories)

- **Tier-2 Regression Test / Gate Backport (`pr_test_gate_backport`)**: `47` tasks
- **Tier-1 Multi-Workflow PR Commit-Pairs (`path_a_pr`)**: `0` tasks
- **Tier-2 Toolchain / Strictness Bump (`pr_toolchain_bump`)**: `2` tasks

Sample tasks (see [`docs/BENCHMARK_CATALOG.md`](docs/BENCHMARK_CATALOG.md) for all **55** tasks):

| Task Slug | Source Repo | Paradigm | Stack & Scope |
|---|---|---|---|
| `atoms-co-splitter-ae00916a-96dec80a-1c06c8a81e-fdae6c1c85` | `atoms-co/splitter` | `pr_toolchain_bump` | `go` (1 jobs, 11 files, 100 lines) |
| `boostsecurityio-bagel-dd54ec58-13142136-994cebec59-c90e2fccac` | `boostsecurityio/bagel` | `pr_test_gate_backport` | `go` (1 jobs, 9 files, 156 lines) |
| `datarhei-gosrt-bbad0f0f-d7fe54d2-0cf0b3567b-409df24727` | `datarhei/gosrt` | `pr_test_gate_backport` | `go` (1 jobs, 4 files, 28 lines) |
| `jnosql-807` | `eclipse-jnosql/jnosql` | `new_upstream_actions` | `linux` (0 jobs, 1 files, 16 lines) |
| `elementalsouls-claude-bughunter-0a108dc2-e5f97040-830de61765-a7250ad8ae` | `elementalsouls/Claude-BugHunter` | `pr_test_gate_backport` | `python` (3 jobs, 1 files, 24 lines) |
| `elementalsouls-claude-bughunter-0a57fbcf-845ddad4-9b9345154f-7f799bc4ff` | `elementalsouls/Claude-BugHunter` | `pr_test_gate_backport` | `python` (3 jobs, 3 files, 51 lines) |
| `elementalsouls-claude-bughunter-28561985-8b488595-edfab03c16-d36505d2c7` | `elementalsouls/Claude-BugHunter` | `pr_test_gate_backport` | `python` (3 jobs, 3 files, 68 lines) |
| `elementalsouls-claude-bughunter-2ca8b358-9d64390b-110910a22f-898b490ddf` | `elementalsouls/Claude-BugHunter` | `pr_test_gate_backport` | `python` (3 jobs, 1 files, 28 lines) |
| `elementalsouls-claude-bughunter-8c6d126f-17201bdc-284098923d-8198edef86` | `elementalsouls/Claude-BugHunter` | `pr_test_gate_backport` | `python` (4 jobs, 1 files, 31 lines) |
| `elementalsouls-claude-bughunter-b93248c7-1bc177b0-5550818527-52b87e7249` | `elementalsouls/Claude-BugHunter` | `pr_test_gate_backport` | `python` (3 jobs, 2 files, 21 lines) |
