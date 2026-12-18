# Repair the failing CI checks in withastro/astro

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **astro check** — `.github/workflows/check.yml` · Job ID `126644836141` · **failure** · Full log `/ci_context/logs/126644836141.log`

- **biome-lint** — `.github/workflows/ci.yml` · Job ID `126644838757` · **success**

- **Build: ubuntu-latest** — `.github/workflows/ci.yml` · Job ID `126644839322` · **failure** · Full log `/ci_context/logs/126644839322.log`

- **Build: windows-2025** — `.github/workflows/ci.yml` · Job ID `126644839446` · **success**

- **changes** — `.github/workflows/ci.yml` · Job ID `126644839572` · **success**

- **Lint** — `.github/workflows/ci.yml` · Job ID `126673629578` · **failure** · Full log `/ci_context/logs/126673629578.log`

- **Test (Smoke): ${{ matrix.os }} (node@${{ matrix.NODE_VERSION }})** — `.github/workflows/ci.yml` · Job ID `126681606567` · **skipped**

- **Test (E2E): ${{ matrix.os }} (node@${{ matrix.NODE_VERSION }})** — `.github/workflows/ci.yml` · Job ID `126681606954` · **skipped**

- **Test (${{ matrix.TEST_SUITE.name }}): ${{ matrix.os }} (node@${{ matrix.NODE_VERSION }})** — `.github/workflows/ci.yml` · Job ID `126681607215` · **skipped**

- **Test (language-tools): node-${{ matrix.node_version }}, ${{ matrix.os }}** — `.github/workflows/ci.yml` · Job ID `126683127527` · **skipped**

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

