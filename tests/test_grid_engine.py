from shapely.geometry import Point, box

from app.adapters.boundaries.mock_boundary import MockBoundaryProvider
from app.adapters.places.mock_provider import MockPlaceProvider
from app.core.models import Query
from app.services.request_counter import RequestCounter
from app.services.grid_engine import GridEngine, coarse_cells

Q = Query(text="medical shop", category="pharmacy")


async def test_quadtree_finds_every_place_inside_polygon():
    prov = MockPlaceProvider(n=500)
    poly = (await MockBoundaryProvider().get_boundary("226010")).polygon
    truth = {p.id for p in prov.pool if poly.covers(Point(p.lng, p.lat))}
    res = await GridEngine(prov, 2000, 100, 5, RequestCounter()).scan(poly, Q)
    assert truth <= {p.id for p in res.places}
    assert res.saturated_cells == 0 and not res.truncated and res.api_calls > 1


async def test_large_grid_scans_past_former_cap():
    prov = MockPlaceProvider(n=0)
    poly = box(80.0, 26.0, 80.6, 26.6)
    expected = len(coarse_cells(poly, 2000))
    assert expected > 1000
    res = await GridEngine(prov, 2000, 150, 5, RequestCounter()).scan(poly, Q)
    assert res.api_calls == prov.calls == expected
    assert not res.truncated and not res.places
