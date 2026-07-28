from __future__ import annotations

from sqlalchemy import case, func, or_, select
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


async def location_name(session: AsyncSession, code: str, language: str) -> str:
    normalized = code.upper()
    city = await session.scalar(select(CityCode).where(CityCode.code == normalized))
    if city is not None:
        return city.name_en if language.strip() == "en" and city.name_en else city.name
    airport = await session.scalar(
        select(AirportCode).where(AirportCode.code == normalized)
    )
    if airport is not None:
        return (
            airport.name_en
            if language.strip() == "en" and airport.name_en
            else airport.name
        )
    return normalized


async def search_locations(
    session: AsyncSession, query: str, language: str, limit: int = 12
) -> list[LocationRead]:
    normalized = query.strip().lower()
    pattern = f"%{normalized}%"
    prefix = f"{normalized}%"
    city_name_starts = or_(
        func.lower(CityCode.name).like(prefix),
        func.lower(func.coalesce(CityCode.name_en, "")).like(prefix),
    )
    airport_name_starts = or_(
        func.lower(AirportCode.name).like(prefix),
        func.lower(func.coalesce(AirportCode.name_en, "")).like(prefix),
    )
    city_rank = case(
        (func.lower(CityCode.code) == normalized, 0),
        (func.lower(CityCode.code).like(prefix), 1),
        (city_name_starts, 2),
        else_=4,
    )
    airport_rank = case(
        (func.lower(AirportCode.code) == normalized, 0),
        (func.lower(AirportCode.code).like(prefix), 1),
        (airport_name_starts, 2),
        (func.lower(func.coalesce(AirportCode.city_code, "")).like(prefix), 3),
        else_=4,
    )
    city_result = await session.execute(
        select(CityCode, city_rank.label("match_rank"))
        .where(
            CityCode.has_flightable_airport.is_not(False),
            or_(
                func.lower(CityCode.code).like(prefix),
                func.lower(CityCode.name).like(pattern),
                func.lower(func.coalesce(CityCode.name_en, "")).like(pattern),
                func.lower(func.coalesce(CityCode.country_code, "")).like(prefix),
            ),
        )
        .order_by(city_rank, CityCode.name)
        .limit(limit)
    )
    airport_result = await session.execute(
        select(AirportCode, airport_rank.label("match_rank"))
        .where(
            AirportCode.flightable.is_not(False),
            or_(
                func.lower(AirportCode.code).like(prefix),
                func.lower(AirportCode.name).like(pattern),
                func.lower(func.coalesce(AirportCode.name_en, "")).like(pattern),
                func.lower(func.coalesce(AirportCode.city_code, "")).like(prefix),
                func.lower(func.coalesce(AirportCode.country_code, "")).like(prefix),
            ),
        )
        .order_by(airport_rank, AirportCode.name)
        .limit(limit)
    )
    rows: list[tuple[int, bool, str, LocationRead]] = []
    seen: set[tuple[str, str]] = set()
    for kind, entries in (
        ("city", city_result.all()),
        ("airport", airport_result.all()),
    ):
        for entry, match_rank in entries:
            key = (kind, entry.code)
            if key in seen:
                continue
            seen.add(key)
            name = entry.name_en if language.strip() == "en" and entry.name_en else entry.name
            location = LocationRead(
                code=entry.code,
                name=name,
                kind=kind,
                country_code=entry.country_code,
            )
            rows.append(
                (int(match_rank), kind != "city", location.name.lower(), location)
            )
    rows.sort(key=lambda item: item[:3])
    return [item[3] for item in rows[:limit]]
