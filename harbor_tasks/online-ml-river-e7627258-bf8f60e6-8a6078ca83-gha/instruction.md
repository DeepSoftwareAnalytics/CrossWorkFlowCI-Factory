# Repair the failing CI checks in online-ml/river

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **Build sdist and wheel from sdist** — `.github/workflows/code-quality.yml` · Job ID `139553822803` · **success**

- **Smoke tests ~ Python 3.11** — `.github/workflows/code-quality.yml` · Job ID `139553823031` · **success**

- **Smoke tests ~ Python 3.14** — `.github/workflows/code-quality.yml` · Job ID `139553823072` · **success**

- **Tests with pandas** — `.github/workflows/code-quality.yml` · Job ID `139553823171` · **failure** · Full log `/ci_context/logs/139553823171.log`

- **Smoke tests ~ Python 3.15** — `.github/workflows/code-quality.yml` · Job ID `139553823187` · **success**

- **Smoke tests ~ Python 3.12** — `.github/workflows/code-quality.yml` · Job ID `139553823222` · **success**

- **Smoke tests ~ Python 3.13** — `.github/workflows/code-quality.yml` · Job ID `139553823307` · **success**

- **Tests + prek** — `.github/workflows/code-quality.yml` · Job ID `139553823506` · **failure** · Full log `/ci_context/logs/139553823506.log`

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

