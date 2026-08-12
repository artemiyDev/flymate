from __future__ import annotations

import logging
from unittest.mock import AsyncMock

import httpx
import pytest
from fastapi import FastAPI

from app.observability import register_observability


@pytest.mark.asyncio
async def test_unhandled_request_returns_incident_id(monkeypatch):
    app = FastAPI()
    register_observability(app)

    @app.get("/boom")
    async def boom():
        raise RuntimeError("test failure")

    report = AsyncMock(return_value=True)
    monkeypatch.setattr("app.observability.incident_reporter.report", report)
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.get("/boom")

    assert response.status_code == 500
    assert response.json()["request_id"] == response.headers["X-Request-ID"]
    assert report.await_args.kwargs["kind"] == "backend_unhandled_exception"


@pytest.mark.asyncio
async def test_user_visible_4xx_is_written_to_structured_log(api_client, caplog):
    with caplog.at_level(logging.WARNING, logger="flymate.http"):
        response = await api_client.get("/api/v1/me")

    assert response.status_code == 401
    record = next(record for record in caplog.records if "HTTP_USER_ERROR" in record.message)
    assert '"status": 401' in record.message
    assert "authorization" not in record.message.lower()


@pytest.mark.asyncio
async def test_failed_mini_app_auth_triggers_deduplicated_alert(
    api_client, monkeypatch
):
    report = AsyncMock(return_value=True)
    monkeypatch.setattr("app.observability.incident_reporter.report", report)

    response = await api_client.post("/api/v1/auth/telegram")

    assert response.status_code == 401
    assert report.await_args.kwargs["kind"] == "telegram_auth_failed"
    assert report.await_args.kwargs["severity"] == "warning"
