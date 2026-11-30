import os
import httpx
from app.database import Database
from app.redis_store import RedisStore
from app.queue import JobPublisher
from uuid import UUID
from secrets import compare_digest
from fastapi import FastAPI, Request, HTTPException
from aiogram import Bot, Dispatcher, Router, F
from aiogram.filters import CommandStart, Command
from app.config import is_admin
from aiogram.types import Message, Update, CallbackQuery
from app.menu import main_menu, admin_menu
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
    await message.answer("AI Foto Studio — Admin panel\n\n/stats — statistika\n/limit [MIQDOR] — kunlik limit\n/balance ID — foydalanuvchi balansi\n/credits ID MIQDOR — kredit qo‘shish yoki ayirish\n/recover — 30 daqiqadan oshgan navbatdagi vazifalarni bekor qilish va kreditlarni qaytarish.", reply_markup=admin_menu())

@router.message(Command("limit"))
async def admin_limit(message: Message):
    if message.chat.type != "private" or not message.from_user or not is_admin(message.from_user.id):
        await message.answer("Ruxsat yo‘q.")
        return
    try:
        args = (message.text or "").split()
        if len(args) > 2:
            raise ValueError("Invalid command")
        limit = int(args[1]) if len(args) == 2 else None
        if limit is not None and not 0 <= limit <= 10000:
            raise ValueError("Invalid limit")
    except ValueError:
        await message.answer("Foydalanish: /limit yoki /limit 100 (0–10000).")
        return
    try:
        async with httpx.AsyncClient() as client:
            db = Database(client)
            if limit is not None:
                await db.set_daily_limit(limit)
            current = await db.daily_limit()
        await message.answer(f"Kunlik generatsiya limiti: {current}. 0 — generatsiya bloklangan.")
    except (httpx.HTTPError, KeyError, ValueError, RuntimeError):
        await message.answer("Limit holatini tekshirib bo‘lmadi.")

@router.message(Command("stats"))
async def stats(message: Message):
    if message.chat.type != "private" or not message.from_user or not is_admin(message.from_user.id):
        await message.answer("Ruxsat yo‘q.")
        return
    try:
        async with httpx.AsyncClient() as client:
            s = await Database(client).statistics()
        await message.answer(
            f"AI Foto Studio — statistika\n"
            f"Foydalanuvchilar: {s['users']}\n"
            f"Navbatda: {s['queued']}\n"
            f"Jarayonda: {s['running']}\n"
            f"Yakunlangan: {s['succeeded']}\n"
            f"Xatolik: {s['failed']}\n"
            f"To‘lovlar: {s['payments']}\n"
            f"Referallar: {s['referrals']}")
    except (httpx.HTTPError, KeyError, ValueError, RuntimeError):
        await message.answer("Statistikani olishda xatolik.")

@router.message(Command("balance"))
async def admin_balance(message: Message):
    if message.chat.type != "private" or not message.from_user or not is_admin(message.from_user.id):
        await message.answer("Ruxsat yo‘q.")
        return
    try:
        args = (message.text or "").split()
        if len(args) != 2 or not 0 < int(args[1]) < 2**63:
            raise ValueError("Invalid ID")
        user_id = int(args[1])
    except ValueError:
        await message.answer("Foydalanish: /balance TELEGRAM_ID")
        return
    try:
        async with httpx.AsyncClient() as client:
            balance = await Database(client).get_credits(user_id)
        await message.answer("Foydalanuvchi topilmadi." if balance is None else f"ID: {user_id}\nBalans: {balance} kredit")
    except (httpx.HTTPError, KeyError, ValueError, RuntimeError):
        await message.answer("Balansni olishda xatolik.")

@router.message(Command("credits"))
async def admin_credits(message: Message, event_update: Update | None = None):
    if message.chat.type != "private" or not message.from_user or not is_admin(message.from_user.id):
        await message.answer("Ruxsat yo‘q.")
        return
    try:
        args = (message.text or "").split()
        if len(args) != 3 or event_update is None:
            raise ValueError("Invalid command")
        user_id, amount = int(args[1]), int(args[2])
        if not 0 < user_id < 2**63 or not 0 < abs(amount) <= 10000:
            raise ValueError("Invalid adjustment")
    except ValueError:
        await message.answer("Foydalanish: /credits ID 10 yoki /credits ID -10")
        return
    try:
        async with httpx.AsyncClient() as client:
            balance = await Database(client).adjust_credits(message.from_user.id, event_update.update_id, user_id, amount)
        await message.answer("Foydalanuvchi topilmadi yoki balans yetarli emas." if balance is None else f"ID: {user_id}\nJoriy balans: {balance} kredit")
    except (httpx.HTTPError, KeyError, ValueError, RuntimeError):
        await message.answer("Operatsiya holati noaniq. Takrorlashdan oldin /balance orqali tekshiring.")

@router.message(Command("recover"))
async def recover(message: Message):
    if message.chat.type != "private" or not message.from_user or not is_admin(message.from_user.id):
        await message.answer("Ruxsat yo‘q.")
        return
    try:
        async with httpx.AsyncClient() as client:
            count = await Database(client).expire_queued_jobs()
        await message.answer(f"Tiklangan vazifalar: {count}")
    except (httpx.HTTPError, KeyError, ValueError, RuntimeError):
        await message.answer("Tiklashda xatolik. Qayta urinib ko‘ring.")

@router.callback_query(F.data.startswith("admin:"))
async def admin_action(query: CallbackQuery):
    if not isinstance(query.message, Message) or query.message.chat.type != "private" or not is_admin(query.from_user.id):
        await query.answer("Ruxsat yo‘q.", show_alert=True)
        return
    await query.answer()
    action = query.data
    try:
        if action == "admin:balance":
            text = "Balansni ko‘rish: /balance TELEGRAM_ID"
        elif action == "admin:credits":
            text = "Kredit qo‘shish: /credits ID 10\nKredit ayirish: /credits ID -10"
        elif action == "admin:recover":
            text = "30 daqiqadan oshgan navbatdagi vazifalarni bekor qilish uchun /recover buyrug‘ini yuboring."
        elif action == "admin:limit":
            async with httpx.AsyncClient() as client:
                limit = await Database(client).daily_limit()
            text = f"Kunlik limit: {limit}\nO‘zgartirish: /limit MIQDOR"
        elif action == "admin:stats":
            async with httpx.AsyncClient() as client:
                s = await Database(client).statistics()
            text = (f"Foydalanuvchilar: {s['users']}\nNavbatda: {s['queued']}\n"
                    f"Jarayonda: {s['running']}\nYakunlangan: {s['succeeded']}\n"
                    f"Xatoliklar: {s['failed']}\nTo‘lovlar: {s['payments']}\nReferallar: {s['referrals']}")
        else:
            return
        await query.message.answer(text, reply_markup=admin_menu())
    except (httpx.HTTPError, KeyError, ValueError, RuntimeError):
        await query.message.answer("Ma’lumot olishda xatolik.")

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
async def photo(message: Message, event_update: Update | None = None):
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
    if os.getenv("GENERATION_ENABLED", "false").lower() != "true":
        await message.answer("AI generatsiyasi vaqtincha yopiq. Kredit yechilmadi.")
        return
    prompt = (message.caption or "").strip()
    if not prompt or len(prompt) > 2000:
        await message.answer("Rasmga izoh sifatida tahrirlash topshirig‘ini yozing (1–2000 belgi).")
        return
    if event_update is None or not message.photo:
        await message.answer("So‘rovni qayta yuboring.")
        return
    source = message.photo[-1]
    if source.file_size is None or not 0 < source.file_size <= 4_000_000:
        await message.answer("Rasm hajmi 4 MB dan oshmasligi kerak.")
        return
    try:
        async with httpx.AsyncClient() as client:
            db = Database(client)
            publisher = JobPublisher(client)
            await db.register_user(message.from_user.id)
            job_id = await db.reserve_image_job(message.from_user.id, event_update.update_id,
                os.getenv("AI_IMAGE_MODEL", "google/gemini-2.5-flash-image"), source.file_id, prompt)
            if job_id is None:
                await message.answer("Kredit yetarli emas.")
                return
            job = await db.get_image_job(job_id)
            if not job or job["telegram_id"] != message.from_user.id or job["status"] != "queued":
                await message.answer("Bu so‘rov avval qabul qilingan.")
                return
            # A publish timeout may mean delivery succeeded; do not refund blindly.
            await publisher.publish(UUID(job_id))
    except (httpx.HTTPError, KeyError, ValueError, RuntimeError):
        await message.answer("So‘rov holatini tasdiqlab bo‘lmadi. Kredit band qilingan bo‘lishi mumkin; administratorga murojaat qiling.")
        return
    await message.answer("Rasmingiz navbatga qo‘shildi. Tayyor natija shu chatga yuboriladi.")

@lru_cache
def dispatcher():
    dp = Dispatcher()
    dp.include_router(router)
    return dp

@app.get("/")
async def health():
    if os.getenv("BOOTSTRAP_TELEGRAM", "false") == "true":
        # Temporary deployment-controlled activation; no caller-supplied URL or credentials.
        import re
        from aiogram.exceptions import TelegramAPIError
        secret = os.getenv("TELEGRAM_WEBHOOK_SECRET", "")
        target = "https://ai-foto-studio.vercel.app/api/telegram"
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,256}", secret):
            return {"status": "ok", "telegram": "invalid_webhook_secret"}
        try:
            async with Bot(os.environ["BOT_TOKEN"]).context() as bot:
                info = await bot.get_webhook_info()
                if info.url != target or os.getenv("BOOTSTRAP_FORCE", "false") == "true":
                    await bot.set_webhook(url=target, secret_token=secret,
                        allowed_updates=["message", "callback_query"], drop_pending_updates=False)
                info = await bot.get_webhook_info()
                return {"status": "ok", "telegram": "registered" if info.url == target else "not_registered"}
        except (TelegramAPIError, KeyError, ValueError):
            return {"status": "ok", "telegram": "activation_failed"}
    return {"status": "ok"}

@app.get("/api/maintenance/expire")
async def expire(request: Request):
    secret = os.getenv("CRON_SECRET", "")
    if not secret or not compare_digest(request.headers.get("Authorization", ""), "Bearer " + secret):
        raise HTTPException(403)
    async with httpx.AsyncClient() as client:
        count = await Database(client).expire_queued_jobs()
    return {"expired": count}

@app.post("/api/telegram")
async def webhook(request: Request):
    secret = os.environ.get("TELEGRAM_WEBHOOK_SECRET", "")
    if not secret or not compare_digest(request.headers.get("X-Telegram-Bot-Api-Secret-Token", ""), secret):
        raise HTTPException(403)
    async with Bot(os.environ["BOT_TOKEN"]).context() as bot:
        update = Update.model_validate(await request.json(), context={"bot": bot})
        await dispatcher().feed_update(bot, update)
    return {"ok": True}
