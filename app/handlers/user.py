import html
import logging
from datetime import datetime
from aiogram import Bot, F, Router
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, ChatMemberUpdated, Message
from app.config import admin_ids, support_contact
from app.database import Database
from app.handlers.common import bot_username, public_doc_url
from app.i18n import t
from app.keyboards import (account_menu, back_menu, cancel_menu, history_menu, language_menu, main_menu,
                           referral_menu)
from app.redis_store import RedisStore
from app.runtime import invalidate_profile
from app.subscription import missing_channels, required_channels

logger = logging.getLogger("ai_foto_studio")
router = Router(name="user")
router.message.filter(F.chat.type == "private")
router.callback_query.filter(F.message.chat.type == "private")

KIND_ICONS = {"generate": "🎨", "edit": "🖌", "photoshoot": "📸", "enhance": "✨", "background": "🖼",
              "remove_bg": "✂️", "restore": "🕰", "template": "🧩"}
STATUS_ICONS = {"queued": "⏳", "running": "⚙️", "succeeded": "✅", "failed": "❌"}


class UserStates(StatesGroup):
    promo = State()
    support = State()


async def send_menu(message: Message, lang: str, credits: int | None = None, welcome: bool = False):
    text = t(lang, "welcome", credits=credits or 0) if welcome else t(lang, "menu")
    await message.answer(text, reply_markup=main_menu(lang))


@router.message(CommandStart())
async def start(message: Message, state: FSMContext, db: Database, lang: str = "uz"):
    await state.clear()
    credits = await db.get_credits(message.from_user.id)
    await send_menu(message, lang, credits, welcome=True)


@router.message(Command("menu"))
async def menu_command(message: Message, state: FSMContext, lang: str = "uz"):
    await state.clear()
    await send_menu(message, lang)


@router.message(Command("cancel"))
async def cancel_command(message: Message, state: FSMContext, lang: str = "uz"):
    await state.clear()
    await message.answer(t(lang, "cancelled"), reply_markup=main_menu(lang))


@router.callback_query(F.data == "u:menu")
async def menu_callback(query: CallbackQuery, state: FSMContext, lang: str = "uz"):
    await state.clear()
    await query.answer()
    await query.message.answer(t(lang, "menu"), reply_markup=main_menu(lang))


@router.callback_query(F.data == "u:cancel")
async def cancel_callback(query: CallbackQuery, state: FSMContext, lang: str = "uz"):
    await state.clear()
    await query.answer(t(lang, "cancelled"))
    await query.message.answer(t(lang, "menu"), reply_markup=main_menu(lang))


@router.message(Command("help"))
async def help_command(message: Message, lang: str = "uz"):
    await message.answer(t(lang, "help"), reply_markup=back_menu(lang))


@router.callback_query(F.data == "u:help")
async def help_callback(query: CallbackQuery, lang: str = "uz"):
    await query.answer()
    await send_help(query.message, lang)


async def send_help(message: Message, lang: str):
    await message.answer(t(lang, "help"), reply_markup=account_menu(lang))


@router.message(Command("privacy"))
async def privacy(message: Message, settings: dict | None = None, lang: str = "uz"):
    days = (settings or {}).get("retention_days", 30)
    await message.answer(t(lang, "privacy", days=days, url=public_doc_url("privacy")), disable_web_page_preview=True)


@router.message(Command("terms"))
async def terms(message: Message, lang: str = "uz"):
    await message.answer(t(lang, "terms", url=public_doc_url("terms")), disable_web_page_preview=True)


@router.message(Command("paysupport"))
async def paysupport(message: Message, state: FSMContext, lang: str = "uz"):
    contact = "@" + support_contact() if support_contact() else "💬"
    await message.answer(t(lang, "paysupport", contact=contact))
    await state.set_state(UserStates.support)
    await message.answer(t(lang, "support_ask"), reply_markup=cancel_menu(lang))


@router.callback_query(F.data == "u:account")
async def account(query: CallbackQuery, db: Database, lang: str = "uz"):
    await query.answer()
    await send_account(query.message, query.from_user.id, db, lang)


async def send_account(message: Message, user_id: int, db: Database, lang: str):
    p = await db.user_profile(user_id) or {}
    premium = t(lang, "premium_none")
    if p.get("premium_until"):
        until = datetime.fromisoformat(p["premium_until"].replace("Z", "+00:00"))
        if until > datetime.now(until.tzinfo):
            premium = t(lang, "premium_until", date=until.strftime("%d.%m.%Y"))
    await message.answer(t(lang, "account", id=user_id, credits=p.get("credits", 0), premium=premium,
                                 generations=p.get("succeeded", 0), invited=p.get("invited", 0),
                                 discount=p.get("discount_percent", 0)), reply_markup=account_menu(lang))


@router.callback_query(F.data == "u:language")
async def language(query: CallbackQuery, lang: str = "uz"):
    await query.answer()
    await query.message.answer(t(lang, "language_choose"), reply_markup=language_menu())


@router.callback_query(F.data.in_({"lang:uz", "lang:ru", "lang:en"}))
async def set_language(query: CallbackQuery, db: Database, store: RedisStore):
    code = query.data.split(":", 1)[1]
    await db.set_language(query.from_user.id, code)
    await invalidate_profile(store, query.from_user.id)
    await query.answer(t(code, "language_set"))
    await query.message.answer(t(code, "menu"), reply_markup=main_menu(code))


@router.callback_query(F.data == "u:history")
async def history(query: CallbackQuery, db: Database, lang: str = "uz"):
    await query.answer()
    rows = await db.user_generations(query.from_user.id, 10)
    if not rows:
        await query.message.answer(t(lang, "history_empty"), reply_markup=back_menu(lang))
        return
    lines = [t(lang, "history_title")]
    for i, r in enumerate(rows, 1):
        when = r["created_at"][:16].replace("T", " ")
        lines.append(f"{i}. {KIND_ICONS.get(r['kind'], '🖼')} {STATUS_ICONS.get(r['status'], '')} {when} · {r['cost']} 💎")
    await query.message.answer("\n".join(lines), reply_markup=history_menu(lang, rows))


@router.callback_query(F.data.startswith("hist:"))
async def history_item(query: CallbackQuery, db: Database, lang: str = "uz"):
    try:
        file_id = await db.get_generation_result(query.from_user.id, query.data.split(":", 1)[1])
    except ValueError:
        file_id = None
    await query.answer()
    if file_id:
        await query.message.answer_document(file_id, caption=t(lang, "result_caption"))


@router.callback_query(F.data == "u:payments")
async def payments(query: CallbackQuery, db: Database, lang: str = "uz"):
    await query.answer()
    rows = await db.user_payments(query.from_user.id, 10)
    if not rows:
        await query.message.answer(t(lang, "payments_empty"), reply_markup=back_menu(lang))
        return
    lines = [t(lang, "payments_title")]
    for r in rows:
        mark = "↩️" if r["status"] == "refunded" else "✅"
        lines.append(f"{mark} {r['created_at'][:16].replace('T', ' ')} · {r['stars']} ⭐ → {r['credits']} 💎")
    await query.message.answer("\n".join(lines), reply_markup=back_menu(lang))


@router.callback_query(F.data == "u:referral")
async def referral(query: CallbackQuery, db: Database, bot: Bot, settings: dict, lang: str = "uz"):
    await query.answer()
    await send_referral(query.message, query.from_user.id, db, bot, settings, lang)


async def send_referral(message: Message, user_id: int, db: Database, bot: Bot, settings: dict, lang: str):
    p = await db.user_profile(user_id) or {}
    link = f"https://t.me/{await bot_username(bot)}?start=ref_{user_id}"
    await message.answer(t(lang, "referral", bonus=settings.get("referral_bonus", 0),
                                 new_bonus=settings.get("referral_new_bonus", 0), link=link,
                                 invited=p.get("invited", 0), rewarded=p.get("invited_rewarded", 0)),
                               reply_markup=referral_menu(lang, link))


@router.callback_query(F.data == "u:promo")
async def promo_start(query: CallbackQuery, state: FSMContext, lang: str = "uz"):
    await query.answer()
    await state.set_state(UserStates.promo)
    await query.message.answer(t(lang, "promo_ask"), reply_markup=cancel_menu(lang))


@router.message(UserStates.promo, F.text)
async def promo_redeem(message: Message, state: FSMContext, db: Database, store: RedisStore, lang: str = "uz"):
    code = message.text.strip().upper()
    if not await store.allow_request(message.from_user.id, 3):
        await message.answer(t(lang, "slow_down"))
        return
    await state.clear()
    result = await db.redeem_promo(message.from_user.id, code) if 3 <= len(code) <= 32 else {"status": "invalid"}
    status = result.get("status")
    if status == "ok":
        await invalidate_profile(store, message.from_user.id)
        key = "promo_ok_credits" if result["kind"] == "credits" else "promo_ok_discount"
        await message.answer(t(lang, key, value=result["value"]), reply_markup=main_menu(lang))
    else:
        key = {"used": "promo_used", "exhausted": "promo_exhausted"}.get(status, "promo_invalid")
        await message.answer(t(lang, key), reply_markup=back_menu(lang))


@router.callback_query(F.data == "u:support")
async def support_start(query: CallbackQuery, state: FSMContext, lang: str = "uz"):
    await query.answer()
    await state.set_state(UserStates.support)
    await query.message.answer(t(lang, "support_ask"), reply_markup=cancel_menu(lang))


@router.message(UserStates.support)
async def support_message(message: Message, state: FSMContext, bot: Bot, store: RedisStore, lang: str = "uz"):
    if not await store.allow_request(message.from_user.id, 20):
        await message.answer(t(lang, "slow_down"))
        return
    await state.clear()
    from app.config import log_chat_id
    user = message.from_user
    header = (f"💬 <b>Murojaat</b> · <code>{user.id}</code> · {html.escape(user.full_name)}"
              f"{' @' + user.username if user.username else ''}\nJavob: <code>/reply {user.id} matn</code>")
    targets = sorted(admin_ids()) or ([log_chat_id()] if log_chat_id() else [])
    for chat_id in targets[:5]:
        try:
            await bot.send_message(chat_id, header)
            await message.copy_to(chat_id)
        except Exception:
            logger.warning("Support message not delivered to %s", chat_id)
    await message.answer(t(lang, "support_sent"), reply_markup=main_menu(lang))


@router.callback_query(F.data == "sub:check")
async def check_subscription(query: CallbackQuery, bot: Bot, store: RedisStore, bundle: dict, lang: str = "uz"):
    await store.delete(f"sub:{query.from_user.id}")
    if await missing_channels(bot, store, query.from_user.id, required_channels(bundle)):
        await query.answer(t(lang, "not_subscribed"), show_alert=True)
        return
    await query.answer("✅")
    await query.message.answer(t(lang, "menu"), reply_markup=main_menu(lang))


@router.my_chat_member(F.chat.type == "private")
async def chat_member(event: ChatMemberUpdated, db: Database, store: RedisStore):
    status = event.new_chat_member.status
    status = status.value if hasattr(status, "value") else str(status)
    await db.set_bot_blocked([event.from_user.id], status == "kicked")
    await invalidate_profile(store, event.from_user.id)

