
import asyncio
from pathlib import Path

import ijson
from shapely import make_valid
from shapely.geometry import shape
from shapely.ops import unary_union

from app.core.errors import BoundaryNotFound, ProviderError
from app.ports.boundary_provider import Boundary, BoundaryProvider


KEYS = ("pincode", "pin_code", "pin", "postalcode", "postal_code", "postcode")

APPROX_SOURCES = {
    "voronoi_from_post_offices": "post_office_voronoi"
}


def _pin_from_props(props: dict) -> str | None:
    low = {str(k).lower(): v for k, v in (props or {}).items()}

    for key in KEYS:
        value = low.get(key)

        if value not in (None, ""):
            return str(value).strip().split(".")[0]

    return None


class GeoJSONBoundaryProvider(BoundaryProvider):
    """Streams GeoJSON and retains only matching PIN code polygons."""

    def __init__(self, path: str):
        self.path = Path(path)

    def _load_boundary(self, pincode: str) -> Boundary:

        if not self.path.is_file():
            raise BoundaryNotFound(
                f"GeoJSON file not found: {self.path}"
            )

        items = []

        try:
            with self.path.open("rb") as file:
                features = ijson.items(
                    file, "features.item", use_float=True
                )

                for feature in features:
                    props = feature.get("properties") or {}

                    if _pin_from_props(props) != pincode:
                        continue

                    geometry = feature.get("geometry")

                    if geometry:
                        items.append(
                            (shape(geometry), props.get("source"))
                        )

        except (OSError, ijson.JSONError) as exc:
            raise ProviderError("Unable to read GeoJSON file") from exc

        if not items:
            raise BoundaryNotFound(
                f"No polygon for pincode {pincode} in {self.path.name}"
            )

        geoms = [
            g if g.is_valid else make_valid(g)
            for g, _ in items
        ]

        polygon = unary_union(geoms)
        source = items[0][1]

        if source in APPROX_SOURCES:
            return Boundary(
                pincode, polygon,
                APPROX_SOURCES[source],
                approximate=True
            )

        return Boundary(
            pincode, polygon, "geojson_file",
            approximate=False
        )

    async def get_boundary(self, pincode: str) -> Boundary:
        return await asyncio.to_thread(
            self._load_boundary, pincode
        )
