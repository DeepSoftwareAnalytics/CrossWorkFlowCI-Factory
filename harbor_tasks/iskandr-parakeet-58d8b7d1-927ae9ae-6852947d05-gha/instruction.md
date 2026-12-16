# Repair the failing CI checks in iskandr/parakeet

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **lint** — `.github/workflows/ci.yml` · Job ID `147163296578` · **success**

- **atomistic** — `.github/workflows/ci.yml` · Job ID `147163296769` · **success**

- **docs** — `.github/workflows/ci.yml` · Job ID `147163296876` · **success**

- **test (ubuntu-latest, py3.13)** — `.github/workflows/ci.yml` · Job ID `147163296945` · **failure** · Full log `/ci_context/logs/147163296945.log`

- **interop (pandas 3 / NumPy 2)** — `.github/workflows/ci.yml` · Job ID `147163296972` · **success**

- **test (macos-latest, py3.13)** — `.github/workflows/ci.yml` · Job ID `147163297030` · **failure** · Full log `/ci_context/logs/147163297030.log`

- **test (windows-latest, py3.12)** — `.github/workflows/ci.yml` · Job ID `147163297039` · **failure** · Full log `/ci_context/logs/147163297039.log`

- **test (windows-latest, py3.11)** — `.github/workflows/ci.yml` · Job ID `147163297066` · **failure** · Full log `/ci_context/logs/147163297066.log`

- **test (ubuntu-latest, py3.11)** — `.github/workflows/ci.yml` · Job ID `147163297079` · **failure** · Full log `/ci_context/logs/147163297079.log`

- **test (macos-latest, py3.12)** — `.github/workflows/ci.yml` · Job ID `147163297084` · **failure** · Full log `/ci_context/logs/147163297084.log`

- **test (ubuntu-latest, py3.14)** — `.github/workflows/ci.yml` · Job ID `147163297093` · **failure** · Full log `/ci_context/logs/147163297093.log`

- **test (windows-latest, py3.14)** — `.github/workflows/ci.yml` · Job ID `147163297098` · **failure** · Full log `/ci_context/logs/147163297098.log`

- **test (ubuntu-latest, py3.12)** — `.github/workflows/ci.yml` · Job ID `147163297099` · **failure** · Full log `/ci_context/logs/147163297099.log`

- **test (macos-latest, py3.14)** — `.github/workflows/ci.yml` · Job ID `147163297117` · **failure** · Full log `/ci_context/logs/147163297117.log`

- **test (macos-latest, py3.11)** — `.github/workflows/ci.yml` · Job ID `147163297124` · **failure** · Full log `/ci_context/logs/147163297124.log`

- **interop (pandas 2.2 / NumPy 2.0)** — `.github/workflows/ci.yml` · Job ID `147163297149` · **success**

- **test (windows-latest, py3.13)** — `.github/workflows/ci.yml` · Job ID `147163297160` · **failure** · Full log `/ci_context/logs/147163297160.log`

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

