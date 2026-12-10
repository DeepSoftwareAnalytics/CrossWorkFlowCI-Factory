# Repair the failing CI checks in CherryHQ/cherry-studio

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **basic-checks** — `.github/workflows/ci.yml` · Job ID `106074629441` · **failure** · Full log `/ci_context/logs/106074629441.log`

- **changes** — `.github/workflows/ci.yml` · Job ID `106074629528` · **success**

- **main-test (macos-latest 1/1)** — `.github/workflows/ci.yml` · Job ID `106074654221` · **success**

- **main-test (ubuntu-latest 3/3)** — `.github/workflows/ci.yml` · Job ID `106074654225` · **success**

- **main-test (ubuntu-latest 1/3)** — `.github/workflows/ci.yml` · Job ID `106074654228` · **success**

- **renderer-test (5/5)** — `.github/workflows/ci.yml` · Job ID `106074654243` · **success**

- **main-test (ubuntu-latest 2/3)** — `.github/workflows/ci.yml` · Job ID `106074654245` · **failure** · Full log `/ci_context/logs/106074654245.log`

- **renderer-test (3/5)** — `.github/workflows/ci.yml` · Job ID `106074654267` · **failure** · Full log `/ci_context/logs/106074654267.log`

- **renderer-test (4/5)** — `.github/workflows/ci.yml` · Job ID `106074654272` · **success**

- **renderer-test (2/5)** — `.github/workflows/ci.yml` · Job ID `106074654326` · **success**

- **renderer-test (1/5)** — `.github/workflows/ci.yml` · Job ID `106074654329` · **success**

- **main-test (windows-2022 1/1)** — `.github/workflows/ci.yml` · Job ID `106074654333` · **success**

- **package-test** — `.github/workflows/ci.yml` · Job ID `106074654657` · **skipped**

- **general-test** — `.github/workflows/ci.yml` · Job ID `106075209100` · **failure** · Full log `/ci_context/logs/106075209100.log`

- **render-test** — `.github/workflows/ci.yml` · Job ID `106075513817` · **failure** · Full log `/ci_context/logs/106075513817.log`

- **notify** — `.github/workflows/ci.yml` · Job ID `106075528253` · **skipped**

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

