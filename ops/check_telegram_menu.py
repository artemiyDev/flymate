"""Verify the bot's global menu button without exposing its token."""

from __future__ import annotations

import asyncio

from aiogram import Bot

from bot.settings import settings


async def main() -> None:
    bot = Bot(settings.TG_TOKEN)
    try:
        menu = await bot.get_chat_menu_button()
        web_app = getattr(menu, "web_app", None)
        menu_type = getattr(menu.type, "value", menu.type)
        actual_url = web_app.url if web_app is not None else None
        expected_url = settings.WEB_APP_URL.rstrip("/")
        if (
            menu_type != "web_app"
            or actual_url is None
            or actual_url.rstrip("/") != expected_url
        ):
            raise RuntimeError(
                f"Unexpected Telegram menu configuration: type={menu_type}, "
                f"url={actual_url!r}, expected={expected_url!r}"
            )
        print(f"Telegram menu verified: {menu_type} {menu.text} {web_app.url}")
    finally:
        await bot.session.close()


if __name__ == "__main__":
    asyncio.run(main())
