# Repair the failing CI checks in microsoft/markitdown

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **tests (ubuntu-latest, 3.11)** — `.github/workflows/tests.yml` · Job ID `143115942298` · **success**

- **mcp-tests (ubuntu-latest, 3.12)** — `.github/workflows/tests.yml` · Job ID `143115942509` · **success**

- **ocr-tests (windows-latest, 3.12)** — `.github/workflows/tests.yml` · Job ID `143115942599` · **failure** · Full log `/ci_context/logs/143115942599.log`

- **ocr-tests (ubuntu-latest, 3.14)** — `.github/workflows/tests.yml` · Job ID `143115942653` · **failure** · Full log `/ci_context/logs/143115942653.log`

- **ocr-tests (ubuntu-latest, 3.13)** — `.github/workflows/tests.yml` · Job ID `143115942682` · **failure** · Full log `/ci_context/logs/143115942682.log`

- **tests (ubuntu-latest, 3.14)** — `.github/workflows/tests.yml` · Job ID `143115942696` · **success**

- **tests (ubuntu-latest, 3.12)** — `.github/workflows/tests.yml` · Job ID `143115942699` · **success**

- **ocr-tests (windows-11-vs2026-arm, 3.12)** — `.github/workflows/tests.yml` · Job ID `143115942704` · **failure** · Full log `/ci_context/logs/143115942704.log`

- **mcp-tests (ubuntu-latest, 3.13)** — `.github/workflows/tests.yml` · Job ID `143115942707` · **success**

- **ocr-tests (ubuntu-latest, 3.10)** — `.github/workflows/tests.yml` · Job ID `143115942739` · **failure** · Full log `/ci_context/logs/143115942739.log`

- **tests (windows-latest, 3.12)** — `.github/workflows/tests.yml` · Job ID `143115942753` · **success**

- **mcp-tests (ubuntu-latest, 3.11)** — `.github/workflows/tests.yml` · Job ID `143115942759` · **success**

- **tests (ubuntu-latest, 3.10)** — `.github/workflows/tests.yml` · Job ID `143115942781` · **success**

- **ocr-tests (ubuntu-latest, 3.11)** — `.github/workflows/tests.yml` · Job ID `143115942805` · **failure** · Full log `/ci_context/logs/143115942805.log`

- **mcp-tests (ubuntu-latest, 3.14)** — `.github/workflows/tests.yml` · Job ID `143115942816` · **success**

- **tests (ubuntu-latest, 3.13)** — `.github/workflows/tests.yml` · Job ID `143115942826` · **success**

- **mcp-tests (windows-latest, 3.12)** — `.github/workflows/tests.yml` · Job ID `143115942861` · **success**

- **tests (windows-11-vs2026-arm, 3.12)** — `.github/workflows/tests.yml` · Job ID `143115942888` · **success**

- **ocr-tests (ubuntu-latest, 3.12)** — `.github/workflows/tests.yml` · Job ID `143115942904` · **failure** · Full log `/ci_context/logs/143115942904.log`

- **mcp-tests (ubuntu-latest, 3.10)** — `.github/workflows/tests.yml` · Job ID `143115942950` · **success**

- **mcp-tests (windows-11-vs2026-arm, 3.12)** — `.github/workflows/tests.yml` · Job ID `143115943112` · **success**

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

