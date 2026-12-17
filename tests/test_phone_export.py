import csv
import io
import json

import pytest

from app.core.models import Place
from app.core.phone import format_international, normalize_phone
from app.services import exporter


@pytest.mark.parametrize("raw,expected", [
    ("098765 43210", "+919876543210"),
    ("+91 98765 43210", "+919876543210"),
    ("919876543210", "+919876543210"),
    ("0522 400 1234", "+915224001234"),
    ("9876543210", "+919876543210"),
    ("+1 415 555 0100", "+14155550100"),
    ("12345", None), ("", None), (None, None),
])
def test_normalize_phone(raw, expected):
    assert normalize_phone(raw) == expected


def test_format_international():
    assert format_international("+919876543210") == "+91 98765 43210"
    assert format_international("+915224001234") == "+91 5224001234"
    assert format_international(None) == ""


def _place(**kw):
    base = dict(id="1", source="x", name="Shop, \"A\"", lat=26.8, lng=80.9, address="1 Road",
                postal_code="226010", phone="098765 43210", phone_e164="+919876543210",
                rating=4.5, rating_count=10, opening_hours=["Mon: 9-5", "Tue: 9-5"],
                open_now=True, confidence="high", maps_url="https://maps.example/1")
    base.update(kw)
    return Place(**base)


def test_csv_phone_is_excel_safe_and_round_trips():
    raw = exporter.to_csv([_place()])
    assert raw.startswith(b"\xef\xbb\xbf")
    rows = list(csv.reader(io.StringIO(raw.decode("utf-8-sig"))))
    assert rows[0][0] == "Name" and rows[1][0] == 'Shop, "A"'
    assert '="+91 98765 43210"' in rows[1] and '="+919876543210"' in rows[1]
    assert rows[1][rows[0].index("Opening hours")] == "Mon: 9-5 | Tue: 9-5"


def test_csv_plain_phone_option_and_formula_guard():
    rows = list(csv.reader(io.StringIO(exporter.to_csv([_place(name="=SUM(A1)")], excel_safe=False).decode("utf-8-sig"))))
    assert rows[1][0] == "'=SUM(A1)"
    assert "+91 98765 43210" in rows[1]


def test_json_shape_is_stable():
    doc = json.loads(exporter.to_json([_place(phone=None, phone_e164=None, rating=None, email="contact@example.org")], "226010", "medical shop", "google"))
    assert doc["meta"]["count"] == 1 and doc["meta"]["pincode"] == "226010"
    row = doc["places"][0]
    assert list(row)[:3] == ["name", "address", "pincode"]
    assert row["phone"] is None and row["phone_e164"] is None and row["rating"] is None
    assert row["email"] == "contact@example.org"
    assert row["opening_hours"] == ["Mon: 9-5", "Tue: 9-5"]


def test_export_endpoint(monkeypatch):
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient
    monkeypatch.setenv("PLACE_PROVIDER", "mock")
    monkeypatch.setenv("BOUNDARY_PROVIDER", "mock")
    from app.main import app
    c = TestClient(app)
    body = {"format": "csv", "pincode": "226010", "query": "Medical Shop", "places": [_place().model_dump()]}
    r = c.post("/export", json=body)
    assert r.status_code == 200 and "medical-shop-226010.csv" in r.headers["content-disposition"]
    r = c.post("/export", json={**body, "format": "json"})
    assert r.json()["places"][0]["phone_e164"] == "+919876543210"
    assert c.post("/export", json={**body, "format": "xml"}).status_code == 422


async def test_search_fills_phone_e164(service):
    r = await service.search("226010", "pharmacy")
    assert r.attribution
    assert all(p.phone_e164 is None or p.phone_e164.startswith("+") for p in r.places)
