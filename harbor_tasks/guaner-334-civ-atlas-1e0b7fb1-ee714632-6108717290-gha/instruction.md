# Repair the failing CI checks in guaner-334/civ-atlas

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **插件沙箱** — `.github/workflows/ci.yml` · Job ID `128730035731` · **success**

- **类型检查 / 构建 / 画面回归** — `.github/workflows/ci.yml` · Job ID `128730035878` · **success**

- **单测 5/8** — `.github/workflows/ci.yml` · Job ID `128730035942` · **success**

- **单测 8/8** — `.github/workflows/ci.yml` · Job ID `128730035951` · **success**

- **压力测试 1/4** — `.github/workflows/ci.yml` · Job ID `128730035953` · **success**

- **压力测试 2/4** — `.github/workflows/ci.yml` · Job ID `128730035993` · **success**

- **单测 2/8** — `.github/workflows/ci.yml` · Job ID `128730036031` · **success**

- **冒烟 2/5** — `.github/workflows/ci.yml` · Job ID `128730036043` · **success**

- **单测 3/8** — `.github/workflows/ci.yml` · Job ID `128730036047` · **success**

- **冒烟 1/5** — `.github/workflows/ci.yml` · Job ID `128730036049` · **success**

- **冒烟 4/5** — `.github/workflows/ci.yml` · Job ID `128730036052` · **success**

- **单测 6/8** — `.github/workflows/ci.yml` · Job ID `128730036057` · **failure** · Full log `/ci_context/logs/128730036057.log`

- **压力测试 4/4** — `.github/workflows/ci.yml` · Job ID `128730036068` · **success**

- **单测 1/8** — `.github/workflows/ci.yml` · Job ID `128730036070` · **success**

- **冒烟 5/5** — `.github/workflows/ci.yml` · Job ID `128730036074` · **success**

- **冒烟 3/5** — `.github/workflows/ci.yml` · Job ID `128730036085` · **success**

- **压力测试 3/4** — `.github/workflows/ci.yml` · Job ID `128730036135` · **success**

- **单测 4/8** — `.github/workflows/ci.yml` · Job ID `128730036147` · **success**

- **单测 7/8** — `.github/workflows/ci.yml` · Job ID `128730036200` · **failure** · Full log `/ci_context/logs/128730036200.log`

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

