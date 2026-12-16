# Repair the failing CI checks in Duskriver/dsh-opencode-go

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **install-pnpm** — `.github/workflows/verify.yml` · Job ID `153145502039` · **success**

- **core (ubuntu-latest, 24)** — `.github/workflows/verify.yml` · Job ID `153145502193` · **failure** · Full log `/ci_context/logs/153145502193.log`

- **installed-dsh (0.3.0-rc.2)** — `.github/workflows/verify.yml` · Job ID `153145502198` · **failure** · Full log `/ci_context/logs/153145502198.log`

- **core (windows-latest, 24)** — `.github/workflows/verify.yml` · Job ID `153145502258` · **failure** · Full log `/ci_context/logs/153145502258.log`

- **installed-dsh (0.3.0-rc.1)** — `.github/workflows/verify.yml` · Job ID `153145502294` · **failure** · Full log `/ci_context/logs/153145502294.log`

- **core (ubuntu-latest, 22.19.0)** — `.github/workflows/verify.yml` · Job ID `153145502301` · **failure** · Full log `/ci_context/logs/153145502301.log`

- **core (windows-latest, 22.19.0)** — `.github/workflows/verify.yml` · Job ID `153145502340` · **failure** · Full log `/ci_context/logs/153145502340.log`

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

