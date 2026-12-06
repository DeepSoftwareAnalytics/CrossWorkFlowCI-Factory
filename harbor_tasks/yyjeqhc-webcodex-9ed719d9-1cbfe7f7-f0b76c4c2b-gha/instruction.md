# Repair the failing CI checks in yyjeqhc/webcodex

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **changes** — `.github/workflows/ci.yml` · Job ID `104645269407` · **success**

- **test-linux-tooling** — `.github/workflows/ci.yml` · Job ID `104645269517` · **success**

- **test-linux-rust (workspace-crates, --workspace --exclude webcodex --exclude webcodex-runner --exc...** — `.github/workflows/ci.yml` · Job ID `104645269619` · **success**

- **test-linux-rust (server, -p webcodex)** — `.github/workflows/ci.yml` · Job ID `104645269657` · **failure** · Full log `/ci_context/logs/104645269657.log`

- **test-linux-rust (runner, -p webcodex-runner -p webcodex-lsp --features runner-real-process-tests)** — `.github/workflows/ci.yml` · Job ID `104645269755` · **success**

- **test-macos-core (darwin-arm64, macos-15, arm64, aarch64-apple-darwin)** — `.github/workflows/ci.yml` · Job ID `104645311061` · **success**

- **test-windows-core** — `.github/workflows/ci.yml` · Job ID `104645311068` · **success**

- **contract** — `.github/workflows/ci.yml` · Job ID `104645311132` · **failure** · Full log `/ci_context/logs/104645311132.log`

- **test-windows-runner** — `.github/workflows/ci.yml` · Job ID `104645311820` · **skipped**

- **test-windows-package** — `.github/workflows/ci.yml` · Job ID `104645312115` · **skipped**

- **test-docker-server** — `.github/workflows/ci.yml` · Job ID `104645312266` · **skipped**

- **test-windows-desktop** — `.github/workflows/ci.yml` · Job ID `104645312316` · **skipped**

- **test-macos-desktop** — `.github/workflows/ci.yml` · Job ID `104645312317` · **skipped**

- **test-macos** — `.github/workflows/ci.yml` · Job ID `104645998610` · **failure** · Full log `/ci_context/logs/104645998610.log`

- **test-windows** — `.github/workflows/ci.yml` · Job ID `104646407766` · **failure** · Full log `/ci_context/logs/104646407766.log`

- **test-native** — `.github/workflows/ci.yml` · Job ID `104646430063` · **failure** · Full log `/ci_context/logs/104646430063.log`

- **test** — `.github/workflows/ci.yml` · Job ID `104646614171` · **failure** · Full log `/ci_context/logs/104646614171.log`

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

