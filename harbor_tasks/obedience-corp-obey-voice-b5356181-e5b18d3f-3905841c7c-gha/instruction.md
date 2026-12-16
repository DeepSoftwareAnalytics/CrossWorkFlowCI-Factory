# Repair the failing CI checks in Obedience-Corp/obey-voice

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **Voiceflow (Linux)** — `.github/workflows/ci.yml` · Job ID `136737181532` · **success**

- **Relocatable Linux artifact** — `.github/workflows/ci.yml` · Job ID `136737181646` · **success**

- **Desktop (Linux)** — `.github/workflows/ci.yml` · Job ID `136737181649` · **success**

- **lint** — `.github/workflows/ci.yml` · Job ID `136737181660` · **failure** · Full log `/ci_context/logs/136737181660.log`

- **Decision owner lifecycle (ubuntu-24.04)** — `.github/workflows/ci.yml` · Job ID `136737181682` · **success**

- **Desktop archive (macOS)** — `.github/workflows/ci.yml` · Job ID `136737181686` · **success**

- **Container integration (Linux)** — `.github/workflows/ci.yml` · Job ID `136737181746` · **success**

- **Test (Linux)** — `.github/workflows/ci.yml` · Job ID `136737181779` · **failure** · Full log `/ci_context/logs/136737181779.log`

- **Decision owner lifecycle (macos-latest)** — `.github/workflows/ci.yml` · Job ID `136737181837` · **success**

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

