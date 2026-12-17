
import asyncio
import logging
from functools import lru_cache
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Response, Header, Request

from app.core.categories import CategoryMapper
from app.core.config import Settings
from app.core.errors import (
    AppError,
    ProviderAuthError,
    ProviderError,
    RateLimitError,
    SearchTimeout,
    TemporaryProviderError,
    BoundaryNotFound,
    ConfigError,
    InvalidPincode,
    InvalidQuery,
    UnknownCategory,
)
from app.core.models import ExportRequest, SearchResponse
from app.factory import build_boundary_provider, build_place_provider, build_email_lookup
from app.services import exporter
from app.services.search_service import SearchService


router = APIRouter()
logger = logging.getLogger(__name__)


@lru_cache
def get_settings() -> Settings:
    return Settings.from_env()


@lru_cache
def get_categories() -> CategoryMapper:
    return CategoryMapper.from_file(get_settings().categories_path)


@lru_cache
def get_local_boundary():
    return build_boundary_provider(get_settings())


def _shared_limiter(request: Request, limit: int) -> asyncio.Semaphore:
    """One concurrency limit per Uvicorn worker/event loop, shared by all searches."""
    loop = asyncio.get_running_loop()
    state = getattr(request.app.state, "search_limiter", None)
    if state is None or state[0] is not loop or state[1] != limit:
        state = (loop, limit, asyncio.Semaphore(limit))
        request.app.state.search_limiter = state
    return state[2]


async def get_service(request: Request, api_key: Annotated[str | None, Header(alias="X-Google-API-Key")] = None):
    base = get_settings()
    key = (api_key or "").strip()
    if (base.place_provider == "google" or base.boundary_provider == "geocoding") and not key:
        raise HTTPException(400, "Enter your Google API key in the browser.")
    settings = base.model_copy(update={"google_api_key": key})
    places = boundaries = None
    try:
        cats = get_categories()
        places = build_place_provider(settings, cats)
        boundaries = (build_boundary_provider(settings) if settings.boundary_provider == "geocoding"
                      else get_local_boundary())
        yield SearchService(places, boundaries, cats, settings,
                            _shared_limiter(request, settings.max_concurrency),
                            email_lookup=build_email_lookup(settings))
    except AppError as exc:
        error = _http(exc)
        logger.warning("Request failed: %s HTTP %d", type(exc).__name__, error.status_code)
        raise error from None
    finally:
        if places is not None:
            await places.aclose()
        if boundaries is not None and settings.boundary_provider == "geocoding":
            await boundaries.aclose()


@lru_cache
def get_suggestions():
    return get_categories().suggestions()


def _http(exc: Exception) -> HTTPException:
    if isinstance(exc, (InvalidPincode, InvalidQuery, UnknownCategory)):
        return HTTPException(400, str(exc))

    if isinstance(exc, BoundaryNotFound):
        return HTTPException(404, str(exc))

    if isinstance(exc, ProviderAuthError):
        return HTTPException(403, "Provider denied access. Check your API key, enabled API, billing and restrictions.")

    if isinstance(exc, RateLimitError):
        return HTTPException(429, "Provider rate limit or quota exceeded. Check your quota or try again later.")

    if isinstance(exc, SearchTimeout):
        return HTTPException(504, "Search timed out. Please try again later.")

    if isinstance(exc, (ConfigError, TemporaryProviderError)):
        return HTTPException(503, str(exc) if isinstance(exc, ConfigError)
                             else "Provider temporarily unavailable. Try again later.")

    if isinstance(exc, ProviderError):
        return HTTPException(502, "Provider request failed. Check your provider settings or try again later.")

    return HTTPException(502, "Unable to complete the request.")


# Reusable query parameters and dependency
Pincode = Annotated[str, Query()]
Keyword = Annotated[str, Query()]
Service = Annotated[SearchService, Depends(get_service)]


@router.get("/health")
async def health():
    return {"status": "ok"}


@router.get("/api/status")
def status():
    s = get_settings()

    try:
        suggestions = get_suggestions()
    except Exception:
        logger.error("Failed to load category suggestions")
        suggestions = []

    return {
        "place_provider": s.place_provider,
        "boundary_provider": s.boundary_provider,
        "google_key_set": False,
        "needs_key": s.place_provider == "google" or s.boundary_provider == "geocoding",
        "suggestions": suggestions,
        "email_lookup_enabled": s.email_lookup_enabled and s.place_provider == "google",
    }


@router.get("/search", response_model=SearchResponse)
async def search(
    pincode: Pincode,
    keyword: Keyword,
    svc: Service,
):
    try:
        return await svc.search(pincode, keyword)
    except AppError as exc:
        error = _http(exc)
        logger.warning("Request failed: %s HTTP %d", type(exc).__name__, error.status_code)
        raise error from None


@router.post("/export")
def export(req: ExportRequest):
    if req.format == "csv":
        body = exporter.to_csv(req.places, req.excel_safe)
        media_type = "text/csv"
    else:
        body = exporter.to_json(
            req.places, req.pincode, req.query, req.provider
        )
        media_type = "application/json"

    filename = exporter.filename(req.pincode, req.query, req.format)

    return Response(
        content=body,
        media_type=media_type,
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"'
        },
    )
