from __future__ import annotations

import asyncio
import logging
import sys
from datetime import date, datetime, timezone
from decimal import Decimal
from logging.handlers import RotatingFileHandler

import aiohttp
from aiogram import Bot
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, WebAppInfo
from app.incidents import incident_reporter, stable_fingerprint
from dateutil import parser as dtparse
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.services import prices as price_service
from bot.db.engine import close_db_engine, get_sessionmaker, init_db_engine
from bot.db.models import FlightSubscription, NotificationOutbox
from bot.db.redis_client import delete_subscription_cache
from bot.db.repo_prices import NotificationOutboxRepo
from bot.db.repo_subscriptions import SubscriptionsRepo
from bot.db.repo_users import UsersRepo
from bot.settings import Settings


UTC = timezone.utc
logger = logging.getLogger("flymate.worker")
build_deeplink = price_service.build_deeplink
build_search_url = price_service.build_search_url
fetch_prices_for_month = price_service.fetch_prices_for_month
month_span = price_service.month_span
refresh_subscription_price = price_service.refresh_subscription_price


def setup_logging(settings: Settings) -> None:
    log_level = getattr(logging, settings.LOG_LEVEL.upper(), logging.INFO)
    logging.basicConfig(
        level=log_level,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    formatter = logging.Formatter(
        fmt="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )
    if not logger.handlers:
        file_handler = RotatingFileHandler(
            settings.WORKER_LOG_FILE,
            maxBytes=10 * 1024 * 1024,
            backupCount=5,
            encoding="utf-8",
        )
        file_handler.setLevel(log_level)
        file_handler.setFormatter(formatter)
        console_handler = logging.StreamHandler(sys.stdout)
        console_handler.setLevel(log_level)
        console_handler.setFormatter(formatter)
        logger.addHandler(file_handler)
        logger.addHandler(console_handler)
    logger.setLevel(log_level)
    logger.propagate = False


def price_tracking_key(
    sub_id: int,
    origin: str,
    destination: str,
    departure_date: str,
    direct: bool,
) -> str:
    """Legacy key helper kept for safe cleanup of pre-v3 Redis data."""
    direct_flag = "direct" if direct else "transfer"
    return f"subs:{sub_id}:minprice:{origin}_{destination}_{departure_date}_{direct_flag}"


def human_duration(minutes: int) -> str:
    hours, remainder = divmod(int(minutes), 60)
    return f"{hours}h {remainder:02d}m"


def localized(language: str, russian: str, english: str) -> str:
    return english if language == "en" else russian


def transfers_text(count: int | None, language: str) -> str:
    count = int(count or 0)
    if language == "en":
        return "Direct" if count == 0 else f"{count} transfer" if count == 1 else f"{count} transfers"
    if count == 0:
        return "Прямой"
    if count == 1:
        return "1 пересадка"
    return f"{count} пересадки"


async def get_airport_name(redis: Redis, iata_code: str) -> str:
    if not iata_code:
        return "Unknown"
    value = await redis.get(f"airport:{iata_code.upper()}")
    if value:
        return value
    value = await redis.get(f"city:{iata_code.upper()}")
    return value or iata_code.upper()


async def get_airline_name(redis: Redis, iata_code: str | None) -> str:
    if not iata_code:
        return "Unknown airline"
    return await redis.get(f"airline:{iata_code.upper()}") or iata_code.upper()


async def _metric(redis: Redis, field: str, amount: int = 1) -> None:
    try:
        await redis.hincrby("flymate:worker:metrics", field, amount)
    except Exception:
        logger.debug("Could not update metric %s", field, exc_info=True)


async def _heartbeat(redis: Redis, settings: Settings) -> None:
    await redis.setex(
        "flymate:worker:heartbeat",
        settings.WORKER_HEARTBEAT_TTL_SECONDS * 2,
        datetime.now(UTC).isoformat(),
    )


async def _send_expired(
    bot: Bot,
    redis: Redis,
    session: AsyncSession,
    settings: Settings,
    subscription: FlightSubscription,
    language: str,
) -> None:
    origin_name = await get_airport_name(redis, subscription.origin)
    destination_name = await get_airport_name(redis, subscription.destination)
    price_limit = (
        f"{subscription.max_price} {subscription.currency}"
        if subscription.max_price is not None
        else localized(language, "без ограничения", "no limit")
    )
    text = localized(
        language,
        (
            "⏰ <b>Подписка завершена</b>\n\n"
            f"🛫 {origin_name} ({subscription.origin}) → "
            f"{destination_name} ({subscription.destination})\n"
            f"📅 {subscription.range_from:%d.%m.%Y} — {subscription.range_to:%d.%m.%Y}\n"
            f"💰 {price_limit}\n\n"
            "Откройте FlyMate, чтобы создать новую подписку."
        ),
        (
            "⏰ <b>Alert completed</b>\n\n"
            f"🛫 {origin_name} ({subscription.origin}) → "
            f"{destination_name} ({subscription.destination})\n"
            f"📅 {subscription.range_from:%d.%m.%Y} — {subscription.range_to:%d.%m.%Y}\n"
            f"💰 {price_limit}\n\n"
            "Open FlyMate to create a new alert."
        ),
    )
    keyboard = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text=f"✈️ {localized(language, 'Открыть FlyMate', 'Open FlyMate')}",
                    web_app=WebAppInfo(url=settings.WEB_APP_URL),
                )
            ]
        ]
    )
    try:
        await bot.send_message(
            chat_id=subscription.user_id,
            text=text,
            parse_mode="HTML",
            reply_markup=keyboard,
        )
    except Exception as exc:
        logger.exception("Could not send expiry notice for subscription %s", subscription.id)
        await incident_reporter.report(
            kind="expiry_notification_failed",
            title="Пользователь не получил сообщение FlyMate",
            message="Could not send an expired-subscription notice",
            details={
                "subscription_id": subscription.id,
                "exception_type": type(exc).__name__,
            },
            fingerprint=stable_fingerprint("expiry_notification_failed", type(exc).__name__),
            redis=redis,
        )
    await SubscriptionsRepo.delete(session, subscription.id, subscription.user_id)
    await delete_subscription_cache(subscription.id, redis)


async def process_subscription(
    bot: Bot,
    redis: Redis,
    session: AsyncSession,
    http: aiohttp.ClientSession,
    settings: Settings,
    subscription: FlightSubscription,
) -> None:
    language = await UsersRepo.get_language(session, subscription.user_id) or "ru"
    if subscription.range_to < date.today():
        await _send_expired(
            bot, redis, session, settings, subscription, language
        )
        return
    best = await refresh_subscription_price(
        session,
        redis,
        http,
        settings,
        subscription,
        language,
        enqueue_notification=True,
    )
    if best is None:
        logger.info(
            "Subscription %s: no matching offers for %s→%s",
            subscription.id,
            subscription.origin,
            subscription.destination,
        )
    else:
        logger.info(
            "Subscription %s: best offer %.2f %s on %s",
            subscription.id,
            best["price"],
            subscription.currency,
            best["departure_at"].date(),
        )


async def _notification_text(
    redis: Redis,
    payload: dict,
    language: str,
) -> str:
    origin_code = payload.get("subscription_origin") or payload.get("origin")
    destination_code = payload.get("subscription_destination") or payload.get("destination")
    origin_name = await get_airport_name(redis, origin_code)
    destination_name = await get_airport_name(redis, destination_code)
    airline_name = await get_airline_name(redis, payload.get("airline"))
    departure = dtparse.isoparse(payload["departure_at"])
    return_at = dtparse.isoparse(payload["return_at"]) if payload.get("return_at") else None
    date_text = departure.strftime("%d.%m %H:%M")
    if return_at:
        date_text += f" ↔ {return_at:%d.%m %H:%M}"
    lines = [
        f"🛫 <b>{origin_name} ({origin_code}) → {destination_name} ({destination_code})</b>",
        f"📅 {date_text}",
        f"💺 {airline_name}",
        f"💰 <b>{payload['price']} {payload['currency']}</b>",
        f"🔁 {transfers_text(payload.get('transfers'), language)}",
    ]
    if payload.get("duration"):
        lines.append(f"🕒 {human_duration(payload['duration'])}")
    previous = payload.get("previous_price")
    if previous and float(previous) > float(payload["price"]):
        saving = float(previous) - float(payload["price"])
        percent = saving / float(previous) * 100
        lines.append(
            localized(
                language,
                f"📉 Дешевле на {saving:.0f} {payload['currency']} (-{percent:.1f}%)",
                f"📉 Down {saving:.0f} {payload['currency']} (-{percent:.1f}%)",
            )
        )
    else:
        lines.append(localized(language, "✨ Лучшая цена сейчас", "✨ Best price now"))
    if payload.get("deeplink"):
        label = localized(language, "Купить билет", "Buy ticket")
        lines.append(f'<a href="{payload["deeplink"]}">🔗 {label}</a>')
    if payload.get("search_link"):
        label = localized(language, "Открыть поиск", "Open search")
        lines.append(f'<a href="{payload["search_link"]}">🔎 {label}</a>')
    return "\n".join(lines)


async def _dispatch_event(
    bot: Bot,
    redis: Redis,
    session_factory: async_sessionmaker[AsyncSession],
    settings: Settings,
    event: NotificationOutbox,
) -> None:
    async with session_factory() as session:
        language = await UsersRepo.get_language(session, event.user_id) or "ru"
    text = await _notification_text(redis, event.payload, language)
    keyboard = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text=f"✈️ {localized(language, 'Открыть FlyMate', 'Open FlyMate')}",
                    web_app=WebAppInfo(
                        url=f"{settings.WEB_APP_URL}?subscription={event.subscription_id}"
                    ),
                )
            ]
        ]
    )
    try:
        await bot.send_message(
            chat_id=event.user_id,
            text=text,
            parse_mode="HTML",
            disable_web_page_preview=True,
            reply_markup=keyboard,
        )
    except Exception as exc:
        async with session_factory() as session:
            async with session.begin():
                await NotificationOutboxRepo.mark_failed(
                    session, event.id, event.attempts, str(exc)
                )
        await _metric(redis, "notifications_failed")
        logger.exception("Notification event %s failed", event.id)
        await incident_reporter.report(
            kind="price_notification_failed",
            title="Пользователь не получил уведомление о цене",
            message="Telegram delivery for a durable outbox event failed",
            details={
                "event_id": event.id,
                "subscription_id": event.subscription_id,
                "attempts": event.attempts,
                "exception_type": type(exc).__name__,
            },
            fingerprint=stable_fingerprint("price_notification_failed", type(exc).__name__),
            redis=redis,
        )
        return
    async with session_factory() as session:
        async with session.begin():
            await NotificationOutboxRepo.mark_sent(
                session,
                event.id,
                event.subscription_id,
                Decimal(str(event.payload["price"])),
            )
    await _metric(redis, "notifications_sent")


async def dispatch_outbox(
    bot: Bot,
    redis: Redis,
    session_factory: async_sessionmaker[AsyncSession],
    settings: Settings,
) -> int:
    async with session_factory() as session:
        async with session.begin():
            await NotificationOutboxRepo.recover_stuck(session)
            events = await NotificationOutboxRepo.claim_due(session)
    for event in events:
        await _dispatch_event(bot, redis, session_factory, settings, event)
    return len(events)


async def loop_worker() -> None:
    settings = Settings()
    setup_logging(settings)
    init_db_engine()
    session_factory = get_sessionmaker()
    redis = Redis(
        host=settings.REDIS_HOST,
        port=settings.REDIS_PORT,
        password=settings.REDIS_PASSWORD or None,
        decode_responses=True,
    )
    bot = Bot(token=settings.TG_TOKEN)
    logger.info("FlyMate worker started; loop=%ss", settings.WORKER_LOOP_SECONDS)
    async with aiohttp.ClientSession() as http:
        try:
            while True:
                try:
                    await _heartbeat(redis, settings)
                    async with session_factory() as session:
                        async with session.begin():
                            due = await SubscriptionsRepo.claim_due(session, limit=200)
                    for claimed in due:
                        try:
                            async with session_factory() as session:
                                async with session.begin():
                                    subscription = await SubscriptionsRepo.get_by_id(
                                        session, claimed.id, claimed.user_id
                                    )
                                    if subscription is not None:
                                        await process_subscription(
                                            bot,
                                            redis,
                                            session,
                                            http,
                                            settings,
                                            subscription,
                                        )
                        except Exception as exc:
                            await _metric(redis, "subscription_errors")
                            logger.exception(
                                "Subscription %s processing failed", claimed.id
                            )
                            await incident_reporter.report(
                                kind="subscription_processing_failed",
                                title="Не выполнена проверка цены FlyMate",
                                message="A due subscription could not be processed",
                                details={
                                    "subscription_id": claimed.id,
                                    "exception_type": type(exc).__name__,
                                },
                                fingerprint=stable_fingerprint(
                                    "subscription_processing_failed", type(exc).__name__
                                ),
                                redis=redis,
                            )
                    dispatched = await dispatch_outbox(
                        bot, redis, session_factory, settings
                    )
                    logger.debug(
                        "Worker cycle: claimed=%s dispatched=%s", len(due), dispatched
                    )
                except Exception as exc:
                    logger.exception("Worker cycle failed")
                    await incident_reporter.report(
                        kind="worker_cycle_failed",
                        title="Фоновая проверка FlyMate остановилась с ошибкой",
                        message="The worker cycle failed before completion",
                        details={"exception_type": type(exc).__name__},
                        fingerprint=stable_fingerprint(
                            "worker_cycle_failed", type(exc).__name__
                        ),
                        redis=redis,
                    )
                await asyncio.sleep(settings.WORKER_LOOP_SECONDS)
        finally:
            await close_db_engine()
            await redis.aclose()
            await bot.session.close()


def main() -> None:
    asyncio.run(loop_worker())


if __name__ == "__main__":
    main()
