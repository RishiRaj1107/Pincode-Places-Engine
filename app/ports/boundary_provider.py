from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Callable

from shapely.geometry.base import BaseGeometry


@dataclass(frozen=True)
class Boundary:
    pincode: str
    polygon: BaseGeometry
    source: str
    approximate: bool


class BoundaryProvider(ABC):
    @abstractmethod
    async def get_boundary(self, pincode: str) -> Boundary:
        """Raise BoundaryNotFound if unknown."""

    async def get_boundary_with_accounting(self, pincode: str,
                                       before_request: Callable[[], None]) -> Boundary:
        """Local boundary providers do not consume external API requests."""
        return await self.get_boundary(pincode)

    async def aclose(self) -> None:
        return None
