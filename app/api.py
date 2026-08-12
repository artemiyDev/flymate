from __future__ import annotations

import logging

import aiohttp

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from fastapi.encoders import jsonable_encoder
from pydantic import ValidationError
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import TelegramAuthError, validate_init_data
from app.deps import get_current_user, get_db_session
from app.incidents import anonymize_remote, incident_reporter, stable_fingerprint
from app.schemas import (
    ClientErrorReport,
    LocationRead,
    PriceSnapshotRead,
    SubscriptionCreate,
    SubscriptionRead,
    SubscriptionUpdate,
    UserRead,
    UserSettingsUpdate,
)
from app.services.locations import location_exists, location_name, search_locations
from app.services.prices import refresh_subscription_price
from bot.db.models import FlightSubscription, User
from bot.db.redis_client import delete_subscription_cache, get_redis_client
from bot.db.repo_prices import PriceSnapshotsRepo
from bot.db.repo_subscriptions import SubscriptionsRepo
from bot.db.repo_users import UsersRepo
from bot.settings import settings


logger = logging.getLogger("flymate.api")
router = APIRouter(prefix="/api/v1")


def get_redis() -> Redis:
    return get_redis_client()


async def _validate_subscription_locations(
    session: AsyncSession, origin: str, destination: str
) -> None:
    if not await location_exists(session, origin):
        raise HTTPException(status_code=422, detail=f"Unknown origin: {origin}")
    if not await location_exists(session, destination):
        raise HTTPException(status_code=422, detail=f"Unknown destination: {destination}")


async def _rate_limit(
    redis: Redis, user_id: int | str, bucket: str, *, limit: int, window_seconds: int
) -> None:
    key = f"flymate:rate:{bucket}:{user_id}"
    try:
        count = await redis.incr(key)
        if count == 1:
            await redis.expire(key, window_seconds)
        if count > limit:
            raise HTTPException(
                status_code=429,
                detail="Too many requests. Please wait a moment and try again.",
                headers={"Retry-After": str(window_seconds)},
            )
    except HTTPException:
        raise
    except Exception:
        logger.warning("Rate limiter unavailable for %s", bucket, exc_info=True)


async def _enrich_subscription(
    session: AsyncSession, subscription: FlightSubscription, language: str
) -> FlightSubscription:
    subscription.origin_name = await location_name(session, subscription.origin, language)
    subscription.destination_name = await location_name(
        session, subscription.destination, language
    )
    return subscription


@router.post("/auth/telegram", response_model=UserRead)
async def authenticate(user: User = Depends(get_current_user)) -> User:
    return user


@router.get("/me", response_model=UserRead)
async def get_me(user: User = Depends(get_current_user)) -> User:
    return user


@router.patch("/me/settings", response_model=UserRead)
async def update_settings(
    payload: UserSettingsUpdate,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
    redis: Redis = Depends(get_redis),
) -> User:
    await _rate_limit(redis, user.user_id, "settings", limit=20, window_seconds=60)
    updated = await UsersRepo.update_settings(
        session, user.user_id, payload.model_dump(exclude_unset=True)
    )
    await session.commit()
    if updated is None:
        raise HTTPException(status_code=404, detail="User not found")
    await session.refresh(updated)
    return updated


@router.get("/subscriptions", response_model=list[SubscriptionRead])
async def list_subscriptions(
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> list[FlightSubscription]:
    subscriptions = list(await SubscriptionsRepo.list_by_user(session, user.user_id))
    for subscription in subscriptions:
        await _enrich_subscription(session, subscription, user.language)
    return subscriptions


@router.post(
    "/subscriptions",
    response_model=SubscriptionRead,
    status_code=status.HTTP_201_CREATED,
)
async def create_subscription(
    payload: SubscriptionCreate,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
    redis: Redis = Depends(get_redis),
) -> FlightSubscription:
    await _rate_limit(redis, user.user_id, "subscription-write", limit=20, window_seconds=60)
    await _validate_subscription_locations(session, payload.origin, payload.destination)
    subscription = await SubscriptionsRepo.create(
        session, user_id=user.user_id, **payload.model_dump()
    )
    await session.commit()
    await session.refresh(subscription)
    return await _enrich_subscription(session, subscription, user.language)


@router.get("/subscriptions/{subscription_id}", response_model=SubscriptionRead)
async def get_subscription(
    subscription_id: int,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> FlightSubscription:
    subscription = await SubscriptionsRepo.get_by_id(session, subscription_id, user.user_id)
    if subscription is None:
        raise HTTPException(status_code=404, detail="Subscription not found")
    return await _enrich_subscription(session, subscription, user.language)


@router.patch("/subscriptions/{subscription_id}", response_model=SubscriptionRead)
async def update_subscription(
    subscription_id: int,
    payload: SubscriptionUpdate,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
    redis: Redis = Depends(get_redis),
) -> FlightSubscription:
    await _rate_limit(redis, user.user_id, "subscription-write", limit=20, window_seconds=60)
    subscription = await SubscriptionsRepo.get_by_id(session, subscription_id, user.user_id)
    if subscription is None:
        raise HTTPException(status_code=404, detail="Subscription not found")
    values = payload.model_dump(exclude_unset=True)
    merged = {
        "origin": subscription.origin,
        "destination": subscription.destination,
        "range_from": subscription.range_from,
        "range_to": subscription.range_to,
        "return_from": subscription.return_from,
        "return_to": subscription.return_to,
        "direct": subscription.direct,
        "max_transfers": subscription.max_transfers,
        "weekend_only": subscription.weekend_only,
        "max_price": subscription.max_price,
        "currency": subscription.currency,
        "notification_frequency": subscription.notification_frequency,
        "min_drop_percent": subscription.min_drop_percent,
        "min_drop_amount": subscription.min_drop_amount,
        "active": subscription.active,
        **values,
    }
    try:
        validated = SubscriptionCreate(**merged)
    except ValidationError as exc:
        raise HTTPException(
            status_code=422, detail=jsonable_encoder(exc.errors(include_url=False))
        ) from exc
    normalized = validated.model_dump()
    active = normalized.pop("active") if "active" in values else None
    normalized_values = {key: normalized[key] for key in values if key != "active"}
    if "direct" in values:
        normalized_values["max_transfers"] = normalized["max_transfers"]
    origin = normalized["origin"]
    destination = normalized["destination"]
    if "origin" in values or "destination" in values:
        await _validate_subscription_locations(session, origin, destination)
    updated = await SubscriptionsRepo.update_for_user(
        session, subscription_id, user.user_id, normalized_values
    )
    if active is not None:
        updated = await SubscriptionsRepo.set_active(
            session, subscription_id, user.user_id, active
        )
    assert updated is not None
    await session.commit()
    await session.refresh(updated)
    if normalized_values:
        try:
            await delete_subscription_cache(subscription_id, redis)
        except Exception:
            logger.exception("Failed to reset Redis cache for subscription %s", subscription_id)
    return await _enrich_subscription(session, updated, user.language)


@router.post(
    "/subscriptions/{subscription_id}/refresh", response_model=SubscriptionRead
)
async def refresh_subscription(
    subscription_id: int,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
    redis: Redis = Depends(get_redis),
) -> FlightSubscription:
    await _rate_limit(redis, user.user_id, "price-refresh", limit=5, window_seconds=60)
    subscription = await SubscriptionsRepo.get_by_id(
        session, subscription_id, user.user_id
    )
    if subscription is None:
        raise HTTPException(status_code=404, detail="Subscription not found")
    try:
        async with aiohttp.ClientSession() as http:
            await refresh_subscription_price(
                session,
                redis,
                http,
                settings,
                subscription,
                user.language,
                enqueue_notification=False,
            )
        await session.commit()
        await session.refresh(subscription)
    except Exception as exc:
        await session.rollback()
        logger.exception("Immediate price refresh failed for subscription %s", subscription_id)
        raise HTTPException(
            status_code=503,
            detail="Price search is temporarily unavailable. The alert was saved and will retry automatically.",
        ) from exc
    return await _enrich_subscription(session, subscription, user.language)


@router.get(
    "/subscriptions/{subscription_id}/history",
    response_model=list[PriceSnapshotRead],
)
async def subscription_history(
    subscription_id: int,
    limit: int = Query(default=60, ge=1, le=180),
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> list:
    return list(
        await PriceSnapshotsRepo.list_for_user(
            session, subscription_id, user.user_id, limit
        )
    )


@router.delete(
    "/subscriptions/{subscription_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
)
async def delete_subscription(
    subscription_id: int,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
    redis: Redis = Depends(get_redis),
) -> Response:
    await _rate_limit(redis, user.user_id, "subscription-write", limit=20, window_seconds=60)
    deleted_id = await SubscriptionsRepo.delete(session, subscription_id, user.user_id)
    if not deleted_id:
        raise HTTPException(status_code=404, detail="Subscription not found")
    await session.commit()
    try:
        await delete_subscription_cache(subscription_id, redis)
    except Exception:
        logger.exception("Failed to clean Redis cache for subscription %s", subscription_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/locations/search", response_model=list[LocationRead])
async def locations_search(
    q: str = Query(min_length=2, max_length=80),
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
    redis: Redis = Depends(get_redis),
) -> list[LocationRead]:
    await _rate_limit(redis, user.user_id, "location-search", limit=60, window_seconds=60)
    return await search_locations(session, q, user.language)


def _optional_telemetry_user_id(request: Request) -> int | None:
    authorization = request.headers.get("authorization", "")
    if not authorization.lower().startswith("tma "):
        return None
    try:
        return validate_init_data(
            authorization[4:],
            settings.TG_TOKEN,
            max_age_seconds=settings.TELEGRAM_AUTH_MAX_AGE_SECONDS,
        ).user_id
    except TelegramAuthError:
        return None


@router.post("/client-errors", status_code=status.HTTP_202_ACCEPTED)
async def collect_client_error(
    payload: ClientErrorReport,
    request: Request,
    redis: Redis = Depends(get_redis),
) -> Response:
    remote = request.headers.get("x-real-ip")
    if not remote and request.client:
        remote = request.client.host
    remote_id = anonymize_remote(remote) or "unknown"
    await _rate_limit(
        redis,
        remote_id,
        "client-error",
        limit=20,
        window_seconds=300,
    )
    user_id = _optional_telemetry_user_id(request)
    details = {
        "client_kind": payload.kind,
        "path": payload.path,
        "status": payload.status,
        "stack": payload.stack,
        "session_id": payload.session_id,
        "telegram_platform": payload.telegram_platform,
        "telegram_version": payload.telegram_version,
        "online": payload.online,
        "telegram_user_id": user_id,
        "remote_id": remote_id,
    }
    fingerprint = stable_fingerprint(
        "client_error",
        payload.kind,
        payload.path,
        payload.status,
        payload.message,
    )
    await incident_reporter.report(
        kind=f"client_{payload.kind}",
        title="Ошибка на устройстве пользователя",
        message=payload.message,
        details=details,
        severity="error",
        fingerprint=fingerprint,
        redis=redis,
        notify=user_id is not None,
    )
    return Response(status_code=status.HTTP_202_ACCEPTED)
