import os
from aiogram import Bot

_bot_username: dict[str, str] = {}


async def bot_username(bot: Bot) -> str:
    configured = os.getenv("BOT_USERNAME", "").strip().lstrip("@")
    if configured:
        return configured
    if "name" not in _bot_username:
        me = await bot.me()
        _bot_username["name"] = me.username or ""
    return _bot_username["name"]


def public_doc_url(name: str) -> str:
    return os.getenv("APP_BASE_URL", "https://ai-foto-studio.vercel.app").rstrip("/") + "/" + name
