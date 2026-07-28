from __future__ import annotations

from datetime import date, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock

import fakeredis.aioredis
import pytest
from sqlalchemy import select

from bot.db.models import NotificationOutbox, PriceSnapshot
from bot.db.repo_subscriptions import SubscriptionsRepo
from bot.db.repo_users import UsersRepo
from bot.worker import process_subscription


async def make_subscription(db_session, *, expired: bool = False):
    user = await UsersRepo.upsert_identity(
        db_session,
        user_id=9001,
        username="flyer",
        first_name="Flyer",
        last_name=None,
        language_code="en",
    )
    start = date.today() - timedelta(days=3) if expired else date.today() + timedelta(days=1)
    end = date.today() - timedelta(days=1) if expired else date.today() + timedelta(days=4)
    subscription = await SubscriptionsRepo.create(
        db_session,
        user_id=user.user_id,
        origin="MOW",
        destination="AYT",
        range_from=start,
        range_to=end,
        direct=True,
        max_price=None,
        currency="RUB",
    )
    await db_session.commit()
    return subscription


@pytest.mark.asyncio
async def test_expired_subscription_is_deleted(db_session):
    subscription = await make_subscription(db_session, expired=True)
    redis = fakeredis.aioredis.FakeRedis(decode_responses=True)
    await redis.set(f"subs:{subscription.id}:old", "1")
    bot = SimpleNamespace(send_message=AsyncMock())
    await process_subscription(
        bot,
        redis,
        db_session,
        SimpleNamespace(),
        SimpleNamespace(
            WEB_APP_URL="https://flymate.run.place",
            TRAVELPAYOUTS_MARKER="",
            AVIASALES_API_TOKEN="test",
        ),
        subscription,
    )
    assert await SubscriptionsRepo.get_by_id(db_session, subscription.id, 9001) is None
    assert await redis.exists(f"subs:{subscription.id}:old") == 0
    assert bot.send_message.await_count == 1
    await redis.aclose()


@pytest.mark.asyncio
async def test_price_offer_queues_single_durable_notification(db_session, monkeypatch):
    subscription = await make_subscription(db_session)
    offer = {
        "origin": "MOW",
        "destination": "AYT",
        "departure_at": (date.today() + timedelta(days=2)).isoformat() + "T12:00:00+00:00",
        "price": 10000,
        "airline": "SU",
        "transfers": 0,
        "duration": 180,
        "origin": "MOW",
        "destination": "AYT",
        "link": "/search/MOWAYT",
    }
    higher_offer = dict(offer, price=12500)
    monkeypatch.setattr(
        "app.services.prices.fetch_prices_for_month",
        AsyncMock(return_value=[higher_offer, offer]),
    )
    bot = SimpleNamespace(send_message=AsyncMock())
    redis = fakeredis.aioredis.FakeRedis(decode_responses=True)
    await process_subscription(
        bot,
        redis,
        db_session,
        SimpleNamespace(),
        SimpleNamespace(
            WEB_APP_URL="https://flymate.run.place",
            TRAVELPAYOUTS_MARKER="",
            AVIASALES_API_TOKEN="test",
        ),
        subscription,
    )
    assert bot.send_message.await_count == 0
    events = list((await db_session.execute(select(NotificationOutbox))).scalars())
    snapshots = list((await db_session.execute(select(PriceSnapshot))).scalars())
    assert len(events) == 1
    assert events[0].payload["price"] == 10000
    assert len(snapshots) == 1
    assert float(subscription.current_price) == 10000
    await redis.aclose()
