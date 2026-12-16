# Repair the failing CI checks in yyjeqhc/webcodex

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **changes** — `.github/workflows/ci.yml` · Job ID `106667652596` · **success**

- **test-linux-rust (server, -p webcodex)** — `.github/workflows/ci.yml` · Job ID `106667652697` · **failure** · Full log `/ci_context/logs/106667652697.log`

- **test-linux-tooling** — `.github/workflows/ci.yml` · Job ID `106667652728` · **success**

- **test-linux-rust (runner, -p webcodex-runner -p webcodex-lsp --features runner-real-process-tests)** — `.github/workflows/ci.yml` · Job ID `106667652737` · **success**

- **test-linux-rust (workspace-crates, --workspace --exclude webcodex --exclude webcodex-runner --exc...** — `.github/workflows/ci.yml` · Job ID `106667652846` · **success**

- **test-macos-core (darwin-arm64, macos-15, arm64, aarch64-apple-darwin)** — `.github/workflows/ci.yml` · Job ID `106667699211` · **success**

- **contract** — `.github/workflows/ci.yml` · Job ID `106667699261` · **success**

- **test-windows-runner** — `.github/workflows/ci.yml` · Job ID `106667699526` · **success**

- **test-windows-core** — `.github/workflows/ci.yml` · Job ID `106667699686` · **success**

- **test-macos-desktop** — `.github/workflows/ci.yml` · Job ID `106667700460` · **skipped**

- **test-windows-package** — `.github/workflows/ci.yml` · Job ID `106667700539` · **skipped**

- **test-docker-server** — `.github/workflows/ci.yml` · Job ID `106667700727` · **skipped**

- **test-windows-desktop** — `.github/workflows/ci.yml` · Job ID `106667700901` · **skipped**

- **mcp-conformance** — `.github/workflows/ci.yml` · Job ID `106668781703` · **success**

- **test-macos** — `.github/workflows/ci.yml` · Job ID `106668781807` · **success**

- **test-windows** — `.github/workflows/ci.yml` · Job ID `106668935665` · **success**

- **test** — `.github/workflows/ci.yml` · Job ID `106669327167` · **failure** · Full log `/ci_context/logs/106669327167.log`

- **test-native** — `.github/workflows/ci.yml` · Job ID `106669825197` · **success**

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

