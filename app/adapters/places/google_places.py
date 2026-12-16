import asyncio
import re
from typing import Optional

import httpx

from app.core.categories import CategoryMapper
from app.core.errors import ConfigError, ProviderError
from app.core.geo import Cell
from app.core.models import Place, Query
from app.ports.place_provider import Capabilities, PlaceProvider

NEARBY_URL = "https://places.googleapis.com/v1/places:searchNearby"
TEXT_URL = "https://places.googleapis.com/v1/places:searchText"
FIELD_MASK = ",".join([
    "places.id", "places.displayName", "places.formattedAddress", "places.location",
    "places.nationalPhoneNumber", "places.internationalPhoneNumber", "places.rating",
    "places.userRatingCount", "places.regularOpeningHours", "places.currentOpeningHours",
    "places.types", "places.googleMapsUri", "places.addressComponents",
])
PIN_RE = re.compile(r"\b[1-9]\d{5}\b")


class GooglePlacesProvider(PlaceProvider):
    """Google Places API (New).
    Known categories -> Nearby Search (type filter, circle covering the cell).
    Any other keyword -> Text Search restricted to the exact cell rectangle.
    """

    def __init__(self, api_key: str, categories: CategoryMapper, timeout_s: float = 15.0,
                 client: Optional[httpx.AsyncClient] = None):
        if not api_key:
            raise ConfigError("GOOGLE_API_KEY is not set")
        self.capabilities = Capabilities(
            name="google", max_results_per_call=20,
            attribution="Place data from Google Maps Platform.",
            fields=frozenset({"name", "address", "phone", "rating", "opening_hours", "location"}),
        )
        self._key = api_key
        self._cats = categories
        self._client = client or httpx.AsyncClient(timeout=timeout_s)

    async def aclose(self) -> None:
        await self._client.aclose()

    async def search(self, cell: Cell, query: Query) -> list:
        cap = self.capabilities.max_results_per_call
        types = self._cats.types_or_none(query.category, "google")
        if types:
            url = NEARBY_URL
            body = {
                "includedTypes": types,
                "maxResultCount": cap,
                "rankPreference": "DISTANCE",
                "locationRestriction": {"circle": {
                    "center": {"latitude": cell.center_lat, "longitude": cell.center_lon},
                    "radius": min(cell.radius_m, 50000.0),
                }},
            }
        else:
            url = TEXT_URL
            body = {
                "textQuery": query.text,
                "pageSize": cap,
                "locationRestriction": {"rectangle": {
                    "low": {"latitude": cell.min_lat, "longitude": cell.min_lon},
                    "high": {"latitude": cell.max_lat, "longitude": cell.max_lon},
                }},
            }
        headers = {"X-Goog-Api-Key": self._key, "X-Goog-FieldMask": FIELD_MASK,
                   "Content-Type": "application/json"}
        data = await self._post_with_retry(url, body, headers)
        return [p for p in (self._normalize(x, query) for x in data.get("places", [])) if p]

    async def _post_with_retry(self, url: str, body: dict, headers: dict) -> dict:
        last = None
        for attempt in range(3):
            try:
                r = await self._client.post(url, json=body, headers=headers)
            except httpx.HTTPError as exc:
                last = str(exc)
            else:
                if r.status_code == 200:
                    return r.json()
                if r.status_code in (429, 500, 502, 503, 504):
                    last = f"HTTP {r.status_code}"
                else:
                    raise ProviderError(f"Google Places error {r.status_code}: {r.text[:300]}")
            await asyncio.sleep(0.5 * (2 ** attempt))
        raise ProviderError(f"Google Places failed after retries: {last}")

    @staticmethod
    def _normalize(raw: dict, query: Query) -> Optional[Place]:
        loc = raw.get("location") or {}
        if "latitude" not in loc or "longitude" not in loc or not raw.get("id"):
            return None
        address = raw.get("formattedAddress")
        postal = None
        for comp in raw.get("addressComponents", []):
            if "postal_code" in comp.get("types", []):
                postal = comp.get("longText") or comp.get("shortText")
                break
        if not postal and address:
            m = PIN_RE.search(address)
            postal = m.group(0) if m else None
        hours = raw.get("regularOpeningHours") or {}
        current = raw.get("currentOpeningHours") or {}
        cats = raw.get("types") or ([query.category] if query.category else [])
        return Place(
            id=raw["id"], source="google",
            name=(raw.get("displayName") or {}).get("text", ""),
            lat=loc["latitude"], lng=loc["longitude"],
            address=address, postal_code=postal,
            phone=raw.get("nationalPhoneNumber") or raw.get("internationalPhoneNumber"),
            rating=raw.get("rating"), rating_count=raw.get("userRatingCount"),
            opening_hours=hours.get("weekdayDescriptions"),
            open_now=current.get("openNow", hours.get("openNow")),
            categories=cats, maps_url=raw.get("googleMapsUri"),
        )
