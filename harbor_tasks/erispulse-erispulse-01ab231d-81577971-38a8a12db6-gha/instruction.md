# Repair the failing CI checks in ErisPulse/ErisPulse

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **ruff-check** — `.github/workflows/code-quality-check.yml` · Job ID `121227401749` · **failure** · Full log `/ci_context/logs/121227401749.log`

- **i18n Locale Keys** — `.github/workflows/code-quality-check.yml` · Job ID `121227401953` · **success**

- **pytest-check (3.14)** — `.github/workflows/code-quality-check.yml` · Job ID `121227401981` · **success**

- **integration-check** — `.github/workflows/code-quality-check.yml` · Job ID `121227401982` · **success**

- **free-threaded-smoke** — `.github/workflows/code-quality-check.yml` · Job ID `121227401988` · **success**

- **security-audit** — `.github/workflows/code-quality-check.yml` · Job ID `121227401990` · **success**

- **pytest-check (3.13)** — `.github/workflows/code-quality-check.yml` · Job ID `121227401992` · **success**

- **typecheck** — `.github/workflows/code-quality-check.yml` · Job ID `121227402009` · **failure** · Full log `/ci_context/logs/121227402009.log`

- **pytest-check (3.10)** — `.github/workflows/code-quality-check.yml` · Job ID `121227402019` · **success**

- **Docs Internal Links** — `.github/workflows/code-quality-check.yml` · Job ID `121227402025` · **success**

- **pytest-check (3.11)** — `.github/workflows/code-quality-check.yml` · Job ID `121227402029` · **success**

- **Storage Backends (postgres)** — `.github/workflows/code-quality-check.yml` · Job ID `121227402042` · **success**

- **Storage Backends (mysql)** — `.github/workflows/code-quality-check.yml` · Job ID `121227402052` · **success**

- **pytest-check (3.12)** — `.github/workflows/code-quality-check.yml` · Job ID `121227402083` · **success**

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

