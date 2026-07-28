from __future__ import annotations

import asyncio
import hashlib
import json
import logging
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Any
from urllib.parse import urlparse

import aiohttp
from dateutil import parser as dtparse
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from bot.db.models import FlightSubscription
from bot.db.repo_prices import NotificationOutboxRepo, PriceSnapshotsRepo


logger = logging.getLogger("flymate.prices")
UTC = timezone.utc
API_BASE_URL = "https://api.travelpayouts.com/aviasales/v3/prices_for_dates"


def month_span(d1: date, d2: date) -> list[str]:
    current = date(d1.year, d1.month, 1)
    last = date(d2.year, d2.month, 1)
    months: list[str] = []
    while current <= last:
        months.append(current.strftime("%Y-%m"))
        current = (
            date(current.year + 1, 1, 1)
            if current.month == 12
            else date(current.year, current.month + 1, 1)
        )
    return months


def build_deeplink(path: str | None, marker: str = "", language: str = "ru") -> str | None:
    if not path:
        return None
    parsed = urlparse(path)
    if parsed.scheme in {"http", "https"}:
        base_url = path
    else:
        domain = "aviasales.ru" if language == "ru" else "aviasales.com"
        base_url = f"https://{domain}{path if path.startswith('/') else '/' + path}"
    if marker and "marker=" not in base_url:
        base_url += ("&" if "?" in base_url else "?") + f"marker={marker}"
    return base_url


def build_search_url(
    origin: str,
    destination: str,
    departure_at: str | datetime,
    marker: str = "",
    language: str = "ru",
) -> str:
    departure = (
        dtparse.isoparse(departure_at) if isinstance(departure_at, str) else departure_at
    )
    domain = "aviasales.ru" if language == "ru" else "aviasales.com"
    base_url = (
        f"https://www.{domain}/search/"
        f"{origin}{departure:%d%m}{destination}21"
    )
    return base_url + (f"?marker={marker}" if marker else "")


def _cache_key(
    origin: str,
    destination: str,
    departure_month: str,
    return_month: str | None,
    direct: bool,
    currency: str,
) -> str:
    raw = "|".join(
        (
            origin,
            destination,
            departure_month,
            return_month or "one-way",
            "direct" if direct else "any",
            currency,
        )
    )
    return "flymate:prices:v2:" + hashlib.sha256(raw.encode()).hexdigest()


async def _safe_metric(redis: Redis | None, field: str, amount: int = 1) -> None:
    if redis is None:
        return
    try:
        await redis.hincrby("flymate:worker:metrics", field, amount)
    except Exception:
        logger.debug("Could not update Redis metric %s", field, exc_info=True)


async def fetch_prices_for_month(  # noqa: C901
    session_http: aiohttp.ClientSession,
    base_url: str,
    token: str,
    origin: str,
    destination: str,
    departure_month: str,
    direct: bool,
    currency: str,
    *,
    return_month: str | None = None,
    redis: Redis | None = None,
    cache_ttl_seconds: int = 600,
) -> list[dict[str, Any]]:
    cache_key = _cache_key(
        origin, destination, departure_month, return_month, direct, currency
    )
    if redis is not None:
        try:
            cached = await redis.get(cache_key)
            if cached:
                await _safe_metric(redis, "cache_hits")
                return json.loads(cached)
        except Exception:
            logger.warning("Price cache read failed", exc_info=True)

    params = {
        "origin": origin,
        "destination": destination,
        "departure_at": departure_month,
        "sorting": "price",
        "direct": "true" if direct else "false",
        "limit": 100,
        "page": 1,
        "one_way": "false" if return_month else "true",
        "token": token,
        "currency": currency,
    }
    if return_month:
        params["return_at"] = return_month

    retryable = {429, 500, 502, 503, 504}
    for attempt in range(3):
        async with session_http.get(base_url, params=params, timeout=30) as response:
            if response.status == 200:
                payload = await response.json()
                offers = payload.get("data", [])
                if not isinstance(offers, list):
                    offers = []
                if redis is not None:
                    try:
                        await redis.setex(cache_key, cache_ttl_seconds, json.dumps(offers))
                        await redis.set(
                            "flymate:provider:last_success_at",
                            datetime.now(UTC).isoformat(),
                        )
                    except Exception:
                        logger.warning("Price cache write failed", exc_info=True)
                await _safe_metric(redis, "provider_requests")
                return offers
            body = (await response.text())[:500]
            await _safe_metric(redis, "provider_errors")
            if response.status not in retryable or attempt == 2:
                raise RuntimeError(f"Aviasales {response.status}: {body}")
            retry_after = response.headers.get("Retry-After")
            delay = (
                float(retry_after)
                if retry_after and retry_after.isdigit()
                else 2**attempt
            )
        await asyncio.sleep(delay)
    raise RuntimeError("Aviasales request exhausted retries")


def _parse_datetime(value: Any) -> datetime | None:
    if not value:
        return None
    parsed = dtparse.isoparse(str(value))
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def normalize_offer(raw: dict[str, Any]) -> dict[str, Any] | None:
    try:
        price = Decimal(str(raw.get("price")))
        departure_at = _parse_datetime(raw.get("departure_at"))
    except Exception:
        return None
    if price <= 0 or departure_at is None:
        return None
    return {
        "price": float(price),
        "departure_at": departure_at,
        "return_at": _parse_datetime(raw.get("return_at")),
        "transfers": int(raw.get("transfers") or raw.get("number_of_changes") or 0),
        "airline": raw.get("airline"),
        "duration": int(raw.get("duration") or 0) or None,
        "origin": str(raw.get("origin") or "").upper(),
        "destination": str(raw.get("destination") or "").upper(),
        "link": raw.get("link"),
    }


def offer_matches(subscription: FlightSubscription, offer: dict[str, Any]) -> bool:
    departure_date = offer["departure_at"].date()
    if not subscription.range_from <= departure_date <= subscription.range_to:
        return False
    if subscription.weekend_only and departure_date.weekday() not in {4, 5, 6}:
        return False
    if subscription.max_price is not None and Decimal(str(offer["price"])) > subscription.max_price:
        return False
    max_transfers = 0 if subscription.direct else subscription.max_transfers
    if max_transfers is not None and int(offer["transfers"]) > max_transfers:
        return False
    if subscription.return_from is not None:
        return_at = offer.get("return_at")
        if return_at is None:
            return False
        return_date = return_at.date()
        if not subscription.return_from <= return_date <= subscription.return_to:
            return False
        if return_date < departure_date:
            return False
    return True


async def find_best_offer(
    http: aiohttp.ClientSession,
    redis: Redis,
    settings: Any,
    subscription: FlightSubscription,
    language: str,
) -> dict[str, Any] | None:
    departure_months = month_span(subscription.range_from, subscription.range_to)
    return_months: list[str | None] = [None]
    if subscription.return_from is not None:
        return_months = month_span(subscription.return_from, subscription.return_to)
    candidates: list[dict[str, Any]] = []
    for departure_month in departure_months:
        for return_month in return_months:
            if return_month is not None and return_month < departure_month:
                continue
            raw_offers = await fetch_prices_for_month(
                http,
                API_BASE_URL,
                settings.AVIASALES_API_TOKEN,
                subscription.origin,
                subscription.destination,
                departure_month,
                subscription.direct or subscription.max_transfers == 0,
                subscription.currency,
                return_month=return_month,
                redis=redis,
                cache_ttl_seconds=getattr(settings, "PRICE_CACHE_TTL_SECONDS", 600),
            )
            for raw_offer in raw_offers:
                offer = normalize_offer(raw_offer)
                if offer is None or not offer_matches(subscription, offer):
                    continue
                offer["origin"] = offer["origin"] or subscription.origin
                offer["destination"] = offer["destination"] or subscription.destination
                offer["deeplink"] = build_deeplink(
                    offer.get("link"), settings.TRAVELPAYOUTS_MARKER, language
                )
                offer["search_link"] = build_search_url(
                    offer["origin"],
                    offer["destination"],
                    offer["departure_at"],
                    settings.TRAVELPAYOUTS_MARKER,
                    language,
                )
                candidates.append(offer)
    if not candidates:
        return None
    return min(
        candidates,
        key=lambda item: (
            Decimal(str(item["price"])),
            int(item["transfers"]),
            int(item.get("duration") or 10**9),
        ),
    )


def should_notify(subscription: FlightSubscription, price: Decimal) -> bool:
    if subscription.last_notified_price is None:
        return True
    if price >= subscription.last_notified_price:
        return False
    drop_amount = subscription.last_notified_price - price
    drop_percent = drop_amount / subscription.last_notified_price * Decimal("100")
    return (
        drop_amount >= subscription.min_drop_amount
        and drop_percent >= subscription.min_drop_percent
    )


async def refresh_subscription_price(
    session: AsyncSession,
    redis: Redis,
    http: aiohttp.ClientSession,
    settings: Any,
    subscription: FlightSubscription,
    language: str,
    *,
    enqueue_notification: bool,
) -> dict[str, Any] | None:
    now = datetime.now(UTC)
    best = await find_best_offer(http, redis, settings, subscription, language)
    subscription.last_checked_at = now
    subscription.next_check_at = now + timedelta(
        minutes=int(subscription.check_interval_minutes)
    )
    if best is None:
        subscription.current_price = None
        subscription.current_departure_at = None
        subscription.current_return_at = None
        subscription.current_airline = None
        subscription.current_transfers = None
        subscription.current_duration_minutes = None
        subscription.current_deeplink = None
        await session.flush()
        return None

    subscription.current_price = Decimal(str(best["price"]))
    subscription.current_departure_at = best["departure_at"]
    subscription.current_return_at = best.get("return_at")
    subscription.current_airline = best.get("airline")
    subscription.current_transfers = int(best.get("transfers") or 0)
    subscription.current_duration_minutes = best.get("duration")
    subscription.current_deeplink = best.get("deeplink")
    best["subscription_origin"] = subscription.origin
    best["subscription_destination"] = subscription.destination
    best["currency"] = subscription.currency
    best["previous_price"] = (
        float(subscription.last_notified_price)
        if subscription.last_notified_price is not None
        else None
    )
    await PriceSnapshotsRepo.record_best(session, subscription, best)

    price = Decimal(str(best["price"]))
    if enqueue_notification and should_notify(subscription, price):
        available_at = now
        if (
            subscription.notification_frequency == "daily"
            and subscription.last_notified_at is not None
        ):
            available_at = max(
                now, subscription.last_notified_at + timedelta(hours=24)
            )
        await NotificationOutboxRepo.enqueue_offer(
            session, subscription, best, available_at
        )
        await _safe_metric(redis, "notifications_queued")
    elif enqueue_notification:
        await _safe_metric(redis, "notifications_suppressed")
    await _safe_metric(redis, "subscriptions_refreshed")
    await session.flush()
    return best
