# Repair the failing CI checks in jeikl/JeikCode

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **Native libraries (macos-latest)** — `.github/workflows/portability.yml` · Job ID `114352123876` · **failure** · Full log `/ci_context/logs/114352123876.log`

- **Native libraries (ubuntu-latest)** — `.github/workflows/portability.yml` · Job ID `114352123971` · **failure** · Full log `/ci_context/logs/114352123971.log`

- **Supported subset (provider,tools, ubuntu-latest)** — `.github/workflows/portability.yml` · Job ID `114352123972` · **success**

- **Native libraries (windows-latest)** — `.github/workflows/portability.yml` · Job ID `114352123974` · **failure** · Full log `/ci_context/logs/114352123974.log`

- **Supported subset (provider,tools, windows-latest)** — `.github/workflows/portability.yml` · Job ID `114352124026` · **success**

- **Supported subset (provider,tools, macos-latest)** — `.github/workflows/portability.yml` · Job ID `114352124029` · **success**

- **Supported subset (provider,tools,cc-hooks, ubuntu-latest)** — `.github/workflows/portability.yml` · Job ID `114352124071` · **success**

- **Supported subset (provider,tools,cc-hooks, macos-latest)** — `.github/workflows/portability.yml` · Job ID `114352124078` · **success**

- **Supported subset (provider,tools,cc-hooks, windows-latest)** — `.github/workflows/portability.yml` · Job ID `114352124116` · **success**

- **Beta portability result** — `.github/workflows/portability.yml` · Job ID `114352859169` · **failure** · Full log `/ci_context/logs/114352859169.log`

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

