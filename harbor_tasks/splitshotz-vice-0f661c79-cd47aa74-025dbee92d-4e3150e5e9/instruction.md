# Repair the failing CI checks in splitshotz/Vice

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **unittest (3.10)** — `.github/workflows/tests.yml` · Job ID `905616591401` · **failure** · Full log `/ci_context/logs/905616591401.log`

- **unittest (3.12)** — `.github/workflows/tests.yml` · Job ID `905616591402` · **failure** · Full log `/ci_context/logs/905616591402.log`

- **unittest (3.13)** — `.github/workflows/tests.yml` · Job ID `905616591403` · **failure** · Full log `/ci_context/logs/905616591403.log`

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Repair the repository so that every originally failing check executes and passes. Preserve the behavior covered by its tests and assertions.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.
