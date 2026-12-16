# Repair the failing CI checks in Slynx-Language/slynx

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **Format** — `.github/workflows/ci.yml` · Job ID `119418458330` · **success**

- **Test (stable)** — `.github/workflows/ci.yml` · Job ID `119418458703` · **cancelled**

- **Clippy** — `.github/workflows/ci.yml` · Job ID `119418458743` · **failure** · Full log `/ci_context/logs/119418458743.log`

- **Test (beta)** — `.github/workflows/ci.yml` · Job ID `119418458923` · **failure** · Full log `/ci_context/logs/119418458923.log`

- **Build** — `.github/workflows/ci.yml` · Job ID `119418459067` · **success**

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

