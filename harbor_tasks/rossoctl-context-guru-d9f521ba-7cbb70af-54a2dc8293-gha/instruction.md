# Repair the failing CI checks in rossoctl/context-guru

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **lint-build** — `.github/workflows/ci.yaml` · Job ID `140158582633` · **success**

- **trivy** — `.github/workflows/ci.yaml` · Job ID `140158582948` · **success**

- **purego** — `.github/workflows/ci.yaml` · Job ID `140158583046` · **failure** · Full log `/ci_context/logs/140158583046.log`

- **changed-since-green** — `.github/workflows/ci.yaml` · Job ID `140158584503` · **skipped**

- **build-test** — `.github/workflows/ci.yaml` · Job ID `140158584641` · **skipped**

- **record** — `.github/workflows/ci.yaml` · Job ID `140158584889` · **skipped**

- **report** — `.github/workflows/ci.yaml` · Job ID `140158585461` · **skipped**

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

