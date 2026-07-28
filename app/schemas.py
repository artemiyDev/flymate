from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

Currency = Literal["RUB", "USD", "EUR"]
Language = Literal["ru", "en"]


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


class UserSettingsUpdate(BaseModel):
    language: Language | None = None
    notifications_enabled: bool | None = None


class SubscriptionBase(BaseModel):
    origin: str = Field(min_length=3, max_length=3)
    destination: str = Field(min_length=3, max_length=3)
    range_from: date
    range_to: date
    direct: bool = False
    max_price: Decimal | None = Field(default=None, gt=0, max_digits=12)
    currency: Currency = "RUB"

    @field_validator("origin", "destination")
    @classmethod
    def normalize_iata(cls, value: str) -> str:
        value = value.strip().upper()
        if not value.isalpha():
            raise ValueError("IATA code must contain letters only")
        return value

    @model_validator(mode="after")
    def validate_dates(self) -> SubscriptionBase:
        if self.range_to < self.range_from:
            raise ValueError("range_to must not be before range_from")
        if self.range_to < date.today():
            raise ValueError("date range must not be in the past")
        if self.origin == self.destination:
            raise ValueError("origin and destination must be different")
        return self


class SubscriptionCreate(SubscriptionBase):
    pass


class SubscriptionUpdate(BaseModel):
    origin: str | None = Field(default=None, min_length=3, max_length=3)
    destination: str | None = Field(default=None, min_length=3, max_length=3)
    range_from: date | None = None
    range_to: date | None = None
    direct: bool | None = None
    max_price: Decimal | None = Field(default=None, gt=0, max_digits=12)
    currency: Currency | None = None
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
    last_checked_at: datetime | None
    next_check_at: datetime | None
    created_at: datetime
    updated_at: datetime


class LocationRead(BaseModel):
    code: str
    name: str
    kind: Literal["city", "airport"]
    country_code: str | None


class ParsedFlightRequest(BaseModel):
    origin: str
    destination: str
    range_from: date
    range_to: date
    currency: Currency | None = None
    max_price: Decimal | None = None
    direct: bool | None = None


class ParseRequest(BaseModel):
    text: str = Field(min_length=4, max_length=500)
