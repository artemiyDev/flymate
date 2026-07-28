from __future__ import annotations

import fakeredis.aioredis
import pytest

from bot.db.redis_client import delete_subscription_cache, get_airline_name, get_airport_name
from bot.db.repo_users import UsersRepo


@pytest.mark.asyncio
async def test_user_repository_updates_identity_and_settings(db_session):
    user = await UsersRepo.upsert_identity(
        db_session,
        user_id=1601,
        username="first",
        first_name="First",
        last_name=None,
        language_code="de",
    )
    await db_session.commit()
    assert user.language == "ru"

    refreshed = await UsersRepo.upsert_identity(
        db_session,
        user_id=1601,
        username="second",
        first_name="Second",
        last_name="Name",
        language_code="en",
        is_premium=True,
        plan="premium",
    )
    assert refreshed.username == "second"
    assert refreshed.plan == "premium"
    assert await UsersRepo.get(db_session, 1601) is refreshed
    assert await UsersRepo.get_language(db_session, 1601) == "ru"
    assert not await UsersRepo.set_language(db_session, 1601, "de")
    assert await UsersRepo.set_language(db_session, 1601, "en")
    assert await UsersRepo.set_notifications_enabled(db_session, 1601, False)
    updated = await UsersRepo.update_settings(
        db_session,
        1601,
        {"language": "ru", "notifications_enabled": True, "plan": "ignored"},
    )
    assert updated is not None
    assert updated.language == "ru"
    assert updated.notifications_enabled is True


@pytest.mark.asyncio
async def test_redis_subscription_cleanup_is_scoped(monkeypatch):
    redis = fakeredis.aioredis.FakeRedis(decode_responses=True)
    await redis.mset(
        {
            "subs:1:minprice:a": "1",
            "subs:1:minprice:b": "2",
            "subs:2:minprice:a": "3",
        }
    )
    assert await delete_subscription_cache(1, redis) == 2
    assert await redis.exists("subs:2:minprice:a") == 1

    await redis.set("airport:MOW", "Moscow")
    await redis.set("airline:SU", "Aeroflot")
    monkeypatch.setattr("bot.db.redis_client.get_redis_client", lambda: redis)
    assert await get_airport_name("MOW") == "Moscow"
    assert await get_airport_name("ZZZ") == "ZZZ"
    assert await get_airline_name("SU") == "Aeroflot"
    assert await get_airline_name("") == "Unknown airline"
    await redis.aclose()
