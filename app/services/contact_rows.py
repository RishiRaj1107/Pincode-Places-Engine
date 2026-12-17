"""Shared contact filtering and ranking for browser results and exports."""
import re

from app.core.models import Place

_EMAIL = re.compile(r"[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+")
_CONFIDENCE = {"high": 0, "medium": 1}


def clean_email(value: str | None) -> str | None:
    value = (value or "").strip()
    if len(value) <= 254 and _EMAIL.fullmatch(value):
        return value
    return None


def has_phone(place: Place) -> bool:
    # Accept a plausible dialable number even when local normalization failed.
    return any(value and len(re.sub(r"\D", "", value)) >= 6
               for value in (place.phone_e164, place.phone))


def has_contact(place: Place) -> bool:
    return bool(has_phone(place) or clean_email(place.email))


def rank_key(place: Place) -> tuple:
    return (
        _CONFIDENCE.get(place.confidence, 2),
        -(place.rating if place.rating is not None else -1),
        -(place.rating_count or 0),
        place.name.casefold(),
        place.id,
    )


def contact_rows(places: list[Place]) -> list[Place]:
    return sorted((p for p in places if has_contact(p)), key=rank_key)
