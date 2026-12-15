# Repair the failing CI checks in yyjeqhc/webcodex

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **test-linux-tooling** — `.github/workflows/ci.yml` · Job ID `106386733161` · **success**

- **test-linux-rust (workspace-crates, --workspace --exclude webcodex --exclude webcodex-runner --exc...** — `.github/workflows/ci.yml` · Job ID `106386733166` · **success**

- **test-linux-rust (server, -p webcodex)** — `.github/workflows/ci.yml` · Job ID `106386733284` · **failure** · Full log `/ci_context/logs/106386733284.log`

- **test-linux-rust (runner, -p webcodex-runner -p webcodex-lsp --features runner-real-process-tests)** — `.github/workflows/ci.yml` · Job ID `106386733292` · **success**

- **changes** — `.github/workflows/ci.yml` · Job ID `106386733314` · **success**

- **test-macos-desktop (darwin-arm64, macos-15, arm64, aarch64-apple-darwin)** — `.github/workflows/ci.yml` · Job ID `106386813737` · **success**

- **test-docker-server** — `.github/workflows/ci.yml` · Job ID `106386813786` · **success**

- **contract** — `.github/workflows/ci.yml` · Job ID `106386813794` · **success**

- **test-windows-package** — `.github/workflows/ci.yml` · Job ID `106386813873` · **success**

- **test-macos-core (darwin-arm64, macos-15, arm64, aarch64-apple-darwin)** — `.github/workflows/ci.yml` · Job ID `106386813918` · **success**

- **test-windows-core** — `.github/workflows/ci.yml` · Job ID `106386813933` · **success**

- **test-windows-desktop** — `.github/workflows/ci.yml` · Job ID `106386814006` · **success**

- **test-windows-runner** — `.github/workflows/ci.yml` · Job ID `106386814039` · **success**

- **test** — `.github/workflows/ci.yml` · Job ID `106388588896` · **failure** · Full log `/ci_context/logs/106388588896.log`

- **mcp-conformance** — `.github/workflows/ci.yml` · Job ID `106388589050` · **success**

- **test-macos** — `.github/workflows/ci.yml` · Job ID `106391681502` · **success**

- **test-windows** — `.github/workflows/ci.yml` · Job ID `106393962200` · **success**

- **test-native** — `.github/workflows/ci.yml` · Job ID `106394017495` · **success**

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

