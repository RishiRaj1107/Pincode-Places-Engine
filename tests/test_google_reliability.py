import asyncio
import time
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime

import httpx
import pytest
from shapely.geometry import box

from app.adapters.places.google_places import GooglePlacesProvider
from app.core.errors import ProviderAuthError, ProviderError, RateLimitError, TemporaryProviderError
from app.services.request_counter import RequestCounter
from app.services.grid_engine import GridEngine, coarse_cells
from tests.contract.test_place_provider_contract import CELL, GOOGLE_FIXTURE, KNOWN

SECRET = "test-key-do-not-log"


def provider(cats, handler):
    return GooglePlacesProvider(SECRET, cats, client=httpx.AsyncClient(
        transport=httpx.MockTransport(handler)))


@pytest.fixture
def sleeps(monkeypatch):
    waits = []

    async def sleep(delay):
        waits.append(delay)

    monkeypatch.setattr(asyncio, "sleep", sleep)
    return waits


async def test_retries_respect_retry_after_and_count_attempts(cats, sleeps):
    responses = iter([
        httpx.Response(429, headers={"Retry-After": "3"}),
        httpx.Response(503),
        httpx.Response(200, json=GOOGLE_FIXTURE),
    ])
    calls = []

    def handle(request):
        calls.append(request)
        return next(responses)

    p = provider(cats, handle)
    counter = RequestCounter()
    try:
        places = await p.search_with_accounting(CELL, KNOWN, counter.record)
        assert len(places) == 1
        assert len(calls) == counter.used == 3
        assert sleeps[0] >= 3 and 1 <= sleeps[1] <= 1.25
        assert len(sleeps) == 2
    finally:
        await p.aclose()


async def test_persistent_429_three_attempts_no_final_sleep(cats, sleeps):
    calls = []

    def handle(request):
        calls.append(request)
        return httpx.Response(429, text=SECRET)

    p = provider(cats, handle)
    try:
        with pytest.raises(RateLimitError) as exc:
            await p.search(CELL, KNOWN)
        assert len(calls) == 3 and len(sleeps) == 2
        assert SECRET not in str(exc.value)
    finally:
        await p.aclose()


@pytest.mark.parametrize("header", ["60", format_datetime(datetime.now(timezone.utc) + timedelta(minutes=60))])
async def test_long_retry_after_stops_without_retry(cats, sleeps, header):
    calls = []

    def handle(request):
        calls.append(request)
        return httpx.Response(429, headers={"Retry-After": header})

    p = provider(cats, handle)
    try:
        with pytest.raises(RateLimitError):
            await p.search(CELL, KNOWN)
        assert len(calls) == 1 and not sleeps
    finally:
        await p.aclose()


def test_retry_after_date_and_invalid_header():
    value = format_datetime(datetime.now(timezone.utc) + timedelta(seconds=5), usegmt=True)
    assert 0 < GooglePlacesProvider._retry_after(httpx.Response(429, headers={"Retry-After": value})) <= 5
    assert GooglePlacesProvider._retry_after(httpx.Response(429, headers={"Retry-After": "nonsense"})) is None


@pytest.mark.parametrize("status,body,error", [
    (400, {"error": {"details": [{"reason": "API_KEY_INVALID"}], "message": SECRET}}, ProviderAuthError),
    (401, {"error": {"message": SECRET}}, ProviderAuthError),
    (403, {"error": {"message": SECRET}}, ProviderAuthError),
    (400, {"error": {"message": SECRET}}, ProviderError),
    (200, [SECRET], ProviderError),
    (200, {"places": [SECRET]}, ProviderError),
])
async def test_invalid_key_or_payload_no_retry_no_secret(cats, sleeps, status, body, error):
    calls = []

    def handle(request):
        calls.append(request)
        return httpx.Response(status, json=body)

    p = provider(cats, handle)
    try:
        with pytest.raises(error) as exc:
            await p.search(CELL, KNOWN)
        assert SECRET not in str(exc.value)
        assert len(calls) == 1 and not sleeps
    finally:
        await p.aclose()


async def test_invalid_json_safe_error(cats):
    p = provider(cats, lambda req: httpx.Response(200, text=SECRET))
    try:
        with pytest.raises(ProviderError) as exc:
            await p.search(CELL, KNOWN)
        assert SECRET not in str(exc.value)
    finally:
        await p.aclose()


@pytest.mark.parametrize("recover", [True, False])
async def test_network_failure_retries(cats, sleeps, recover):
    calls = []

    def handle(request):
        calls.append(request)
        if recover and len(calls) == 2:
            return httpx.Response(200, json=GOOGLE_FIXTURE)
        raise httpx.ConnectError(SECRET, request=request)

    p = provider(cats, handle)
    try:
        if recover:
            assert await p.search(CELL, KNOWN)
            assert len(calls) == 2 and len(sleeps) == 1
        else:
            with pytest.raises(TemporaryProviderError) as exc:
                await p.search(CELL, KNOWN)
            assert len(calls) == 3 and len(sleeps) == 2
            assert SECRET not in str(exc.value)
    finally:
        await p.aclose()


POLYGON = box(80.95, 26.80, 81.05, 26.88)


async def test_retry_attempts_are_counted_and_preserve_results(cats, sleeps):
    calls = []

    def handle(request):
        calls.append(request)
        if len(calls) == 1:
            return httpx.Response(200, json=GOOGLE_FIXTURE)
        return httpx.Response(429)

    p = provider(cats, handle)
    try:
        result = await GridEngine(p, 2000, 150, 1, RequestCounter()).scan(POLYGON, KNOWN)
        assert len(calls) == result.api_calls == 4
        assert result.truncated and result.stop_reason == "rate_limit"
        assert len(result.places) == 1
    finally:
        await p.aclose()


@pytest.mark.parametrize("concurrency", [1, 2])
async def test_quota_stops_new_cells_and_keeps_completed_inflight(cats, concurrency):
    calls = []
    second_started = asyncio.Event()

    async def handle(request):
        calls.append(request)
        if len(calls) == 1:
            if concurrency == 2:
                await second_started.wait()
                await asyncio.sleep(0)
            return httpx.Response(200, json=GOOGLE_FIXTURE)
        second_started.set()
        return httpx.Response(429, headers={"Retry-After": "60"})

    p = provider(cats, handle)
    try:
        result = await GridEngine(p, 2000, 150, concurrency, RequestCounter()).scan(POLYGON, KNOWN)
        assert result.stop_reason == "rate_limit" and result.truncated
        assert result.api_calls == len(calls) == 2
        assert len(result.places) == 1
    finally:
        await p.aclose()


async def test_no_successful_grid_returns_rate_limit_error(cats):
    p = provider(cats, lambda req: httpx.Response(429, headers={"Retry-After": "60"}))
    try:
        with pytest.raises(RateLimitError):
            await GridEngine(p, 2000, 150, 1, RequestCounter()).scan(POLYGON, KNOWN)
    finally:
        await p.aclose()


async def test_temporary_error_keeps_partial_results(cats):
    calls = []

    def handle(request):
        calls.append(request)
        if len(calls) == 1:
            return httpx.Response(200, json=GOOGLE_FIXTURE)
        return httpx.Response(503, headers={"Retry-After": "60"})

    p = provider(cats, handle)
    try:
        result = await GridEngine(p, 2000, 150, 1, RequestCounter()).scan(POLYGON, KNOWN)
        assert result.truncated and result.stop_reason == "provider_unavailable"
        assert result.api_calls == len(calls) == 2 and result.places
    finally:
        await p.aclose()


async def test_search_timeout_cancels_inflight_and_preserves_results(cats):
    calls = []
    cancelled = asyncio.Event()

    async def handle(request):
        calls.append(request)
        if len(calls) == 1:
            return httpx.Response(200, json=GOOGLE_FIXTURE)
        try:
            await asyncio.sleep(5)
        finally:
            cancelled.set()

    p = provider(cats, handle)
    try:
        result = await GridEngine(p, 2000, 150, 1, RequestCounter()).scan(
            POLYGON, KNOWN, deadline=time.monotonic() + 0.2)
        assert result.stop_reason == "timeout" and result.truncated
        assert result.api_calls == len(calls) == 2 and result.places
        assert cancelled.is_set()
    finally:
        await p.aclose()


async def test_concurrent_calls_count_all_cells_without_cap(cats):
    calls = []
    active = peak = 0

    async def handle(request):
        nonlocal active, peak
        calls.append(request)
        active += 1
        peak = max(peak, active)
        try:
            await asyncio.sleep(0.001)
            return httpx.Response(200, json={"places": []})
        finally:
            active -= 1

    p = provider(cats, handle)
    try:
        result = await GridEngine(p, 2000, 150, 5, RequestCounter()).scan(POLYGON, KNOWN)
        assert len(calls) == result.api_calls == len(coarse_cells(POLYGON, 2000))
        assert peak == 5 and not result.truncated
    finally:
        await p.aclose()


async def test_fatal_error_cancels_other_inflight_cells(cats):
    first_started = asyncio.Event()
    cancelled = asyncio.Event()
    calls = []

    async def handle(request):
        calls.append(request)
        if len(calls) == 1:
            first_started.set()
            try:
                await asyncio.sleep(5)
            finally:
                cancelled.set()
        await first_started.wait()
        return httpx.Response(403)

    p = provider(cats, handle)
    try:
        with pytest.raises(ProviderAuthError):
            await GridEngine(p, 2000, 150, 2, RequestCounter()).scan(POLYGON, KNOWN)
        assert cancelled.is_set() and len(calls) == 2
    finally:
        await p.aclose()


async def test_terminal_quota_prevents_retry_already_waiting(cats):
    calls = []
    first_started = asyncio.Event()

    async def handle(request):
        calls.append(request)
        if len(calls) == 1:
            first_started.set()
            return httpx.Response(429)
        await first_started.wait()
        return httpx.Response(429, headers={"Retry-After": "60"})

    p = provider(cats, handle)
    try:
        with pytest.raises(RateLimitError):
            await GridEngine(p, 2000, 150, 2, RequestCounter()).scan(POLYGON, KNOWN)
        assert len(calls) == 2
    finally:
        await p.aclose()
