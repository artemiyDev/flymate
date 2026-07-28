from __future__ import annotations

import logging

from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from bot.db.models import AirportCode, CityCode


logger = logging.getLogger("flymate.reference-cache")


async def _delete_pattern(redis: Redis, pattern: str) -> None:
    keys = [key async for key in redis.scan_iter(match=pattern, count=1000)]
    if keys:
        await redis.delete(*keys)


async def load_reference_cache(sessionmaker: async_sessionmaker[AsyncSession], redis: Redis) -> None:
    await _delete_pattern(redis, "airport:*")
    await _delete_pattern(redis, "city:*")
    async with sessionmaker() as session:
        airports = (
            await session.execute(select(AirportCode.code, AirportCode.name_en, AirportCode.name))
        ).all()
        cities = (await session.execute(select(CityCode.code, CityCode.name_en, CityCode.name))).all()
    async with redis.pipeline(transaction=False) as pipeline:
        for code, name_en, name in airports:
            if code:
                pipeline.set(f"airport:{code.upper()}", name_en or name or code)
        for code, name_en, name in cities:
            if code:
                pipeline.set(f"city:{code.upper()}", name_en or name or code)
        await pipeline.execute()
    logger.info("Reference cache refreshed: airports=%s cities=%s", len(airports), len(cities))
