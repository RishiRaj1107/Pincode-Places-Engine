from typing import Literal

from pydantic import BaseModel, Field


class Query(BaseModel):
    """What the user wants. Providers decide how to turn it into their own request."""

    text: str
    category: str | None = None


class Place(BaseModel):
    id: str
    source: str
    name: str

    lat: float = Field(ge=-90, le=90)
    lng: float = Field(ge=-180, le=180)

    address: str | None = None
    postal_code: str | None = None
    phone: str | None = None
    phone_e164: str | None = None
    email: str | None = None
    website: str | None = None
    email_source: str | None = None

    rating: float | None = Field(default=None, ge=0, le=5)
    rating_count: int | None = Field(default=None, ge=0)

    opening_hours: list[str] | None = None
    open_now: bool | None = None

    categories: list[str] = Field(default_factory=list)

    maps_url: str | None = None
    confidence: Literal["high", "medium"] | None = None


class BoundaryInfo(BaseModel):
    pincode: str
    source: str
    approximate: bool
    area_km2: float

    bbox: list[float] = Field(min_length=4, max_length=4)

    geometry: dict


class ScanStats(BaseModel):
    api_calls: int
    raw_results: int
    unique_results: int
    returned: int
    dropped_outside: int
    saturated_cells: int
    truncated: bool
    duration_s: float


class SearchResponse(BaseModel):
    pincode: str
    query: str
    category: str | None = None
    provider: str
    attribution: str = ""

    boundary: BoundaryInfo
    stats: ScanStats

    warnings: list[str] = Field(default_factory=list)
    places: list[Place]


class ExportRequest(BaseModel):
    """Visible rows; exports keep only places with a phone or email and rank them. No provider calls."""

    format: Literal["csv", "json"]
    pincode: str = ""
    query: str = ""
    provider: str = ""
    excel_safe: bool = True

    places: list[Place] = Field(max_length=5000)