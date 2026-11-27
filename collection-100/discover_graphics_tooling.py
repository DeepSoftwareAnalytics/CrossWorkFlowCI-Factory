"""Mine independent CI runs in typography, document rendering and graphics tooling."""
from discover_library_cohort import run_cohort

repos = """
fonttools/fonttools googlefonts/fontmake fonttools/ufoLib2 fonttools/skia-pathops
googlefonts/fontbakery googlefonts/gftools googlefonts/glyphsLib googlefonts/nanoemoji
googlefonts/fontations googlefonts/fontc googlefonts/axisregistry harfbuzz/harfbuzz
harfbuzz/harfrust linebender/kurbo linebender/peniko linebender/parley
linebender/vello linebender/tiny-skia linebender/resvg
typst/typst-assets typst/codex Myriad-Dreamin/typst.ts Myriad-Dreamin/tinymist
Kozea/WeasyPrint Kozea/CairoSVG Kozea/tinycss2 Kozea/cssselect2
pymupdf/PyMuPDF py-pdf/pypdf foliojs/pdfkit Hopding/pdf-lib bpampuch/pdfmake
mozilla/pdf.js apache/pdfbox itext/itext-java asciidoctor/asciidoctor-pdf
mermaid-js/mermaid mermaid-js/mermaid-cli plantuml/plantuml terrastruct/d2
squidfunk/mkdocs-material facelessuser/mkdocs-material-extensions DioxusLabs/taffy
plotly/plotly.js ecomfe/zrender apache/echarts recharts/recharts plouc/nivo
observablehq/plot rough-stuff/rough fabricjs/fabric.js svg/svgo
svgdotjs/svg.js pixijs/pixijs paperjs/paper.js konvajs/konva
""".split()

if __name__=='__main__':
    run_cohort(repos,'graphics-tooling')
