import random

from app.core.geo import Cell, haversine_m
from app.core.models import Place, Query
from app.ports.place_provider import Capabilities, PlaceProvider


class MockPlaceProvider(PlaceProvider):
    """Offline provider with a capped result size, so quadtree splitting can be tested for free."""

    def __init__(self, bbox=(80.95, 26.80, 81.05, 26.88), n=400, cap=20, seed=7, pincode="226010"):
        self.capabilities = Capabilities(
            name="mock", max_results_per_call=cap, attribution="Demo data (mock provider), not real places.",
            fields=frozenset({"name", "address", "phone", "email", "rating", "opening_hours", "location"}),
        )
        self.calls = 0
        rnd = random.Random(seed)
        min_lon, min_lat, max_lon, max_lat = bbox
        centers = [(rnd.uniform(min_lon, max_lon), rnd.uniform(min_lat, max_lat)) for _ in range(6)]
        self.pool = []
        for i in range(n):
            if rnd.random() < 0.6:
                cx, cy = rnd.choice(centers)
                lon, lat = rnd.gauss(cx, 0.004), rnd.gauss(cy, 0.003)
            else:
                lon, lat = rnd.uniform(min_lon, max_lon), rnd.uniform(min_lat, max_lat)
            self.pool.append(Place(
                id=f"mock-{i}", source="mock", name=f"Mock Place {i}",
                lat=lat, lng=lon,
                address=f"{i} Mock Road, Lucknow, Uttar Pradesh {pincode}",
                postal_code=pincode,
                phone=f"+91 98{rnd.randint(10000000, 99999999)}",
                email=f"contact{i}@example.invalid" if i % 3 == 0 else None,
                rating=round(rnd.uniform(3.0, 5.0), 1), rating_count=rnd.randint(1, 500),
                opening_hours=["Monday: 9:00 AM - 9:00 PM"], open_now=rnd.random() < 0.5,
                categories=["mock"],
            ))

    async def search(self, cell: Cell, query: Query) -> list:
        self.calls += 1
        r = cell.radius_m
        hits = [(haversine_m(cell.center_lat, cell.center_lon, p.lat, p.lng), p) for p in self.pool]
        hits = sorted((h for h in hits if h[0] <= r), key=lambda x: x[0])
        out = []
        for _, p in hits[: self.capabilities.max_results_per_call]:
            q = p.model_copy()
            q.name = f"{query.text.title()} #{p.id.split('-')[1]}"
            out.append(q)
        return out
