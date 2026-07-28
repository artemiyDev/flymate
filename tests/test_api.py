from __future__ import annotations

from datetime import date, timedelta
from unittest.mock import AsyncMock

import pytest


def auth_headers(init_data_factory, user_id: int = 1001) -> dict[str, str]:
    return {"Authorization": f"tma {init_data_factory(user_id=user_id)}"}


def subscription_payload(**overrides):
    payload = {
        "origin": "MOW",
        "destination": "AYT",
        "range_from": (date.today() + timedelta(days=3)).isoformat(),
        "range_to": (date.today() + timedelta(days=7)).isoformat(),
        "direct": True,
        "max_price": "25000",
        "currency": "RUB",
    }
    payload.update(overrides)
    return payload


@pytest.mark.asyncio
async def test_authentication_and_settings(api_client, init_data_factory):
    headers = auth_headers(init_data_factory)
    response = await api_client.post("/api/v1/auth/telegram", headers=headers)
    assert response.status_code == 200
    assert response.json()["user_id"] == 1001
    assert response.json()["language"] == "en"

    response = await api_client.patch(
        "/api/v1/me/settings",
        headers=headers,
        json={"language": "ru", "notifications_enabled": False},
    )
    assert response.status_code == 200
    assert response.json()["language"] == "ru"
    assert response.json()["notifications_enabled"] is False


@pytest.mark.asyncio
async def test_invalid_authentication_is_rejected(api_client):
    response = await api_client.get("/api/v1/me")
    assert response.status_code == 401
    response = await api_client.get(
        "/api/v1/me", headers={"X-Telegram-Init-Data": "hash=invalid"}
    )
    assert response.status_code == 401


@pytest.mark.asyncio
async def test_subscription_crud_is_scoped_to_owner(api_client, init_data_factory):
    owner = auth_headers(init_data_factory, 1001)
    stranger = auth_headers(init_data_factory, 2002)
    created = await api_client.post(
        "/api/v1/subscriptions", headers=owner, json=subscription_payload()
    )
    assert created.status_code == 201
    subscription_id = created.json()["id"]

    listed = await api_client.get("/api/v1/subscriptions", headers=owner)
    assert [item["id"] for item in listed.json()] == [subscription_id]
    assert (await api_client.get(f"/api/v1/subscriptions/{subscription_id}", headers=stranger)).status_code == 404

    updated = await api_client.patch(
        f"/api/v1/subscriptions/{subscription_id}",
        headers=owner,
        json={"active": False, "max_price": None},
    )
    assert updated.status_code == 200
    assert updated.json()["active"] is False
    assert updated.json()["max_price"] is None

    assert (await api_client.delete(f"/api/v1/subscriptions/{subscription_id}", headers=stranger)).status_code == 404
    assert (await api_client.delete(f"/api/v1/subscriptions/{subscription_id}", headers=owner)).status_code == 204
    assert (await api_client.get("/api/v1/subscriptions", headers=owner)).json() == []


@pytest.mark.asyncio
async def test_unknown_location_is_rejected(api_client, init_data_factory):
    response = await api_client.post(
        "/api/v1/subscriptions",
        headers=auth_headers(init_data_factory),
        json=subscription_payload(origin="ZZZ"),
    )
    assert response.status_code == 422
    assert response.json()["detail"] == "Unknown origin: ZZZ"


@pytest.mark.asyncio
async def test_location_search_and_parse(api_client, init_data_factory, monkeypatch):
    headers = auth_headers(init_data_factory)
    response = await api_client.get("/api/v1/locations/search?q=mos", headers=headers)
    assert response.status_code == 200
    assert response.json()[0]["code"] == "MOW"

    monkeypatch.setattr(
        "app.api.parse_text_request",
        AsyncMock(
            return_value={
                "departure": "mow",
                "destination": "ayt",
                "range_from": (date.today() + timedelta(days=1)).isoformat(),
                "range_to": (date.today() + timedelta(days=2)).isoformat(),
                "currency": "RUB",
                "max_price": 20000,
                "direct": True,
            }
        ),
    )
    parsed = await api_client.post(
        "/api/v1/parse-flight-request", headers=headers, json={"text": "Moscow to Antalya soon"}
    )
    assert parsed.status_code == 200
    assert parsed.json()["origin"] == "MOW"
