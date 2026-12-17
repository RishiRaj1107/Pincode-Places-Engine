import asyncio
import math
import time
from collections import deque
from contextlib import nullcontext
from dataclasses import dataclass, field

from shapely.geometry.base import BaseGeometry

from app.core.errors import ScanStopped, RateLimitError, SearchTimeout, TemporaryProviderError
from app.core.geo import M_PER_DEG_LAT, Cell, m_per_deg_lon
from app.core.models import Query
from app.ports.place_provider import PlaceProvider
from app.services.request_counter import RequestCounter


@dataclass
class ScanResult:
    places: list = field(default_factory=list)
    api_calls: int = 0
    saturated_cells: int = 0
    truncated: bool = False
    stop_reason: str | None = None


def _iter_coarse_cells(polygon: BaseGeometry, cell_m: float, deadline: float | None = None):
    min_lon, min_lat, max_lon, max_lat = polygon.bounds
    mid_lat = (min_lat + max_lat) / 2
    dlat = cell_m / M_PER_DEG_LAT
    dlon = cell_m / m_per_deg_lon(mid_lat)
    rows = max(1, math.ceil((max_lat - min_lat) / dlat))
    cols = max(1, math.ceil((max_lon - min_lon) / dlon))
    for r in range(rows):
        for c in range(cols):
            if deadline is not None and time.monotonic() >= deadline:
                raise TimeoutError
            cell = Cell(min_lon + c * dlon, min_lat + r * dlat,
                        min_lon + (c + 1) * dlon, min_lat + (r + 1) * dlat)
            if polygon.intersects(cell.box):
                yield cell


def coarse_cells(polygon: BaseGeometry, cell_m: float) -> list:
    return list(_iter_coarse_cells(polygon, cell_m))


class GridEngine:
    def __init__(self, provider: PlaceProvider, coarse_cell_m: float, min_cell_m: float,
                 max_concurrency: int, counter: RequestCounter,
                 shared_limiter: asyncio.Semaphore | None = None):
        self.provider = provider
        self.coarse_cell_m = coarse_cell_m
        self.min_cell_m = min_cell_m
        self.max_concurrency = max_concurrency
        self.counter = counter
        self.shared_limiter = shared_limiter

    async def scan(self, polygon: BaseGeometry, query: Query,
                   deadline: float | None = None) -> ScanResult:
        res = ScanResult()
        cap = self.provider.capabilities.max_results_per_call
        coarse = iter(_iter_coarse_cells(polygon, self.coarse_cell_m, deadline))
        pending = deque()
        completed = 0
        terminal_error = None

        def stop(reason: str, error=None):
            nonlocal terminal_error
            res.truncated = True
            if res.stop_reason is None:
                res.stop_reason = reason
                terminal_error = error

        def before_request():
            if res.stop_reason is not None:
                raise ScanStopped()
            self.counter.record()

        async def visit(cell: Cell):
            nonlocal completed
            try:
                # Shared across overlapping HTTP searches in the same server worker.
                async with (self.shared_limiter or nullcontext()):
                    if res.stop_reason is not None:
                        return
                    found = await self.provider.search_with_accounting(cell, query, before_request)
            except ScanStopped:
                return
            except RateLimitError as exc:
                stop("rate_limit", exc)
                return
            except TemporaryProviderError as exc:
                stop("provider_unavailable", exc)
                return

            # A completed in-flight request is still useful after another cell fails.
            completed += 1
            res.places.extend(found)
            if res.stop_reason is not None:
                return
            if len(found) >= cap:
                if cell.size_m / 2 >= self.min_cell_m:
                    pending.extend(s for s in cell.split() if polygon.intersects(s.box))
                else:
                    res.saturated_cells += 1

        async def run_batches():
            # Schedule at most max_concurrency cells, rather than one task per grid cell.
            # Scan coarse cells first, then refine saturated cells.
            while res.stop_reason is None:
                cells = []
                for _ in range(self.max_concurrency):
                    cell = next(coarse, None)
                    if cell is None:
                        if not pending:
                            break
                        cell = pending.popleft()
                    cells.append(cell)
                if not cells:
                    return
                batch = [asyncio.create_task(visit(cell)) for cell in cells]
                try:
                    await asyncio.gather(*batch)
                finally:
                    # Fatal errors, deadline and client cancellation cannot leave
                    # background tasks running against a client being closed.
                    for task in batch:
                        if not task.done():
                            task.cancel()
                    await asyncio.gather(*batch, return_exceptions=True)

        try:
            remaining = None if deadline is None else max(0, deadline - time.monotonic())
            async with asyncio.timeout(remaining):
                await run_batches()
        except TimeoutError:
            stop("timeout", SearchTimeout("Search timed out. Try a smaller search or try again later."))

        res.api_calls = self.counter.used
        if not completed and terminal_error is not None:
            raise terminal_error
        return res
