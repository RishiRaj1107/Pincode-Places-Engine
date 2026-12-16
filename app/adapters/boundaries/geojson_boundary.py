import asyncio
import json
from pathlib import Path

from shapely import make_valid
from shapely.geometry import shape
from shapely.ops import unary_union

from app.core.errors import BoundaryNotFound
from app.ports.boundary_provider import Boundary, BoundaryProvider

KEYS = ("pincode", "pin_code", "pin", "postalcode", "postal_code", "postcode")
APPROX_SOURCES = {"voronoi_from_post_offices": "post_office_voronoi"}


def _pin_from_props(props: dict):
    low = {str(k).lower(): v for k, v in (props or {}).items()}
    for k in KEYS:
        v = low.get(k)
        if v not in (None, ""):
            return str(v).strip().split(".")[0]
    return None


class GeoJSONBoundaryProvider(BoundaryProvider):
    """Loads a pincode polygon GeoJSON (WGS84 lon/lat) once, then answers from memory.
    A feature property source=voronoi_from_post_offices marks the data as approximate."""

    def __init__(self, path: str):
        self.path = Path(path)
        self._index = None
        self._lock = asyncio.Lock()

    def _load(self) -> dict:
        if not self.path.exists():
            raise BoundaryNotFound(f"GeoJSON file not found: {self.path}")
        data = json.loads(self.path.read_text(encoding="utf-8"))
        index = {}
        for f in data.get("features", []):
            props = f.get("properties") or {}
            code = _pin_from_props(props)
            geom = f.get("geometry")
            if not code or not geom:
                continue
            index.setdefault(code, []).append((shape(geom), props.get("source")))
        return index

    async def get_boundary(self, pincode: str) -> Boundary:
        async with self._lock:
            if self._index is None:
                self._index = await asyncio.to_thread(self._load)
        items = self._index.get(pincode)
        if not items:
            raise BoundaryNotFound(f"No polygon for pincode {pincode} in {self.path.name}")
        geoms = [g if g.is_valid else make_valid(g) for g, _ in items]
        poly = unary_union(geoms)
        src = items[0][1]
        if src in APPROX_SOURCES:
            return Boundary(pincode, poly, APPROX_SOURCES[src], approximate=True)
        return Boundary(pincode, poly, "geojson_file", approximate=False)
