from __future__ import annotations

import asyncio
import logging

from aiogram import Bot, Dispatcher, Router
from aiogram.filters import Command, CommandStart
from aiogram.types import (
    BotCommand,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    MenuButtonWebApp,
    Message,
    WebAppInfo,
)
from app.incidents import IncidentReporter, stable_fingerprint

from bot.db.engine import close_db_engine, get_sessionmaker, init_db_engine
from bot.db.repo_users import UsersRepo
from bot.settings import Settings


logger = logging.getLogger("flymate.bot")


def language_for(message: Message) -> str:
    language = (message.from_user.language_code if message.from_user else "ru") or "ru"
    return "en" if language.startswith("en") else "ru"


def launch_markup(web_app_url: str, language: str = "ru") -> InlineKeyboardMarkup:
    label = "Open FlyMate" if language == "en" else "Открыть FlyMate"
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text=f"✈️ {label}", web_app=WebAppInfo(url=web_app_url))]
        ]
    )


def launch_text(language: str = "ru") -> str:
    if language == "en":
        return (
            "FlyMate now works entirely inside the app. "
            "Open it to create, edit, pause, or delete flight alerts."
        )
    return (
        "FlyMate теперь полностью работает внутри приложения. "
        "Откройте его, чтобы создавать, редактировать, приостанавливать "
        "или удалять подписки на авиабилеты."
    )


def build_router(settings: Settings) -> Router:
    router = Router(name="mini-app-launcher")

    async def send_launcher(message: Message) -> None:
        language = language_for(message)
        if message.from_user:
            sessionmaker = get_sessionmaker()
            async with sessionmaker() as session:
                await UsersRepo.upsert_from_tg(session, message.from_user)
                await session.commit()
        await message.answer(
            launch_text(language), reply_markup=launch_markup(settings.WEB_APP_URL, language)
        )

    @router.message(CommandStart())
    async def start(message: Message) -> None:
        await send_launcher(message)

    @router.message(Command("help"))
    async def help_command(message: Message) -> None:
        await send_launcher(message)

    @router.message()
    async def redirect_all_messages(message: Message) -> None:
        await send_launcher(message)

    return router


async def configure_bot(bot: Bot, settings: Settings) -> None:
    await bot.set_my_commands(
        [
            BotCommand(command="start", description="Open FlyMate"),
            BotCommand(command="help", description="Open FlyMate"),
        ]
    )
    await bot.set_chat_menu_button(
        menu_button=MenuButtonWebApp(text="FlyMate", web_app=WebAppInfo(url=settings.WEB_APP_URL))
    )


async def run() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    settings = Settings()
    init_db_engine()
    bot = Bot(token=settings.TG_TOKEN)
    dispatcher = Dispatcher()
    dispatcher.include_router(build_router(settings))
    try:
        await configure_bot(bot, settings)
        await dispatcher.start_polling(bot, allowed_updates=dispatcher.resolve_used_update_types())
    except Exception as exc:
        await IncidentReporter(settings).report(
            kind="bot_polling_failed",
            title="Telegram-вход FlyMate остановился",
            message="The FlyMate launcher bot stopped with an exception",
            details={"exception_type": type(exc).__name__},
            severity="critical",
            fingerprint=stable_fingerprint("bot_polling_failed", type(exc).__name__),
        )
        raise
    finally:
        await bot.session.close()
        await close_db_engine()


def main() -> None:
    asyncio.run(run())


if __name__ == "__main__":
    main()
