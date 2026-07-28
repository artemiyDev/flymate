from __future__ import annotations

from redis.asyncio import Redis

from bot.settings import settings


_redis_client: Redis | None = None


def init_redis_client() -> None:
    global _redis_client
    _redis_client = Redis(
        host=settings.REDIS_HOST,
        port=settings.REDIS_PORT,
        password=settings.REDIS_PASSWORD or None,
        db=0,
        decode_responses=True,
    )


def get_redis_client() -> Redis:
    global _redis_client
    if _redis_client is None:
        init_redis_client()
    assert _redis_client is not None
    return _redis_client


async def close_redis_client() -> None:
    global _redis_client
    if _redis_client is not None:
        await _redis_client.aclose()
        _redis_client = None


async def delete_subscription_cache(subscription_id: int, redis: Redis | None = None) -> int:
    client = redis or get_redis_client()
    keys = [key async for key in client.scan_iter(match=f"subs:{subscription_id}:*")]
    return int(await client.delete(*keys)) if keys else 0


async def get_airport_name(iata_code: str) -> str:
    if not iata_code:
        return "Unknown"
    client = get_redis_client()
    code = iata_code.upper()
    return await client.get(f"airport:{code}") or await client.get(f"city:{code}") or code


async def get_airline_name(iata_code: str) -> str:
    if not iata_code:
        return "Unknown airline"
    code = iata_code.upper()
    return await get_redis_client().get(f"airline:{code}") or code
