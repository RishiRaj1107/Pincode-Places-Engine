from shapely.geometry import Polygon

from app.ports.boundary_provider import Boundary, BoundaryProvider


class MockBoundaryProvider(BoundaryProvider):
    async def get_boundary(self, pincode: str) -> Boundary:
        poly = Polygon([(80.96, 26.81), (81.03, 26.80), (81.04, 26.85), (81.01, 26.87), (80.97, 26.86)])
        return Boundary(pincode, poly, "mock", approximate=False)
