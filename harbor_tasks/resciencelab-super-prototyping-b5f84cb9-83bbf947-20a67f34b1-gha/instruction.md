# Repair the failing CI checks in ReScienceLab/super-prototyping

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **Canvas** — `.github/workflows/validate.yml` · Job ID `108145731848` · **failure** · Full log `/ci_context/logs/108145731848.log`

- **Canvas on Windows** — `.github/workflows/validate.yml` · Job ID `108145732056` · **failure** · Full log `/ci_context/logs/108145732056.log`

- **Versions** — `.github/workflows/validate.yml` · Job ID `108145732214` · **success**

- **macOS app** — `.github/workflows/validate.yml` · Job ID `108145732253` · **success**

- **Toolkit** — `.github/workflows/validate.yml` · Job ID `108145732426` · **success**

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

