from shapely.geometry import box

from app.core.models import Place
from app.services.clipper import clip
from app.services.dedupe import dedupe


def mk(i, name, lat, lng, addr="x 226010", src="g", postal=None):
    return Place(id=i, source=src, name=name, lat=lat, lng=lng, address=addr, postal_code=postal)


def test_dedupe_same_id_and_near_same_name():
    ps = [mk("1", "Apollo Pharmacy", 26.8, 81.0), mk("1", "Apollo Pharmacy", 26.8, 81.0),
          mk("2", "Apollo  pharmacy", 26.80005, 81.00005), mk("3", "Other", 26.8, 81.0)]
    assert {p.id for p in dedupe(ps)} == {"1", "3"}


def test_clip_confidence_levels():
    poly = box(80.9, 26.7, 81.1, 26.9)
    inside_ok = mk("a", "A", 26.8, 81.0)
    inside_wrong_pin = mk("b", "B", 26.8, 81.0, addr="x 226011")
    outside_ok_pin = mk("c", "C", 27.5, 81.0)
    outside_wrong = mk("d", "D", 27.5, 81.0, addr="x 226099")
    out, dropped = clip([inside_ok, inside_wrong_pin, outside_ok_pin, outside_wrong], poly, "226010")
    conf = {p.id: p.confidence for p in out}
    assert conf == {"a": "high", "b": "medium", "c": "medium"}
    assert dropped == 1
