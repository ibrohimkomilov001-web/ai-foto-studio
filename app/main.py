import os
from secrets import compare_digest
from fastapi import FastAPI, Request, HTTPException
from aiogram import Bot, Dispatcher, Router, F
from aiogram.filters import CommandStart, Command
from app.config import is_admin
from aiogram.types import Message, Update, CallbackQuery
from app.menu import main_menu
from functools import lru_cache

app = FastAPI()
router = Router()

@router.message(CommandStart())
async def start(message: Message):
    await message.answer("AI Foto Studio — xush kelibsiz! Kerakli xizmatni tanlang.", reply_markup=main_menu())

@router.message(Command("admin"))
async def admin(message: Message):
    if message.chat.type != "private" or not message.from_user or not is_admin(message.from_user.id):
        await message.answer("Ruxsat yo‘q.")
        return
    await message.answer("Admin panel — kirish tasdiqlandi. Boshqaruv modullari hali ishlab chiqilmoqda.")

@router.callback_query(F.data.startswith("studio:"))
async def studio_menu(query: CallbackQuery):
    await query.answer("Bu xizmat hali ishga tushirilmagan.", show_alert=True)

@router.message(F.photo)
async def photo(message: Message):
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
