from __future__ import annotations

from unittest.mock import AsyncMock

import fakeredis.aioredis
import pytest

from app.incidents import IncidentReporter, sanitize_text, stable_fingerprint
from bot.settings import settings


def test_incident_text_is_bounded_and_redacts_credentials():
    text = sanitize_text(
        "https://flymate.run.place/?token=secret&hash=signed TMA private-init-data",
        limit=200,
    )

    assert "secret" not in text
    assert "signed" not in text
    assert "private-init-data" not in text
    assert "[redacted]" in text
    assert stable_fingerprint("client", text) == stable_fingerprint("client", text)


@pytest.mark.asyncio
async def test_incident_alert_is_deduplicated_in_redis():
    config = settings.model_copy(
        update={
            "INCIDENT_ALERT_CHAT_ID": "123",
            "INCIDENT_ALERT_BOT_TOKEN": "test-token",
            "INCIDENT_ALERT_COOLDOWN_SECONDS": 300,
        }
    )
    redis = fakeredis.aioredis.FakeRedis(decode_responses=True)
    reporter = IncidentReporter(config)
    reporter._send_telegram = AsyncMock(return_value=True)  # type: ignore[method-assign]

    first = await reporter.report(
        kind="test_failure",
        title="Test",
        message="same failure",
        fingerprint="same-fingerprint",
        redis=redis,
    )
    second = await reporter.report(
        kind="test_failure",
        title="Test",
        message="same failure",
        fingerprint="same-fingerprint",
        redis=redis,
    )

    assert first is True
    assert second is False
    reporter._send_telegram.assert_awaited_once()
    await redis.aclose()
