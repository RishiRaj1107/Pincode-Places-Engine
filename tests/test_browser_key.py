import httpx
from fastapi.testclient import TestClient
from app.main import app
from app.api import routes
from app.core.config import Settings
from app.adapters.places.google_places import GooglePlacesProvider


def test_browser_key_required_and_isolated(monkeypatch):
    settings = Settings(place_provider="google", boundary_provider="mock", google_api_key="")
    monkeypatch.setattr(routes, "get_settings", lambda: settings)
    routes.get_categories.cache_clear()
    routes.get_local_boundary.cache_clear()
    seen = set()

    def handler(request):
        seen.add(request.headers["X-Goog-Api-Key"])
        return httpx.Response(200, json={"places": []})

    def build(s, cats):
        client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        return GooglePlacesProvider(s.google_api_key, cats, client=client)

    monkeypatch.setattr(routes, "build_place_provider", build)
    try:
        with TestClient(app) as client:
            url = "/search?pincode=226010&keyword=medical+shop"
            assert client.get(url).status_code == 400
            for key in ("test-key-one", "test-key-two"):
                response = client.get(url, headers={"X-Google-API-Key": key})
                assert response.status_code == 200, response.text
                stats = response.json()["stats"]
                assert stats["max_calls"] == settings.default_max_calls
                assert stats["api_calls"] <= settings.default_max_calls
                assert "estimated_cost_usd" not in stats
            assert client.get(url).status_code == 400
            assert seen == {"test-key-one", "test-key-two"}
            assert client.get("/search/estimate").status_code == 404
            status = client.get("/api/status").json()
            assert "cost_per_call_usd" not in status
            assert "default_max_calls" not in status
            html = client.get("/").text
            for removed in ("estimateBtn", "confirmSpend", "estimated cost", "Default API call limit", "/search/estimate"):
                assert removed not in html
            assert '[s.api_calls, "API calls used"]' in html
    finally:
        routes.get_categories.cache_clear()
        routes.get_local_boundary.cache_clear()
