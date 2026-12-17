import pytest

from app.core.errors import InvalidPincode, InvalidQuery


async def test_known_keyword_maps_to_category(service):
    r = await service.search("226010", "medical shop")
    assert r.category == "pharmacy" and r.provider == "mock"
    assert r.boundary.geometry["type"] == "Polygon"
    assert r.stats.returned == len(r.places) > 0
    p = r.places[0]
    assert p.name and p.address and p.phone and p.lat and p.lng
    assert len({x.id for x in r.places}) == len(r.places)


async def test_free_text_keyword_has_no_category(service):
    r = await service.search("226010", "  yoga   studio ")
    assert r.query == "yoga studio" and r.category is None and r.places


async def test_search_counts_each_request(service):
    r = await service.search("226010", "pharmacy")
    assert r.stats.api_calls == service.places.calls > 0
    assert "max_calls" not in r.stats.model_dump()
    assert "estimated_cost_usd" not in r.stats.model_dump()


async def test_old_internal_cap_settings_no_longer_apply(service, monkeypatch):
    from app.core.config import Settings

    monkeypatch.setenv("DEFAULT_MAX_CALLS", "1")
    monkeypatch.setenv("MAX_API_CALLS", "1")
    service.s = Settings(place_provider="mock", boundary_provider="mock")
    result = await service.search("226010", "pharmacy")
    assert result.stats.api_calls > 1 and not result.stats.truncated
    assert "default_max_calls" not in service.s.model_dump()
    assert "max_api_calls" not in service.s.model_dump()


async def test_request_counter_starts_fresh_per_search(service):
    first = await service.search("226010", "pharmacy")
    second = await service.search("226010", "pharmacy")
    assert first.stats.api_calls == second.stats.api_calls
    assert service.places.calls == first.stats.api_calls + second.stats.api_calls


async def test_validation(service):
    with pytest.raises(InvalidPincode):
        await service.search("12345", "pharmacy")
    with pytest.raises(InvalidQuery):
        await service.search("226010", "x")
