from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

import pytest

from bot.db.repo_subscriptions import SubscriptionsRepo
from bot.db.repo_users import UsersRepo


@pytest.mark.asyncio
async def test_subscription_repository_lifecycle(db_session):
    user = await UsersRepo.upsert_identity(
        db_session,
        user_id=7001,
        username="owner",
        first_name="Owner",
        last_name=None,
        language_code="en",
    )
    subscription = await SubscriptionsRepo.create(
        db_session,
        user_id=user.user_id,
        origin="mow",
        destination="ayt",
        range_from=date.today() + timedelta(days=1),
        range_to=date.today() + timedelta(days=5),
        direct=False,
        max_price=Decimal("123.45"),
        currency="rub",
    )
    await db_session.commit()
    assert subscription.origin == "MOW"
    assert user.subs_active_cnt == 1
    assert subscription in await SubscriptionsRepo.fetch_due(db_session)

    assert await SubscriptionsRepo.update_max_price(
        db_session, subscription.id, user.user_id, None
    )
    assert subscription.max_price is None
    assert not await SubscriptionsRepo.update_max_price(
        db_session, subscription.id, 9999, Decimal("1")
    )
    await SubscriptionsRepo.bump_next_check(db_session, subscription.id)
    assert subscription.last_checked_at is not None
    await SubscriptionsRepo.set_active(db_session, subscription.id, user.user_id, False)
    assert subscription.active is False
    assert user.subs_active_cnt == 0
    assert await SubscriptionsRepo.delete(db_session, subscription.id, user.user_id) == subscription.id


@pytest.mark.asyncio
async def test_notifications_disabled_users_are_not_due(db_session):
    user = await UsersRepo.upsert_identity(
        db_session,
        user_id=7002,
        username=None,
        first_name="Silent",
        last_name=None,
        language_code="ru",
    )
    await UsersRepo.set_notifications_enabled(db_session, user.user_id, False)
    await SubscriptionsRepo.create(
        db_session,
        user_id=user.user_id,
        origin="MOW",
        destination="AYT",
        range_from=date.today(),
        range_to=date.today() + timedelta(days=1),
        direct=True,
        max_price=None,
        currency="RUB",
    )
    assert await SubscriptionsRepo.fetch_due(db_session) == []
