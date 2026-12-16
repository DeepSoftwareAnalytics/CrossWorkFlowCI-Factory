# Repair the failing CI checks in SpekoAI/gateway

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **python-livekit-floor** — `.github/workflows/ci.yml` · Job ID `145601458983` · **failure** · Full log `/ci_context/logs/145601458983.log`

- **python-livekit-retained-stream** — `.github/workflows/ci.yml` · Job ID `145601459153` · **failure** · Full log `/ci_context/logs/145601459153.log`

- **go (macos-latest)** — `.github/workflows/ci.yml` · Job ID `145601459200` · **success**

- **container** — `.github/workflows/ci.yml` · Job ID `145601459230` · **success**

- **go (ubuntu-latest)** — `.github/workflows/ci.yml` · Job ID `145601459242` · **success**

- **python** — `.github/workflows/ci.yml` · Job ID `145601459263` · **failure** · Full log `/ci_context/logs/145601459263.log`

- **python-livekit-python310** — `.github/workflows/ci.yml` · Job ID `145601459266` · **failure** · Full log `/ci_context/logs/145601459266.log`

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

