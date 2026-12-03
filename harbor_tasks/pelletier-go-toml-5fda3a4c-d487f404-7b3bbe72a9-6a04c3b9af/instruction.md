# Repair the failing CI checks in pelletier/go-toml

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **1.25/ubuntu-latest (ubuntu-latest, 1.25)** — `.github/workflows/workflow.yml` · Job ID `901239459403` · **failure** · Full log `/ci_context/logs/901239459403.log`

- **1.26/ubuntu-latest (ubuntu-latest, 1.26)** — `.github/workflows/workflow.yml` · Job ID `901239459404` · **failure** · Full log `/ci_context/logs/901239459404.log`

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Repair the repository so that every originally failing check executes and passes. Preserve the behavior covered by its tests and assertions.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.
