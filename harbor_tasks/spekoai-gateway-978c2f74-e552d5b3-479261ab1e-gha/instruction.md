# Repair the failing CI checks in SpekoAI/gateway

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **python-livekit-python310** — `.github/workflows/ci.yml` · Job ID `145840349725` · **failure** · Full log `/ci_context/logs/145840349725.log`

- **container** — `.github/workflows/ci.yml` · Job ID `145840349854` · **success**

- **python-livekit-retained-stream** — `.github/workflows/ci.yml` · Job ID `145840349917` · **failure** · Full log `/ci_context/logs/145840349917.log`

- **go (ubuntu-latest)** — `.github/workflows/ci.yml` · Job ID `145840349929` · **success**

- **go (macos-latest)** — `.github/workflows/ci.yml` · Job ID `145840349949` · **success**

- **python-livekit-floor** — `.github/workflows/ci.yml` · Job ID `145840349953` · **failure** · Full log `/ci_context/logs/145840349953.log`

- **python** — `.github/workflows/ci.yml` · Job ID `145840349979` · **failure** · Full log `/ci_context/logs/145840349979.log`

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

