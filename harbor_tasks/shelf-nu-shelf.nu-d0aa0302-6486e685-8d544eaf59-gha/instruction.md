# Repair the failing CI checks in Shelf-nu/shelf.nu

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **🧩 Package & companion tests** — `.github/workflows/test.yml` · Job ID `150214028458` · **success**

- **🛠️ PR review tooling** — `.github/workflows/test.yml` · Job ID `150214028971` · **success**

- **ʦ TypeScript** — `.github/workflows/test.yml` · Job ID `150214029034` · **success**

- **⚡ Vitest (2/4)** — `.github/workflows/test.yml` · Job ID `150214029150` · **failure** · Full log `/ci_context/logs/150214029150.log`

- **⚡ Vitest (4/4)** — `.github/workflows/test.yml` · Job ID `150214029182` · **success**

- **⚡ Vitest (3/4)** — `.github/workflows/test.yml` · Job ID `150214029244` · **failure** · Full log `/ci_context/logs/150214029244.log`

- **⚡ Vitest (1/4)** — `.github/workflows/test.yml` · Job ID `150214029271` · **success**

- **⬣ ESLint** — `.github/workflows/test.yml` · Job ID `150214029380` · **success**

- **⚡ Vitest** — `.github/workflows/test.yml` · Job ID `150217273876` · **failure** · Full log `/ci_context/logs/150217273876.log`

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

