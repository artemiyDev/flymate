from __future__ import annotations

import time
from collections.abc import AsyncIterator

from fastapi import Depends, Header, HTTPException, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import TelegramAuthError, TelegramIdentity, validate_init_data
from bot.db.engine import get_sessionmaker
from bot.db.models import User
from bot.db.repo_users import UsersRepo
from bot.settings import settings


async def get_db_session() -> AsyncIterator[AsyncSession]:
    sessionmaker = get_sessionmaker()
    async with sessionmaker() as session:
        yield session


async def get_current_identity(
    request: Request,
    authorization: str | None = Header(default=None),
    x_telegram_init_data: str | None = Header(default=None),
    x_debug_telegram_user: int | None = Header(default=None),
) -> TelegramIdentity:
    if settings.DEBUG and x_debug_telegram_user is not None:
        identity = TelegramIdentity(
            user_id=x_debug_telegram_user,
            username="debug_user",
            first_name="Debug",
            last_name=None,
            language_code="en",
            is_premium=False,
            auth_date=int(time.time()),
        )
        request.state.telegram_user_id = identity.user_id
        return identity

    init_data = x_telegram_init_data
    if authorization and authorization.lower().startswith("tma "):
        init_data = authorization[4:]
    try:
        identity = validate_init_data(
            init_data or "",
            settings.TG_TOKEN,
            max_age_seconds=settings.TELEGRAM_AUTH_MAX_AGE_SECONDS,
        )
        request.state.telegram_user_id = identity.user_id
        return identity
    except TelegramAuthError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=str(exc),
        ) from exc


async def get_current_user(
    identity: TelegramIdentity = Depends(get_current_identity),
    session: AsyncSession = Depends(get_db_session),
) -> User:
    user = await UsersRepo.upsert_identity(
        session,
        user_id=identity.user_id,
        username=identity.username,
        first_name=identity.first_name,
        last_name=identity.last_name,
        language_code=identity.language_code,
        is_premium=identity.is_premium,
    )
    await session.commit()
    return user
