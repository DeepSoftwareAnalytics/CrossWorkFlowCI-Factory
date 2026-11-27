"""Look for multi-workflow PRs in active R libraries and cross-language build tooling."""
from concurrent.futures import ThreadPoolExecutor, as_completed
from linux_discovery import search
from mine_recent import check
from collect import ROOT, save

repos = """
r-lib/roxygen2 r-lib/pkgdown r-lib/testthat r-lib/pkgbuild r-lib/pkgload r-lib/cli
r-lib/devtools r-lib/rlang r-lib/vctrs r-lib/usethis r-lib/covr r-lib/pak
r-lib/httr2 r-lib/withr yihui/knitr rstudio/rmarkdown rstudio/shiny rstudio/bslib
rstudio/renv rstudio/tinytex tidymodels/recipes tidymodels/tune tidymodels/parsnip
tidyverse/readr tidyverse/tidyr tidyverse/dplyr tidyverse/stringr tidyverse/lubridate
pandas-dev/pandas-stubs pypa/hatch pypa/flit pypa/pipx tox-dev/tox python-poetry/poetry-core
mesonbuild/meson ninja-build/ninja gradle/gradle apache/maven apache/maven-surefire
pantsbuild/pants bazelbuild/rules_go bazelbuild/rules_python aspect-build/rules_js
pnpm/pnpm yarnpkg/berry rust-lang/cargo rust-lang/rustfmt haskell/cabal
swiftlang/swift-package-manager dart-lang/build julia-actions/julia-buildpkg
""".split()
if __name__=='__main__':
    rows=[]
    errors={}
    with ThreadPoolExecutor(5) as pool:
        futures={pool.submit(search,s):s for s in repos}
        for fut in as_completed(futures):
            try:rows.extend(fut.result())
            except Exception as e:errors[futures[fut]]=str(e)[:200]
    rows.sort(key=lambda r:(r['repo'],r['pr']))
    save(ROOT/'recent-90d/r-build-tool-leads.json',rows)
    save(ROOT/'recent-90d/r-build-tool-errors.json',errors)
    print('repositories',len(repos),'leads',len(rows),'errors',len(errors),flush=True)
    with ThreadPoolExecutor(5) as pool:
        list(pool.map(check,[r for r in rows if r['type']=='multi_repair']))
