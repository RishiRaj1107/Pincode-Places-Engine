from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Callable

from app.core.geo import Cell
from app.core.models import Place, Query


@dataclass(frozen=True)
class Capabilities:
    name: str
    max_results_per_call: int
    fields: frozenset = frozenset()
    attribution: str = ""  # text the UI must show for this provider's data


class PlaceProvider(ABC):
    capabilities: Capabilities

    @abstractmethod
    async def search(self, cell: Cell, query: Query) -> list:
        """Return canonical Place objects for this query inside/around the cell.

        Each adapter chooses its own request style (types vs free text, circle vs rectangle).
        Returning max_results_per_call items tells the engine the cell is 'full' and must be split.
        """

    async def search_with_accounting(self, cell: Cell, query: Query,
                                 before_request: Callable[[], None]) -> list:
        """Default: one request per search. Adapters that retry must override this."""
        before_request()
        return await self.search(cell, query)

    async def aclose(self) -> None:
        return None
