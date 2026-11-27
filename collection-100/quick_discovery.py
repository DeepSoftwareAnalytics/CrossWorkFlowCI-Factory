"""Collect recent merged PR histories from lightweight tools before scheduling any replay."""
from concurrent.futures import ThreadPoolExecutor, as_completed
from collections import Counter
import csv
from linux_discovery import search,cache
from collect import ROOT,save

repos="""
adrienverge/yamllint koalaman/shellcheck mvdan/sh rhysd/actionlint ludeeus/action-shellcheck
hadolint/hadolint editorconfig-checker/editorconfig-checker editorconfig/editorconfig-core-js
editorconfig/editorconfig-core-py igorshubovych/markdownlint-cli DavidAnson/markdownlint
DavidAnson/markdownlint-cli2 markdownlint/markdownlint markdown-it/markdown-it
markdown-it/markdown-it-py Python-Markdown/markdown PyCQA/docformatter PyCQA/pydocstyle
pycqa/isort pycqa/flake8 PyCQA/mccabe PyCQA/pycodestyle PyCQA/pyflakes
pre-commit/pre-commit pre-commit/pre-commit-hooks asottile/pyupgrade asottile/add-trailing-comma
asottile/reorder-python-imports asottile/yesqa asottile/seed-isort-config asottile/blacken-docs
python-attrs/attrs python-attrs/cattrs python-hyper/h11 python-hyper/h2
python-jsonschema/jsonschema python-jsonschema/referencing python-jsonschema/check-jsonschema
json-schema-org/JSON-Schema-Test-Suite json-schema-org/website learnbyexample/learn_gnugrep_ripgrep
yamlfmt/yamlfmt google/yamlfmt mikefarah/yq kislyuk/yq jqlang/jq itchyny/gojq
jmespath/jmespath.py jmespath/jmespath.js toml-lang/toml toml-lang/toml-test
taplo/taplo uiri/toml python-poetry/tomlkit hukkin/tomli hukkin/tomli-w
squidfunk/mkdocs-material mkdocs/mkdocs-redirects mkdocs/mkdocs-redirects-plugin
mkdocstrings/mkdocstrings mkdocstrings/griffe mkdocstrings/mkdocstrings-python
mkdocs/catalog mkdocs/mkdocs-get-deps readthedocs/sphinx_rtd_theme
sphinx-doc/sphinx-autobuild sphinx-doc/alabaster executablebooks/MyST-Parser
executablebooks/markdown-it-py executablebooks/mdit-py-plugins pradyunsg/furo
textlint/textlint remarkjs/remark-lint remarkjs/remark-gfm remarkjs/remark-rehype
rehypejs/rehype unifiedjs/unified wooorm/markdown-table markdownlint/markdownlint
numpydoc/numpydoc pytest-dev/pytest-cov pytest-dev/pytest-mock pytest-dev/pytest-timeout
pytest-dev/pytest-xdist pytest-dev/pluggy tox-dev/filelock tox-dev/platformdirs tox-dev/pyproject-api
pypa/packaging pypa/build pypa/pyproject-hooks pypa/readme_renderer
pypa/validate-pyproject PyCQA/flake8-bugbear hynek/build-and-inspect-python-package
typeddjango/django-stubs python/typeshed pytoolz/toolz
""".split()
def main():
    target=ROOT/'recent-90d/quick-search';target.mkdir(exist_ok=True)
    known={r['pr'].lower() for r in csv.DictReader((ROOT/'recent-90d/catalog.csv').open())}
    groups={};errors={}
    with ThreadPoolExecutor(8) as pool:
        futures={pool.submit(search,s):s for s in dict.fromkeys(repos)}
        for future in as_completed(futures):
            repo=futures[future]
            try:
                groups[repo]=[r for r in future.result() if r['pr'].lower() not in known]
                error=cache/repo.replace('/','__')/'request-error.json'
                if error.exists():errors[repo]=error.read_text()[:350]
            except Exception as exc:errors[repo]=str(exc)
            rows={r['pr'].lower():r for group in groups.values() for r in group}
            save(target/'leads.json',list(rows.values()))
            save(target/'search.json',dict(repositories_processed=len(groups.keys()|errors.keys()),
                 requested=len(futures),new_candidate_prs=len(rows),errors=errors,repository_lead_counts={k:len(v) for k,v in groups.items()}))
            if groups.get(repo):print(repo,len(groups[repo]),flush=True)
if __name__=='__main__':main()
