import re

from app.core.geo import haversine_m
from app.core.models import Place


def _norm(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", name.lower()).strip()


def dedupe(places: list[Place], near_m: float = 30.0) -> list[Place]:
    """Drop repeated ids, then same-name places within near_m metres (only compares like names)."""
    by_id: dict[tuple[str, str], Place] = {}
    for p in places:
        by_id.setdefault((p.source, p.id), p)
    kept: list[Place] = []
    by_name: dict[str, list[Place]] = {}
    for p in by_id.values():
        same = by_name.setdefault(_norm(p.name), [])
        if any(haversine_m(p.lat, p.lng, k.lat, k.lng) <= near_m for k in same):
            continue
        same.append(p)
        kept.append(p)
    return kept
