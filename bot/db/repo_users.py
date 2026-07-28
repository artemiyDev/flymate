from __future__ import annotations

from typing import Any

from aiogram.types import User as TelegramUser
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from bot.db.models import User


class UsersRepo:
    @staticmethod
    async def upsert_identity(
        session: AsyncSession,
        *,
        user_id: int,
        username: str | None,
        first_name: str | None,
        last_name: str | None,
        language_code: str | None,
        is_premium: bool = False,
        plan: str | None = None,
    ) -> User:
        user = await session.get(User, user_id)
        if user is None:
            language = (language_code or "ru")[:2]
            if language not in {"ru", "en"}:
                language = "ru"
            user = User(
                user_id=user_id,
                username=username,
                first_name=first_name,
                last_name=last_name,
                language_code=language_code,
                language=language,
                is_premium=is_premium,
                plan=plan or "basic",
            )
            session.add(user)
        else:
            language = (user.language or "ru").strip()
            user.language = language if language in {"ru", "en"} else "ru"
            user.username = username
            user.first_name = first_name
            user.last_name = last_name
            user.language_code = language_code
            user.is_premium = is_premium
            if plan is not None:
                user.plan = plan
        await session.flush()
        return user

    @staticmethod
    async def upsert_from_tg(session: AsyncSession, tg: TelegramUser, plan: str | None = None) -> User:
        return await UsersRepo.upsert_identity(
            session,
            user_id=tg.id,
            username=tg.username,
            first_name=tg.first_name,
            last_name=tg.last_name,
            language_code=getattr(tg, "language_code", None),
            is_premium=bool(getattr(tg, "is_premium", False)),
            plan=plan,
        )

    @staticmethod
    async def get(session: AsyncSession, user_id: int) -> User | None:
        return await session.get(User, user_id)

    @staticmethod
    async def get_language(session: AsyncSession, user_id: int) -> str | None:
        result = await session.execute(select(User.language).where(User.user_id == user_id))
        language = result.scalar_one_or_none()
        return language.strip() if language else None

    @staticmethod
    async def set_language(session: AsyncSession, user_id: int, language: str) -> bool:
        if language not in {"ru", "en"}:
            return False
        result = await session.execute(
            update(User).where(User.user_id == user_id).values(language=language).returning(User.user_id)
        )
        return result.scalar_one_or_none() is not None

    @staticmethod
    async def set_notifications_enabled(session: AsyncSession, user_id: int, enabled: bool) -> bool:
        result = await session.execute(
            update(User)
            .where(User.user_id == user_id)
            .values(notifications_enabled=enabled)
            .returning(User.user_id)
        )
        return result.scalar_one_or_none() is not None

    @staticmethod
    async def update_settings(session: AsyncSession, user_id: int, values: dict[str, Any]) -> User | None:
        allowed: dict[str, Any] = {}
        if "language" in values and values["language"] in {"ru", "en"}:
            allowed["language"] = values["language"]
        if "notifications_enabled" in values:
            allowed["notifications_enabled"] = bool(values["notifications_enabled"])
        if allowed:
            await session.execute(update(User).where(User.user_id == user_id).values(**allowed))
        await session.flush()
        return await session.get(User, user_id)
