import logging
from uuid import UUID
import httpx
from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message, Update
from app.config import generation_enabled
from app.database import Database
from app.gateway import MAX_SOURCE
from app.i18n import t
from app.keyboards import (back_menu, backgrounds_menu, cancel_menu, packages_menu, styles_menu,
                           templates_menu)
from app.prompts import BACKGROUNDS, KINDS, STYLES, TEMPLATES, build_prompt
from app.queue import JobPublisher, qstash_configured
from app.redis_store import RedisStore
from app.runtime import active_model, invalidate_profile

logger = logging.getLogger("ai_foto_studio")
router = Router(name="generation")
router.message.filter(F.chat.type == "private")
router.callback_query.filter(F.message.chat.type == "private")
IMAGE_MIMES = {"image/jpeg", "image/png", "image/webp"}


class Gen(StatesGroup):
    prompt = State()
    photo = State()
    text = State()


def cost_of(settings: dict, kind: str) -> int:
    return int(settings.get("cost_" + kind, 1))


def extract_image(message: Message) -> str | None:
    """Return a Telegram file_id for a photo or an image document within the size limit."""
    if message.photo:
        photo = message.photo[-1]
        return photo.file_id if photo.file_size and 0 < photo.file_size <= MAX_SOURCE else None
    doc = message.document
    if doc and doc.mime_type in IMAGE_MIMES and doc.file_size and 0 < doc.file_size <= MAX_SOURCE:
        return doc.file_id
    return None


def valid_text(text: str | None) -> bool:
    return text is not None and 3 <= len(text.strip()) <= 1500


@router.callback_query(F.data.startswith("gen:"))
async def choose_kind(query: CallbackQuery, state: FSMContext, settings: dict, lang: str = "uz"):
    await query.answer()
    await start_kind(query.message, state, settings, lang, query.data.split(":", 1)[1])


async def start_kind(message: Message, state: FSMContext, settings: dict, lang: str, kind: str):
    if kind not in KINDS:
        return
    await state.clear()
    cost = cost_of(settings, kind)
    if kind == "generate":
        await state.set_state(Gen.prompt)
        await message.answer(t(lang, "ask_prompt", cost=cost), reply_markup=cancel_menu(lang))
    elif kind == "photoshoot":
        await message.answer(t(lang, "choose_style"), reply_markup=styles_menu(lang))
    elif kind == "template":
        await message.answer(t(lang, "choose_template"), reply_markup=templates_menu(lang))
    else:
        await state.set_state(Gen.photo)
        await state.update_data(kind=kind)
        key = "ask_photo_caption" if kind == "edit" else "ask_photo"
        await message.answer(t(lang, key, cost=cost), reply_markup=cancel_menu(lang))


@router.callback_query(F.data.startswith("style:") | F.data.startswith("tpl:"))
async def choose_option(query: CallbackQuery, state: FSMContext, settings: dict, lang: str = "uz"):
    prefix, option = query.data.split(":", 1)
    kind, options = ("photoshoot", STYLES) if prefix == "style" else ("template", TEMPLATES)
    await query.answer()
    if option not in options:
        return
    await state.set_state(Gen.photo)
    await state.update_data(kind=kind, option=option)
    await query.message.answer(t(lang, "ask_photo", cost=cost_of(settings, kind)), reply_markup=cancel_menu(lang))


@router.message(Gen.prompt)
async def got_prompt(message: Message, state: FSMContext, **data):
    lang = data.get("lang", "uz")
    if not valid_text(message.text):
        await message.answer(t(lang, "bad_prompt"), reply_markup=cancel_menu(lang))
        return
    await submit(message, state, "generate", None, message.text, None, **data)


@router.message(Gen.photo)
async def got_photo(message: Message, state: FSMContext, **data):
    lang = data.get("lang", "uz")
    file_id = extract_image(message)
    if not file_id:
        await message.answer(t(lang, "bad_photo"), reply_markup=cancel_menu(lang))
        return
    info = await state.get_data()
    kind, option, caption = info.get("kind", "edit"), info.get("option"), message.caption
    if kind == "edit" and not valid_text(caption):
        await state.set_state(Gen.text)
        await state.update_data(file_id=file_id)
        await message.answer(t(lang, "ask_edit_text"), reply_markup=cancel_menu(lang))
        return
    if kind == "background" and not valid_text(caption):
        await state.set_state(Gen.text)
        await state.update_data(file_id=file_id)
        await message.answer(t(lang, "ask_background_text"), reply_markup=backgrounds_menu(lang))
        return
    text = caption if kind in {"edit", "background"} else ""
    await submit(message, state, kind, file_id, text, option, **data)


@router.message(Gen.text)
async def got_text(message: Message, state: FSMContext, **data):
    lang = data.get("lang", "uz")
    info = await state.get_data()
    if not info.get("file_id") or not valid_text(message.text):
        await message.answer(t(lang, "bad_prompt"), reply_markup=cancel_menu(lang))
        return
    await submit(message, state, info.get("kind", "edit"), info["file_id"], message.text, None, **data)


@router.callback_query(Gen.text, F.data.startswith("bg:"))
async def got_background(query: CallbackQuery, state: FSMContext, **data):
    option = query.data.split(":", 1)[1]
    info = await state.get_data()
    await query.answer()
    if option not in BACKGROUNDS or not info.get("file_id"):
        return
    await submit(query.message, state, "background", info["file_id"], "", option,
                 user_id=query.from_user.id, **data)


@router.message(F.photo | F.document)
async def photo_without_state(message: Message, state: FSMContext, **data):
    """Shortcut: a photo with a caption is an edit request; without a caption we ask what to change."""
    lang = data.get("lang", "uz")
    file_id = extract_image(message)
    if not file_id:
        await message.answer(t(lang, "bad_photo"))
        return
    if valid_text(message.caption):
        await submit(message, state, "edit", file_id, message.caption, None, **data)
        return
    await state.set_state(Gen.text)
    await state.update_data(kind="edit", file_id=file_id)
    await message.answer(t(lang, "ask_edit_text"), reply_markup=cancel_menu(lang))


async def submit(message: Message, state: FSMContext, kind: str, file_id: str | None, text: str | None,
                 option: str | None, *, db: Database, store: RedisStore, http: httpx.AsyncClient, bundle: dict,
                 event_update: Update, lang: str = "uz", user_id: int | None = None, bot=None,
                 ai_token: str | None = None, **_):
    uid = user_id or message.from_user.id
    if not await store.allow_request(uid, 3):
        await message.answer(t(lang, "slow_down"))
        return
    if not generation_enabled():
        await state.clear()
        await message.answer(t(lang, "gen_disabled"), reply_markup=back_menu(lang))
        return
    prompt = build_prompt(kind, text or "", option)
    result = await db.reserve_job(uid, event_update.update_id, active_model(bundle), kind, file_id, prompt)
    status = result.get("status")
    if status in {"ok", "duplicate"}:
        await state.clear()
    if status == "ok":
        await invalidate_profile(store, uid)
        if not qstash_configured():
            # No queue configured: generate inside this webhook request (Telegram dedupe protects retries).
            from app.worker import run_job
            await message.answer(t(lang, "queued", credits=result.get("credits", 0)))
            await run_job(db, bot or message.bot, http, UUID(result["job_id"]), ai_token)
            return
        try:
            await JobPublisher(http).publish(UUID(result["job_id"]))
        except Exception:
            # A publish timeout may mean delivery succeeded; expire_queued_jobs refunds stuck jobs.
            logger.exception("Job publish failed")
            await message.answer(t(lang, "uncertain"), reply_markup=back_menu(lang))
            return
        await message.answer(t(lang, "queued", credits=result.get("credits", 0)))
    elif status == "no_credits":
        from app.payments import effective_discount
        packages = await db.packages()
        discount = effective_discount(await db.user_discount(uid), bundle["settings"].get("global_discount"))
        await message.answer(t(lang, "no_credits", cost=result.get("cost", 0), credits=result.get("credits", 0)),
                             reply_markup=packages_menu(lang, packages, discount))
    else:
        key = {"busy": "busy", "user_limit": "user_limit", "daily_limit": "daily_limit", "disabled": "gen_disabled",
               "duplicate": "duplicate", "banned": "banned"}.get(status, "error")
        await message.answer(t(lang, key, limit=result.get("limit", 0)) if key == "user_limit" else t(lang, key),
                             reply_markup=back_menu(lang))
