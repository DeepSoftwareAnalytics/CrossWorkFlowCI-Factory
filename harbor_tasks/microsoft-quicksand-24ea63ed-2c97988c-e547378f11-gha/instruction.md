# Repair the failing CI checks in microsoft/quicksand

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **rust-guest-agent** — `.github/workflows/check.yml` · Job ID `145284532370` · **success**

- **go-net (macos-15)** — `.github/workflows/check.yml` · Job ID `145284532803` · **success**

- **go-net (ubuntu-24.04)** — `.github/workflows/check.yml` · Job ID `145284532822` · **failure** · Full log `/ci_context/logs/145284532822.log`

- **go-net (windows-2025)** — `.github/workflows/check.yml` · Job ID `145284532823` · **failure** · Full log `/ci_context/logs/145284532823.log`

- **go-net (windows-11-arm)** — `.github/workflows/check.yml` · Job ID `145284532882` · **failure** · Full log `/ci_context/logs/145284532882.log`

- **checks (windows-latest, test:unit)** — `.github/workflows/check.yml` · Job ID `145284532896` · **success**

- **checks (ubuntu-latest, test:unit)** — `.github/workflows/check.yml` · Job ID `145284532948` · **success**

- **go-net (ubuntu-24.04-arm)** — `.github/workflows/check.yml` · Job ID `145284532993` · **failure** · Full log `/ci_context/logs/145284532993.log`

- **checks (ubuntu-latest, check)** — `.github/workflows/check.yml` · Job ID `145284533029` · **success**

- **detect-net-changes** — `.github/workflows/check.yml` · Job ID `145284533050` · **success**

- **integration-network-policy** — `.github/workflows/check.yml` · Job ID `145284668012` · **success**

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

