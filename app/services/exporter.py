"""Turns canonical Place objects into CSV / JSON. Knows nothing about any provider, so the
export layout stays identical when the provider changes."""
import csv
import io
import json
import re
from datetime import datetime, timezone
from typing import Callable

from app.core.models import Place
from app.core.phone import format_international
from app.services.contact_rows import clean_email, contact_rows

# (json key, CSV header, getter). This list IS the export contract: edit it in one place.
FIELDS: list[tuple[str, str, Callable[[Place], object]]] = [
    ("name", "Name", lambda p: p.name),
    ("address", "Address", lambda p: p.address or ""),
    ("pincode", "Pincode", lambda p: p.postal_code or ""),
    ("phone", "Phone", lambda p: format_international(p.phone_e164) or (p.phone or "")),
    ("phone_e164", "Phone (E.164)", lambda p: p.phone_e164 or ""),
    ("email", "Email", lambda p: clean_email(p.email) or ""),
    ("email_source", "Email source", lambda p: (p.email_source or "") if clean_email(p.email) else ""),
    ("rating", "Rating", lambda p: "" if p.rating is None else p.rating),
    ("rating_count", "Reviews", lambda p: "" if p.rating_count is None else p.rating_count),
    ("opening_hours", "Opening hours", lambda p: " | ".join(p.opening_hours or [])),
    ("open_now", "Open now", lambda p: "" if p.open_now is None else ("yes" if p.open_now else "no")),
    ("latitude", "Latitude", lambda p: p.lat),
    ("longitude", "Longitude", lambda p: p.lng),
    ("maps_url", "Maps link", lambda p: p.maps_url or ""),
    ("match_confidence", "Match confidence", lambda p: p.confidence or ""),
    ("source", "Source", lambda p: p.source),
]
PHONE_KEYS = {"phone", "phone_e164"}
_FORMULA_START = ("=", "+", "-", "@", "\t", "\r")


def _csv_cell(key: str, value, excel_safe: bool):
    if isinstance(value, str) and value:
        if key in PHONE_KEYS and value.startswith("+") and excel_safe and re.fullmatch(r"\+[0-9 ()-]+", value):
            return f'="{value}"'  # Excel shows it as text and keeps the + and every digit
        if value.startswith(_FORMULA_START) and (key not in PHONE_KEYS or not re.fullmatch(r"\+[0-9 ()-]+", value)):
            return "'" + value  # blocks spreadsheet formula injection from place names
    return value


def to_csv(places: list[Place], excel_safe: bool = True) -> bytes:
    buf = io.StringIO(newline="")
    w = csv.writer(buf, lineterminator="\r\n")
    w.writerow([h for _, h, _ in FIELDS])
    for p in contact_rows(places):
        w.writerow([_csv_cell(k, g(p), excel_safe) for k, _, g in FIELDS])
    return ("\ufeff" + buf.getvalue()).encode("utf-8")  # BOM so Excel reads UTF-8 correctly


def to_json(places: list[Place], pincode: str = "", query: str = "", provider: str = "") -> bytes:
    rows = []
    for p in contact_rows(places):
        row = {k: g(p) for k, _, g in FIELDS if k != "opening_hours" and k != "open_now"}
        row["opening_hours"] = p.opening_hours or []
        row["open_now"] = p.open_now
        row["phone"] = format_international(p.phone_e164) or p.phone
        row["phone_e164"] = p.phone_e164
        for k in ("address", "pincode", "email", "email_source", "maps_url", "match_confidence", "rating", "rating_count"):
            if row.get(k) == "":
                row[k] = None
        rows.append(row)
    doc = {
        "meta": {"pincode": pincode, "query": query, "provider": provider, "count": len(rows),
                 "exported_at": datetime.now(timezone.utc).isoformat(timespec="seconds")},
        "places": rows,
    }
    return json.dumps(doc, ensure_ascii=False, indent=2).encode("utf-8")


def filename(pincode: str, query: str, ext: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", (query or "places").lower()).strip("-")[:40] or "places"
    pin = re.sub(r"\D", "", pincode or "")[:6]
    return f"{slug}-{pin}.{ext}" if pin else f"{slug}.{ext}"
