import os
import httpx
from app.database import Database
from app.redis_store import RedisStore
from secrets import compare_digest
from fastapi import FastAPI, Request, HTTPException
from aiogram import Bot, Dispatcher, Router, F
from aiogram.filters import CommandStart, Command
from app.config import is_admin
from aiogram.types import Message, Update, CallbackQuery
from app.menu import main_menu
from functools import lru_cache

from app.worker import router as worker_router

app = FastAPI()
app.include_router(worker_router)
router = Router()

@router.message(CommandStart(), F.chat.type == "private")
async def start(message: Message):
    if not message.from_user:
        return
    try:
        async with httpx.AsyncClient() as client:
            await Database(client).register_user(message.from_user.id)
    except (httpx.HTTPError, KeyError, ValueError):
        await message.answer("Xizmat vaqtincha mavjud emas. Qayta urinib ko‘ring.")
        return
    await message.answer("AI Foto Studio — xush kelibsiz! Kerakli xizmatni tanlang.", reply_markup=main_menu())

@router.message(Command("admin"))
async def admin(message: Message):
    if message.chat.type != "private" or not message.from_user or not is_admin(message.from_user.id):
        await message.answer("Ruxsat yo‘q.")
        return
    await message.answer("Admin panel — kirish tasdiqlandi. Boshqaruv modullari hali ishlab chiqilmoqda.")

@router.callback_query(F.data == "studio:account")
async def account(query: CallbackQuery):
    if not isinstance(query.message, Message) or query.message.chat.type != "private":
        await query.answer("Botni shaxsiy chatda oching.", show_alert=True)
        return
    await query.answer()
    try:
        async with httpx.AsyncClient() as client:
            db = Database(client)
            await db.register_user(query.from_user.id)
            credits = await db.get_credits(query.from_user.id)
        await query.message.answer(f"Shaxsiy kabinet\nID: {query.from_user.id}\nBalans: {credits or 0} kredit")
    except (httpx.HTTPError, KeyError, ValueError):
        await query.message.answer("Balansni olishda xatolik. Qayta urinib ko‘ring.")

@router.callback_query(F.data.startswith("studio:"))
async def studio_menu(query: CallbackQuery):
    await query.answer("Bu xizmat hali ishga tushirilmagan.", show_alert=True)

@router.message(F.photo, F.chat.type == "private")
async def photo(message: Message):
    if not message.from_user:
        return
    try:
        async with httpx.AsyncClient() as client:
            allowed = await RedisStore(client).allow_request(message.from_user.id)
    except (httpx.HTTPError, KeyError, ValueError, RuntimeError):
        await message.answer("Xizmat vaqtincha mavjud emas. Keyinroq urinib ko‘ring.")
        return
    if not allowed:
        await message.answer("Iltimos, so‘rovlar orasida 3 soniya kuting.")
        return
    await message.answer("Surat qabul qilindi. AI generatsiya moduli hali ulanmagan.")

@lru_cache
def dispatcher():
    dp = Dispatcher()
    dp.include_router(router)
    return dp

@app.get("/")
async def health():
    return {"status": "ok"}

@app.post("/api/telegram")
async def webhook(request: Request):
    secret = os.environ.get("TELEGRAM_WEBHOOK_SECRET", "")
    if not secret or not compare_digest(request.headers.get("X-Telegram-Bot-Api-Secret-Token", ""), secret):
        raise HTTPException(403)
    async with Bot(os.environ["BOT_TOKEN"]).context() as bot:
        update = Update.model_validate(await request.json(), context={"bot": bot})
        await dispatcher().feed_update(bot, update)
    return {"ok": True}
