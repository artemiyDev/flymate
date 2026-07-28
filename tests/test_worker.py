from __future__ import annotations

from datetime import date
from types import SimpleNamespace

import pytest
import fakeredis.aioredis

from bot.worker import (
    _notification_text,
    build_deeplink,
    build_search_url,
    fetch_prices_for_month,
    human_duration,
    month_span,
    price_tracking_key,
)


def test_worker_formatting_helpers():
    assert month_span(date(2026, 1, 31), date(2026, 3, 1)) == ["2026-01", "2026-02", "2026-03"]
    assert human_duration(125) == "2h 05m"
    assert price_tracking_key(1, "MOW", "AYT", "2026-08-01", False).startswith("subs:1:")
    assert build_deeplink("/search/MOW0108AYT1", marker="abc", language="en")
    assert "MOW0108AYT21" in build_search_url("MOW", "AYT", "2026-08-01", language="en")
    assert build_deeplink(None) is None


@pytest.mark.asyncio
async def test_fetch_prices_retries_transient_response(monkeypatch):
    responses = [
        SimpleNamespace(status=429, headers={"Retry-After": "0"}, text=lambda: None),
        SimpleNamespace(status=200),
    ]

    class Response:
        def __init__(self, raw):
            self.status = raw.status
            self.headers = getattr(raw, "headers", {})

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        async def json(self):
            return {"success": True, "data": []}

        async def text(self):
            return "rate limited"

    class Session:
        def get(self, *args, **kwargs):
            return Response(responses.pop(0))

    monkeypatch.setattr("bot.worker.asyncio.sleep", lambda *_: _completed())
    result = await fetch_prices_for_month(
        Session(), "https://example.test", "token", "MOW", "AYT", "2026-08", False, "RUB"
    )
    assert result == []


async def _completed():
    return None


@pytest.mark.asyncio
async def test_price_provider_response_is_cached_and_round_trip_params_are_sent():
    redis = fakeredis.aioredis.FakeRedis(decode_responses=True)

    class Response:
        status = 200
        headers = {}

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        async def json(self):
            return {"data": [{"price": 100, "departure_at": "2026-08-01T10:00:00Z"}]}

    class Session:
        def __init__(self):
            self.calls = []

        def get(self, *args, **kwargs):
            self.calls.append(kwargs["params"])
            return Response()

    session = Session()
    first = await fetch_prices_for_month(
        session,
        "https://example.test",
        "token",
        "MOW",
        "AYT",
        "2026-08",
        False,
        "RUB",
        return_month="2026-09",
        redis=redis,
    )
    second = await fetch_prices_for_month(
        session,
        "https://example.test",
        "token",
        "MOW",
        "AYT",
        "2026-08",
        False,
        "RUB",
        return_month="2026-09",
        redis=redis,
    )
    assert first == second
    assert len(session.calls) == 1
    assert session.calls[0]["one_way"] == "false"
    assert session.calls[0]["return_at"] == "2026-09"
    assert int(await redis.hget("flymate:worker:metrics", "cache_hits")) == 1
    await redis.aclose()


@pytest.mark.asyncio
async def test_single_offer_notification_is_compact_and_localized():
    redis = fakeredis.aioredis.FakeRedis(decode_responses=True)
    await redis.set("city:MOW", "Moscow")
    await redis.set("city:AYT", "Antalya")
    await redis.set("airline:SU", "Aeroflot")
    payload = {
        "subscription_origin": "MOW",
        "subscription_destination": "AYT",
        "departure_at": "2026-08-10T10:00:00+00:00",
        "return_at": "2026-08-20T12:00:00+00:00",
        "price": 9000,
        "previous_price": 10000,
        "currency": "RUB",
        "airline": "SU",
        "transfers": 0,
        "duration": 180,
        "deeplink": "https://aviasales.com/example",
        "search_link": "https://aviasales.com/search/example",
    }
    text = await _notification_text(redis, payload, "en")
    assert "Moscow (MOW)" in text
    assert "Antalya (AYT)" in text
    assert "Down 1000 RUB (-10.0%)" in text
    assert "Direct" in text
    assert text.count("Buy ticket") == 1
    await redis.aclose()
