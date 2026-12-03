import json

import pytest
from pydantic import ValidationError

from hikari.datasets.raster import RASTER_OPERATORS, RasterSpatialConfig


CENTER_GRID = """NCOLS 2
NROWS 2
XLLCENTER 200
YLLCENTER 100
CELLSIZE 10
NODATA_value -9999
1 -9999
3 4
"""


def _analyze(tmp_path, content, **policy):
    source = tmp_path / "test.asc"
    source.write_text(content, encoding="ascii")
    adapter = RASTER_OPERATORS["raster_spatial_analysis"]
    config = RasterSpatialConfig.model_validate({"grid_crs": "EPSG:3857", **policy})
    return json.loads(adapter.execute(config, {"raster": source}, workspace=tmp_path, provider=None)["report"])


def test_center_origin_north_to_south_cells_and_half_open_outer_bounds(tmp_path):
    report = _analyze(tmp_path, CENTER_GRID, sample_points=[
        {"point_id": "lower-corner", "x": 195, "y": 95},
        {"point_id": "internal-edge", "x": 205, "y": 105},
        {"point_id": "upper-edge", "x": 200, "y": 115},
        {"point_id": "right-edge", "x": 215, "y": 100},
    ])
    assert report["grid"]["extent"] == {"west": "195", "south": "95", "east": "215", "north": "115"}
    assert report["grid"]["grid_crs"] == "EPSG:3857"
    assert report["grid"]["origin_reference"] == "center"
    assert report["counts"] == {"cell_count": 4, "nodata_count": 1, "valid_value_count": 3}
    assert report["range"] == {"minimum": "1", "maximum": "4"}
    assert [(sample["status"], sample["row"], sample["column"], sample["value"]) for sample in report["samples"]] == [
        ("value", 2, 1, "3"), ("nodata", 1, 2, None), ("outside", None, None, None), ("outside", None, None, None),
    ]


def test_corner_origin_with_no_valid_values(tmp_path):
    grid = CENTER_GRID.replace("CENTER", "CORNER").replace("1 -9999\n3 4", "-9999 -9999\n-9999 -9999")
    report = _analyze(tmp_path, grid)
    assert report["grid"]["extent"]["west"] == "200"
    assert report["counts"]["nodata_count"] == 4
    assert report["range"] == {"minimum": None, "maximum": None}


@pytest.mark.parametrize(("from_text", "to_text", "error"), [
    ("YLLCENTER", "YLLCORNER", "matching origin"), ("NROWS 2", "NROWS 3", "row 3"),
    ("3 4", "3 4 5", "row 2"), ("CELLSIZE 10", "CELLSIZE 0", "positive"),
    ("3 4", "3 NaN", "finite"), ("3 4", "3 4\n9 9", "more rows"),
    ("NCOLS 2", "NCOLS 250001", "cell limit"),
])
def test_malformed_or_oversized_grid_fails_without_partial_scientific_results(tmp_path, from_text, to_text, error):
    with pytest.raises(ValueError, match=error):
        _analyze(tmp_path, CENTER_GRID.replace(from_text, to_text))


def test_raster_requires_declared_crs_and_unique_finite_sample_points(tmp_path):
    point = {"point_id": "s1", "x": 195, "y": 95}
    with pytest.raises(ValidationError):
        RasterSpatialConfig.model_validate({"sample_points": [point]})
    with pytest.raises(ValidationError, match="distinct"):
        RasterSpatialConfig.model_validate({"grid_crs": "EPSG:3857", "sample_points": [point, point]})
    with pytest.raises(ValidationError):
        RasterSpatialConfig.model_validate({"grid_crs": "EPSG:3857", "sample_points": [{**point, "x": "Infinity"}]})
    with pytest.raises(ValueError, match="two-dimensional horizontal"):
        _analyze(tmp_path, CENTER_GRID, grid_crs="EPSG:4978")
