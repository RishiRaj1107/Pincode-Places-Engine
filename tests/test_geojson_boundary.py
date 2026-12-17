import json
from pathlib import Path

import pytest

from app.adapters.boundaries.geojson_boundary import GeoJSONBoundaryProvider
from app.core.config import Settings
from app.core.errors import BoundaryNotFound
from shapely.geometry import Point


def ring(x, y, d=0.01):
    return [[[x, y], [x + d, y], [x + d, y + d], [x, y + d], [x, y]]]


def feat(props, x, y):
    return {"type": "Feature", "properties": props, "geometry": {"type": "Polygon", "coordinates": ring(x, y)}}


async def test_merges_multi_feature_pincode_and_flags_exact(tmp_path):
    gj = {"type": "FeatureCollection", "features": [
        feat({"Pincode": 226010}, 81.0, 26.8), feat({"PINCODE": "226010"}, 81.01, 26.8),
        feat({"pincode": "110001"}, 77.2, 28.6)]}
    f = tmp_path / "p.geojson"
    f.write_text(json.dumps(gj))
    prov = GeoJSONBoundaryProvider(str(f))
    b = await prov.get_boundary("226010")
    assert b.source == "geojson_file" and not b.approximate
    assert b.polygon.area == pytest.approx(0.0002, rel=1e-6)
    with pytest.raises(BoundaryNotFound):
        await prov.get_boundary("999999")


async def test_voronoi_source_is_flagged_approximate(tmp_path):
    gj = {"type": "FeatureCollection", "features": [
        feat({"Pincode": "226010", "source": "voronoi_from_post_offices"}, 81.0, 26.8)]}
    f = tmp_path / "v.geojson"
    f.write_text(json.dumps(gj))
    b = await GeoJSONBoundaryProvider(str(f)).get_boundary("226010")
    assert b.approximate and b.source == "post_office_voronoi"


async def test_bundled_data_file_has_lucknow_226010():
    path = Settings.from_env().geojson_path
    if not Path(path).is_file():
        pytest.skip("Original GeoJSON is optional for SQLite deployment")
    b = await GeoJSONBoundaryProvider(path).get_boundary("226010")
    assert b.polygon.covers(Point(81.000667, 26.837258))  # Gomtinagar post office
