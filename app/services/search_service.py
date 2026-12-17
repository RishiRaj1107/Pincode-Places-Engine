import asyncio
import logging
import re
import time
from contextlib import nullcontext

from shapely.geometry import mapping

from app.core.categories import CategoryMapper
from app.core.config import Settings
from app.core.errors import AppError, InvalidPincode, InvalidQuery, SearchTimeout
from app.core.geo import M_PER_DEG_LAT, m_per_deg_lon
from app.core.phone import normalize_phone
from app.core.models import BoundaryInfo, Query, ScanStats, SearchResponse
from app.ports.boundary_provider import Boundary, BoundaryProvider
from app.ports.place_provider import PlaceProvider
from app.services.request_counter import RequestCounter
from app.services.clipper import clip
from app.services.contact_rows import rank_key, clean_email
from app.services.dedupe import dedupe
from app.services.grid_engine import GridEngine

logger = logging.getLogger(__name__)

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
                 categories: CategoryMapper, settings: Settings,
                 shared_limiter: asyncio.Semaphore | None = None, *, email_lookup=None):
        self.places, self.boundaries, self.categories, self.s = places, boundaries, categories, settings
        self.shared_limiter = shared_limiter
        self.email_lookup = email_lookup

    def _prepare(self, pincode: str, keyword: str):
        pincode = (pincode or "").strip()
        if not PIN_OK.match(pincode):
            raise InvalidPincode("Pincode must be 6 digits and not start with 0")
        text = " ".join((keyword or "").split())
        if not 2 <= len(text) <= 60:
            raise InvalidQuery("Search keyword must be 2 to 60 characters")
        return pincode, Query(text=text, category=self.categories.lookup(text))

    async def _enrich_emails(self, places, deadline: float) -> bool:
        """Lookup distinct website URLs within the shared search deadline."""
        if self.email_lookup is None:
            return True
        websites = {}
        for place in places:
            if not clean_email(place.email) and place.website:
                websites.setdefault(place.website, []).append(place)
        pending = iter(websites.items())
        async def worker():
            for website, matches in pending:
                try:
                    async with (self.shared_limiter or nullcontext()):
                        result = await self.email_lookup(website)
                except Exception as exc:
                    # Email enrichment is optional; preserve all main search data.
                    logger.warning("Optional website lookup failed: %s", type(exc).__name__)
                    continue
                if result:
                    email, source = result
                    for place in matches:
                        place.email = clean_email(email)
                        place.email_source = source if place.email else None
        if not websites:
            return True
        try:
            async with asyncio.timeout(min(self.s.email_lookup_timeout_s,
                                           max(0, deadline - time.monotonic()))):
                async with asyncio.TaskGroup() as tasks:
                    for _ in range(min(3, len(websites))):
                        tasks.create_task(worker())
        except TimeoutError:
            return False
        return True

    async def search(self, pincode: str, keyword: str) -> SearchResponse:
        t0 = time.monotonic()
        deadline = t0 + self.s.search_timeout_s
        pincode, query = self._prepare(pincode, keyword)
        counter = RequestCounter()
        try:
            async with asyncio.timeout(max(0, deadline - time.monotonic())):
                limiter = self.shared_limiter if self.s.boundary_provider == "geocoding" else None
                async with (limiter or nullcontext()):
                    boundary = await self.boundaries.get_boundary_with_accounting(pincode, counter.record)
        except TimeoutError:
            logger.warning("Boundary deadline reached: pincode=%s calls=%d", pincode, counter.used)
            raise SearchTimeout("Boundary lookup timed out. Try again later.") from None
        except AppError as exc:
            logger.warning("Boundary failed: pincode=%s calls=%d error=%s",
                           pincode, counter.used, type(exc).__name__)
            raise
        engine = GridEngine(self.places, self.s.coarse_cell_m, self.s.min_cell_m,
                            self.s.max_concurrency, counter, self.shared_limiter)
        try:
            scan = await engine.scan(boundary.polygon, query, deadline)
        except AppError as exc:
            logger.warning("Search failed: pincode=%s calls=%d error=%s",
                           pincode, counter.used, type(exc).__name__)
            raise
        unique = dedupe(scan.places)
        final, dropped = clip(unique, boundary.polygon, pincode)
        for p in final:
            p.phone_e164 = normalize_phone(p.phone, self.s.default_country_code)
        final.sort(key=rank_key)
        warnings = []
        if self.email_lookup is not None:
            if not await self._enrich_emails(final, deadline):
                warnings.append("Website email lookup reached its time limit. Some published emails may be missing.")
        elif self.places.capabilities.name == "google":
            warnings.append("Google Places does not supply emails. Website email lookup is disabled.")
        if boundary.approximate:
            warnings.append(
                f"Boundary is approximate (source: {boundary.source}). Shops near the edge may belong "
                "to a neighbouring pincode; 'medium' confidence means only one of polygon/address agreed.")
        if scan.truncated:
            reason = {
                "rate_limit": "Google API rate limit or quota reached.",
                "provider_unavailable": "Places provider is temporarily unavailable.",
                "timeout": "Search time limit reached.",
            }.get(scan.stop_reason, "Scan stopped early.")
            warnings.append(f"{reason} Results may be incomplete.")
        if scan.saturated_cells:
            warnings.append(f"{scan.saturated_cells} of the smallest cells were still full; some places may be missing.")
        stats = ScanStats(
            api_calls=scan.api_calls, raw_results=len(scan.places),
            unique_results=len(unique), returned=len(final), dropped_outside=dropped,
            saturated_cells=scan.saturated_cells, truncated=scan.truncated,
            duration_s=round(time.monotonic() - t0, 3))
        logger.info("Search finished: provider=%s pincode=%s calls=%d returned=%d duration=%.3fs stop=%s",
                    self.places.capabilities.name, pincode, stats.api_calls, stats.returned,
                    stats.duration_s, scan.stop_reason or "complete")
        return SearchResponse(pincode=pincode, query=query.text, category=query.category,
                              provider=self.places.capabilities.name,
                              attribution=self.places.capabilities.attribution, boundary=_info(boundary),
                              stats=stats, warnings=warnings, places=final)

