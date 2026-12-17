import asyncio
import csv
import io
import json
import time
from unittest.mock import AsyncMock

import httpx
import pytest

from app.adapters.contacts import website_email
from app.adapters.places.google_places import GooglePlacesProvider
from app.core.models import Place, Query
from app.core.geo import Cell
from app.services import exporter
from app.services.contact_rows import contact_rows, has_contact


def place(name, **kwargs):
    values = dict(id=name, source="mock", name=name, lat=18.5, lng=74.0,
                  confidence="high")
    values.update(kwargs)
    return Place(**values)


def test_contact_filter_and_rank_for_both_exports():
    rows = [
        place("missing", rating=5),
        place("phone only", phone="+91 98765 43210", rating=4.2),
        place("email only", email=" office@example.org ", rating=4.8),
        place("both", phone_e164="+919876543210", email="info@example.org", rating=4.8, rating_count=10),
        place("medium five", phone="022 12345678", rating=5, confidence="medium"),
        place("unrated", email="help@example.org"),
        place("invalid", phone=" - ", email="invalid"),
        place("unknown confidence", phone="12345678", rating=5, confidence=None),
    ]
    names = ["both", "email only", "phone only", "unrated", "medium five", "unknown confidence"]
    assert [p.name for p in contact_rows(rows)] == names
    data = json.loads(exporter.to_json(rows))
    assert data["meta"]["count"] == len(names)
    assert [p["name"] for p in data["places"]] == names
    assert data["places"][1]["email"] == "office@example.org"
    csv_data = list(csv.DictReader(io.StringIO(exporter.to_csv(rows).decode("utf-8-sig"))))
    assert [p["Name"] for p in csv_data] == names
    assert csv_data[1]["Email"] == "office@example.org"
    assert not has_contact(rows[0]) and not has_contact(rows[6])


def test_no_contacts_export_empty():
    rows = [place("none")]
    assert json.loads(exporter.to_json(rows))["meta"]["count"] == 0
    assert len(list(csv.reader(io.StringIO(exporter.to_csv(rows).decode("utf-8-sig"))))) == 1


def test_export_endpoint_filters_contacts_and_sorts():
    from fastapi.testclient import TestClient
    from app.main import app
    rows = [place("none", rating=5), place("phone", phone="12345678", rating=2),
            place("email", email="info@example.org", rating=5)]
    with TestClient(app) as c:
        r = c.post("/export", json={"format": "json", "places": [p.model_dump() for p in rows]})
        assert r.status_code == 200
        assert [p["name"] for p in r.json()["places"]] == ["email", "phone"]


@pytest.mark.parametrize("url", ["http://example.org", "https://localhost", "https://example.org:8443",
                                  "https://name:pass@example.org", "file:///etc/passwd"])
def test_unsafe_urls_rejected(url):
    with pytest.raises(ValueError):
        website_email._url(url)


@pytest.mark.parametrize("ip", ["127.0.0.1", "169.254.169.254", "10.0.0.1", "192.168.1.1",
                                 "100.64.0.1", "::1", "fc00::1", "224.0.0.1"])
def test_nonpublic_addresses_rejected(ip):
    assert not website_email._public_ip(ip)


async def test_website_email_contact_page(monkeypatch):
    monkeypatch.setattr(website_email, "_resolve", AsyncMock(return_value="8.8.8.8"))
    calls = []
    async def fetch(url, ip):
        calls.append(str(url))
        assert ip == "8.8.8.8"
        return {
            "/robots.txt": (200, "User-agent: *\nAllow: /"),
            "/": (200, '<a href="/contact">Contact</a>'),
            "/contact": (200, '<a href="mailto:office&#64;example.org?subject=Hello">Email</a>'),
        }[url.path]
    monkeypatch.setattr(website_email, "_fetch", fetch)
    assert await website_email.find_website_email("https://example.org") == (
        "office@example.org", "https://example.org/contact")
    assert len(calls) == 3


async def test_website_email_respects_robots(monkeypatch):
    monkeypatch.setattr(website_email, "_resolve", AsyncMock(return_value="8.8.8.8"))
    fetch = AsyncMock(return_value=(200, "User-agent: *\nDisallow: /"))
    monkeypatch.setattr(website_email, "_fetch", fetch)
    assert await website_email.find_website_email("https://example.org") is None
    assert fetch.await_count == 1


async def test_website_email_no_cross_origin_contact(monkeypatch):
    monkeypatch.setattr(website_email, "_resolve", AsyncMock(return_value="8.8.8.8"))
    fetch = AsyncMock(side_effect=[(404, ""), (200, '<a href="https://other.org/contact">Contact</a>')])
    monkeypatch.setattr(website_email, "_fetch", fetch)
    assert await website_email.find_website_email("https://example.org") is None
    assert fetch.await_count == 2


async def test_google_website_field_only_if_enabled(cats):
    for enabled in (False, True):
        def handler(request):
            fields = request.headers["X-Goog-FieldMask"].split(",")
            assert ("places.websiteUri" in fields) == enabled
            return httpx.Response(200, json={"places": [{"id": "1", "location": {"latitude": 18.5,
                "longitude": 74}, **({"websiteUri": "https://example.org"} if enabled else {})}]})
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            google = GooglePlacesProvider("test", cats, client=client, include_website=enabled)
            result = await google.search(Cell(73.9, 18.4, 74.1, 18.6), Query(text="chemist"))
            assert result[0].website == ("https://example.org" if enabled else None)
            assert result[0].email is None


async def test_enrichment_uses_same_website_only_once(service):
    service.email_lookup = AsyncMock(return_value=("info@example.org", "https://example.org/contact"))
    places = [place("one", website="https://example.org"), place("two", website="https://example.org"),
              place("already", email="existing@example.org", website="https://example.org")]
    assert await service._enrich_emails(places, time.monotonic() + 10)
    assert service.email_lookup.await_count == 1
    assert [p.email for p in places] == ["info@example.org", "info@example.org", "existing@example.org"]
    assert places[0].email_source == "https://example.org/contact"


async def test_email_deadline_preserves_places(service):
    async def slow(_):
        await asyncio.sleep(10)
    service.email_lookup = slow
    places = [place("phone", phone="12345678", website="https://example.org")]
    assert not await service._enrich_emails(places, time.monotonic() + 0.01)
    assert has_contact(places[0])


async def test_mixed_public_private_dns_rejected(monkeypatch):
    loop = asyncio.get_running_loop()
    monkeypatch.setattr(loop, "getaddrinfo", AsyncMock(return_value=[
        (2, 1, 6, "", ("8.8.8.8", 443)),
        (2, 1, 6, "", ("127.0.0.1", 443)),
    ]))
    with pytest.raises(ValueError):
        await website_email._resolve("example.org")


async def test_fetch_pins_ip_and_preserves_tls_host(monkeypatch):
    from contextlib import asynccontextmanager
    class Response:
        status_code = 200
        headers = {"content-type": "text/html"}
        async def aiter_raw(self, **kwargs):
            yield b"<html></html>"
    class Client:
        def __init__(self, **kwargs):
            assert kwargs["trust_env"] is False
            assert kwargs["follow_redirects"] is False
        async def __aenter__(self):
            return self
        async def __aexit__(self, *exc):
            pass
        @asynccontextmanager
        async def stream(self, method, url, **kwargs):
            assert method == "GET" and url.host == "8.8.8.8"
            assert kwargs["headers"]["Host"] == "example.org"
            assert kwargs["extensions"]["sni_hostname"] == "example.org"
            assert "X-Goog-Api-Key" not in kwargs["headers"]
            yield Response()
    monkeypatch.setattr(website_email.httpx, "AsyncClient", Client)
    assert await website_email._fetch(website_email._url("https://example.org"), "8.8.8.8") == (
        200, "<html></html>")
