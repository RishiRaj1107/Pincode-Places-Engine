import json

import httpx
import pytest

from app.adapters.places.google_places import GooglePlacesProvider
from app.adapters.places.mock_provider import MockPlaceProvider
from app.core.categories import CategoryMapper
from app.core.config import Settings
from app.core.geo import Cell
from app.core.models import Place, Query

GOOGLE_FIXTURE = {"places": [{
    "id": "ChIJ1", "displayName": {"text": "City Medicos"},
    "formattedAddress": "12 Main Rd, Lucknow, Uttar Pradesh 226010, India",
    "location": {"latitude": 26.84, "longitude": 81.0},
    "nationalPhoneNumber": "0522 123 4567", "rating": 4.4, "userRatingCount": 120,
    "regularOpeningHours": {"weekdayDescriptions": ["Monday: 9:00 AM - 9:00 PM"]},
    "currentOpeningHours": {"openNow": True}, "googleMapsUri": "https://maps.google.com/?cid=1",
    "addressComponents": [{"longText": "226010", "types": ["postal_code"]}],
    "types": ["pharmacy", "store"],
}, {"id": "bad-no-location", "displayName": {"text": "X"}}]}

CELL = Cell(80.99, 26.83, 81.01, 26.85)
KNOWN = Query(text="medical shop", category="pharmacy")
FREE = Query(text="yoga studio", category=None)


def make_google():
    seen = {}

    def handler(request: httpx.Request):
        seen["url"] = str(request.url)
        seen["headers"] = request.headers
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json=GOOGLE_FIXTURE)

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    cats = CategoryMapper.from_file(Settings.from_env().categories_path)
    return GooglePlacesProvider("KEY", cats, client=client), seen


@pytest.fixture(params=["mock", "google"])
def provider(request):
    return MockPlaceProvider() if request.param == "mock" else make_google()[0]


@pytest.mark.parametrize("query", [KNOWN, FREE])
async def test_contract_returns_canonical_places(provider, query):
    out = await provider.search(CELL, query)
    assert isinstance(out, list) and len(out) <= provider.capabilities.max_results_per_call
    for p in out:
        assert isinstance(p, Place)
        assert p.id and p.source == provider.capabilities.name
        assert -90 <= p.lat <= 90 and -180 <= p.lng <= 180


async def test_google_known_category_uses_nearby_search():
    prov, seen = make_google()
    out = await prov.search(CELL, KNOWN)
    assert seen["url"].endswith("places:searchNearby")
    assert seen["body"]["includedTypes"] == ["pharmacy", "drugstore"]
    assert "circle" in seen["body"]["locationRestriction"]
    assert seen["headers"]["x-goog-fieldmask"].startswith("places.id")
    p = out[0]
    assert (p.name, p.postal_code, p.phone, p.rating, p.open_now) == ("City Medicos", "226010", "0522 123 4567", 4.4, True)
    assert len(out) == 1


async def test_google_free_text_uses_text_search_with_exact_rectangle():
    prov, seen = make_google()
    await prov.search(CELL, FREE)
    assert seen["url"].endswith("places:searchText")
    assert seen["body"]["textQuery"] == "yoga studio" and seen["body"]["pageSize"] == 20
    rect = seen["body"]["locationRestriction"]["rectangle"]
    assert rect["low"] == {"latitude": 26.83, "longitude": 80.99}
    assert rect["high"] == {"latitude": 26.85, "longitude": 81.01}
