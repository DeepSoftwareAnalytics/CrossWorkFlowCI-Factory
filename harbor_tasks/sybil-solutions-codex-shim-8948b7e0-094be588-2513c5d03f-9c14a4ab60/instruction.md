# Repair the failing CI checks in sybil-solutions/codex-shim

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **pytest (3.11) (3.11)** — `.github/workflows/ci.yml` · Job ID `887773824401` · **failure** · Full log `/ci_context/logs/887773824401.log`

- **pytest (3.12) (3.12)** — `.github/workflows/ci.yml` · Job ID `887773824402` · **failure** · Full log `/ci_context/logs/887773824402.log`

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Repair the repository so that every originally failing check executes and passes. Preserve the behavior covered by its tests and assertions.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.
