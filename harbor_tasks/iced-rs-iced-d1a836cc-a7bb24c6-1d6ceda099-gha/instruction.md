# Repair the failing CI checks in iced-rs/iced

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **all (ubuntu-latest, 1.93)** — `.github/workflows/test.yml` · Job ID `135403578573` · **failure** · Full log `/ci_context/logs/135403578573.log`

- **all (ubuntu-latest, beta)** — `.github/workflows/test.yml` · Job ID `135403578743` · **cancelled**

- **all (ubuntu-latest, stable)** — `.github/workflows/test.yml` · Job ID `135403578748` · **cancelled**

- **all (windows-latest, 1.93)** — `.github/workflows/test.yml` · Job ID `135403578750` · **cancelled**

- **all (windows-latest, stable)** — `.github/workflows/test.yml` · Job ID `135403578764` · **cancelled**

- **all (macOS-latest, stable)** — `.github/workflows/test.yml` · Job ID `135403578785` · **cancelled**

- **all (windows-latest, beta)** — `.github/workflows/test.yml` · Job ID `135403578808` · **cancelled**

- **all (macOS-latest, beta)** — `.github/workflows/test.yml` · Job ID `135403578901` · **cancelled**

- **all (macOS-latest, 1.93)** — `.github/workflows/test.yml` · Job ID `135403578905` · **cancelled**

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

