"""Search geospatial tools, data formats and text-processing projects for recent multi-workflow repairs."""
from discover_library_cohort import run_cohort

projects = """
OSGeo/gdal OSGeo/PROJ libgeos/geos rasterio/rasterio pyproj4/pyproj
geopandas/geopandas shapely/shapely pydata/xarray pydata/sparse
scikit-image/scikit-image imageio/imageio pyvista/pyvista holoviz/geoviews
qgis/QGIS maplibre/maplibre-gl-js maplibre/maplibre-native turfjs/turf
openlayers/openlayers locationtech/jts PostgREST/postgrest
geoarrow/geoarrow-rs georust/geo georust/geozero georust/gdal
apache/sedona geopandas/pyogrio bastibe/python-soundfile
rapidsai/cudf duckdb/duckdb-spatial apache/arrow-rs apache/parquet-format
jgm/pandoc danfis/libccd assimp/assimp
pymupdf/PyMuPDF python-pillow/Pillow py-pdf/pypdf
hynek/structlog Textualize/textual pydantic/pydantic-settings
pola-rs/polars-xdt duckdb/duckdb-python ibis-project/ibis
""".split()
if __name__=='__main__':
    run_cohort(projects, 'geospatial-and-data-formats')
