# Repair the failing CI checks in apimatic/apimatic-cli

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **ubuntu-latest / Node 22** — `.github/workflows/test.yml` · Job ID `144988244552` · **failure** · Full log `/ci_context/logs/144988244552.log`

- **windows-latest / Node 24** — `.github/workflows/test.yml` · Job ID `144988244632` · **failure** · Full log `/ci_context/logs/144988244632.log`

- **windows-latest / Node 22.14.0** — `.github/workflows/test.yml` · Job ID `144988244692` · **failure** · Full log `/ci_context/logs/144988244692.log`

- **windows-latest / Node 26** — `.github/workflows/test.yml` · Job ID `144988244728` · **failure** · Full log `/ci_context/logs/144988244728.log`

- **macos-latest / Node 26** — `.github/workflows/test.yml` · Job ID `144988244787` · **failure** · Full log `/ci_context/logs/144988244787.log`

- **macos-latest / Node 22.14.0** — `.github/workflows/test.yml` · Job ID `144988244800` · **failure** · Full log `/ci_context/logs/144988244800.log`

- **windows-latest / Node 22** — `.github/workflows/test.yml` · Job ID `144988244825` · **failure** · Full log `/ci_context/logs/144988244825.log`

- **macos-latest / Node 22** — `.github/workflows/test.yml` · Job ID `144988244834` · **failure** · Full log `/ci_context/logs/144988244834.log`

- **ubuntu-latest / Node 26** — `.github/workflows/test.yml` · Job ID `144988244847` · **failure** · Full log `/ci_context/logs/144988244847.log`

- **ubuntu-latest / Node 22.14.0** — `.github/workflows/test.yml` · Job ID `144988244870` · **failure** · Full log `/ci_context/logs/144988244870.log`

- **macos-latest / Node 24** — `.github/workflows/test.yml` · Job ID `144988244906` · **failure** · Full log `/ci_context/logs/144988244906.log`

- **ubuntu-latest / Node 24** — `.github/workflows/test.yml` · Job ID `144988245053` · **failure** · Full log `/ci_context/logs/144988245053.log`

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

