"""Bounded spatial correspondence with explicit metric projection."""

import json
import math
from pathlib import Path
from typing import Literal, Mapping

from pyproj import CRS, Transformer
from pyproj.exceptions import ProjError
from pydantic import Field
from shapely import STRtree, get_num_coordinates, transform
from shapely.errors import GEOSException
from shapely.geometry import shape

from hikari.acquisition.base import AcquisitionProvider
from hikari.datasets.profile import read_dataset
from hikari.inventory.workflow_adapters import OperatorConfig, OperatorDefinition


class VectorPolicy(OperatorConfig):
    operation: Literal["intersection", "point_in_polygon"]
    analysis_crs: str = Field(pattern=r"^EPSG:[0-9]{4,6}$")
    max_pairs: int = Field(default=5000, ge=1, le=20000, strict=True)


def _layer(path: Path, analysis: CRS, permitted: set[str]):
    dataset = read_dataset(path)
    if dataset.metadata.format != "geojson" or dataset.metadata.crs != "OGC:CRS84":
        raise ValueError("Supply a standard longitude/latitude GeoJSON feature collection.")
    if len(dataset.geometries) > 1000:
        raise ValueError("Use a bounded sample of at most 1,000 features per input.")
    transform_coordinates = Transformer.from_crs("OGC:CRS84", analysis, always_xy=True)
    shapes, issues, points = [], [], 0
    area = analysis.area_of_use
    for index, geometry in enumerate(dataset.geometries, 1):
        try:
            if geometry is None or not isinstance(geometry.get("type"), str) or geometry["type"] not in permitted:
                raise ValueError("Missing geometry or unsupported geometry type.")
            original = shape(geometry)
            points += get_num_coordinates(original)
            if original.is_empty or not original.is_valid or original.has_z:
                raise ValueError("Use valid, nonempty two-dimensional geometries.")
            x0, y0, x1, y1 = original.bounds
            if not (-180 <= x0 <= x1 <= 180 and -90 <= y0 <= y1 <= 90) or x1 - x0 >= 180:
                raise ValueError("Coordinate bounds are invalid or span the antimeridian.")
            if not area or not (area.west <= x0 <= x1 <= area.east and area.south <= y0 <= y1 <= area.north):
                raise ValueError("Feature is outside the projection's declared area of use.")
            projected = transform(original, transform_coordinates.transform, interleaved=False)
            if projected.is_empty or not projected.is_valid or not all(map(math.isfinite, projected.bounds)):
                raise ValueError("Projection produced unusable geometry.")
            shapes.append((index, projected))
        except (ValueError, TypeError, AttributeError, IndexError, GEOSException, ProjError) as exc:
            issues.append({"source_feature": index, "reason": str(exc)[:300]})
        if points > 150_000:
            raise ValueError("Vector input exceeds the coordinate processing limit.")
    return dataset.metadata.source_sha256, shapes, issues


def _compare(config: VectorPolicy, paths: Mapping[str, Path], *, workspace: Path,
             provider: AcquisitionProvider | None) -> dict[str, bytes]:
    analysis = CRS.from_user_input(config.analysis_crs)
    if not analysis.is_projected or len(analysis.axis_info) < 2 or any(
        axis.unit_conversion_factor != 1 for axis in analysis.axis_info[:2]
    ):
        raise ValueError("Use a projected CRS with metre axes appropriate to both layers.")
    polygons = {"Polygon", "MultiPolygon"}
    left_types = {"Point"} if config.operation == "point_in_polygon" else polygons
    left_hash, left, left_issues = _layer(paths["left"], analysis, left_types)
    right_hash, right, right_issues = _layer(paths["right"], analysis, polygons)
    matches, unmatched, tested_pairs = [], [], 0
    tree = STRtree([geometry for _, geometry in right])
    for left_index, left_geometry in left:
        found = False
        for index in sorted(tree.query(left_geometry)):
            tested_pairs += 1
            if tested_pairs > config.max_pairs:
                raise ValueError("Spatial correspondence exceeded the approved candidate pair limit.")
            right_index, right_geometry = right[index]
            if not right_geometry.intersects(left_geometry):
                continue
            found = True
            entry = {"left_feature": left_index, "right_feature": right_index}
            if config.operation == "intersection":
                entry["intersection_square_metres"] = left_geometry.intersection(right_geometry).area
            else:
                entry["relation"] = "interior" if right_geometry.contains(left_geometry) else "boundary"
            matches.append(entry)
        if not found:
            unmatched.append(left_index)
    report = {"operation": config.operation, "analysis_crs": config.analysis_crs,
              "left_sha256": left_hash, "right_sha256": right_hash, "matches": matches,
              "unmatched_left_features": unmatched, "left_issues": left_issues, "right_issues": right_issues,
              "candidate_pairs_examined": tested_pairs, "review_required": True,
              "limitations": ["Measurements use the configured projection. Correspondence does not establish scientific identity or allocation."]}
    return {"report": json.dumps(report, sort_keys=True, allow_nan=False).encode()}


VECTOR_OPERATORS = {
    "vector_spatial_analysis": OperatorDefinition(
        "vector_spatial_analysis", "1.0.0", VectorPolicy,
        {"left": ("geographic_dataset",), "right": ("geographic_dataset",)},
        {"report": "vector_spatial_report"}, _compare,
    ),
}
