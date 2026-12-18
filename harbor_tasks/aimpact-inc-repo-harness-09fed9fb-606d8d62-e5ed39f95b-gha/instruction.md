# Repair the failing CI checks in aimpact-inc/repo-harness

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **Select test coverage** — `.github/workflows/ci.yml` · Job ID `125507761775` · **success**

- **Test capability projection** — `.github/workflows/ci.yml` · Job ID `125508704707` · **success**

- **Native OAR acceptance (macOS) (tests/herdr-task-lifecycle.test.ts)** — `.github/workflows/ci.yml` · Job ID `125508704725` · **failure** · Full log `/ci_context/logs/125508704725.log`

- **Affected tests (shard 1/3)** — `.github/workflows/ci.yml` · Job ID `125508704763` · **failure** · Full log `/ci_context/logs/125508704763.log`

- **Affected tests (shard 2/3)** — `.github/workflows/ci.yml` · Job ID `125508704790` · **failure** · Full log `/ci_context/logs/125508704790.log`

- **Test HOME isolation (ubuntu-latest)** — `.github/workflows/ci.yml` · Job ID `125508704815` · **success**

- **Native OAR acceptance (macOS) (tests/generic-review.test.ts)** — `.github/workflows/ci.yml` · Job ID `125508704822` · **failure** · Full log `/ci_context/logs/125508704822.log`

- **PR architecture freshness (advisory)** — `.github/workflows/ci.yml` · Job ID `125508704857` · **success**

- **Native OAR acceptance (macOS) (tests/acceptance-receipt.test.ts)** — `.github/workflows/ci.yml` · Job ID `125508704864` · **failure** · Full log `/ci_context/logs/125508704864.log`

- **Test HOME isolation (macos-latest)** — `.github/workflows/ci.yml` · Job ID `125508704891` · **success**

- **Test HOME isolation (windows-latest)** — `.github/workflows/ci.yml` · Job ID `125508704912` · **success**

- **Affected tests (shard 0/3)** — `.github/workflows/ci.yml` · Job ID `125508704934` · **failure** · Full log `/ci_context/logs/125508704934.log`

- **Native OAR acceptance (macOS) (tests/docs-host-isolation.test.ts)** — `.github/workflows/ci.yml` · Job ID `125508704946` · **success**

- **Daily governance** — `.github/workflows/ci.yml` · Job ID `125508707228` · **skipped**

- **Daily MCP path matrix (${{ matrix.os }})** — `.github/workflows/ci.yml` · Job ID `125508707323` · **skipped**

- **Daily architecture freshness** — `.github/workflows/ci.yml` · Job ID `125508707889` · **skipped**

- **Daily full tests and package** — `.github/workflows/ci.yml` · Job ID `125508708137` · **skipped**

- **Required / CI** — `.github/workflows/ci.yml` · Job ID `125510002574` · **failure** · Full log `/ci_context/logs/125510002574.log`

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

