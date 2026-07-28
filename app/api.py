from __future__ import annotations

import logging
from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from app.deps import get_current_user, get_db_session
from app.schemas import (
    LocationRead,
    ParsedFlightRequest,
    ParseRequest,
    SubscriptionCreate,
    SubscriptionRead,
    SubscriptionUpdate,
    UserRead,
    UserSettingsUpdate,
)
from app.services.locations import location_exists, search_locations
from bot.db.models import FlightSubscription, User
from bot.db.redis_client import delete_subscription_cache, get_redis_client
from bot.db.repo_subscriptions import SubscriptionsRepo
from bot.db.repo_users import UsersRepo
from bot.gpt_parser import parse_text_request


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
) -> User:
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
    return list(await SubscriptionsRepo.list_by_user(session, user.user_id))


@router.post(
    "/subscriptions",
    response_model=SubscriptionRead,
    status_code=status.HTTP_201_CREATED,
)
async def create_subscription(
    payload: SubscriptionCreate,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> FlightSubscription:
    await _validate_subscription_locations(session, payload.origin, payload.destination)
    subscription = await SubscriptionsRepo.create(
        session, user_id=user.user_id, **payload.model_dump()
    )
    await session.commit()
    await session.refresh(subscription)
    return subscription


@router.get("/subscriptions/{subscription_id}", response_model=SubscriptionRead)
async def get_subscription(
    subscription_id: int,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> FlightSubscription:
    subscription = await SubscriptionsRepo.get_by_id(session, subscription_id, user.user_id)
    if subscription is None:
        raise HTTPException(status_code=404, detail="Subscription not found")
    return subscription


@router.patch("/subscriptions/{subscription_id}", response_model=SubscriptionRead)
async def update_subscription(
    subscription_id: int,
    payload: SubscriptionUpdate,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> FlightSubscription:
    subscription = await SubscriptionsRepo.get_by_id(session, subscription_id, user.user_id)
    if subscription is None:
        raise HTTPException(status_code=404, detail="Subscription not found")
    values = payload.model_dump(exclude_unset=True)
    origin = values.get("origin", subscription.origin)
    destination = values.get("destination", subscription.destination)
    range_from = values.get("range_from", subscription.range_from)
    range_to = values.get("range_to", subscription.range_to)
    if origin == destination:
        raise HTTPException(status_code=422, detail="Route endpoints must differ")
    if range_to < range_from or range_to < date.today():
        raise HTTPException(status_code=422, detail="Invalid date range")
    if "origin" in values or "destination" in values:
        await _validate_subscription_locations(session, origin, destination)
    active = values.pop("active", None)
    updated = await SubscriptionsRepo.update_for_user(
        session, subscription_id, user.user_id, values
    )
    if active is not None:
        updated = await SubscriptionsRepo.set_active(
            session, subscription_id, user.user_id, active
        )
    assert updated is not None
    await session.commit()
    await session.refresh(updated)
    return updated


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
) -> list[LocationRead]:
    return await search_locations(session, q, user.language)


@router.post("/parse-flight-request", response_model=ParsedFlightRequest)
async def parse_flight_request(
    payload: ParseRequest, _: User = Depends(get_current_user)
) -> ParsedFlightRequest:
    parsed = await parse_text_request(payload.text)
    if not parsed:
        raise HTTPException(status_code=422, detail="Could not understand the flight request")
    try:
        return ParsedFlightRequest(
            origin=parsed["departure"].upper(),
            destination=parsed["destination"].upper(),
            range_from=parsed["range_from"],
            range_to=parsed["range_to"],
            currency=parsed.get("currency"),
            max_price=parsed.get("max_price"),
            direct=parsed.get("direct"),
        )
    except (KeyError, TypeError, ValueError) as exc:
        raise HTTPException(status_code=422, detail="Invalid parsed request") from exc
