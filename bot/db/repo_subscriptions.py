from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Any, Sequence

from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from bot.db.models import FlightSubscription, NotificationOutbox, PriceSnapshot, User


UTC = timezone.utc


class SubscriptionsRepo:
    @staticmethod
    async def _sync_active_count(session: AsyncSession, user_id: int) -> None:
        count = await session.scalar(
            select(func.count(FlightSubscription.id)).where(
                FlightSubscription.user_id == user_id,
                FlightSubscription.active.is_(True),
            )
        )
        await session.execute(
            update(User).where(User.user_id == user_id).values(subs_active_cnt=int(count or 0))
        )

    @staticmethod
    async def create(
        session: AsyncSession,
        *,
        user_id: int,
        origin: str,
        destination: str,
        range_from: date,
        range_to: date,
        return_from: date | None = None,
        return_to: date | None = None,
        direct: bool = False,
        max_transfers: int | None = None,
        weekend_only: bool = False,
        max_price: Decimal | float | None = None,
        currency: str = "RUB",
        notification_frequency: str = "instant",
        min_drop_percent: Decimal | float = 5,
        min_drop_amount: Decimal | float = 0,
        check_interval_minutes: int = 5,
        active: bool = True,
    ) -> FlightSubscription:
        subscription = FlightSubscription(
            user_id=user_id,
            origin=origin.upper(),
            destination=destination.upper(),
            range_from=range_from,
            range_to=range_to,
            return_from=return_from,
            return_to=return_to,
            direct=direct,
            max_transfers=0 if direct else max_transfers,
            weekend_only=weekend_only,
            max_price=max_price,
            currency=currency.upper(),
            notification_frequency=notification_frequency,
            min_drop_percent=min_drop_percent,
            min_drop_amount=min_drop_amount,
            check_interval_minutes=check_interval_minutes,
            active=active,
            next_check_at=datetime.now(UTC),
        )
        session.add(subscription)
        await session.flush()
        await SubscriptionsRepo._sync_active_count(session, user_id)
        return subscription

    @staticmethod
    async def list_by_user(session: AsyncSession, user_id: int) -> Sequence[FlightSubscription]:
        result = await session.execute(
            select(FlightSubscription)
            .where(FlightSubscription.user_id == user_id)
            .order_by(FlightSubscription.created_at.desc())
        )
        return result.scalars().all()

    @staticmethod
    async def get_by_id(
        session: AsyncSession, subscription_id: int, user_id: int
    ) -> FlightSubscription | None:
        result = await session.execute(
            select(FlightSubscription).where(
                FlightSubscription.id == subscription_id,
                FlightSubscription.user_id == user_id,
            )
        )
        return result.scalar_one_or_none()

    @staticmethod
    async def update_for_user(
        session: AsyncSession,
        subscription_id: int,
        user_id: int,
        values: dict[str, Any],
    ) -> FlightSubscription | None:
        subscription = await SubscriptionsRepo.get_by_id(session, subscription_id, user_id)
        if subscription is None:
            return None
        searchable_fields = {
            "origin",
            "destination",
            "range_from",
            "range_to",
            "return_from",
            "return_to",
            "direct",
            "max_transfers",
            "weekend_only",
            "max_price",
            "currency",
        }
        notification_fields = {
            "notification_frequency",
            "min_drop_percent",
            "min_drop_amount",
        }
        for field, value in values.items():
            if field in searchable_fields | notification_fields:
                if field in {"origin", "destination", "currency"} and value:
                    value = value.upper()
                setattr(subscription, field, value)
        if searchable_fields.intersection(values):
            subscription.next_check_at = datetime.now(UTC)
            subscription.current_price = None
            subscription.current_departure_at = None
            subscription.current_return_at = None
            subscription.current_airline = None
            subscription.current_transfers = None
            subscription.current_duration_minutes = None
            subscription.current_deeplink = None
            subscription.last_notified_price = None
            subscription.last_notified_at = None
            await session.execute(
                delete(PriceSnapshot).where(PriceSnapshot.subscription_id == subscription_id)
            )
            await session.execute(
                delete(NotificationOutbox).where(NotificationOutbox.subscription_id == subscription_id)
            )
        await session.flush()
        return subscription

    @staticmethod
    async def set_active(
        session: AsyncSession, subscription_id: int, user_id: int, active: bool
    ) -> FlightSubscription | None:
        subscription = await SubscriptionsRepo.get_by_id(session, subscription_id, user_id)
        if subscription is None:
            return None
        subscription.active = active
        if active:
            subscription.next_check_at = datetime.now(UTC)
        await session.flush()
        await SubscriptionsRepo._sync_active_count(session, user_id)
        return subscription

    @staticmethod
    async def bump_next_check(session: AsyncSession, subscription_id: int) -> None:
        interval = await session.scalar(
            select(FlightSubscription.check_interval_minutes).where(FlightSubscription.id == subscription_id)
        )
        if interval is None:
            return
        now = datetime.now(UTC)
        await session.execute(
            update(FlightSubscription)
            .where(FlightSubscription.id == subscription_id)
            .values(last_checked_at=now, next_check_at=now + timedelta(minutes=int(interval)))
        )

    @staticmethod
    async def fetch_due(session: AsyncSession, limit: int = 200) -> Sequence[FlightSubscription]:
        now = datetime.now(UTC)
        result = await session.execute(
            select(FlightSubscription)
            .join(User, User.user_id == FlightSubscription.user_id)
            .where(
                FlightSubscription.active.is_(True),
                User.notifications_enabled.is_(True),
                (FlightSubscription.next_check_at.is_(None)) | (FlightSubscription.next_check_at <= now),
            )
            .order_by(
                FlightSubscription.next_check_at.is_(None).desc(),
                FlightSubscription.next_check_at.asc(),
            )
            .limit(limit)
        )
        return result.scalars().all()

    @staticmethod
    async def claim_due(
        session: AsyncSession, limit: int = 200, lease_minutes: int = 15
    ) -> Sequence[FlightSubscription]:
        """Claim due alerts so another worker instance cannot process them concurrently."""
        now = datetime.now(UTC)
        result = await session.execute(
            select(FlightSubscription)
            .join(User, User.user_id == FlightSubscription.user_id)
            .where(
                FlightSubscription.active.is_(True),
                User.notifications_enabled.is_(True),
                (FlightSubscription.next_check_at.is_(None))
                | (FlightSubscription.next_check_at <= now),
            )
            .order_by(
                FlightSubscription.next_check_at.is_(None).desc(),
                FlightSubscription.next_check_at.asc(),
            )
            .with_for_update(skip_locked=True)
            .limit(limit)
        )
        subscriptions = list(result.scalars().all())
        lease_until = now + timedelta(minutes=lease_minutes)
        for subscription in subscriptions:
            subscription.next_check_at = lease_until
        await session.flush()
        return subscriptions

    @staticmethod
    async def update_max_price(
        session: AsyncSession,
        subscription_id: int,
        user_id: int,
        max_price: Decimal | float | None,
    ) -> bool:
        result = await SubscriptionsRepo.update_for_user(
            session, subscription_id, user_id, {"max_price": max_price}
        )
        return result is not None

    @staticmethod
    async def delete(session: AsyncSession, subscription_id: int, user_id: int) -> int:
        result = await session.execute(
            delete(FlightSubscription)
            .where(
                FlightSubscription.id == subscription_id,
                FlightSubscription.user_id == user_id,
            )
            .returning(FlightSubscription.id)
        )
        deleted_id = result.scalar_one_or_none()
        if deleted_id is not None:
            await SubscriptionsRepo._sync_active_count(session, user_id)
        return int(deleted_id or 0)
