from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

Currency = Literal["RUB", "USD", "EUR"]
Language = Literal["ru", "en"]
NotificationFrequency = Literal["instant", "daily"]
ClientErrorKind = Literal[
    "api_network_error",
    "api_response_error",
    "bootstrap_timeout",
    "javascript_error",
    "resource_error",
    "unhandled_rejection",
]


class UserRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    user_id: int
    username: str | None
    first_name: str | None
    last_name: str | None
    language: Language
    is_premium: bool
    plan: str
    notifications_enabled: bool
    subs_active_cnt: int

    @field_validator("language", mode="before")
    @classmethod
    def normalize_language(cls, value: str) -> str:
        return value.strip() if isinstance(value, str) else value


class UserSettingsUpdate(BaseModel):
    language: Language | None = None
    notifications_enabled: bool | None = None


class SubscriptionBase(BaseModel):
    origin: str = Field(min_length=3, max_length=3)
    destination: str = Field(min_length=3, max_length=3)
    range_from: date
    range_to: date
    return_from: date | None = None
    return_to: date | None = None
    direct: bool = False
    max_transfers: int | None = Field(default=None, ge=0, le=2)
    weekend_only: bool = False
    max_price: Decimal | None = Field(default=None, gt=0, max_digits=12)
    currency: Currency = "RUB"
    notification_frequency: NotificationFrequency = "instant"
    min_drop_percent: Decimal = Field(default=Decimal("5"), ge=0, le=100)
    min_drop_amount: Decimal = Field(default=Decimal("0"), ge=0, max_digits=12)

    @field_validator("origin", "destination")
    @classmethod
    def normalize_iata(cls, value: str) -> str:
        value = value.strip().upper()
        if not value.isalpha():
            raise ValueError("IATA code must contain letters only")
        return value

    @model_validator(mode="after")
    def validate_dates(self) -> SubscriptionBase:  # noqa: C901
        if self.range_to < self.range_from:
            raise ValueError("range_to must not be before range_from")
        if (self.range_to - self.range_from).days > 180:
            raise ValueError("departure window must not exceed 180 days")
        if self.range_to < date.today():
            raise ValueError("date range must not be in the past")
        if self.origin == self.destination:
            raise ValueError("origin and destination must be different")
        if (self.return_from is None) != (self.return_to is None):
            raise ValueError("return_from and return_to must be provided together")
        if self.return_from is not None:
            if self.return_to < self.return_from:
                raise ValueError("return_to must not be before return_from")
            if (self.return_to - self.return_from).days > 180:
                raise ValueError("return window must not exceed 180 days")
            if self.return_from < self.range_from:
                raise ValueError("return flight must not start before departure window")
        if self.direct:
            self.max_transfers = 0
        return self


class SubscriptionCreate(SubscriptionBase):
    active: bool = True


class SubscriptionUpdate(BaseModel):
    origin: str | None = Field(default=None, min_length=3, max_length=3)
    destination: str | None = Field(default=None, min_length=3, max_length=3)
    range_from: date | None = None
    range_to: date | None = None
    return_from: date | None = None
    return_to: date | None = None
    direct: bool | None = None
    max_transfers: int | None = Field(default=None, ge=0, le=2)
    weekend_only: bool | None = None
    max_price: Decimal | None = Field(default=None, gt=0, max_digits=12)
    currency: Currency | None = None
    notification_frequency: NotificationFrequency | None = None
    min_drop_percent: Decimal | None = Field(default=None, ge=0, le=100)
    min_drop_amount: Decimal | None = Field(default=None, ge=0, max_digits=12)
    active: bool | None = None

    @field_validator("origin", "destination")
    @classmethod
    def normalize_optional_iata(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = value.strip().upper()
        if not normalized.isalpha():
            raise ValueError("IATA code must contain letters only")
        return normalized


class SubscriptionRead(SubscriptionBase):
    model_config = ConfigDict(from_attributes=True)

    id: int
    active: bool
    origin_name: str | None = None
    destination_name: str | None = None
    current_price: Decimal | None
    current_departure_at: datetime | None
    current_return_at: datetime | None
    current_airline: str | None
    current_transfers: int | None
    current_duration_minutes: int | None
    current_deeplink: str | None
    last_notified_price: Decimal | None
    last_notified_at: datetime | None
    last_checked_at: datetime | None
    next_check_at: datetime | None
    created_at: datetime
    updated_at: datetime


class LocationRead(BaseModel):
    code: str
    name: str
    kind: Literal["city", "airport"]
    country_code: str | None


class PriceSnapshotRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    price: Decimal
    currency: Currency
    departure_at: datetime
    return_at: datetime | None
    transfers: int
    airline: str | None
    duration_minutes: int | None
    deeplink: str | None
    observed_at: datetime


class ClientErrorReport(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: ClientErrorKind
    message: str = Field(min_length=1, max_length=800)
    path: str = Field(default="/", min_length=1, max_length=300)
    status: int | None = Field(default=None, ge=0, le=599)
    stack: str | None = Field(default=None, max_length=2500)
    session_id: str | None = Field(default=None, max_length=80)
    telegram_platform: str | None = Field(default=None, max_length=40)
    telegram_version: str | None = Field(default=None, max_length=40)
    online: bool | None = None
