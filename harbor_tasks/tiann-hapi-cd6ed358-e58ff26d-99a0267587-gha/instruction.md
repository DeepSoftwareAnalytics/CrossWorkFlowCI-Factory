# Repair the failing CI checks in tiann/hapi

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **core** — `.github/workflows/test.yml` · Job ID `141417973332` · **failure** · Full log `/ci_context/logs/141417973332.log`

- **unit-cli** — `.github/workflows/test.yml` · Job ID `141417973506` · **success**

- **windows-codex-mcp** — `.github/workflows/test.yml` · Job ID `141417973520` · **success**

- **wrapper-parity** — `.github/workflows/test.yml` · Job ID `141417973601` · **success**

- **integration** — `.github/workflows/test.yml` · Job ID `141417973617` · **success**

- **unit-web** — `.github/workflows/test.yml` · Job ID `141417973621` · **success**

- **browser** — `.github/workflows/test.yml` · Job ID `141417973628` · **success**

- **test** — `.github/workflows/test.yml` · Job ID `141419582351` · **failure** · Full log `/ci_context/logs/141419582351.log`

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

