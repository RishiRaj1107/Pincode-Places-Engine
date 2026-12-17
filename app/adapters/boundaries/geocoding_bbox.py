from typing import Callable, Optional

import httpx
from shapely.geometry import box

from app.core.errors import (BoundaryNotFound, ConfigError,
                             ProviderAuthError, ProviderError, RateLimitError,
                             TemporaryProviderError)
from app.ports.boundary_provider import Boundary, BoundaryProvider

URL = "https://maps.googleapis.com/maps/api/geocode/json"


class GeocodingBBoxBoundaryProvider(BoundaryProvider):
    """Fallback only: Google returns a rectangular viewport, not the true pincode shape."""

    def __init__(self, api_key: str, timeout_s: float = 15.0, client: Optional[httpx.AsyncClient] = None):
        if not api_key:
            raise ConfigError("GOOGLE_API_KEY is not set")
        self._key = api_key
        self._client = client or httpx.AsyncClient(timeout=timeout_s)

    async def aclose(self) -> None:
        await self._client.aclose()

    async def get_boundary(self, pincode: str) -> Boundary:
        return await self.get_boundary_with_accounting(pincode, lambda: None)

    async def get_boundary_with_accounting(self, pincode: str,
                                       before_request: Callable[[], None]) -> Boundary:
        before_request()
        try:
            response = await self._client.get(URL, params={
                "components": f"postal_code:{pincode}|country:IN", "key": self._key})
        except httpx.RequestError:
            raise TemporaryProviderError("Google Geocoding is unavailable. Try again later.") from None

        if response.status_code == 429:
            raise RateLimitError("Google Geocoding rate limit or quota exceeded.")
        if response.status_code in (401, 403):
            raise ProviderAuthError("Google Geocoding denied access. Check your API key and settings.")
        if response.status_code >= 500:
            raise TemporaryProviderError("Google Geocoding is unavailable. Try again later.")
        if response.status_code != 200:
            raise ProviderError(f"Google Geocoding request rejected (HTTP {response.status_code}).")

        try:
            data = response.json()
            status = data["status"]
        except (ValueError, TypeError, KeyError):
            raise ProviderError("Invalid response from Google Geocoding.") from None
        if status in ("OVER_QUERY_LIMIT", "OVER_DAILY_LIMIT"):
            raise RateLimitError("Google Geocoding quota or usage limit exceeded.")
        if status == "REQUEST_DENIED":
            raise ProviderAuthError("Google Geocoding denied access. Check your API key and settings.")
        if status == "UNKNOWN_ERROR":
            raise TemporaryProviderError("Google Geocoding is unavailable. Try again later.")
        if status == "ZERO_RESULTS":
            raise BoundaryNotFound(f"Geocoder found nothing for {pincode}")
        if status != "OK":
            raise ProviderError("Google Geocoding request rejected.")
        try:
            geom = data["results"][0]["geometry"]
            vp = geom.get("bounds") or geom["viewport"]
            poly = box(vp["southwest"]["lng"], vp["southwest"]["lat"],
                       vp["northeast"]["lng"], vp["northeast"]["lat"])
        except (TypeError, KeyError, IndexError, AttributeError, ValueError):
            raise ProviderError("Invalid boundary from Google Geocoding.") from None
        return Boundary(pincode, poly, "google_geocoding_bbox", approximate=True)
