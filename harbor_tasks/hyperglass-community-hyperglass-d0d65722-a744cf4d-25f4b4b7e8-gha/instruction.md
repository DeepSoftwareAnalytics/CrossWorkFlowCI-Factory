# Repair the failing CI checks in hyperglass-community/hyperglass

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **Backend tests (Python 3.11)** — `.github/workflows/ci.yml` · Job ID `141686126205` · **success**

- **Build Python distributions** — `.github/workflows/ci.yml` · Job ID `141686126551` · **success**

- **SSH transport tests** — `.github/workflows/ci.yml` · Job ID `141686126564` · **success**

- **Backend tests (Python 3.12)** — `.github/workflows/ci.yml` · Job ID `141686126611` · **success**

- **Build and scan Docker image** — `.github/workflows/ci.yml` · Job ID `141686126677` · **success**

- **Frontend tests** — `.github/workflows/ci.yml` · Job ID `141686126701` · **failure** · Full log `/ci_context/logs/141686126701.log`

- **Coverage** — `.github/workflows/ci.yml` · Job ID `141688345041` · **success**

- **CI gate** — `.github/workflows/ci.yml` · Job ID `141688345046` · **failure** · Full log `/ci_context/logs/141688345046.log`

- **Publish Docker image** — `.github/workflows/ci.yml` · Job ID `141688380643` · **skipped**

- **Scan the main image for release** — `.github/workflows/ci.yml` · Job ID `141688381017` · **skipped**

- **Promote the main image** — `.github/workflows/ci.yml` · Job ID `141688381491` · **skipped**

- **Publish GitHub release** — `.github/workflows/ci.yml` · Job ID `141688381513` · **skipped**

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

