"""Search tooling with separately executable data, rendering, serialization and runtime checks."""
from discover_library_cohort import run_cohort
repos="""
vega/vega vega/vega-lite altair-viz/altair bokeh/bokeh holoviz/holoviews
pyvista/pyvista vispy/vispy napari/napari manimCommunity/manim matplotlib/matplotlib plotly/plotly.py
observablehq/plot apache/echarts chartjs/Chart.js highcharts/highcharts ggplot2/ggplot2 tidyverse/ggplot2
r-lib/vctrs r-lib/rlang r-lib/cli tidyverse/dplyr tidyverse/tidyr tidyverse/readr
posit-dev/gt quarto-dev/quarto-cli pandoc/lua-filters jgm/pandoc typst/typst typst/hayagriva
zarr-developers/zarr-python pydata/sparse dask/dask distributed/distributed dask/distributed
Unidata/xarray-simlab pydata/xarray scipy/scipy scikit-image/scikit-image scikit-learn/scikit-learn
pola-rs/polars ibis-project/ibis sqlfluff/sqlfluff sqlglot/sqlglot
apache/arrow apache/datafusion delta-io/delta-rs duckdb/duckdb duckdb/duckdb-python
apache/parquet-java apache/parquet-testing parquet-go/parquet-go apache/arrow-go apache/arrow-rs
google/flatbuffers protocolbuffers/protobuf bufbuild/protocompile grpc/grpc-java
graphql/graphql-js graphql-java/graphql-java dotnet/efcore dotnet/roslyn Microsoft/kiota
""".split()
if __name__=='__main__':
    for alias in ['ggplot2/ggplot2','distributed/distributed','Unidata/xarray-simlab','sqlglot/sqlglot']:
        repos.remove(alias)
    repos+=['TobikoData/sqlglot','xarray-contrib/xarray-simlab']
    run_cohort(repos,'scientific-and-serialization')
