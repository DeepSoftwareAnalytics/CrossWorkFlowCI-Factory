# Repair the failing CI checks in Shelf-nu/shelf.nu

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **⬣ ESLint** — `.github/workflows/test.yml` · Job ID `116354212755` · **success**

- **🧩 Package & companion tests** — `.github/workflows/test.yml` · Job ID `116354213145` · **success**

- **⚡ Vitest (3/4)** — `.github/workflows/test.yml` · Job ID `116354213174` · **success**

- **ʦ TypeScript** — `.github/workflows/test.yml` · Job ID `116354213185` · **success**

- **⚡ Vitest (4/4)** — `.github/workflows/test.yml` · Job ID `116354213195` · **success**

- **⚡ Vitest (2/4)** — `.github/workflows/test.yml` · Job ID `116354213212` · **failure** · Full log `/ci_context/logs/116354213212.log`

- **⚡ Vitest (1/4)** — `.github/workflows/test.yml` · Job ID `116354213227` · **success**

- **🛠️ PR review tooling** — `.github/workflows/test.yml` · Job ID `116354213251` · **success**

- **⚡ Vitest** — `.github/workflows/test.yml` · Job ID `116355967775` · **failure** · Full log `/ci_context/logs/116355967775.log`

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

