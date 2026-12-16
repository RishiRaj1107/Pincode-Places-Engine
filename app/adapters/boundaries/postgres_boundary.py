import asyncio

import psycopg
from shapely import make_valid
from shapely.geometry import shape
from shapely.ops import unary_union

from app.core.errors import BoundaryNotFound, ConfigError, ProviderError
from app.ports.boundary_provider import Boundary, BoundaryProvider

APPROX_SOURCES = {"voronoi_from_post_offices": "post_office_voronoi"}


class PostgresBoundaryProvider(BoundaryProvider):
    """Read only matching PIN code polygons from an indexed PostgreSQL table."""

    def __init__(self, database_url: str):
        if not database_url.strip():
            raise ConfigError("DATABASE_URL is missing for the postgres boundary provider")
        self._database_url = database_url.strip()

    async def get_boundary(self, pincode: str) -> Boundary:
        try:
            async with await psycopg.AsyncConnection.connect(
                self._database_url, connect_timeout=15, sslmode="require"
            ) as conn:
                async with conn.cursor() as cur:
                    # Read source when available, even with the original three-column schema.
                    # The PIN code index restricts the lookup before geometry is decoded.
                    await cur.execute(
                        """
                        SELECT b.geometry, to_jsonb(b)->>'source'
                        FROM boundaries AS b
                        WHERE b.pincode = %s
                        ORDER BY b.id
                        """,
                        (pincode,),
                    )
                    items = await cur.fetchall()
        except psycopg.Error:
            # Never include database credentials or DSN in a browser-facing error.
            raise ProviderError(
                "Unable to retrieve boundary from PostgreSQL. Check database availability."
            ) from None

        if not items:
            raise BoundaryNotFound(f"No polygon for pincode {pincode} in PostgreSQL")

        return await asyncio.to_thread(self._make_boundary, pincode, items)

    @staticmethod
    def _make_boundary(pincode: str, items: list) -> Boundary:
        geoms = [shape(geometry) for geometry, _ in items]
        geoms = [g if g.is_valid else make_valid(g) for g in geoms]
        polygon = unary_union(geoms)
        source = items[0][1]
        if source in APPROX_SOURCES:
            return Boundary(pincode, polygon, APPROX_SOURCES[source], approximate=True)
        return Boundary(pincode, polygon, "postgres", approximate=False)
