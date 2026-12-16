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


async def test_max_calls_limits_scan(service):
    r = await service.search("226010", "pharmacy", max_calls=3)
    assert r.stats.api_calls <= 3 and r.stats.truncated and r.warnings


async def test_max_calls_is_capped_by_ceiling(service):
    service.s = type(service.s)(**{**service.s.__dict__, "max_api_calls": 5})
    r = await service.search("226010", "pharmacy", max_calls=999)
    assert r.stats.max_calls == 5


async def test_default_budget_and_stats(service):
    r = await service.search("226010", "pharmacy")
    assert r.stats.max_calls == service.s.default_max_calls
    assert r.stats.api_calls <= r.stats.max_calls
    assert "estimated_cost_usd" not in r.stats.model_dump()


async def test_validation(service):
    with pytest.raises(InvalidPincode):
        await service.search("12345", "pharmacy")
    with pytest.raises(InvalidQuery):
        await service.search("226010", "x")
