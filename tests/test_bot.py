from types import SimpleNamespace

import pytest

from bot.main import configure_bot, language_for, launch_markup, launch_text


def test_bot_only_offers_mini_app_launcher():
    markup = launch_markup("https://flymate.run.place", "en")
    button = markup.inline_keyboard[0][0]
    assert button.callback_data is None
    assert button.web_app is not None
    assert button.web_app.url == "https://flymate.run.place"
    assert "entirely inside the app" in launch_text("en")


def test_language_selection_falls_back_to_russian():
    assert language_for(SimpleNamespace(from_user=SimpleNamespace(language_code="en-US"))) == "en"
    assert language_for(SimpleNamespace(from_user=None)) == "ru"


@pytest.mark.asyncio
async def test_configure_bot_sets_commands_and_web_app_menu():
    class FakeBot:
        commands = None
        menu = None

        async def set_my_commands(self, commands):
            self.commands = commands

        async def set_chat_menu_button(self, *, menu_button):
            self.menu = menu_button

    bot = FakeBot()
    settings = SimpleNamespace(WEB_APP_URL="https://flymate.run.place")
    await configure_bot(bot, settings)
    assert [command.command for command in bot.commands] == ["start", "help"]
    assert bot.menu.web_app.url == "https://flymate.run.place"
