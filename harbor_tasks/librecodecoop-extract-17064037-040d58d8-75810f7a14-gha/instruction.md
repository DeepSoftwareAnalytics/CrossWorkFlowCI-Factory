# Repair the failing CI checks in LibreCodeCoop/extract

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **php8.3** — `.github/workflows/phpunit.yml` · Job ID `137236587982` · **failure** · Full log `/ci_context/logs/137236587982.log`

- **php8.5** — `.github/workflows/phpunit.yml` · Job ID `137236588275` · **failure** · Full log `/ci_context/logs/137236588275.log`

- **php8.4** — `.github/workflows/phpunit.yml` · Job ID `137236588422` · **failure** · Full log `/ci_context/logs/137236588422.log`

- **phpunit-summary** — `.github/workflows/phpunit.yml` · Job ID `137236748004` · **failure** · Full log `/ci_context/logs/137236748004.log`

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

