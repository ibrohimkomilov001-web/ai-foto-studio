"""Forced channel/group subscription checks."""
from aiogram import Bot
from aiogram.exceptions import TelegramAPIError
from app.redis_store import RedisStore

OK_STATUSES = {"creator", "administrator", "member", "restricted"}


def required_channels(bundle: dict) -> list[dict]:
    if not bundle["settings"].get("subscription_enabled"):
        return []
    return [c for c in bundle["channels"] if c.get("enabled")]


async def missing_channels(bot: Bot, store: RedisStore, user_id: int, channels: list[dict]) -> list[dict]:
    if not channels:
        return []
    cache_key = f"sub:{user_id}"
    try:
        if await store.get_json(cache_key):
            return []
    except Exception:
        pass
    missing = []
    for channel in channels:
        try:
            member = await bot.get_chat_member(int(channel["chat_id"]), user_id)
            status = member.status.value if hasattr(member.status, "value") else str(member.status)
            if status not in OK_STATUSES or (status == "restricted" and not getattr(member, "is_member", True)):
                missing.append(channel)
        except TelegramAPIError:
            # Bot is not an admin of the channel or the channel is gone: do not lock users out.
            continue
    if not missing:
        try:
            await store.set_json(cache_key, 1, 600)
        except Exception:
            pass
    return missing
