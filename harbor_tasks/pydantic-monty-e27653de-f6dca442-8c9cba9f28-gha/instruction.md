# Repair the failing CI checks in pydantic/monty

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **miri** — `.github/workflows/ci.yml` · Job ID `111990673605` · **success**

- **lint** — `.github/workflows/ci.yml` · Job ID `111990673886` · **success**

- **test python 3.10** — `.github/workflows/ci.yml` · Job ID `111990673921` · **success**

- **build-sdist** — `.github/workflows/ci.yml` · Job ID `111990673979` · **success**

- **test-python-coverage** — `.github/workflows/ci.yml` · Job ID `111990673990` · **success**

- **bench-test** — `.github/workflows/ci.yml` · Job ID `111990673992` · **success**

- **fuzz tokens_input_panic** — `.github/workflows/ci.yml` · Job ID `111990673998` · **success**

- **test rust on windows-latest** — `.github/workflows/ci.yml` · Job ID `111990673999` · **failure** · Full log `/ci_context/logs/111990673999.log`

- **test-rust** — `.github/workflows/ci.yml` · Job ID `111990674007` · **success**

- **build wasm** — `.github/workflows/ci.yml` · Job ID `111990674086` · **success**

- **test python 3.11** — `.github/workflows/ci.yml` · Job ID `111990674097` · **success**

- **test python 3.14t** — `.github/workflows/ci.yml` · Job ID `111990674101` · **success**

- **test-rust-crates** — `.github/workflows/ci.yml` · Job ID `111990674105` · **failure** · Full log `/ci_context/logs/111990674105.log`

- **test python 3.14** — `.github/workflows/ci.yml` · Job ID `111990674112` · **success**

- **test JS on macos-latest - node@22** — `.github/workflows/ci.yml` · Job ID `111990674125` · **failure** · Full log `/ci_context/logs/111990674125.log`

- **test rust on macos-latest** — `.github/workflows/ci.yml` · Job ID `111990674140` · **failure** · Full log `/ci_context/logs/111990674140.log`

- **test JS on windows-latest - node@20** — `.github/workflows/ci.yml` · Job ID `111990674160` · **failure** · Full log `/ci_context/logs/111990674160.log`

- **test python 3.15t** — `.github/workflows/ci.yml` · Job ID `111990674163` · **success**

- **test python 3.13** — `.github/workflows/ci.yml` · Job ID `111990674171` · **success**

- **test JS on windows-latest - node@22** — `.github/workflows/ci.yml` · Job ID `111990674198` · **failure** · Full log `/ci_context/logs/111990674198.log`

- **test JS on macos-latest - node@20** — `.github/workflows/ci.yml` · Job ID `111990674204` · **failure** · Full log `/ci_context/logs/111990674204.log`

- **test python 3.12** — `.github/workflows/ci.yml` · Job ID `111990674272` · **success**

- **test JS on ubuntu-latest - node@22** — `.github/workflows/ci.yml` · Job ID `111990674273` · **failure** · Full log `/ci_context/logs/111990674273.log`

- **test python 3.15** — `.github/workflows/ci.yml` · Job ID `111990674296` · **success**

- **test JS on ubuntu-latest - node@20** — `.github/workflows/ci.yml` · Job ID `111990674425` · **failure** · Full log `/ci_context/logs/111990674425.log`

- **build on ${{ matrix.os }} (${{ matrix.target }} - ${{ (matrix.manylinux || 'auto') }})** — `.github/workflows/ci.yml` · Job ID `111990675864` · **skipped**

- **build JS addon - ${{ matrix.settings.triple }}** — `.github/workflows/ci.yml` · Job ID `111990675925` · **skipped**

- **test build on ${{ matrix.os }}** — `.github/workflows/ci.yml` · Job ID `111990676237` · **skipped**

- **test build on ${{ matrix.target }}** — `.github/workflows/ci.yml` · Job ID `111990676916` · **skipped**

- **inspect-python-assets** — `.github/workflows/ci.yml` · Job ID `111991336438` · **skipped**

- **assemble JS packages** — `.github/workflows/ci.yml` · Job ID `111993897806` · **skipped**

- **test browser** — `.github/workflows/ci.yml` · Job ID `111993898635` · **success**

- **test packed JS package in browser** — `.github/workflows/ci.yml` · Job ID `111993915210` · **skipped**

- **test ${{ matrix.platform.triple }} JS package on node@${{ matrix.node }}** — `.github/workflows/ci.yml` · Job ID `111993916010` · **skipped**

- **coverage-upload** — `.github/workflows/ci.yml` · Job ID `111994140875` · **skipped**

- **check** — `.github/workflows/ci.yml` · Job ID `111996473491` · **failure** · Full log `/ci_context/logs/111996473491.log`

- **publish-docs** — `.github/workflows/ci.yml` · Job ID `111996536538` · **skipped**

- **release to PyPI** — `.github/workflows/ci.yml` · Job ID `111996537011` · **skipped**

- **Release to NPM** — `.github/workflows/ci.yml` · Job ID `111996537278` · **skipped**

- **release to crates.io** — `.github/workflows/ci.yml` · Job ID `111996538586` · **skipped**

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

