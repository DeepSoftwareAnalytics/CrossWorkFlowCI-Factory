# Real-CI Mining, Extensible Category Registry & Difficulty Criteria

CrossWorkFlowCI-Factory collects **100% real upstream GitHub Actions CI/CD failure → developer fix → success episodes** (`new_upstream_actions`) targeting **high-difficulty, low-signal-locality, offline-reproducible Linux container tasks** built on Harbor (`schema_version = "1.4"`). Synthetic/constructed PR backports (`pr_test_gate_backport` / `pr_toolchain_bump`) are **disabled by default** (`require_path_a_pr: true`, `exclude_tier2_backport: true`).

---

## 1. Configuration-Driven Multi-Path Mining (`configs/mining.*.json`, `cwci/miner.py`)

All repository pools, exclusion blacklists, discovery queries, diff gates, filter regexes, and scoring weights live declaratively in [`configs/mining.default.json`](../configs/mining.default.json) and [`configs/mining.systems_60d.json`](../configs/mining.systems_60d.json) (loaded via `cwci/config.py` / `HARDCI_MINING_CONFIG`):

- **Repository Discovery & High-Star Industrial Floor**:
  - Curated multi-stack seed repositories (Rust, Go, Python, TypeScript/Node, C/C++, Java, PHP, DB/storage, compilers, monorepos, containers) + dynamic topic-based `discovery_queries` (prioritizing under-quota categories first) + rotating language × high-star buckets (`>10000`, `2000..10000`, `1000..1999`).
  - **Hard Industrial Scale Floor (`cwci/config.py`, `cwci/miner.py`, `cwci/auditor.py`)**:
    - Default repositories require **`stargazers >= 1000`** (`min_stars: 1000`), `size >= 1500 KB`, non-fork, non-archived, excluding ultra-heavy/docs/hobby repos (`exclude_repos`).
    - Curated systems, compiler, and database kernel seed repositories (`SYSTEM_SEED_REPOS` in `configs/mining.systems_60d.json` / `mining.default.json`) are eligible at **`stargazers >= 500`** (`systems_seed_min_stars: 500`).
    - Every `candidate.json` stamps real `stars`, and `auditor.collect()` performs an O(1) `lookup_repo_stars()` lookup against `upstream/` metadata with secondary hard routing (`excluded_low_stars`) so zero `stars == 0` or `< 500★` repos can ever enter `build_ready` or `pending_causal_review`.
- **Offline Workflow Vetting (`vet_workflow_offline`)**:
  - Allows mixed-OS matrices (non-Linux cells are pruned at compile time), Docker/Buildx/Gradle/local composite actions, large matrices, and standard `GITHUB_TOKEN` / `github.event`.
  - Rejects trivial workflows (`lint`, `format`, `docs`, `coverage`, `release`, `publish`, `deploy`, `codeql`, `scorecard`, `zizmor`, `copilot`, `post-tag`, `label`, `changelog`, `dco`, `cla`).
  - Tracks up to `max_workflows_per_repo = 10` workflows per repository (`COVERAGE_POLICY = 4`).
- **Three Real-CI Acquisition Paths (Single- & Multi-Workflow)**:
  1. **Path A (`path_a_pr_step` / `path_b_streak_span`)**: Pull-request or non-default-branch `push` runs on the same workflow (`failure -> fix -> success`, `right_attempt == 1`). When `fail_streak >= 2` and `prefer_first_fail_on_streak = true`, the miner **first attempts the earliest failing commit (`first_fail_sha -> pass_sha`, up to 8 commits)** to preserve cascading multi-layer failures, falling back to `last_fail_sha -> pass_sha` only if the full span fails range/causality checks.
  2. **Path B (`path_b_fix_pr`)**: Recently merged `fix(ci)` / `fix(build)` / `fix(docker)` / `fix(workflow)` PRs whose `base.sha` failed on hosted Ubuntu and whose `head.sha` passed the same workflow (`run_attempt == 1`).
  3. **Path C (`path_c_seesaw`)**: Cross-workflow seesaw sequences on the same branch (`c1`: W1 red & W2 green → `c2`: W1 green & W2 red → `c3`: both green). Both single-workflow hard tasks and multi-workflow coupled tasks are retained.

---

## 2. Hard Causality, Pure-Linux & Anti-Trap Gates (Section 6.2)

- **Linear Causality & Hard-Only Substantive Size**:
  - Strict `compare.status == "ahead"` (rejects force-push / diverged history), `run_attempt == 1` (rejects rerun-induced passes), unique repair-side job/step counterpart (`pair_failed_job`), and external Fork PR fallback.
  - **First-Fail Streak Deduplication**: When both `path_b_streak_span` (`first_fail_sha -> pass_sha`, `fail_streak >= 2`) and `path_a_pr_step` (`last_fail_sha -> pass_sha`) target the same `(repo, right_sha)`, `auditor.collect()` deduplicates in favor of the cascading `first_fail_sha` span.
  - **Cross-Layer Accounting & Hard-Only Size Floor** (`substantive_patch_summary` in `cwci/core.py`, `configs/policy.json`): counts **both production source code AND CI/build configuration files** (`.github/workflows/*`, `Dockerfile`, `docker-compose*`, `CMakeLists.txt`, `Makefile`, `Cargo.toml`, `pyproject.toml`, `go.mod`, `package.json`, `pom.xml`, `build.gradle*`), while strictly excluding pure test-only patches (`excluded_test_only`).
  - Default Hard-Only floors: **`minimum_non_test_files >= 2`**, **`minimum_non_test_lines >= 25`**, **`minimum_developer_effective_lines >= 25`**, and diff range bounds (`min_changes >= 25`, `<= 30` files, `<= 1500` total lines, `<= 8` commits).
  - **Single-File Deep-Core Exception**: A 1-file production fix is admitted ONLY when `non_test_lines >= 60` in a core compiler/planner/storage/runtime path (`CORE_ENGINE_PATH_RE`) or curated systems seed repo AND its verified causal chain has `>= 3` distinct nodes.
- **Scan-Time Pure-Linux Hosted Runner Gate**:
  - Requires at least one non-trivial, non-gate-only (`alls-green` / `ci-gate`) failed job on a GitHub-hosted Ubuntu runner (`ubuntu-latest`, `ubuntu-22.04`, `ubuntu-24.04`, `ubuntu-26.04`, etc.). Rejects self-hosted, GPU/CUDA/ROCm, and Windows/macOS-only failures immediately.
- **Six False-Causality / Flake Anti-Patterns Blocked Automatically**:
  1. **Unrelated Random Flakes**: `ptrace appears to be blocked`, `LeakSanitizer may hang`, `test timed out`, `EADDRINUSE`, `SQLITE_BUSY`, zero causal diff overlap (`has_causal_diff_overlap`).
  2. **Upstream External Download Failures**: `failed to download`, `SHA256SUMS.sig`, `Could not resolve host`, `TLS handshake timeout`, HTTP `502/503/504`, `ETIMEDOUT/ECONNRESET`, rate limits.
  3. **Test-Skip Fake Fixes**: Rejects patches adding `continue-on-error: true`, `|| true`, `pytest.skip`, `mark.xfail`, `t.Skip(`, `#[ignore]`, `@Disabled`, `it.skip`, `test.skip`, `markTestSkipped`, or early-return test bypasses (`if legacy_indexer { return; }` / bare `return;` in test-only diffs).
  4. **Docs / PR-Metadata Compliance Gates**: `pr-title`, `dco`, `cla`, `label`, `changelog`, `This pull request changes the public API, and its description`.
  5. **Runtime Auto-Upgrade Drift**: `go get -u`, `pip install --upgrade`, `cargo update`, `npm update` in failing steps (blocked in `cwci/compiler.py` & Neon audit).
  6. **Nested DinD / Heavy Browser GUI / Android SDK**: `docker:dind`, `/var/run/docker.sock`, `testcontainers`, `android-sdk`, `playwright`, `cypress`, `selenium`, `puppeteer` — unless explicitly bypassed for sidecar testing (e.g. `CLICKHOUSE_USE_DOCKER=false`, `TESTCONTAINERS_DISABLED=true`).
  - Also rejects missing external secrets (`AWS_ACCESS_KEY_ID`, `DOCKERHUB_TOKEN`, `NPM_TOKEN`, `PYPI_API_TOKEN`, `401 Unauthorized`).

---

## 3. Extensible Category Registry & Two-Axis Priority Scoring (`configs/categories.json`)

- **Declarative Category Registry ([`configs/categories.json`](../configs/categories.json))**:
  - Defines **13 built-in high-difficulty categories** (cascading streaks, 32-bit cross-compile/codegen, multi-dialect DB/migration topologies, monorepo multi-module, cross-layer architecture boundaries, messaging/storage sidecars, memory/race sanitizers, WASM/musl cross-targets, polyglot FFI/IDL, compiler/planner/solver passes, stateful property/simulation tests, protocol/concurrency state machines, cross-workflow seesaws).
  - Supports multi-source matching (`paths`, `workflows_or_jobs`, `logs`, `services`, `structural`), `match_mode` (`any` / `all`), `weight`, `target_quota`, `max_quota`, `discovery_queries`, and `rubric_hint`.
  - **Zero-Code Extensibility**: Adding Category #14+ only requires appending one JSON block to `configs/categories.json`. Existing local candidates are re-tagged on the next `cwci intake` with zero GitHub API calls. Uncategorized complex tasks are **never blocked** — they still qualify via universal structural difficulty.
- **Two-Axis Capped Priority Score (`compute_priority_score` in `cwci/config.py`)**:
  $$\text{PriorityScore} = \text{StructuralScore} + \min(\sum w_{\text{cat}},\ \text{category\_bonus\_cap}) + \text{ScarcityBoost} - \text{Penalties}$$
  - **Axis A (`StructuralScore`)**: Cross-layer edit, workflow/Docker/build-dep edits, multi-extension, `>= 3` & `>= 5` files, `>= 25` & `>= 80` lines, partial matrix, `multi_failed_jobs`, `fail_streak`, cascading first-fail start, cross-workflow seesaw, real `services:` sidecar (`service_sidecar_bonus: +6`), cross-arch/multi-module (`cross_arch_multimod_bonus: +3`), high-star industrial weight (`high_star_bonus: +2`, `2x` for `>= 10k★`), indirect failure signal (`indirect_high_value`), pure hosted Ubuntu bonus, and pure-test-only / mixed-OS penalties.
  - **Axis B (`DomainBonus`, capped at `+8`) + `ScarcityBoost` (up to `+4`)**: Prevents keyword-inflation while prioritizing under-quota categories and demoting saturated ones (`over_quota_penalty: -6`).
  - **Score Gates & Dispatch Order**: `min_score_to_keep = 8` at mining (`configs/mining.default.json`), `minimum_priority_score = 10` + `max_accepted_per_repo = 3` at intake (`configs/policy.json`), and `image-build` dispatches candidates sorted by descending `hard_score` and `fail_streak`.

---

## 4. Citation-Verified Hard-Only Causal Audit (`cwci/auditor.py`)

Every queued pair is reviewed by **`agy` + `gemini-4-neon-high` (Gemini 4 Neon High)** with matched category `rubric_hint`s injected:
- **Hard Target Profile**: Observable CI failure occurs in downstream consumers, integration/E2E tests, or architectural boundary checks, while the true root cause spans at least **2 subsystems or contract layers** (e.g. cross-language IDL/OpenAPI/Protobuf codegen contracts, multi-module `go.mod`/workspace dependency graphs, planner/compiler IR state machines, multi-container real DB/cache protocol recovery, concurrency/race lifecycle), backed by a verified causal chain with verbatim `D`/`S`/`L` evidence IDs and an explicit **regression constraint**.
- **Explicit `simple` Disqualifications (High-Signal Local Fixes)**:
  1. Compiler/typechecker errors (TS/Go/Rust/Java) directly naming a missing interface method/field where the fix is a mechanical forwarding wrapper delegating to an existing method (e.g. `return this._map.neighbors8(...)`).
  2. Stack traces pointing directly to a nil/null dereference line fixed by a local 1–10 line guard (e.g. `if x != nil` / `if node.IsRelayed`).
  3. Pure type narrowing, exhaustive enum branch additions, lint/formatting refactors (e.g. `no-nested-ternary`), typos, or pure test-only expectation tweaks.
- **Tier-1 `no_piggyback_feature` Gate (`outside_scope`)**: One-vote rejection whenever the repair commit or newly added tests bundle unrelated new features, CLI/API capabilities, or gratuitous internal refactors (e.g. forcing a passing `redis.incr()` to switch to `redis.multi()` pipeline, or tacking new routing/ACL features onto a local nil guard).
- Automatically runs follow-up file/symbol context retrieval when `decision == "insufficient"`, and rejects test-skipping early returns, external download failures, runtime dependency drift, or non-causal flakes.
