from __future__ import annotations

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.schemas import LocationRead
from bot.db.models import AirportCode, CityCode


async def location_exists(session: AsyncSession, code: str) -> bool:
    normalized = code.upper()
    city = await session.scalar(
        select(CityCode.id).where(
            CityCode.code == normalized,
            CityCode.has_flightable_airport.is_not(False),
        )
    )
    if city is not None:
        return True
    airport = await session.scalar(
        select(AirportCode.id).where(
            AirportCode.code == normalized,
            AirportCode.flightable.is_not(False),
        )
    )
    return airport is not None


async def search_locations(
    session: AsyncSession, query: str, language: str, limit: int = 12
) -> list[LocationRead]:
    normalized = query.strip().lower()
    pattern = f"%{normalized}%"
    prefix = f"{normalized}%"
    city_result = await session.execute(
        select(CityCode)
        .where(
            CityCode.has_flightable_airport.is_not(False),
            or_(
                func.lower(CityCode.code).like(prefix),
                func.lower(CityCode.name).like(pattern),
                func.lower(func.coalesce(CityCode.name_en, "")).like(pattern),
            ),
        )
        .order_by(
            func.lower(CityCode.code) != normalized,
            func.lower(CityCode.code).not_like(prefix),
            CityCode.name,
        )
        .limit(limit)
    )
    airport_result = await session.execute(
        select(AirportCode)
        .where(
            AirportCode.flightable.is_not(False),
            or_(
                func.lower(AirportCode.code).like(prefix),
                func.lower(AirportCode.name).like(pattern),
                func.lower(func.coalesce(AirportCode.name_en, "")).like(pattern),
            ),
        )
        .order_by(
            func.lower(AirportCode.code) != normalized,
            func.lower(AirportCode.code).not_like(prefix),
            AirportCode.name,
        )
        .limit(limit)
    )
    rows: list[LocationRead] = []
    seen: set[tuple[str, str]] = set()
    for kind, entries in (
        ("city", city_result.scalars().all()),
        ("airport", airport_result.scalars().all()),
    ):
        for entry in entries:
            key = (kind, entry.code)
            if key in seen:
                continue
            seen.add(key)
            name = entry.name_en if language == "en" and entry.name_en else entry.name
            rows.append(
                LocationRead(
                    code=entry.code,
                    name=name,
                    kind=kind,
                    country_code=entry.country_code,
                )
            )
    rows.sort(
        key=lambda item: (
            not item.code.lower().startswith(normalized),
            item.kind != "city",
            item.name.lower(),
        )
    )
    return rows[:limit]
