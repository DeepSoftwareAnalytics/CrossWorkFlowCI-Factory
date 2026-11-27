"""Search active public typesetting, static-site and documentation repositories for multi-workflow PRs."""
from discover_library_cohort import run_cohort
repos="""
typst/typst typst/hayagriva typst/typstfmt typst/packages typst/codex
latex3/latex2e latex3/latex3 latex3/lualibs latex-lsp/texlab tectonic-typesetting/tectonic
KaTeX/KaTeX mathjax/MathJax-src mathjax/MathJax-docs matplotlib/matplotlib
sphinx-doc/sphinx executablebooks/MyST-Parser executablebooks/MyST-NB
mystmd/mystmd jupyter-book/jupyter-book readthedocs/sphinx_rtd_theme
squidfunk/mkdocs-material mkdocs/mkdocs mkdocstrings/mkdocstrings mkdocstrings/griffe
pradyunsg/furo sphinx-doc/alabaster pydata/pydata-sphinx-theme asottile/sphinxcontrib-spelling
asciidoctor/asciidoctor asciidoctor/asciidoctorj asciidoctor/asciidoctor-pdf
asciidoctor/asciidoctor.js asciidoc-py/asciidoc-py docutils/docutils
rust-lang/mdBook rust-lang/mdBook-i18n getzola/zola gohugoio/hugo
gohugoio/hugo-modules 11ty/eleventy jekyll/jekyll withastro/starlight
withastro/astro facebook/docusaurus vuejs/vitepress vuepress/core
docsifyjs/docsify gatsbyjs/gatsby metalsmith/metalsmith hexojs/hexo
quarto-dev/quarto-cli quarto-dev/quarto jgm/pandoc pandoc/lua-filters
weasyprint/weasyprint Kozea/WeasyPrint borb-pdf/borb pypdfium2-team/pypdfium2
py-pdf/pypdf reportlab/reportlab jsreport/jsreport react-pdf-viewer/react-pdf-viewer
foliojs/pdfkit pdfme/pdfme bpampuch/pdfmake parallax/jsPDF Vivliostyle/vivliostyle.js
""".split()
if __name__=='__main__':
    run_cohort(list(dict.fromkeys(r for r in repos if r!='weasyprint/weasyprint')),'publishing-tooling')
