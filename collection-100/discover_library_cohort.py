"""Prioritize cross-workflow partial fixes in language tooling and libraries."""
from concurrent.futures import ThreadPoolExecutor, as_completed
from linux_discovery import search
from mine_recent import check
from collect import H, ROOT, save
from audit import audit

repos="""
rubocop/rubocop rubocop/rubocop-rails rubocop/rubocop-rspec rubocop/rubocop-performance
rails/rails ruby/rubygems rspec/rspec factorybot/factory_bot sidekiq/sidekiq
jekyll/jekyll asciidoctor/asciidoctor Shopify/liquid rack/rack
hanami/hanami sequelpro/sequelpro jeremyevans/sequel
standardrb/standard pragmatic-bookshelf/ruby-compilers faker-ruby/faker
elixir-lang/elixir elixir-lang/elixir_sense phoenixframework/phoenix elixir-ecto/ecto elixir-ecto/ecto_sql
dashbitco/broadway livebook-dev/livebook phoenixframework/phoenix_live_view
ocaml/dune ocaml/merlin ocaml-ppx/ppxlib ocaml/opam
sbt/sbt typelevel/cats typelevel/cats-effect typelevel/fs2 scala-steward-org/scala-steward
kotlin/kotlinx.coroutines Kotlin/kotlinx.serialization detekt/detekt JetBrains/kotlin
stylelint/stylelint markdownlint/markdownlint unifiedjs/remark remarkjs/remark
changesets/changesets eslint/eslintrc typescript-eslint/typescript-eslint
readthedocs/readthedocs.org mkdocs/mkdocs sphinx-doc/sphinx-doc-translations
pallets/jinja pallet/pallets-sphinx-themes pallets/werkzeug sphinx-doc/sphinx
""".split()
# Use the canonical project names for renamed tooling.
replacements={'factorybot/factory_bot':'thoughtbot/factory_bot','elixir-lang/elixir_sense':'elixir-lsp/elixir_sense',
              'unifiedjs/remark':'unifiedjs/unified','pallet/pallets-sphinx-themes':'pallets/pallets-sphinx-themes'}
repos=[replacements.get(s,s) for s in repos if s not in ('pragmatic-bookshelf/ruby-compilers','sequelpro/sequelpro')]
def validate(r):
    path=H/'historical-evidence'/(r['repo'].replace('/','__')+'-'+r['pr'].rsplit('/',1)[1]+'.json')
    if path.is_file():return
    if r['type']=='swap':
        if r['later_green']:audit([r])
    else:check(r)
def run_cohort(repositories, label):
    rows=[];errors={}
    with ThreadPoolExecutor(5) as pool:
        submitted={pool.submit(search,s):s for s in repositories}
        for fut in as_completed(submitted):
            try:rows.extend(fut.result())
            except Exception as exc:errors[submitted[fut]]=str(exc)[:300]
    rows.sort(key=lambda r:(r['type']!='swap',-len(r['before']),r['repo'],r['pr']))
    save(ROOT/f'recent-90d/{label}-leads.json',rows)
    save(ROOT/f'recent-90d/{label}-errors.json',errors)
    print(len(rows),'leads across',len(repositories),'repositories',flush=True)
    with ThreadPoolExecutor(5) as pool:list(pool.map(validate,rows))

if __name__=='__main__':
    run_cohort(repos,'library-project')
