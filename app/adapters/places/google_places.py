import asyncio
import logging
import random
import re
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Callable, Optional

import httpx

from app.core.categories import CategoryMapper
from app.core.errors import (ConfigError, ProviderAuthError,
                             ProviderError, RateLimitError, TemporaryProviderError)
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
logger = logging.getLogger(__name__)
MAX_ATTEMPTS = 3
MAX_RETRY_WAIT = 10.0
RETRYABLE_STATUS = {429, 500, 502, 503, 504}
ACCESS_REASONS = {
    "API_KEY_INVALID", "API_KEY_SERVICE_BLOCKED", "API_KEY_HTTP_REFERRER_BLOCKED",
    "API_KEY_IP_ADDRESS_BLOCKED", "SERVICE_DISABLED", "BILLING_DISABLED",
    "API_KEY_ANDROID_APP_BLOCKED", "API_KEY_IOS_APP_BLOCKED",
}


class GooglePlacesProvider(PlaceProvider):
    """Google Places API (New).
    Known categories -> Nearby Search (type filter, circle covering the cell).
    Any other keyword -> Text Search restricted to the exact cell rectangle.
    """

    def __init__(self, api_key: str, categories: CategoryMapper, timeout_s: float = 15.0,
                 client: Optional[httpx.AsyncClient] = None, *, include_website: bool = False):
        if not api_key:
            raise ConfigError("GOOGLE_API_KEY is not set")
        self.capabilities = Capabilities(
            name="google", max_results_per_call=20,
            attribution="Place data from Google Maps Platform.",
            fields=frozenset({"name", "address", "phone", "rating", "opening_hours", "location"}),
        )
        self._field_mask = FIELD_MASK + (",places.websiteUri" if include_website else "")
        self._key = api_key
        self._cats = categories
        self._client = client or httpx.AsyncClient(timeout=timeout_s)

    async def aclose(self) -> None:
        await self._client.aclose()

    async def search(self, cell: Cell, query: Query) -> list:
        return await self.search_with_accounting(cell, query, lambda: None)

    async def search_with_accounting(self, cell: Cell, query: Query,
                                 before_request: Callable[[], None]) -> list:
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
        headers = {"X-Goog-Api-Key": self._key, "X-Goog-FieldMask": self._field_mask,
                   "Content-Type": "application/json"}
        data = await self._post_with_retry(url, body, headers, before_request)
        try:
            return [p for p in (self._normalize(x, query) for x in data.get("places", [])) if p]
        except (ValueError, TypeError, KeyError, AttributeError):
            raise ProviderError("Unexpected Google Places result.") from None

    async def _post_with_retry(self, url: str, body: dict, headers: dict,
                               before_request: Callable[[], None]) -> dict:
        error = None
        for attempt in range(MAX_ATTEMPTS):
            # Count every attempt, including failed requests and retries.
            # The grid callback also refuses new calls after a terminal error.
            before_request()
            delay = 0.5 * (2 ** attempt) + random.uniform(0, 0.25)
            try:
                response = await self._client.post(url, json=body, headers=headers)
            except httpx.RequestError:
                error = TemporaryProviderError("Unable to connect to Google Places. Try again later.")
            else:
                status = response.status_code
                if status == 200:
                    try:
                        data = response.json()
                    except ValueError:
                        raise ProviderError("Invalid response from Google Places.") from None
                    if not isinstance(data, dict) or not isinstance(data.get("places", []), list):
                        raise ProviderError("Unexpected Google Places response.")
                    return data

                if status == 429:
                    error = RateLimitError(
                        "Google API rate limit or quota exceeded. Check your quota or try again later."
                    )
                elif status in (401, 403) or (status == 400 and self._access_denied(response)):
                    raise ProviderAuthError(
                        "Google denied access. Check your API key, Places API enablement, "
                        "billing and key restrictions."
                    )
                elif status in RETRYABLE_STATUS:
                    error = TemporaryProviderError(
                        f"Google Places temporarily unavailable (HTTP {status}). Try again later."
                    )
                else:
                    # Never return the upstream response body or credentials.
                    raise ProviderError(f"Google Places request rejected (HTTP {status}).")

                retry_after = self._retry_after(response)
                if retry_after is not None:
                    delay = max(delay, retry_after)

            # Respect long Retry-After instructions by stopping, not retrying early.
            if attempt == MAX_ATTEMPTS - 1 or delay > MAX_RETRY_WAIT:
                raise error
            logger.info("Retrying Places request: attempt=%d delay=%.2fs reason=%s",
                        attempt + 2, delay, type(error).__name__)
            await asyncio.sleep(delay)

    @staticmethod
    def _access_denied(response: httpx.Response) -> bool:
        try:
            data = response.json()
        except ValueError:
            return False
        error = data.get("error") if isinstance(data, dict) else None
        if not isinstance(error, dict):
            return False
        details = error.get("details")
        return isinstance(details, list) and any(
            isinstance(item, dict) and isinstance(item.get("reason"), str)
            and item["reason"] in ACCESS_REASONS
            for item in details
        )

    @staticmethod
    def _retry_after(response: httpx.Response) -> float | None:
        value = response.headers.get("Retry-After")
        if not value:
            return None
        try:
            return max(0, int(value))
        except ValueError:
            pass
        try:
            retry_time = parsedate_to_datetime(value)
            if retry_time.tzinfo is None:
                retry_time = retry_time.replace(tzinfo=timezone.utc)
            return max(0, (retry_time - datetime.now(timezone.utc)).total_seconds())
        except (ValueError, TypeError, OverflowError):
            return None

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
            categories=cats, maps_url=raw.get("googleMapsUri"), website=raw.get("websiteUri"),
        )
