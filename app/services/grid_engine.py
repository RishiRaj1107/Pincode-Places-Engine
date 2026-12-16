import asyncio
import math
from dataclasses import dataclass, field

from shapely.geometry.base import BaseGeometry

from app.core.geo import M_PER_DEG_LAT, Cell, m_per_deg_lon
from app.core.models import Query
from app.ports.place_provider import PlaceProvider
from app.services.budget import Budget


@dataclass
class ScanResult:
    places: list = field(default_factory=list)
    api_calls: int = 0
    saturated_cells: int = 0
    truncated: bool = False


def coarse_cells(polygon: BaseGeometry, cell_m: float) -> list:
    min_lon, min_lat, max_lon, max_lat = polygon.bounds
    mid_lat = (min_lat + max_lat) / 2
    dlat = cell_m / M_PER_DEG_LAT
    dlon = cell_m / m_per_deg_lon(mid_lat)
    rows = max(1, math.ceil((max_lat - min_lat) / dlat))
    cols = max(1, math.ceil((max_lon - min_lon) / dlon))
    cells = []
    for r in range(rows):
        for c in range(cols):
            cell = Cell(min_lon + c * dlon, min_lat + r * dlat,
                        min_lon + (c + 1) * dlon, min_lat + (r + 1) * dlat)
            if polygon.intersects(cell.box):
                cells.append(cell)
    return cells


class GridEngine:
    def __init__(self, provider: PlaceProvider, coarse_cell_m: float, min_cell_m: float,
                 max_concurrency: int, budget: Budget):
        self.provider = provider
        self.coarse_cell_m = coarse_cell_m
        self.min_cell_m = min_cell_m
        self.sem = asyncio.Semaphore(max_concurrency)
        self.budget = budget

    async def scan(self, polygon: BaseGeometry, query: Query) -> ScanResult:
        res = ScanResult()
        cap = self.provider.capabilities.max_results_per_call

        async def visit(cell: Cell):
            if not self.budget.try_spend():
                res.truncated = True
                return
            async with self.sem:
                found = await self.provider.search(cell, query)
            res.api_calls += 1
            res.places.extend(found)
            if len(found) >= cap:
                if cell.size_m / 2 >= self.min_cell_m:
                    subs = [s for s in cell.split() if polygon.intersects(s.box)]
                    await asyncio.gather(*(visit(s) for s in subs))
                else:
                    res.saturated_cells += 1

        await asyncio.gather(*(visit(c) for c in coarse_cells(polygon, self.coarse_cell_m)))
        return res
