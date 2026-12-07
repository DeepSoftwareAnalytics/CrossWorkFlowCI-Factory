# Repair the failing CI checks in faker-js/faker

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **Timezone Test: node-24, ubuntu-latest** — `.github/workflows/ci.yml` · Job ID `123136959619` · **failure** · Full log `/ci_context/logs/123136959619.log`

- **Codecov: node-24, ubuntu-latest** — `.github/workflows/ci.yml` · Job ID `123136959868` · **failure** · Full log `/ci_context/logs/123136959868.log`

- **TS-Check: node-24, ubuntu-latest** — `.github/workflows/ci.yml` · Job ID `123136959893` · **success**

- **Lint: node-24, ubuntu-latest** — `.github/workflows/ci.yml` · Job ID `123136959975` · **success**

- **Build & Unit Test: node-26, ubuntu-latest** — `.github/workflows/ci.yml` · Job ID `123136960006` · **failure** · Full log `/ci_context/logs/123136960006.log`

- **Build & Unit Test: node-24, windows-latest** — `.github/workflows/ci.yml` · Job ID `123136960013` · **failure** · Full log `/ci_context/logs/123136960013.log`

- **E2E Doc Test: node-24, ubuntu-latest** — `.github/workflows/ci.yml` · Job ID `123136960106` · **success**

- **Build & Unit Test: node-26, windows-latest** — `.github/workflows/ci.yml` · Job ID `123136960127` · **failure** · Full log `/ci_context/logs/123136960127.log`

- **Build & Unit Test: node-24, ubuntu-latest** — `.github/workflows/ci.yml` · Job ID `123136960155` · **failure** · Full log `/ci_context/logs/123136960155.log`

- **Build & Unit Test: node-24, macos-latest** — `.github/workflows/ci.yml` · Job ID `123136960158` · **failure** · Full log `/ci_context/logs/123136960158.log`

- **Build & Unit Test: node-22, macos-latest** — `.github/workflows/ci.yml` · Job ID `123136960182` · **failure** · Full log `/ci_context/logs/123136960182.log`

- **Build & Unit Test: node-26, macos-latest** — `.github/workflows/ci.yml` · Job ID `123136960194` · **failure** · Full log `/ci_context/logs/123136960194.log`

- **Build & Unit Test: node-22, ubuntu-latest** — `.github/workflows/ci.yml` · Job ID `123136960268` · **failure** · Full log `/ci_context/logs/123136960268.log`

- **Build & Unit Test: node-22, windows-latest** — `.github/workflows/ci.yml` · Job ID `123136960278` · **failure** · Full log `/ci_context/logs/123136960278.log`

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

