from __future__ import annotations

from datetime import date, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock

import fakeredis.aioredis
import pytest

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
async def test_price_offer_sends_notification_with_web_app(db_session, monkeypatch):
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
    monkeypatch.setattr("bot.worker.fetch_prices_for_month", AsyncMock(return_value=[offer]))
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
    assert bot.send_message.await_count == 1
    keyboard = bot.send_message.await_args.kwargs["reply_markup"]
    assert keyboard.inline_keyboard[0][0].web_app.url.startswith("https://flymate.run.place")
    await redis.aclose()
