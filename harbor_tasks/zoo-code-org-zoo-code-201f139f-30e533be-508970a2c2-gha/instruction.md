# Repair the failing CI checks in Zoo-Code-Org/Zoo-Code

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **Build test VSIX** — `.github/workflows/code-qa.yml` · Job ID `110284600807` · **failure** · Full log `/ci_context/logs/110284600807.log`

- **check-translations** — `.github/workflows/code-qa.yml` · Job ID `110284601094` · **success**

- **knip** — `.github/workflows/code-qa.yml` · Job ID `110284601099` · **success**

- **dependency-review** — `.github/workflows/code-qa.yml` · Job ID `110284601123` · **success**

- **invisible-chars** — `.github/workflows/code-qa.yml` · Job ID `110284601191` · **success**

- **compile** — `.github/workflows/code-qa.yml` · Job ID `110284601274` · **failure** · Full log `/ci_context/logs/110284601274.log`

- **platform-unit-test (ubuntu-latest)** — `.github/workflows/code-qa.yml` · Job ID `110284601390` · **failure** · Full log `/ci_context/logs/110284601390.log`

- **platform-unit-test (windows-latest)** — `.github/workflows/code-qa.yml` · Job ID `110284601601` · **cancelled**

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

