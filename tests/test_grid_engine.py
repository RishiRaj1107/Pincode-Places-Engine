from shapely.geometry import Point

from app.adapters.boundaries.mock_boundary import MockBoundaryProvider
from app.adapters.places.mock_provider import MockPlaceProvider
from app.core.models import Query
from app.services.budget import Budget
from app.services.grid_engine import GridEngine

Q = Query(text="medical shop", category="pharmacy")


async def test_quadtree_finds_every_place_inside_polygon():
    prov = MockPlaceProvider(n=500)
    poly = (await MockBoundaryProvider().get_boundary("226010")).polygon
    truth = {p.id for p in prov.pool if poly.covers(Point(p.lng, p.lat))}
    res = await GridEngine(prov, 2000, 100, 5, Budget(2000)).scan(poly, Q)
    assert truth <= {p.id for p in res.places}
    assert res.saturated_cells == 0 and not res.truncated and res.api_calls > 1


async def test_budget_stops_scan_and_flags_truncation():
    prov = MockPlaceProvider(n=500)
    poly = (await MockBoundaryProvider().get_boundary("226010")).polygon
    res = await GridEngine(prov, 2000, 100, 5, Budget(3)).scan(poly, Q)
    assert res.truncated and res.api_calls <= 3
