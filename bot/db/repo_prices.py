from __future__ import annotations

import hashlib
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any, Sequence

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from bot.db.models import FlightSubscription, NotificationOutbox, PriceSnapshot


UTC = timezone.utc


def json_offer(offer: dict[str, Any]) -> dict[str, Any]:
    payload = dict(offer)
    payload["price"] = float(offer["price"])
    payload["departure_at"] = offer["departure_at"].isoformat()
    payload["return_at"] = (
        offer["return_at"].isoformat() if offer.get("return_at") else None
    )
    return payload


def as_utc(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=UTC)


def offer_fingerprint(subscription_id: int, offer: dict[str, Any]) -> str:
    return hashlib.sha256(
        "|".join(
            (
                str(subscription_id),
                f"{Decimal(str(offer['price'])):.2f}",
                str(offer["departure_at"]),
                str(offer.get("return_at") or ""),
                str(offer.get("transfers") or 0),
            )
        ).encode()
    ).hexdigest()


class PriceSnapshotsRepo:
    @staticmethod
    async def record_best(
        session: AsyncSession,
        subscription: FlightSubscription,
        offer: dict[str, Any],
    ) -> PriceSnapshot:
        fingerprint = hashlib.sha256(
            (
                offer_fingerprint(subscription.id, offer)
                + "|"
                + datetime.now(UTC).date().isoformat()
            ).encode()
        ).hexdigest()
        existing = await session.scalar(
            select(PriceSnapshot).where(PriceSnapshot.fingerprint == fingerprint)
        )
        if existing is not None:
            return existing
        snapshot = PriceSnapshot(
            subscription_id=subscription.id,
            fingerprint=fingerprint,
            price=Decimal(str(offer["price"])),
            currency=subscription.currency,
            departure_at=offer["departure_at"],
            return_at=offer.get("return_at"),
            transfers=int(offer.get("transfers") or 0),
            airline=offer.get("airline"),
            duration_minutes=offer.get("duration"),
            deeplink=offer.get("deeplink"),
        )
        session.add(snapshot)
        await session.flush()
        return snapshot

    @staticmethod
    async def list_for_user(
        session: AsyncSession,
        subscription_id: int,
        user_id: int,
        limit: int = 60,
    ) -> Sequence[PriceSnapshot]:
        result = await session.execute(
            select(PriceSnapshot)
            .join(
                FlightSubscription,
                FlightSubscription.id == PriceSnapshot.subscription_id,
            )
            .where(
                PriceSnapshot.subscription_id == subscription_id,
                FlightSubscription.user_id == user_id,
            )
            .order_by(PriceSnapshot.observed_at.desc())
            .limit(limit)
        )
        return result.scalars().all()


class NotificationOutboxRepo:
    @staticmethod
    async def enqueue_offer(
        session: AsyncSession,
        subscription: FlightSubscription,
        offer: dict[str, Any],
        available_at: datetime,
    ) -> NotificationOutbox:
        fingerprint = offer_fingerprint(subscription.id, offer)
        payload = json_offer(offer)
        if subscription.notification_frequency == "daily":
            existing = await session.scalar(
                select(NotificationOutbox)
                .where(
                    NotificationOutbox.subscription_id == subscription.id,
                    NotificationOutbox.status.in_(("pending", "failed")),
                )
                .order_by(NotificationOutbox.created_at.desc())
                .limit(1)
            )
            if existing is not None:
                if Decimal(str(offer["price"])) < Decimal(str(existing.payload["price"])):
                    existing.payload = payload
                    existing.last_error = None
                existing.available_at = min(
                    as_utc(existing.available_at), as_utc(available_at)
                )
                existing.status = "pending"
                await session.flush()
                return existing
            dedupe_key = f"{subscription.id}:daily:{available_at.date().isoformat()}"
        else:
            dedupe_key = f"{subscription.id}:offer:{fingerprint}"

        existing = await session.scalar(
            select(NotificationOutbox).where(NotificationOutbox.dedupe_key == dedupe_key)
        )
        if existing is not None:
            return existing
        event = NotificationOutbox(
            subscription_id=subscription.id,
            user_id=subscription.user_id,
            dedupe_key=dedupe_key,
            payload=payload,
            available_at=available_at,
        )
        session.add(event)
        await session.flush()
        return event

    @staticmethod
    async def claim_due(
        session: AsyncSession, limit: int = 50
    ) -> list[NotificationOutbox]:
        now = datetime.now(UTC)
        result = await session.execute(
            select(NotificationOutbox)
            .where(
                NotificationOutbox.status.in_(("pending", "failed")),
                NotificationOutbox.available_at <= now,
                NotificationOutbox.attempts < 5,
            )
            .order_by(NotificationOutbox.available_at.asc())
            .with_for_update(skip_locked=True)
            .limit(limit)
        )
        events = list(result.scalars().all())
        for event in events:
            event.status = "sending"
            event.attempts += 1
            event.updated_at = now
        await session.flush()
        return events

    @staticmethod
    async def mark_sent(
        session: AsyncSession, event_id: int, subscription_id: int, price: Decimal
    ) -> None:
        now = datetime.now(UTC)
        await session.execute(
            update(NotificationOutbox)
            .where(NotificationOutbox.id == event_id)
            .values(status="sent", sent_at=now, last_error=None, updated_at=now)
        )
        await session.execute(
            update(FlightSubscription)
            .where(FlightSubscription.id == subscription_id)
            .values(last_notified_price=price, last_notified_at=now)
        )

    @staticmethod
    async def mark_failed(
        session: AsyncSession, event_id: int, attempts: int, error: str
    ) -> None:
        now = datetime.now(UTC)
        delay_seconds = min(3600, 60 * (2 ** max(0, attempts - 1)))
        await session.execute(
            update(NotificationOutbox)
            .where(NotificationOutbox.id == event_id)
            .values(
                status="failed",
                available_at=now + timedelta(seconds=delay_seconds),
                last_error=error[:500],
                updated_at=now,
            )
        )

    @staticmethod
    async def recover_stuck(session: AsyncSession, minutes: int = 15) -> int:
        now = datetime.now(UTC)
        result = await session.execute(
            update(NotificationOutbox)
            .where(
                NotificationOutbox.status == "sending",
                NotificationOutbox.updated_at < now - timedelta(minutes=minutes),
            )
            .values(status="failed", available_at=now, updated_at=now)
        )
        return int(result.rowcount or 0)
