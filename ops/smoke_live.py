"""Run a reversible, signed Telegram Mini App smoke test against a live API."""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import time
from datetime import date, timedelta
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from sqlalchemy import delete, select

from bot.db.engine import close_db_engine, get_sessionmaker, init_db_engine
from bot.db.models import FlightSubscription, User
from bot.settings import settings


BASE_URL = "http://127.0.0.1:8000"
TEST_USER_ID = 987_654_321_012_345


def signed_init_data() -> str:
    values = {
        "auth_date": str(int(time.time())),
        "query_id": "flymate-live-smoke",
        "user": json.dumps(
            {
                "id": TEST_USER_ID,
                "first_name": "FlyMate",
                "last_name": "Smoke Test",
                "username": "flymate_smoke_test",
                "language_code": "en",
            },
            separators=(",", ":"),
        ),
    }
    check_string = "\n".join(f"{key}={values[key]}" for key in sorted(values))
    secret = hmac.new(b"WebAppData", settings.TG_TOKEN.encode(), hashlib.sha256).digest()
    values["hash"] = hmac.new(secret, check_string.encode(), hashlib.sha256).hexdigest()
    return urlencode(values)


def api_call(method: str, path: str, init_data: str, payload: dict | None = None):
    body = json.dumps(payload).encode() if payload is not None else None
    request = Request(
        BASE_URL + path,
        data=body,
        method=method,
        headers={
            "Authorization": f"tma {init_data}",
            "Content-Type": "application/json",
        },
    )
    try:
        with urlopen(request, timeout=15) as response:
            raw = response.read()
            return response.status, json.loads(raw) if raw else None
    except HTTPError as exc:
        detail = exc.read().decode(errors="replace")[:500]
        raise RuntimeError(f"{method} {path} failed with {exc.code}: {detail}") from exc


async def assert_clean_start() -> None:
    init_db_engine()
    async with get_sessionmaker()() as session:
        if await session.get(User, TEST_USER_ID) is not None:
            raise RuntimeError("Reserved smoke-test user already exists; refusing to overwrite it")
    await close_db_engine()


async def cleanup() -> None:
    init_db_engine()
    async with get_sessionmaker()() as session:
        await session.execute(
            delete(FlightSubscription).where(FlightSubscription.user_id == TEST_USER_ID)
        )
        await session.execute(delete(User).where(User.user_id == TEST_USER_ID))
        await session.commit()
        remaining = await session.scalar(
            select(User.user_id).where(User.user_id == TEST_USER_ID)
        )
        if remaining is not None:
            raise RuntimeError("Smoke-test cleanup failed")
    await close_db_engine()


def main() -> None:
    asyncio.run(assert_clean_start())
    init_data = signed_init_data()
    results: list[str] = []
    try:
        status, user = api_call("POST", "/api/v1/auth/telegram", init_data)
        assert status == 200 and user["user_id"] == TEST_USER_ID
        results.append("auth=200")

        status, user = api_call(
            "PATCH", "/api/v1/me/settings", init_data, {"language": "ru"}
        )
        assert status == 200 and user["language"] == "ru"
        status, user = api_call("POST", "/api/v1/auth/telegram", init_data)
        assert status == 200 and user["language"] == "ru"
        results.append("persisted-language=200")

        status, locations = api_call("GET", "/api/v1/locations/search?q=MOW", init_data)
        assert status == 200 and any(item["code"] == "MOW" for item in locations)
        results.append("locations=200")

        status, airports = api_call(
            "GET", "/api/v1/locations/search?q=sher", init_data
        )
        assert status == 200 and airports[0]["code"] == "SVO"
        results.append("airport-ranking=200")

        start = date.today() + timedelta(days=7)
        status, subscription = api_call(
            "POST",
            "/api/v1/subscriptions",
            init_data,
            {
                "origin": "MOW",
                "destination": "AYT",
                "range_from": start.isoformat(),
                "range_to": (start + timedelta(days=4)).isoformat(),
                "direct": True,
                "max_price": None,
                "currency": "RUB",
                "active": False,
            },
        )
        assert status == 201 and subscription["active"] is False
        subscription_id = subscription["id"]
        results.append("safe-create=201")

        status, refreshed = api_call(
            "POST", f"/api/v1/subscriptions/{subscription_id}/refresh", init_data
        )
        assert status == 200 and refreshed["active"] is False
        results.append("price-refresh=200")

        status, history = api_call(
            "GET", f"/api/v1/subscriptions/{subscription_id}/history", init_data
        )
        assert status == 200 and isinstance(history, list)
        results.append("history=200")

        status, updated = api_call(
            "PATCH",
            f"/api/v1/subscriptions/{subscription_id}",
            init_data,
            {"active": False, "max_price": 25000},
        )
        assert status == 200 and updated["active"] is False
        results.append("update=200")

        status, _ = api_call(
            "DELETE", f"/api/v1/subscriptions/{subscription_id}", init_data
        )
        assert status == 204
        results.append("delete=204")
    finally:
        asyncio.run(cleanup())
    print("FlyMate live smoke passed: " + ", ".join(results))


if __name__ == "__main__":
    main()
