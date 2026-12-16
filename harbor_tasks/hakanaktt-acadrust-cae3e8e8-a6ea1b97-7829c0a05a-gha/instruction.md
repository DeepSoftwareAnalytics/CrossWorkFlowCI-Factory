# Repair the failing CI checks in hakanaktt/acadrust

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **Test (ubuntu-latest)** — `.github/workflows/ci.yml` · Job ID `121040326887` · **failure** · Full log `/ci_context/logs/121040326887.log`

- **Test (macos-latest)** — `.github/workflows/ci.yml` · Job ID `121040326995` · **failure** · Full log `/ci_context/logs/121040326995.log`

- **Test (windows-latest)** — `.github/workflows/ci.yml` · Job ID `121040327040` · **failure** · Full log `/ci_context/logs/121040327040.log`

- **Check WebAssembly** — `.github/workflows/ci.yml` · Job ID `121040327053` · **success**

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

