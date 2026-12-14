# Repair the failing CI checks in doobidoo/mcp-memory-service

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **Version Drift (site/index.html)** — `.github/workflows/ci.yml` · Job ID `141614503585` · **success**

- **Secret Scan (gitleaks, PR commits)** — `.github/workflows/ci.yml` · Job ID `141614503794` · **success**

- **Shell Tests (tests/ci/) + Dead Refs (docs/)** — `.github/workflows/ci.yml` · Job ID `141614503902` · **success**

- **Bundled Hooks Config (no secrets)** — `.github/workflows/ci.yml` · Job ID `141614503909` · **success**

- **Plugin Manifest Bump (claude-hooks/)** — `.github/workflows/ci.yml` · Job ID `141614503952` · **success**

- **JS Tests (claude-hooks/, opencode/, codex/, dsh/)** — `.github/workflows/ci.yml` · Job ID `141614503960` · **success**

- **Classify change (docs-only)** — `.github/workflows/ci.yml` · Job ID `141614504021` · **success**

- **Docker Build (slim)** — `.github/workflows/ci.yml` · Job ID `141614560093` · **success**

- **Docker Build (standard)** — `.github/workflows/ci.yml` · Job ID `141614560130` · **success**

- **Tests + Coverage** — `.github/workflows/ci.yml` · Job ID `141614560135` · **failure** · Full log `/ci_context/logs/141614560135.log`

- **Tests with ML Extras (shard 1/2)** — `.github/workflows/ci.yml` · Job ID `141614560165` · **success**

- **Tests with ML Extras (shard 2/2)** — `.github/workflows/ci.yml` · Job ID `141614560176` · **success**

- **Python minimum (3.11)** — `.github/workflows/ci.yml` · Job ID `141614560177` · **success**

- **Changed tests fail without the change** — `.github/workflows/ci.yml` · Job ID `141614560188` · **success**

- **Tests with the milvus extra (${{ matrix.leg }})** — `.github/workflows/ci.yml` · Job ID `141614561938` · **skipped**

- **Tests with ML Extras (transformers paths)** — `.github/workflows/ci.yml` · Job ID `141616049271` · **success**

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

