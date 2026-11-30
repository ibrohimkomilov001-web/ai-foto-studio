"""Error reporting to the log chat or super administrators (rate limited)."""
import hashlib
import html
import logging
import traceback
from aiogram import Bot
from app.config import admin_ids, log_chat_id
from app.redis_store import RedisStore

logger = logging.getLogger("ai_foto_studio")


async def report_error(bot: Bot | None, store: RedisStore | None, where: str, exc: BaseException) -> None:
    # Summary first so truncated log viewers still show the cause.
    logger.error("%s: %s: %s\n%s", where, type(exc).__name__, exc, "".join(traceback.format_exception(exc)))
    if bot is None:
        return
    signature = hashlib.sha256(f"{where}:{type(exc).__name__}:{exc}".encode()).hexdigest()[:16]
    try:
        if store is not None and not await store.once(f"err:{signature}", 300):
            return
    except Exception:
        pass
    text = (f"🚨 <b>Xatolik</b>: {html.escape(where)}\n<code>{html.escape(type(exc).__name__)}: "
            f"{html.escape(str(exc))[:800]}</code>")
    targets = [log_chat_id()] if log_chat_id() else sorted(admin_ids())
    for chat_id in targets[:5]:
        try:
            await bot.send_message(chat_id, text, parse_mode="HTML")
        except Exception:
            logger.warning("Could not deliver error report to %s", chat_id)
