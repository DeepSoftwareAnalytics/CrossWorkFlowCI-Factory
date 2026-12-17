# Repair the failing CI checks in owasp-amass/amass

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **Test (macos-latest, 1.27.5)** — `.github/workflows/go.yml` · Job ID `153084929427` · **cancelled**

- **Test (windows-latest, 1.27.5)** — `.github/workflows/go.yml` · Job ID `153084929607` · **cancelled**

- **Race (ubuntu-latest, 1.27.5)** — `.github/workflows/go.yml` · Job ID `153084929760` · **failure** · Full log `/ci_context/logs/153084929760.log`

- **Coverage** — `.github/workflows/go.yml` · Job ID `153084929771` · **failure** · Full log `/ci_context/logs/153084929771.log`

- **Race (windows-latest, 1.27.5)** — `.github/workflows/go.yml` · Job ID `153084929862` · **failure** · Full log `/ci_context/logs/153084929862.log`

- **Race (macos-latest, 1.27.5)** — `.github/workflows/go.yml` · Job ID `153084929874` · **failure** · Full log `/ci_context/logs/153084929874.log`

- **Test (ubuntu-latest, 1.27.5)** — `.github/workflows/go.yml` · Job ID `153084930118` · **failure** · Full log `/ci_context/logs/153084930118.log`

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

