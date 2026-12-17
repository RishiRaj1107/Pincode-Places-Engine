import asyncio
import logging

import httpx
import pytest
from fastapi.testclient import TestClient

from app.adapters.boundaries.geocoding_bbox import GeocodingBBoxBoundaryProvider
from app.adapters.places.google_places import GooglePlacesProvider
from app.api import routes
from app.core.config import Settings
from app.core.errors import SearchTimeout
from app.main import app
from tests.contract.test_place_provider_contract import GOOGLE_FIXTURE

SECRET = "test-secret-browser-key"
URL = "/search?pincode=226010&keyword=medical+shop"
HEADERS = {"X-Google-API-Key": SECRET}


@pytest.fixture
def setup_api(monkeypatch):
    settings = Settings(place_provider="google", boundary_provider="mock",
                        max_concurrency=2, search_timeout_s=3)

    def setup(handler, **updates):
        configured = settings.model_copy(update=updates)
        monkeypatch.setattr(routes, "get_settings", lambda: configured)

        def build(s, cats):
            return GooglePlacesProvider(s.google_api_key, cats, client=httpx.AsyncClient(
                transport=httpx.MockTransport(handler)))

        monkeypatch.setattr(routes, "build_place_provider", build)
        return configured

    for cached in (routes.get_categories, routes.get_local_boundary, routes.get_suggestions):
        cached.cache_clear()
    yield setup
    for cached in (routes.get_categories, routes.get_local_boundary, routes.get_suggestions):
        cached.cache_clear()


@pytest.mark.parametrize("status,expected", [(429, 429), (403, 403), (503, 503), (400, 502)])
def test_meaningful_http_errors_and_no_secret(setup_api, caplog, status, expected):
    calls = []

    def fail(request):
        calls.append(request)
        return httpx.Response(status, headers={"Retry-After": "60"}, text=SECRET)

    setup_api(fail, max_concurrency=1)
    with caplog.at_level(logging.INFO), TestClient(app) as client:
        response = client.get(URL, headers=HEADERS)
    assert response.status_code == expected
    assert response.json()["detail"]
    assert SECRET not in response.text and SECRET not in caplog.text
    assert len(calls) == 1


def test_partial_search_http_200_warning_and_count(setup_api):
    calls = []

    def handle(request):
        calls.append(request)
        if len(calls) == 1:
            return httpx.Response(200, json=GOOGLE_FIXTURE)
        return httpx.Response(429, headers={"Retry-After": "60"})

    setup_api(handle, max_concurrency=1)
    with TestClient(app) as client:
        response = client.get(URL, headers=HEADERS)
    assert response.status_code == 200
    result = response.json()
    assert result["places"] and result["stats"]["truncated"]
    assert result["stats"]["api_calls"] == len(calls) == 2
    assert any("quota" in warning.lower() and "incomplete" in warning.lower()
               for warning in result["warnings"])


def test_deadline_before_success_returns_504(setup_api):
    async def slow(request):
        await asyncio.sleep(5)
        return httpx.Response(200, json=GOOGLE_FIXTURE)

    setup_api(slow, search_timeout_s=0.1)
    with TestClient(app) as client:
        response = client.get(URL, headers=HEADERS)
    assert response.status_code == 504


async def test_shared_limit_across_simultaneous_searches(setup_api):
    active = peak = total = 0

    async def handle(request):
        nonlocal active, peak, total
        total += 1
        active += 1
        peak = max(peak, active)
        try:
            await asyncio.sleep(0.025)
            return httpx.Response(200, json={"places": []})
        finally:
            active -= 1

    setup_api(handle, max_concurrency=2)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                                 base_url="http://test") as client:
        responses = await asyncio.gather(
            client.get(URL, headers=HEADERS), client.get(URL, headers=HEADERS))
    assert all(r.status_code == 200 for r in responses)
    assert peak == 2 and active == 0
    assert total == sum(r.json()["stats"]["api_calls"] for r in responses)
    assert all(r.json()["stats"]["api_calls"] > 4 and not r.json()["stats"]["truncated"]
               for r in responses)


async def test_boundary_lookup_timeout(service, monkeypatch):
    async def slow(pincode):
        await asyncio.sleep(5)

    service.s = service.s.model_copy(update={"search_timeout_s": 0.05})
    monkeypatch.setattr(service.boundaries, "get_boundary", slow)
    with pytest.raises(SearchTimeout):
        await service.search("226010", "medical shop")


async def test_geocoding_fallback_attempt_is_counted(service):
    calls = []

    def geocode(request):
        calls.append(request)
        return httpx.Response(200, json={"status": "OK", "results": [{
            "geometry": {"viewport": {"southwest": {"lat": 26.80, "lng": 80.95},
                                      "northeast": {"lat": 26.88, "lng": 81.05}}}}]})

    service.s = service.s.model_copy(update={"boundary_provider": "geocoding"})
    service.boundaries = GeocodingBBoxBoundaryProvider(SECRET, client=httpx.AsyncClient(
        transport=httpx.MockTransport(geocode)))
    try:
        result = await service.search("226010", "medical shop")
        assert len(calls) == 1 and service.places.calls > 0
        assert result.stats.api_calls == service.places.calls + 1
        assert result.boundary.approximate
    finally:
        await service.boundaries.aclose()


async def test_geocoding_error_does_not_expose_key(caplog):
    from app.core.errors import ProviderAuthError

    caplog.set_level(logging.DEBUG)
    provider = GeocodingBBoxBoundaryProvider(SECRET, client=httpx.AsyncClient(
        transport=httpx.MockTransport(lambda req: httpx.Response(
            200, json={"status": "REQUEST_DENIED", "error_message": SECRET}))))
    try:
        with pytest.raises(ProviderAuthError) as exc:
            await provider.get_boundary("226010")
        assert SECRET not in str(exc.value) and SECRET not in caplog.text
        assert SECRET not in repr(Settings(google_api_key=SECRET))
    finally:
        await provider.aclose()


def test_large_google_search_has_no_request_cap(setup_api, monkeypatch):
    from shapely.geometry import box
    from app.adapters.boundaries.mock_boundary import MockBoundaryProvider
    from app.ports.boundary_provider import Boundary
    from app.services.grid_engine import coarse_cells

    polygon = box(80.0, 26.0, 80.6, 26.6)

    async def large_boundary(self, pincode):
        return Boundary(pincode, polygon, "mock", False)

    monkeypatch.setattr(MockBoundaryProvider, "get_boundary", large_boundary)
    calls = 0

    def handle(request):
        nonlocal calls
        calls += 1
        return httpx.Response(200, json={"places": []})

    settings = setup_api(handle, max_concurrency=5, search_timeout_s=15)
    expected = len(coarse_cells(polygon, settings.coarse_cell_m))
    assert expected > 1000
    with TestClient(app) as client:
        response = client.get(URL + "&max_calls=1", headers=HEADERS)
        schema = client.get("/openapi.json").json()
    assert response.status_code == 200, response.text
    stats = response.json()["stats"]
    assert calls == stats["api_calls"] == expected
    assert not stats["truncated"] and "max_calls" not in stats
    params = schema["paths"]["/search"]["get"]["parameters"]
    assert all(p["name"] != "max_calls" for p in params)
