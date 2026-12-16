import math
from dataclasses import dataclass

from shapely.geometry import box as shp_box

M_PER_DEG_LAT = 111_320.0


def m_per_deg_lon(lat: float) -> float:
    return M_PER_DEG_LAT * math.cos(math.radians(lat))


def haversine_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6_371_000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = p2 - p1
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


@dataclass(frozen=True)
class Cell:
    min_lon: float
    min_lat: float
    max_lon: float
    max_lat: float

    @property
    def center_lat(self) -> float:
        return (self.min_lat + self.max_lat) / 2

    @property
    def center_lon(self) -> float:
        return (self.min_lon + self.max_lon) / 2

    @property
    def width_m(self) -> float:
        return (self.max_lon - self.min_lon) * m_per_deg_lon(self.center_lat)

    @property
    def height_m(self) -> float:
        return (self.max_lat - self.min_lat) * M_PER_DEG_LAT

    @property
    def size_m(self) -> float:
        return max(self.width_m, self.height_m)

    @property
    def radius_m(self) -> float:
        return 0.5 * math.hypot(self.width_m, self.height_m)

    @property
    def box(self):
        return shp_box(self.min_lon, self.min_lat, self.max_lon, self.max_lat)

    def split(self) -> list["Cell"]:
        mx, my = self.center_lon, self.center_lat
        return [
            Cell(self.min_lon, self.min_lat, mx, my),
            Cell(mx, self.min_lat, self.max_lon, my),
            Cell(self.min_lon, my, mx, self.max_lat),
            Cell(mx, my, self.max_lon, self.max_lat),
        ]
