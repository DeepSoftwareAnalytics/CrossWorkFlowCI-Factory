# Repair the failing CI checks in tornadoweb/tornado

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **Run quick tests** — `.github/workflows/test.yml` · Job ID `138543976207` · **failure** · Full log `/ci_context/logs/138543976207.log`

- **Measure test coverage** — `.github/workflows/test.yml` · Job ID `138544875587` · **skipped**

- **Run full tests** — `.github/workflows/test.yml` · Job ID `138544875642` · **skipped**

- **Run mac tests** — `.github/workflows/test.yml` · Job ID `138544875831` · **skipped**

- **Run windows tests** — `.github/workflows/test.yml` · Job ID `138544875900` · **skipped**

- **Test with cibuildwheel** — `.github/workflows/test.yml` · Job ID `138544875946` · **skipped**

- **Analyze action configs with zizmor** — `.github/workflows/test.yml` · Job ID `138544876350` · **skipped**

- **Compare benchmarks with base branch** — `.github/workflows/test.yml` · Job ID `138544876656` · **skipped**

- **Run fuzzers briefly** — `.github/workflows/test.yml` · Job ID `138544876769` · **skipped**

- **Test cog generation** — `.github/workflows/test.yml` · Job ID `138544876773` · **skipped**

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Repair the repository so that every originally failing check executes and passes. Preserve the behavior covered by its tests and assertions.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.
