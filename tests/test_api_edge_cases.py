from __future__ import annotations

from datetime import date, timedelta
from unittest.mock import AsyncMock

import pytest

from tests.test_api import auth_headers, subscription_payload


@pytest.mark.asyncio
async def test_create_and_update_validation(api_client, init_data_factory):
    headers = auth_headers(init_data_factory)
    same_route = await api_client.post(
        "/api/v1/subscriptions",
        headers=headers,
        json=subscription_payload(destination="MOW"),
    )
    assert same_route.status_code == 422

    created = await api_client.post(
        "/api/v1/subscriptions", headers=headers, json=subscription_payload(max_price=None)
    )
    subscription_id = created.json()["id"]
    invalid_date = await api_client.patch(
        f"/api/v1/subscriptions/{subscription_id}",
        headers=headers,
        json={"range_to": (date.today() - timedelta(days=1)).isoformat()},
    )
    assert invalid_date.status_code == 422
    invalid_route = await api_client.patch(
        f"/api/v1/subscriptions/{subscription_id}",
        headers=headers,
        json={"destination": "MOW"},
    )
    assert invalid_route.status_code == 422
    unknown_destination = await api_client.patch(
        f"/api/v1/subscriptions/{subscription_id}",
        headers=headers,
        json={"destination": "ZZZ"},
    )
    assert unknown_destination.status_code == 422
    missing = await api_client.patch(
        "/api/v1/subscriptions/99999", headers=headers, json={"active": False}
    )
    assert missing.status_code == 404


@pytest.mark.asyncio
async def test_me_endpoint_and_debug_header(api_client, init_data_factory):
    response = await api_client.get("/api/v1/me", headers=auth_headers(init_data_factory, 4444))
    assert response.status_code == 200
    assert response.json()["user_id"] == 4444
    debug = await api_client.get("/api/v1/me", headers={"X-Debug-Telegram-User": "5555"})
    assert debug.status_code == 200
    assert debug.json()["user_id"] == 5555


@pytest.mark.asyncio
async def test_parse_failures_are_reported(api_client, init_data_factory, monkeypatch):
    headers = auth_headers(init_data_factory)
    monkeypatch.setattr("app.api.parse_text_request", AsyncMock(return_value=None))
    response = await api_client.post(
        "/api/v1/parse-flight-request", headers=headers, json={"text": "not a useful route"}
    )
    assert response.status_code == 422
    monkeypatch.setattr("app.api.parse_text_request", AsyncMock(return_value={"departure": "MOW"}))
    response = await api_client.post(
        "/api/v1/parse-flight-request", headers=headers, json={"text": "still incomplete"}
    )
    assert response.status_code == 422
