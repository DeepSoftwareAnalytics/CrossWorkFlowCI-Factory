# Repair the failing CI checks in sodahub-org/sodam

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **Windows x64** — `.github/workflows/ci.yml` · Job ID `144800099712` · **failure** · Full log `/ci_context/logs/144800099712.log`

- **Linux aarch64** — `.github/workflows/ci.yml` · Job ID `144800099967` · **failure** · Full log `/ci_context/logs/144800099967.log`

- **macOS arm64** — `.github/workflows/ci.yml` · Job ID `144800099999` · **failure** · Full log `/ci_context/logs/144800099999.log`

- **Linux x86_64** — `.github/workflows/ci.yml` · Job ID `144800100036` · **failure** · Full log `/ci_context/logs/144800100036.log`

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

