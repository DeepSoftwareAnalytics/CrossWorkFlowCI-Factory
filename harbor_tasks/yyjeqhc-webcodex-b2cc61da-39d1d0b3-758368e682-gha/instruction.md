# Repair the failing CI checks in yyjeqhc/webcodex

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **changes** — `.github/workflows/ci.yml` · Job ID `105888531151` · **success**

- **test-linux-rust (runner, -p webcodex-runner -p webcodex-lsp --features runner-real-process-tests)** — `.github/workflows/ci.yml` · Job ID `105888531183` · **success**

- **test-linux-rust (server, -p webcodex)** — `.github/workflows/ci.yml` · Job ID `105888531198` · **failure** · Full log `/ci_context/logs/105888531198.log`

- **test-linux-tooling** — `.github/workflows/ci.yml` · Job ID `105888531209` · **success**

- **test-linux-rust (workspace-crates, --workspace --exclude webcodex --exclude webcodex-runner --exc...** — `.github/workflows/ci.yml` · Job ID `105888531237` · **success**

- **contract** — `.github/workflows/ci.yml` · Job ID `105888554768` · **success**

- **test-macos-core** — `.github/workflows/ci.yml` · Job ID `105888555348` · **skipped**

- **test-docker-server** — `.github/workflows/ci.yml` · Job ID `105888555358` · **skipped**

- **test-windows-desktop** — `.github/workflows/ci.yml` · Job ID `105888555364` · **skipped**

- **test-windows-core** — `.github/workflows/ci.yml` · Job ID `105888555458` · **skipped**

- **test-windows-runner** — `.github/workflows/ci.yml` · Job ID `105888555496` · **skipped**

- **test-windows-package** — `.github/workflows/ci.yml` · Job ID `105888555525` · **skipped**

- **test-macos-desktop** — `.github/workflows/ci.yml` · Job ID `105888555580` · **skipped**

- **test-macos** — `.github/workflows/ci.yml` · Job ID `105889039074` · **success**

- **test-windows** — `.github/workflows/ci.yml` · Job ID `105889039114` · **success**

- **mcp-conformance** — `.github/workflows/ci.yml` · Job ID `105889039128` · **success**

- **test** — `.github/workflows/ci.yml` · Job ID `105889218958` · **failure** · Full log `/ci_context/logs/105889218958.log`

- **test-native** — `.github/workflows/ci.yml` · Job ID `105889436079` · **success**

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

