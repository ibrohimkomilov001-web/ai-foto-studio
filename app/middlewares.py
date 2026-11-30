"""Per-update context: config bundle, flood control, registration, bans, maintenance and forced subscription."""
import logging
import re
from typing import Any, Awaitable, Callable
from aiogram import BaseMiddleware
from aiogram.types import Update
from app.i18n import t
from app.keyboards import subscription_menu
from app.runtime import get_profile, invalidate_profile, load_bundle, permissions
from app.subscription import missing_channels, required_channels

logger = logging.getLogger("ai_foto_studio")
REF_RE = re.compile(r"^/start(?:@\w+)?\s+ref_(\d{1,19})$")
EXEMPT_COMMANDS = {"/help", "/privacy", "/terms", "/paysupport"}


def parse_referrer(update: Update) -> int | None:
    message = update.message
    match = REF_RE.match((message.text or "").strip()) if message and message.text else None
    if not match:
        return None
    value = int(match.group(1))
    return value if 0 < value < 2**63 else None


def is_exempt(update: Update) -> bool:
    if update.pre_checkout_query or update.my_chat_member:
        return True
    if update.message:
        if update.message.successful_payment:
            return True
        command = (update.message.text or "").split(maxsplit=1)[0].split("@")[0] if update.message.text else ""
        return command in EXEMPT_COMMANDS
    if update.callback_query:
        data = update.callback_query.data or ""
        return data == "sub:check" or data.startswith("lang:")
    return False


async def notify(update: Update, text: str, markup=None) -> None:
    if update.message:
        await update.message.answer(text, reply_markup=markup)
    elif update.callback_query:
        query = update.callback_query
        if markup is not None and query.message is not None:
            await query.answer()
            await query.message.answer(text, reply_markup=markup)
        else:
            await query.answer(text[:200], show_alert=True)
    elif update.pre_checkout_query:
        await update.pre_checkout_query.answer(ok=False, error_message=text[:255])


class ContextMiddleware(BaseMiddleware):
    async def __call__(self, handler: Callable[[Update, dict[str, Any]], Awaitable[Any]], event: Update,
                       data: dict[str, Any]) -> Any:
        user, chat = data.get("event_from_user"), data.get("event_chat")
        db, store, bot = data["db"], data["store"], data["bot"]
        try:
            bundle = await load_bundle(db, store)
        except Exception:
            logger.exception("Configuration unavailable")
            if user is not None and (chat is None or chat.type == "private"):
                await notify(event, t("uz", "error"))
            return None
        data["bundle"], data["settings"] = bundle, bundle["settings"]
        data["lang"], data["perms"] = "uz", frozenset()
        if user is None or user.is_bot:
            return await handler(event, data)
        perms = permissions(bundle, user.id)
        data["perms"] = perms
        if chat is not None and chat.type != "private":
            return await handler(event, data)
        try:
            if not perms and not await store.flood_check(user.id):
                if event.pre_checkout_query:
                    await notify(event, t("uz", "slow_down"))
                return None
            profile = await get_profile(db, store, user, parse_referrer(event))
        except Exception:
            logger.exception("Profile unavailable")
            await notify(event, t((user.language_code or "uz")[:2], "error"))
            return None
        lang = profile.get("language") or "uz"
        data["profile"], data["lang"] = profile, lang
        if perms:
            return await handler(event, data)
        if profile.get("is_banned") and not (event.message and event.message.successful_payment):
            await notify(event, t(lang, "banned"))
            return None
        if bundle["settings"].get("maintenance") and not is_exempt(event):
            await notify(event, t(lang, "maintenance"))
            return None
        if not is_exempt(event):
            channels = required_channels(bundle)
            if channels and await missing_channels(bot, store, user.id, channels):
                text = bundle["settings"].get("subscription_text") or t(lang, "subscribe")
                await notify(event, text, subscription_menu(lang, channels))
                return None
            if profile.get("referral_pending"):
                await self._reward(db, store, bot, bundle, user.id)
        return await handler(event, data)

    @staticmethod
    async def _reward(db, store, bot, bundle, user_id: int) -> None:
        try:
            referrer = await db.reward_referral(user_id)
            await invalidate_profile(store, user_id)
            if referrer:
                ref_profile = await store.get_json(f"profile:{referrer}") or {}
                await invalidate_profile(store, int(referrer))
                bonus = bundle["settings"].get("referral_bonus", 0)
                await bot.send_message(int(referrer), t(ref_profile.get("language", "uz"), "referral_rewarded", bonus=bonus))
        except Exception:
            logger.exception("Referral reward failed")
