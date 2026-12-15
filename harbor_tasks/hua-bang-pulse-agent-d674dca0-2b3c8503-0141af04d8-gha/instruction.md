# Repair the failing CI checks in hua-bang/pulse-agent

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **core** — `.github/workflows/quality.yml` · Job ID `145568031504` · **success**

- **canvas-visual** — `.github/workflows/quality.yml` · Job ID `145568031638` · **success**

- **lint** — `.github/workflows/quality.yml` · Job ID `145568031651` · **success**

- **canvas** — `.github/workflows/quality.yml` · Job ID `145568031666` · **failure** · Full log `/ci_context/logs/145568031666.log`

- **vps-daemon** — `.github/workflows/quality.yml` · Job ID `145568031702` · **success**

- **web-h5** — `.github/workflows/quality.yml` · Job ID `145568031747` · **success**

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

