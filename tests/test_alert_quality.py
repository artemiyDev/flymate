from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock

import fakeredis.aioredis
import pytest
from fastapi import HTTPException
from sqlalchemy import func, select

from app.api import _rate_limit
from app.services.prices import refresh_subscription_price
from bot.db.models import NotificationOutbox, PriceSnapshot
from bot.db.repo_subscriptions import SubscriptionsRepo
from bot.db.repo_users import UsersRepo


UTC = timezone.utc


async def _subscription(db_session, **overrides):
    user = await UsersRepo.upsert_identity(
        db_session,
        user_id=7001,
        username="quality",
        first_name="Quality",
        last_name=None,
        language_code="en",
    )
    start = date.today() + timedelta(days=5)
    values = {
        "origin": "MOW",
        "destination": "AYT",
        "range_from": start,
        "range_to": start + timedelta(days=5),
        "direct": False,
        "max_price": None,
        "currency": "RUB",
        "min_drop_percent": 5,
        "min_drop_amount": 100,
    }
    values.update(overrides)
    subscription = await SubscriptionsRepo.create(
        db_session, user_id=user.user_id, **values
    )
    await db_session.commit()
    return subscription


def _offer(price: int) -> dict:
    return {
        "origin": "MOW",
        "destination": "AYT",
        "departure_at": (date.today() + timedelta(days=7)).isoformat()
        + "T12:00:00+00:00",
        "return_at": None,
        "price": price,
        "airline": "SU",
        "transfers": 1,
        "duration": 180,
        "link": "/search/MOWAYT",
    }


@pytest.mark.asyncio
async def test_refresh_records_history_and_only_queues_meaningful_drops(
    db_session, monkeypatch
):
    subscription = await _subscription(db_session)
    redis = fakeredis.aioredis.FakeRedis(decode_responses=True)
    fetch = AsyncMock(
        side_effect=[[_offer(10000)], [_offer(9700)], [_offer(9000)], [_offer(9000)]]
    )
    monkeypatch.setattr("app.services.prices.fetch_prices_for_month", fetch)
    settings = SimpleNamespace(
        AVIASALES_API_TOKEN="test",
        TRAVELPAYOUTS_MARKER="marker",
        PRICE_CACHE_TTL_SECONDS=600,
    )

    await refresh_subscription_price(
        db_session,
        redis,
        SimpleNamespace(),
        settings,
        subscription,
        "en",
        enqueue_notification=True,
    )
    subscription.last_notified_price = Decimal("10000")
    subscription.last_notified_at = datetime.now(UTC) - timedelta(hours=2)

    await refresh_subscription_price(
        db_session,
        redis,
        SimpleNamespace(),
        settings,
        subscription,
        "en",
        enqueue_notification=True,
    )
    assert await db_session.scalar(select(func.count(NotificationOutbox.id))) == 1

    await refresh_subscription_price(
        db_session,
        redis,
        SimpleNamespace(),
        settings,
        subscription,
        "en",
        enqueue_notification=True,
    )
    await refresh_subscription_price(
        db_session,
        redis,
        SimpleNamespace(),
        settings,
        subscription,
        "en",
        enqueue_notification=True,
    )
    assert await db_session.scalar(select(func.count(NotificationOutbox.id))) == 2
    assert await db_session.scalar(select(func.count(PriceSnapshot.id))) == 3
    assert float(subscription.current_price) == 9000
    await redis.aclose()


@pytest.mark.asyncio
async def test_daily_notifications_are_coalesced_to_best_pending_offer(
    db_session, monkeypatch
):
    subscription = await _subscription(
        db_session,
        notification_frequency="daily",
        min_drop_percent=0,
        min_drop_amount=0,
    )
    subscription.last_notified_price = Decimal("12000")
    subscription.last_notified_at = datetime.now(UTC)
    redis = fakeredis.aioredis.FakeRedis(decode_responses=True)
    fetch = AsyncMock(side_effect=[[_offer(11000)], [_offer(9500)]])
    monkeypatch.setattr("app.services.prices.fetch_prices_for_month", fetch)
    settings = SimpleNamespace(
        AVIASALES_API_TOKEN="test",
        TRAVELPAYOUTS_MARKER="",
        PRICE_CACHE_TTL_SECONDS=600,
    )
    for _ in range(2):
        await refresh_subscription_price(
            db_session,
            redis,
            SimpleNamespace(),
            settings,
            subscription,
            "en",
            enqueue_notification=True,
        )
    events = list((await db_session.execute(select(NotificationOutbox))).scalars())
    assert len(events) == 1
    assert events[0].payload["price"] == 9500
    available_at = events[0].available_at
    if available_at.tzinfo is None:
        available_at = available_at.replace(tzinfo=UTC)
    assert available_at > datetime.now(UTC) + timedelta(hours=23)
    await redis.aclose()


@pytest.mark.asyncio
async def test_round_trip_preferences_and_safe_inactive_create(
    api_client, init_data_factory
):
    headers = {"Authorization": f"tma {init_data_factory(user_id=7010)}"}
    await api_client.post("/api/v1/auth/telegram", headers=headers)
    start = date.today() + timedelta(days=10)
    response = await api_client.post(
        "/api/v1/subscriptions",
        headers=headers,
        json={
            "origin": "MOW",
            "destination": "AYT",
            "range_from": start.isoformat(),
            "range_to": (start + timedelta(days=4)).isoformat(),
            "return_from": (start + timedelta(days=8)).isoformat(),
            "return_to": (start + timedelta(days=12)).isoformat(),
            "direct": False,
            "max_transfers": 1,
            "weekend_only": True,
            "max_price": 50000,
            "currency": "RUB",
            "notification_frequency": "daily",
            "min_drop_percent": 7,
            "min_drop_amount": 500,
            "active": False,
        },
    )
    assert response.status_code == 201
    payload = response.json()
    assert payload["active"] is False
    assert payload["return_from"] == (start + timedelta(days=8)).isoformat()
    assert payload["max_transfers"] == 1
    assert payload["origin_name"]

    invalid = await api_client.patch(
        f"/api/v1/subscriptions/{payload['id']}",
        headers=headers,
        json={"return_from": (start + timedelta(days=8)).isoformat(), "return_to": None},
    )
    assert invalid.status_code == 422


@pytest.mark.asyncio
async def test_redis_rate_limit_is_bounded():
    redis = fakeredis.aioredis.FakeRedis(decode_responses=True)
    await _rate_limit(redis, 1, "test", limit=2, window_seconds=60)
    await _rate_limit(redis, 1, "test", limit=2, window_seconds=60)
    with pytest.raises(HTTPException) as exc:
        await _rate_limit(redis, 1, "test", limit=2, window_seconds=60)
    assert exc.value.status_code == 429
    await redis.aclose()
