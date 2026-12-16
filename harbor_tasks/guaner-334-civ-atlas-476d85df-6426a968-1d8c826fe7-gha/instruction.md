# Repair the failing CI checks in guaner-334/civ-atlas

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **类型检查 / 构建 / 画面回归** — `.github/workflows/ci.yml` · Job ID `128607119243` · **success**

- **冒烟 5/5** — `.github/workflows/ci.yml` · Job ID `128607119353` · **success**

- **单测 3/8** — `.github/workflows/ci.yml` · Job ID `128607119382` · **success**

- **压力测试 1/4** — `.github/workflows/ci.yml` · Job ID `128607119397` · **success**

- **单测 1/8** — `.github/workflows/ci.yml` · Job ID `128607119431` · **failure** · Full log `/ci_context/logs/128607119431.log`

- **插件沙箱** — `.github/workflows/ci.yml` · Job ID `128607119447` · **success**

- **压力测试 2/4** — `.github/workflows/ci.yml` · Job ID `128607119472` · **success**

- **冒烟 1/5** — `.github/workflows/ci.yml` · Job ID `128607119480` · **success**

- **压力测试 3/4** — `.github/workflows/ci.yml` · Job ID `128607119484` · **success**

- **冒烟 4/5** — `.github/workflows/ci.yml` · Job ID `128607119505` · **success**

- **冒烟 3/5** — `.github/workflows/ci.yml` · Job ID `128607119516` · **success**

- **冒烟 2/5** — `.github/workflows/ci.yml` · Job ID `128607119530` · **success**

- **单测 4/8** — `.github/workflows/ci.yml` · Job ID `128607119549` · **success**

- **单测 7/8** — `.github/workflows/ci.yml` · Job ID `128607119581` · **success**

- **单测 8/8** — `.github/workflows/ci.yml` · Job ID `128607119595` · **success**

- **压力测试 4/4** — `.github/workflows/ci.yml` · Job ID `128607119603` · **success**

- **单测 5/8** — `.github/workflows/ci.yml` · Job ID `128607119613` · **success**

- **单测 6/8** — `.github/workflows/ci.yml` · Job ID `128607119629` · **failure** · Full log `/ci_context/logs/128607119629.log`

- **单测 2/8** — `.github/workflows/ci.yml` · Job ID `128607119631` · **success**

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

