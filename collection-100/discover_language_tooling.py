"""Find recent multi-workflow failures in parser generators, template engines and formatters."""
from discover_library_cohort import run_cohort

repos="""
tree-sitter/tree-sitter tree-sitter/tree-sitter-typescript tree-sitter/tree-sitter-rust tree-sitter/tree-sitter-cpp
tree-sitter/tree-sitter-javascript tree-sitter/tree-sitter-python tree-sitter/tree-sitter-go lezer-parser/generator
antlr/antlr4 antlr/grammars-v4 javacc/javacc javaparser/javaparser nikic/PHP-Parser
PEGjs/pegjs peggyjs/peggy pest-parser/pest lalrpop/lalrpop rust-bakery/nom winnow-rs/winnow
lark-parser/lark pyparsing/pyparsing ohmjs/ohm Chevrotain/chevrotain
handlebars-lang/handlebars.js Handlebars-Net/Handlebars.Net Shopify/liquid Shopify/liquid-c
scriban/scriban rinja-rs/askama Keats/tera mitsuhiko/minijinja pallets/jinja
twigphp/Twig nunjucks/nunjucks pebbletemplates/pebble freemarker/freemarker
mvdan/sh shellspec/shellspec editorconfig/editorconfig-core-c editorconfig/editorconfig-core-js
standardrb/standard rubocop/rubocop rubocop/rubocop-ast prettier/plugin-php
jhipster/prettier-java prettier/prettier-plugin-ruby google/google-java-format
ktlint/ktlint scalameta/scalafmt LuaLS/lua-language-server JohnnyMorganz/StyLua
tamasfe/taplo dprint/dprint sqlfluff/sqlfluff duckdb/duckdb-sqlite
sql-formatter-org/sql-formatter mozilla/mozjpeg jgm/pandoc-hs lua/lua
""".split()
if __name__=='__main__':
    run_cohort(repos,'language-tooling')
