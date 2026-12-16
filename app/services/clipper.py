import re

from shapely.geometry import Point
from shapely.geometry.base import BaseGeometry

from app.core.models import Place

PIN_RE = re.compile(r"\b[1-9]\d{5}\b")


def _address_matches(p: Place, pincode: str) -> bool:
    if p.postal_code:
        return p.postal_code.replace(" ", "") == pincode
    return bool(p.address and pincode in PIN_RE.findall(p.address))


def clip(places: list[Place], polygon: BaseGeometry, pincode: str) -> tuple[list[Place], int]:
    """high = inside polygon AND address pincode matches (or address has none);
    medium = exactly one signal agrees; dropped = neither."""
    out, dropped = [], 0
    for p in places:
        inside = polygon.covers(Point(p.lng, p.lat))
        has_pin = bool(p.postal_code) or bool(p.address and PIN_RE.search(p.address))
        addr_ok = _address_matches(p, pincode)
        if inside and (addr_ok or not has_pin):
            p.confidence = "high"
        elif inside or addr_ok:
            p.confidence = "medium"
        else:
            dropped += 1
            continue
        out.append(p)
    out.sort(key=lambda x: (x.confidence != "high", x.name))
    return out, dropped
