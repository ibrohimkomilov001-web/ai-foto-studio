"""Rate-limited broadcast batches (Telegram allows ~30 messages/second per bot)."""
import asyncio
import time
from aiogram import Bot
from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError, TelegramRetryAfter
from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton
import re

BATCH_SIZE = 300
RATE_PER_SECOND = 25
TIME_BUDGET = 45.0
BUTTON_RE = re.compile(r"^(.{1,64}?)\s*\|\s*(https://\S{1,500}|tg://\S{1,200})$")


def parse_buttons(text: str) -> InlineKeyboardMarkup | None:
    """Parse lines like `Text | https://example.com`; several buttons per row are separated by `;`."""
    rows = []
    for line in (text or "").strip().splitlines():
        row = []
        for part in line.split(";"):
            match = BUTTON_RE.fullmatch(part.strip())
            if not match:
                raise ValueError("Invalid button line")
            row.append(InlineKeyboardButton(text=match.group(1).strip(), url=match.group(2)))
        if row:
            rows.append(row)
    if len(rows) > 10:
        raise ValueError("Too many buttons")
    return InlineKeyboardMarkup(inline_keyboard=rows) if rows else None


async def send_one(bot: Bot, user_id: int, from_chat_id: int, message_id: int,
                   markup: InlineKeyboardMarkup | None) -> str:
    for attempt in range(2):
        try:
            await bot.copy_message(user_id, from_chat_id, message_id, reply_markup=markup)
            return "sent"
        except TelegramRetryAfter as exc:
            if attempt:
                return "failed"
            await asyncio.sleep(min(exc.retry_after, 10))
        except TelegramForbiddenError:
            return "blocked"
        except TelegramBadRequest as exc:
            return "blocked" if "chat not found" in str(exc).lower() or "deactivated" in str(exc).lower() else "failed"
        except Exception:
            return "failed"
    return "failed"


async def send_batch(bot: Bot, from_chat_id: int, message_id: int, markup: InlineKeyboardMarkup | None,
                     recipients: list[int], cursor: int, rate: int = RATE_PER_SECOND,
                     budget: float = TIME_BUDGET) -> dict:
    started = time.monotonic()
    result = {"sent": 0, "failed": 0, "blocked": [], "cursor": cursor, "processed": 0}
    for i in range(0, len(recipients), rate):
        if time.monotonic() - started > budget:
            break
        chunk = recipients[i:i + rate]
        tick = time.monotonic()
        outcomes = await asyncio.gather(*(send_one(bot, uid, from_chat_id, message_id, markup) for uid in chunk))
        for uid, outcome in zip(chunk, outcomes):
            if outcome == "sent":
                result["sent"] += 1
            elif outcome == "blocked":
                result["blocked"].append(uid)
            else:
                result["failed"] += 1
        result["cursor"] = chunk[-1]
        result["processed"] += len(chunk)
        await asyncio.sleep(max(0.0, 1.0 - (time.monotonic() - tick)))
    return result
