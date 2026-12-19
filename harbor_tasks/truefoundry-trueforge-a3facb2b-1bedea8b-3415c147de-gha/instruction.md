# Repair the failing CI checks in truefoundry/trueforge

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **Test (Windows)** — `.github/workflows/ci.yml` · Job ID `110220967991` · **failure** · Full log `/ci_context/logs/110220967991.log`

- **Migration Order** — `.github/workflows/ci.yml` · Job ID `110220968138` · **success**

- **Format, Typecheck, Lint and Build** — `.github/workflows/ci.yml` · Job ID `110220968179` · **success**

- **Detect Changes** — `.github/workflows/ci.yml` · Job ID `110220968199` · **success**

- **Store Tests** — `.github/workflows/ci.yml` · Job ID `110221019422` · **success**

- **Package (trueforge)** — `.github/workflows/ci.yml` · Job ID `110221019434` · **failure** · Full log `/ci_context/logs/110221019434.log`

- **Package (trueforge-core)** — `.github/workflows/ci.yml` · Job ID `110221019467` · **success**

- **Helm Chart** — `.github/workflows/ci.yml` · Job ID `110221020368` · **skipped**

- **Release Scripts** — `.github/workflows/ci.yml` · Job ID `110221020703` · **skipped**

- **check** — `.github/workflows/ci.yml` · Job ID `110221865455` · **failure** · Full log `/ci_context/logs/110221865455.log`

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

