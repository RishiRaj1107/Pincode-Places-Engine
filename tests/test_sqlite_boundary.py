import json
import sqlite3
from contextlib import closing

import pytest
from fastapi.testclient import TestClient
from shapely.geometry import Point

from app.adapters.boundaries.geojson_boundary import GeoJSONBoundaryProvider
from app.adapters.boundaries.sqlite_boundary import SQLiteBoundaryProvider
from app.api import routes
from app.core.config import Settings
from app.core.errors import BoundaryNotFound, ConfigError, ProviderError
from app.factory import build_boundary_provider
from app.main import app
from convert_to_sqlite import convert


def feature(props, x):
    return {
        "type": "Feature",
        "properties": props,
        "geometry": {"type": "Polygon", "coordinates": [[
            [x, 26.8], [x + 0.01, 26.8], [x + 0.01, 26.81],
            [x, 26.81], [x, 26.8],
        ]]},
    }


@pytest.fixture
def dataset(tmp_path):
    geojson = tmp_path / "source.json"
    db = tmp_path / "path with spaces.db"
    features = [
        feature({"Pincode": "226010", "source": "voronoi_from_post_offices"}, 81.0),
        feature({"PINCODE": 226010}, 81.01),
        feature({"pincode": "110001"}, 77.2),
    ]
    geojson.write_text(json.dumps({"type": "FeatureCollection", "features": features}, indent=2))
    assert convert(geojson, db) == 3
    return geojson, db


async def test_matches_geojson_including_duplicate_and_source(dataset):
    geojson, db = dataset
    old = GeoJSONBoundaryProvider(str(geojson))
    new = SQLiteBoundaryProvider(str(db))
    for pin in ("226010", "110001"):
        expected = await old.get_boundary(pin)
        actual = await new.get_boundary(pin)
        assert actual.polygon.equals(expected.polygon)
        assert actual.approximate == expected.approximate
        assert actual.source == (expected.source if expected.approximate else "sqlite_file")


async def test_missing_pin_and_parameterized_query(dataset):
    _, db = dataset
    provider = SQLiteBoundaryProvider(str(db))
    for code in ("999999", "' OR 1=1 --"):
        with pytest.raises(BoundaryNotFound):
            await provider.get_boundary(code)


async def test_missing_db_is_not_created(tmp_path):
    db = tmp_path / "missing.db"
    with pytest.raises(ConfigError):
        await SQLiteBoundaryProvider(str(db)).get_boundary("226010")
    assert not db.exists()


async def test_invalid_database_reports_provider_error(tmp_path):
    db = tmp_path / "invalid.db"
    db.write_text("not a database")
    with pytest.raises(ProviderError):
        await SQLiteBoundaryProvider(str(db)).get_boundary("226010")


def test_conversion_preserves_existing_database(dataset):
    source, db = dataset
    original = db.read_bytes()
    with pytest.raises(FileExistsError):
        convert(source, db)
    source.write_text('{"features":[{"properties":{}}]}')
    with pytest.raises(ValueError):
        convert(source, db, replace=True)
    assert db.read_bytes() == original


def test_index_used_and_readonly(dataset):
    _, db = dataset
    with closing(sqlite3.connect(db.as_uri() + "?mode=ro", uri=True)) as conn:
        plan = conn.execute(
            "EXPLAIN QUERY PLAN SELECT geometry, source FROM boundaries WHERE pincode=? ORDER BY id",
            ("226010",),
        ).fetchall()
        assert any("idx_pincode" in row[3] for row in plan)
        with pytest.raises(sqlite3.OperationalError):
            conn.execute("DELETE FROM boundaries")


async def test_bundled_database_boundary():
    provider = build_boundary_provider(Settings(boundary_provider="sqlite"))
    boundary = await provider.get_boundary("226010")
    assert boundary.polygon.covers(Point(81.000667, 26.837258))


def test_real_sqlite_with_mock_places_and_missing_geojson(monkeypatch):
    settings = Settings(place_provider="mock", boundary_provider="sqlite",
                        geojson_path="missing.geojson")
    monkeypatch.setattr(routes, "get_settings", lambda: settings)
    routes.get_categories.cache_clear()
    routes.get_local_boundary.cache_clear()
    routes.get_suggestions.cache_clear()
    try:
        with TestClient(app) as client:
            assert client.get("/api/status").json()["boundary_provider"] == "sqlite"
            response = client.get("/search?pincode=226010&keyword=medical+shop")
            assert response.status_code == 200, response.text
            result = response.json()
            assert result["boundary"]["source"] == "sqlite_file"
            assert result["stats"]["api_calls"] > 0
            assert "max_calls" not in result["stats"]
            assert client.get("/search?pincode=999999&keyword=medical+shop").status_code == 404
    finally:
        routes.get_categories.cache_clear()
        routes.get_local_boundary.cache_clear()
        routes.get_suggestions.cache_clear()
