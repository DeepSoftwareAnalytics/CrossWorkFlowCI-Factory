# Repair the failing CI checks in nowledge-co/community

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **ubuntu-latest** — `.github/workflows/codex-plugin.yml` · Job ID `125757890572` · **failure** · Full log `/ci_context/logs/125757890572.log`

- **windows-latest** — `.github/workflows/codex-plugin.yml` · Job ID `125757890859` · **failure** · Full log `/ci_context/logs/125757890859.log`

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

