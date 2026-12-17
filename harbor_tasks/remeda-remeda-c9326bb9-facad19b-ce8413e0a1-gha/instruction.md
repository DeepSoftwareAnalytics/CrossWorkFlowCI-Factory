# Repair the failing CI checks in remeda/remeda

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **👷 Typecheck** — `.github/workflows/ci-library.yml` · Job ID `145783021057` · **success**

- **💄 Format** — `.github/workflows/ci-library.yml` · Job ID `145783152164` · **success**

- **🐢 Slow types** — `.github/workflows/ci-library.yml` · Job ID `145783152187` · **success**

- **🏗️ Build** — `.github/workflows/ci-library.yml` · Job ID `145783152211` · **success**

- **Tests/🧪 Runtime [Node 22]** — `.github/workflows/ci-library.yml` · Job ID `145783152226` · **success**

- **Tests/🧪 Runtime [Node 20]** — `.github/workflows/ci-library.yml` · Job ID `145783152236` · **success**

- **Tests/🧪 Runtime [Node 18]** — `.github/workflows/ci-library.yml` · Job ID `145783152251` · **success**

- **Tests/🧪 Runtime [Node 26]** — `.github/workflows/ci-library.yml` · Job ID `145783152256` · **success**

- **🧹 Lint** — `.github/workflows/ci-library.yml` · Job ID `145783152282` · **success**

- **Tests/🧪 Runtime [Node 24]** — `.github/workflows/ci-library.yml` · Job ID `145783152297` · **success**

- **🧑‍🔬 Preview** — `.github/workflows/ci-library.yml` · Job ID `145783326110` · **success**

- **Tests/📋 Types [TypeScript 5.6]** — `.github/workflows/ci-library.yml` · Job ID `145783326142` · **failure** · Full log `/ci_context/logs/145783326142.log`

- **⚖️ Size** — `.github/workflows/ci-library.yml` · Job ID `145783326172` · **failure** · Full log `/ci_context/logs/145783326172.log`

- **Tests/📋 Types [TypeScript 6.0]** — `.github/workflows/ci-library.yml` · Job ID `145783326173` · **failure** · Full log `/ci_context/logs/145783326173.log`

- **Tests/📋 Types [TypeScript 7.0]** — `.github/workflows/ci-library.yml` · Job ID `145783326176` · **failure** · Full log `/ci_context/logs/145783326176.log`

- **Tests/📋 Types [TypeScript 5.8]** — `.github/workflows/ci-library.yml` · Job ID `145783326179` · **failure** · Full log `/ci_context/logs/145783326179.log`

- **Tests/📋 Types [TypeScript 5.2]** — `.github/workflows/ci-library.yml` · Job ID `145783326201` · **failure** · Full log `/ci_context/logs/145783326201.log`

- **Tests/📋 Types [TypeScript 5.9]** — `.github/workflows/ci-library.yml` · Job ID `145783326217` · **failure** · Full log `/ci_context/logs/145783326217.log`

- **Tests/📋 Types [TypeScript 5.4]** — `.github/workflows/ci-library.yml` · Job ID `145783326221` · **failure** · Full log `/ci_context/logs/145783326221.log`

- **Tests/📋 Types [TypeScript 5.1]** — `.github/workflows/ci-library.yml` · Job ID `145783326226` · **failure** · Full log `/ci_context/logs/145783326226.log`

- **Tests/📋 Types [TypeScript 5.5]** — `.github/workflows/ci-library.yml` · Job ID `145783326247` · **failure** · Full log `/ci_context/logs/145783326247.log`

- **Tests/📋 Types [TypeScript 5.3]** — `.github/workflows/ci-library.yml` · Job ID `145783326266` · **failure** · Full log `/ci_context/logs/145783326266.log`

- **Tests/📋 Types [TypeScript 5.7]** — `.github/workflows/ci-library.yml` · Job ID `145783326280` · **failure** · Full log `/ci_context/logs/145783326280.log`

- **Tests/🎲 Property** — `.github/workflows/ci-library.yml` · Job ID `145783331941` · **success**

- **🚀 Release** — `.github/workflows/ci-library.yml` · Job ID `145783635899` · **skipped**

- **🦕 Publish to JSR.io** — `.github/workflows/ci-library.yml` · Job ID `145783636801` · **skipped**

- **🔏 Sign release** — `.github/workflows/ci-library.yml` · Job ID `145783636850` · **skipped**

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

