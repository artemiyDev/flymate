from __future__ import annotations

import time

import pytest

from app.auth import TelegramAuthError, validate_init_data
from bot.settings import settings


def test_valid_init_data_is_accepted(init_data_factory):
    identity = validate_init_data(init_data_factory(user_id=42), settings.TG_TOKEN)
    assert identity.user_id == 42
    assert identity.username == "test_user"


def test_tampered_init_data_is_rejected(init_data_factory):
    init_data = init_data_factory(user_id=42).replace("query-42", "query-43")
    with pytest.raises(TelegramAuthError, match="signature"):
        validate_init_data(init_data, settings.TG_TOKEN)


def test_expired_init_data_is_rejected(init_data_factory):
    init_data = init_data_factory(auth_date=int(time.time()) - 120)
    with pytest.raises(TelegramAuthError, match="expired"):
        validate_init_data(
            init_data,
            settings.TG_TOKEN,
            max_age_seconds=60,
        )
