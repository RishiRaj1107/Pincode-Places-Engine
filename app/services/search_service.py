import re
import time
from typing import Optional

from shapely.geometry import mapping

from app.core.categories import CategoryMapper
from app.core.config import Settings
from app.core.errors import InvalidPincode, InvalidQuery
from app.core.geo import M_PER_DEG_LAT, m_per_deg_lon
from app.core.phone import normalize_phone
from app.core.models import BoundaryInfo, Query, ScanStats, SearchResponse
from app.ports.boundary_provider import Boundary, BoundaryProvider
from app.ports.place_provider import PlaceProvider
from app.services.budget import Budget
from app.services.clipper import clip
from app.services.dedupe import dedupe
from app.services.grid_engine import GridEngine

PIN_OK = re.compile(r"^[1-9]\d{5}$")


def _area_km2(poly) -> float:
    c = poly.centroid
    return poly.area * M_PER_DEG_LAT * m_per_deg_lon(c.y) / 1e6


def _info(b: Boundary) -> BoundaryInfo:
    return BoundaryInfo(pincode=b.pincode, source=b.source, approximate=b.approximate,
                        area_km2=round(_area_km2(b.polygon), 3), bbox=list(b.polygon.bounds),
                        geometry=mapping(b.polygon))


class SearchService:
    def __init__(self, places: PlaceProvider, boundaries: BoundaryProvider,
                 categories: CategoryMapper, settings: Settings):
        self.places, self.boundaries, self.categories, self.s = places, boundaries, categories, settings

    def _prepare(self, pincode: str, keyword: str):
        pincode = (pincode or "").strip()
        if not PIN_OK.match(pincode):
            raise InvalidPincode("Pincode must be 6 digits and not start with 0")
        text = " ".join((keyword or "").split())
        if not 2 <= len(text) <= 60:
            raise InvalidQuery("Search keyword must be 2 to 60 characters")
        return pincode, Query(text=text, category=self.categories.lookup(text))

    def _calls(self, max_calls: Optional[int]) -> int:
        n = max_calls if max_calls else self.s.default_max_calls
        return max(1, min(n, self.s.max_api_calls))

    async def search(self, pincode: str, keyword: str, max_calls: Optional[int] = None) -> SearchResponse:
        t0 = time.perf_counter()
        pincode, query = self._prepare(pincode, keyword)
        limit = self._calls(max_calls)
        boundary = await self.boundaries.get_boundary(pincode)
        engine = GridEngine(self.places, self.s.coarse_cell_m, self.s.min_cell_m,
                            self.s.max_concurrency, Budget(limit))
        scan = await engine.scan(boundary.polygon, query)
        unique = dedupe(scan.places)
        final, dropped = clip(unique, boundary.polygon, pincode)
        for p in final:
            p.phone_e164 = normalize_phone(p.phone, self.s.default_country_code)
        warnings = []
        if boundary.approximate:
            warnings.append(
                f"Boundary is approximate (source: {boundary.source}). Shops near the edge may belong "
                "to a neighbouring pincode; 'medium' confidence means only one of polygon/address agreed.")
        if scan.truncated:
            warnings.append("Scan stopped before covering all search cells; results may be incomplete.")
        if scan.saturated_cells:
            warnings.append(f"{scan.saturated_cells} of the smallest cells were still full; some places may be missing.")
        stats = ScanStats(
            api_calls=scan.api_calls, max_calls=limit, raw_results=len(scan.places),
            unique_results=len(unique), returned=len(final), dropped_outside=dropped,
            saturated_cells=scan.saturated_cells, truncated=scan.truncated,
            duration_s=round(time.perf_counter() - t0, 3))
        return SearchResponse(pincode=pincode, query=query.text, category=query.category,
                              provider=self.places.capabilities.name,
                              attribution=self.places.capabilities.attribution, boundary=_info(boundary),
                              stats=stats, warnings=warnings, places=final)

