from __future__ import annotations

import hashlib
import hmac
import json
import os
import time
from collections.abc import AsyncIterator, Callable
from datetime import datetime, timezone
from urllib.parse import urlencode

import fakeredis.aioredis
import httpx
import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine


os.environ.setdefault("TG_TOKEN", "123456:test-token")
os.environ.setdefault("AVIASALES_API_TOKEN", "test-token")
os.environ.setdefault("POSTGRES_USER", "test")
os.environ.setdefault("POSTGRES_PASSWORD", "test")
os.environ.setdefault("POSTGRES_DB", "test")
os.environ.setdefault("POSTGRES_HOST", "localhost")
os.environ.setdefault("REDIS_HOST", "localhost")
os.environ.setdefault("DEBUG", "true")

from app.api import get_redis  # noqa: E402
from app.deps import get_db_session  # noqa: E402
from app.main import create_app  # noqa: E402
from bot.db.models import AirportCode, Base, CityCode  # noqa: E402
from bot.settings import settings  # noqa: E402


@pytest.fixture
def init_data_factory() -> Callable[..., str]:
    def make(
        *,
        user_id: int = 1001,
        auth_date: int | None = None,
        language_code: str = "en",
    ) -> str:
        user = {
            "id": user_id,
            "first_name": "Test",
            "last_name": "User",
            "username": "test_user",
            "language_code": language_code,
            "is_premium": True,
        }
        values = {
            "auth_date": str(auth_date or int(time.time())),
            "query_id": f"query-{user_id}",
            "user": json.dumps(user, separators=(",", ":"), ensure_ascii=False),
        }
        data_check_string = "\n".join(f"{key}={values[key]}" for key in sorted(values))
        secret = hmac.new(b"WebAppData", settings.TG_TOKEN.encode(), hashlib.sha256).digest()
        values["hash"] = hmac.new(
            secret, data_check_string.encode(), hashlib.sha256
        ).hexdigest()
        return urlencode(values)

    return make


@pytest_asyncio.fixture
async def db_session() -> AsyncIterator[AsyncSession]:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    sessionmaker = async_sessionmaker(engine, expire_on_commit=False)
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    async with sessionmaker() as session:
        session.add_all(
            [
                CityCode(id=1, code="MOW", name="Москва", name_en="Moscow", country_code="RU"),
                CityCode(id=2, code="AYT", name="Анталья", name_en="Antalya", country_code="TR"),
                AirportCode(
                    id=1,
                    code="SVO",
                    name="Шереметьево",
                    name_en="Sheremetyevo",
                    city_code="MOW",
                    country_code="RU",
                ),
                AirportCode(
                    id=2,
                    code="ELF",
                    name="Эль-Фашир",
                    name_en="El Fasher Airport",
                    city_code="ELF",
                    country_code="SD",
                ),
            ]
        )
        await session.commit()
        yield session
    await engine.dispose()


@pytest_asyncio.fixture
async def api_client(db_session: AsyncSession) -> AsyncIterator[httpx.AsyncClient]:
    redis = fakeredis.aioredis.FakeRedis(decode_responses=True)
    now = datetime.now(timezone.utc).isoformat()
    await redis.set("flymate:worker:heartbeat", now)
    await redis.set("flymate:edge-monitor:heartbeat", now)
    app = create_app()

    async def session_override() -> AsyncIterator[AsyncSession]:
        yield db_session

    app.dependency_overrides[get_db_session] = session_override
    app.dependency_overrides[get_redis] = lambda: redis
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        yield client
    await redis.aclose()
