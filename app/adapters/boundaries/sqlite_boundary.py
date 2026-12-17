import asyncio
import json
import sqlite3
from contextlib import closing
from pathlib import Path

from shapely import make_valid
from shapely.errors import GEOSException
from shapely.geometry import shape
from shapely.ops import unary_union

from app.adapters.boundaries.geojson_boundary import APPROX_SOURCES
from app.core.errors import BoundaryNotFound, ConfigError, ProviderError
from app.ports.boundary_provider import Boundary, BoundaryProvider


class SQLiteBoundaryProvider(BoundaryProvider):
    """Fetch matching polygons from disk using an indexed, read-only SQLite query."""

    def __init__(self, path: str):
        self.path = Path(path).resolve()

    def _lookup(self, pincode: str) -> Boundary:
        if not self.path.is_file():
            raise ConfigError(
                "SQLite boundary database is missing. "
                "Include data/pincode_boundaries.db or run convert_to_sqlite.py."
            )

        try:
            uri = self.path.as_uri() + "?mode=ro"
            # One connection per lookup, closed before the grid scan starts.
            with closing(sqlite3.connect(uri, uri=True)) as conn:
                items = conn.execute(
                    """
                    SELECT geometry, source FROM boundaries
                    WHERE pincode = ? ORDER BY id
                    """,
                    (pincode,),
                ).fetchall()
        except sqlite3.Error as exc:
            raise ProviderError("Unable to read SQLite boundary database") from exc

        if not items:
            raise BoundaryNotFound(f"No polygon for pincode {pincode} in SQLite dataset")

        try:
            geoms = [shape(json.loads(geometry)) for geometry, _ in items]
            geoms = [g if g.is_valid else make_valid(g) for g in geoms]
            polygon = unary_union(geoms)
        except (ValueError, TypeError, KeyError, IndexError, GEOSException) as exc:
            raise ProviderError(f"Invalid boundary geometry for pincode {pincode}") from exc

        source = items[0][1]
        if source in APPROX_SOURCES:
            return Boundary(pincode, polygon, APPROX_SOURCES[source], approximate=True)
        return Boundary(pincode, polygon, "sqlite_file", approximate=False)

    async def get_boundary(self, pincode: str) -> Boundary:
        # SQLite and Shapely are synchronous. Keep their work off the async event loop.
        return await asyncio.to_thread(self._lookup, pincode)
