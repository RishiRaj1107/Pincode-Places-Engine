from abc import ABC, abstractmethod
from dataclasses import dataclass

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

    async def aclose(self) -> None:
        return None
