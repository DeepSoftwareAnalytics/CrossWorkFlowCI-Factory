# Repair the failing CI checks in yyjeqhc/webcodex

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **test-linux-tooling** — `.github/workflows/ci.yml` · Job ID `105115898399` · **success**

- **test-linux-rust (server, -p webcodex)** — `.github/workflows/ci.yml` · Job ID `105115898574` · **failure** · Full log `/ci_context/logs/105115898574.log`

- **test-linux-rust (workspace-crates, --workspace --exclude webcodex --exclude webcodex-runner --exc...** — `.github/workflows/ci.yml` · Job ID `105115898695` · **failure** · Full log `/ci_context/logs/105115898695.log`

- **changes** — `.github/workflows/ci.yml` · Job ID `105115898731` · **success**

- **test-linux-rust (runner, -p webcodex-runner -p webcodex-lsp --features runner-real-process-tests)** — `.github/workflows/ci.yml` · Job ID `105115898855` · **success**

- **test-windows-core** — `.github/workflows/ci.yml` · Job ID `105115951551` · **success**

- **test-windows-package** — `.github/workflows/ci.yml` · Job ID `105115951552` · **success**

- **test-docker-server** — `.github/workflows/ci.yml` · Job ID `105115951562` · **success**

- **test-windows-desktop** — `.github/workflows/ci.yml` · Job ID `105115951579` · **failure** · Full log `/ci_context/logs/105115951579.log`

- **test-windows-runner** — `.github/workflows/ci.yml` · Job ID `105115951585` · **success**

- **test-macos-core (darwin-arm64, macos-15, arm64, aarch64-apple-darwin)** — `.github/workflows/ci.yml` · Job ID `105115951628` · **success**

- **test-macos-desktop (darwin-arm64, macos-15, arm64, aarch64-apple-darwin)** — `.github/workflows/ci.yml` · Job ID `105115951638` · **failure** · Full log `/ci_context/logs/105115951638.log`

- **contract** — `.github/workflows/ci.yml` · Job ID `105115951714` · **success**

- **mcp-conformance** — `.github/workflows/ci.yml` · Job ID `105116998446` · **success**

- **test-macos** — `.github/workflows/ci.yml` · Job ID `105117131562` · **failure** · Full log `/ci_context/logs/105117131562.log`

- **test** — `.github/workflows/ci.yml` · Job ID `105117804632` · **failure** · Full log `/ci_context/logs/105117804632.log`

- **test-windows** — `.github/workflows/ci.yml` · Job ID `105118144756` · **failure** · Full log `/ci_context/logs/105118144756.log`

- **test-native** — `.github/workflows/ci.yml` · Job ID `105118690272` · **failure** · Full log `/ci_context/logs/105118690272.log`

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

