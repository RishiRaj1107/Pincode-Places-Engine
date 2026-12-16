from typing import Optional

import httpx
from shapely.geometry import box

from app.core.errors import BoundaryNotFound, ConfigError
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
        r = await self._client.get(URL, params={
            "components": f"postal_code:{pincode}|country:IN", "key": self._key})
        data = r.json()
        if data.get("status") != "OK" or not data.get("results"):
            raise BoundaryNotFound(f"Geocoder found nothing for {pincode} ({data.get('status')})")
        geom = data["results"][0]["geometry"]
        vp = geom.get("bounds") or geom["viewport"]
        poly = box(vp["southwest"]["lng"], vp["southwest"]["lat"],
                   vp["northeast"]["lng"], vp["northeast"]["lat"])
        return Boundary(pincode, poly, "google_geocoding_bbox", approximate=True)
