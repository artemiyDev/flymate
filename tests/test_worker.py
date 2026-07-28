from __future__ import annotations

from datetime import date
from types import SimpleNamespace

import pytest

from bot.worker import (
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
