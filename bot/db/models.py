from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    BigInteger,
    Boolean,
    CHAR,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    JSON,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    pass


subscription_id_type = BigInteger().with_variant(Integer, "sqlite")


class User(Base):
    __tablename__ = "users"

    user_id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    username: Mapped[str | None] = mapped_column(Text, nullable=True)
    first_name: Mapped[str | None] = mapped_column(Text, nullable=True)
    last_name: Mapped[str | None] = mapped_column(Text, nullable=True)
    language_code: Mapped[str | None] = mapped_column(Text, nullable=True)
    language: Mapped[str] = mapped_column(String(5), nullable=False, default="ru", server_default="ru")
    is_premium: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="false")
    plan: Mapped[str] = mapped_column(Text, nullable=False, default="basic", server_default="basic")
    notifications_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default="true")
    subs_active_cnt: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )

    subscriptions: Mapped[list[FlightSubscription]] = relationship(back_populates="user", cascade="all, delete-orphan")

    __table_args__ = (
        CheckConstraint("plan in ('basic','premium')", name="users_plan_check"),
        Index("users_username_idx", func.lower(username)),
    )


class FlightSubscription(Base):
    __tablename__ = "flight_subscriptions"

    id: Mapped[int] = mapped_column(subscription_id_type, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("users.user_id", ondelete="CASCADE"), nullable=False
    )
    origin: Mapped[str] = mapped_column(Text, nullable=False)
    destination: Mapped[str] = mapped_column(Text, nullable=False)
    range_from: Mapped[date] = mapped_column(Date, nullable=False)
    range_to: Mapped[date] = mapped_column(Date, nullable=False)
    return_from: Mapped[date | None] = mapped_column(Date, nullable=True)
    return_to: Mapped[date | None] = mapped_column(Date, nullable=True)
    direct: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="false")
    max_transfers: Mapped[int | None] = mapped_column(Integer, nullable=True)
    weekend_only: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="false")
    max_price: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)
    currency: Mapped[str] = mapped_column(CHAR(3), nullable=False, default="RUB", server_default="RUB")
    notification_frequency: Mapped[str] = mapped_column(
        String(16), nullable=False, default="instant", server_default="instant"
    )
    min_drop_percent: Mapped[Decimal] = mapped_column(
        Numeric(5, 2), nullable=False, default=5, server_default="5"
    )
    min_drop_amount: Mapped[Decimal] = mapped_column(
        Numeric(12, 2), nullable=False, default=0, server_default="0"
    )
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default="true")
    last_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    next_check_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    check_interval_minutes: Mapped[int] = mapped_column(Integer, nullable=False, default=5, server_default="5")
    current_price: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)
    current_departure_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    current_return_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    current_airline: Mapped[str | None] = mapped_column(String(3), nullable=True)
    current_transfers: Mapped[int | None] = mapped_column(Integer, nullable=True)
    current_duration_minutes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    current_deeplink: Mapped[str | None] = mapped_column(Text, nullable=True)
    last_notified_price: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)
    last_notified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )

    user: Mapped[User] = relationship(back_populates="subscriptions")
    price_snapshots: Mapped[list[PriceSnapshot]] = relationship(
        back_populates="subscription", cascade="all, delete-orphan"
    )
    notification_events: Mapped[list[NotificationOutbox]] = relationship(
        back_populates="subscription", cascade="all, delete-orphan"
    )

    __table_args__ = (
        CheckConstraint("range_to >= range_from", name="subs_date_range_check"),
        CheckConstraint(
            "(return_from IS NULL AND return_to IS NULL) OR "
            "(return_from IS NOT NULL AND return_to IS NOT NULL AND return_to >= return_from)",
            name="subs_return_range_check",
        ),
        CheckConstraint(
            "max_transfers IS NULL OR max_transfers BETWEEN 0 AND 2",
            name="subs_max_transfers_check",
        ),
        CheckConstraint("max_price IS NULL OR max_price > 0", name="subs_max_price_check"),
        CheckConstraint(
            "notification_frequency IN ('instant','daily')",
            name="subs_notification_frequency_check",
        ),
        CheckConstraint("min_drop_percent >= 0", name="subs_min_drop_percent_check"),
        CheckConstraint("min_drop_amount >= 0", name="subs_min_drop_amount_check"),
        Index("flight_subscriptions_user_id_idx", "user_id"),
        Index("subs_due_idx", "active", "next_check_at", postgresql_where=active.is_(True)),
        Index("subs_route_idx", "origin", "destination"),
    )


class PriceSnapshot(Base):
    __tablename__ = "price_snapshots"

    id: Mapped[int] = mapped_column(subscription_id_type, primary_key=True, autoincrement=True)
    subscription_id: Mapped[int] = mapped_column(
        subscription_id_type,
        ForeignKey("flight_subscriptions.id", ondelete="CASCADE"),
        nullable=False,
    )
    fingerprint: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    price: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    currency: Mapped[str] = mapped_column(CHAR(3), nullable=False)
    departure_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    return_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    transfers: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    airline: Mapped[str | None] = mapped_column(String(3), nullable=True)
    duration_minutes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    deeplink: Mapped[str | None] = mapped_column(Text, nullable=True)
    observed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    subscription: Mapped[FlightSubscription] = relationship(back_populates="price_snapshots")

    __table_args__ = (
        CheckConstraint("price > 0", name="price_snapshots_price_check"),
        Index("price_snapshots_subscription_observed_idx", "subscription_id", "observed_at"),
    )


class NotificationOutbox(Base):
    __tablename__ = "notification_outbox"

    id: Mapped[int] = mapped_column(subscription_id_type, primary_key=True, autoincrement=True)
    subscription_id: Mapped[int] = mapped_column(
        subscription_id_type,
        ForeignKey("flight_subscriptions.id", ondelete="CASCADE"),
        nullable=False,
    )
    user_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    dedupe_key: Mapped[str] = mapped_column(String(128), nullable=False)
    payload: Mapped[dict] = mapped_column(JSON, nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="pending", server_default="pending")
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    available_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )

    subscription: Mapped[FlightSubscription] = relationship(back_populates="notification_events")

    __table_args__ = (
        CheckConstraint(
            "status IN ('pending','sending','sent','failed')",
            name="notification_outbox_status_check",
        ),
        Index("notification_outbox_due_idx", "status", "available_at"),
        UniqueConstraint("dedupe_key", name="notification_outbox_dedupe_key_uq"),
    )


class CityCode(Base):
    __tablename__ = "city_codes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    code: Mapped[str] = mapped_column(String, nullable=False, unique=True)
    name: Mapped[str] = mapped_column(String, nullable=False)
    name_en: Mapped[str | None] = mapped_column(String, nullable=True)
    country_code: Mapped[str | None] = mapped_column(String, nullable=True)
    has_flightable_airport: Mapped[bool | None] = mapped_column(Boolean, nullable=True)


class AirportCode(Base):
    __tablename__ = "airport_codes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    code: Mapped[str] = mapped_column(String, nullable=False, unique=True)
    name: Mapped[str] = mapped_column(String, nullable=False)
    name_en: Mapped[str | None] = mapped_column(String, nullable=True)
    city_code: Mapped[str | None] = mapped_column(String, nullable=True)
    country_code: Mapped[str | None] = mapped_column(String, nullable=True)
    flightable: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
