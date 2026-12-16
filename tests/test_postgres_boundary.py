from unittest.mock import AsyncMock

import psycopg
import pytest
from fastapi.testclient import TestClient
from shapely.geometry import box, mapping

from app.adapters.boundaries.postgres_boundary import PostgresBoundaryProvider
from app.api import routes
from app.core.config import Settings
from app.core.errors import BoundaryNotFound, ConfigError, ProviderError
from app.factory import build_boundary_provider
from app.main import app

URL = "postgresql://user:fake-password@localhost/db"


class AsyncContext:
    def __init__(self, obj):
        self.obj = obj

    async def __aenter__(self):
        return self.obj

    async def __aexit__(self, *args):
        return False


def mock_database(monkeypatch, rows):
    cursor = AsyncMock()
    cursor.fetchall.return_value = rows

    class Connection:
        def cursor(self):
            return AsyncContext(cursor)

    connect = AsyncMock(return_value=AsyncContext(Connection()))
    monkeypatch.setattr(psycopg.AsyncConnection, "connect", connect)
    return connect, cursor


@pytest.mark.asyncio
async def test_indexed_lookup_and_merge(monkeypatch):
    a, b = box(73, 18, 74, 19), box(74, 18, 75, 19)
    connect, cursor = mock_database(
        monkeypatch, [(mapping(a), None), (mapping(b), None)]
    )
    boundary = await PostgresBoundaryProvider(URL).get_boundary("411057")
    assert boundary.polygon.equals(a.union(b))
    assert (boundary.pincode, boundary.source, boundary.approximate) == (
        "411057", "postgres", False
    )
    sql, params = cursor.execute.call_args.args
    assert "WHERE b.pincode = %s" in sql
    assert "to_jsonb(b)->>'source'" in sql
    assert params == ("411057",)
    connect.assert_awaited_once_with(URL, connect_timeout=15, sslmode="require")


@pytest.mark.asyncio
async def test_approximation_metadata_when_present(monkeypatch):
    mock_database(monkeypatch, [(mapping(box(73, 18, 74, 19)),
                                "voronoi_from_post_offices")])
    boundary = await PostgresBoundaryProvider(URL).get_boundary("411057")
    assert boundary.approximate
    assert boundary.source == "post_office_voronoi"


@pytest.mark.asyncio
async def test_missing_boundary(monkeypatch):
    mock_database(monkeypatch, [])
    with pytest.raises(BoundaryNotFound):
        await PostgresBoundaryProvider(URL).get_boundary("411057")


@pytest.mark.asyncio
async def test_database_error_does_not_expose_credentials(monkeypatch):
    monkeypatch.setattr(psycopg.AsyncConnection, "connect",
                        AsyncMock(side_effect=psycopg.OperationalError(URL)))
    with pytest.raises(ProviderError) as exc:
        await PostgresBoundaryProvider(URL).get_boundary("411057")
    assert URL not in str(exc.value)


def test_factory_and_config(monkeypatch):
    monkeypatch.setenv("BOUNDARY_PROVIDER", "POSTGRES")
    monkeypatch.setenv("DATABASE_URL", URL)
    s = Settings.from_env()
    assert isinstance(build_boundary_provider(s), PostgresBoundaryProvider)
    assert URL not in repr(s)
    with pytest.raises(ConfigError):
        build_boundary_provider(s.model_copy(update={"database_url": ""}))


def test_search_endpoint_postgres_without_geojson(monkeypatch):
    mock_database(monkeypatch, [(mapping(box(80.99, 26.8, 81.0, 26.81)), None)])
    settings = Settings(place_provider="mock", boundary_provider="postgres",
                        database_url=URL, geojson_path="missing.geojson",
                        default_max_calls=2)
    monkeypatch.setattr(routes, "get_settings", lambda: settings)
    routes.get_categories.cache_clear()
    routes.get_local_boundary.cache_clear()
    routes.get_suggestions.cache_clear()
    try:
        with TestClient(app) as client:
            assert client.get("/api/status").json()["boundary_provider"] == "postgres"
            response = client.get("/search?pincode=226010&keyword=medical+shop")
            assert response.status_code == 200, response.text
            assert response.json()["boundary"]["source"] == "postgres"
    finally:
        routes.get_categories.cache_clear()
        routes.get_local_boundary.cache_clear()
        routes.get_suggestions.cache_clear()
