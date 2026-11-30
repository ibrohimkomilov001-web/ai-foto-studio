import os
from secrets import compare_digest
from fastapi import FastAPI, Request, HTTPException
from aiogram import Bot, Dispatcher, Router, F
from aiogram.filters import CommandStart
from aiogram.types import Message, Update
from functools import lru_cache

app = FastAPI()
router = Router()

@router.message(CommandStart())
async def start(message: Message):
    await message.answer("AI Foto Studio — xush kelibsiz! Surat yuboring.")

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
