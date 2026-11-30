import logging
import os
from functools import lru_cache
from secrets import compare_digest
import httpx
from aiogram import Dispatcher
from aiogram.types import ErrorEvent, Update
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse
from app import legal
from app.database import Database
from app.fsm_storage import UpstashStorage
from app.handlers import admin, fallback, generation, payments, user
from app.middlewares import ContextMiddleware
from app.monitoring import report_error
from app.redis_store import RedisStore, current_client
from app.worker import make_bot, router as worker_router

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("ai_foto_studio")

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
app.include_router(worker_router)
ALLOWED_UPDATES = ["message", "callback_query", "pre_checkout_query", "my_chat_member"]


async def on_error(event: ErrorEvent, bot, store: RedisStore | None = None):
    update = event.update
    await report_error(bot, store, f"update {update.update_id}", event.exception)
    message = update.message
    if message is not None and message.successful_payment is not None:
        raise event.exception  # 500 -> Telegram redelivers; crediting is idempotent
    try:
        if update.callback_query:
            await update.callback_query.answer("⚠️", show_alert=False)
    except Exception:
        pass
    return True


@lru_cache
def dispatcher() -> Dispatcher:
    dp = Dispatcher(storage=UpstashStorage())
    dp.update.outer_middleware(ContextMiddleware())
    dp.include_routers(admin.router, payments.router, user.router, generation.router, fallback.router)
    dp.errors.register(on_error)
    return dp


@app.get("/")
async def health():
    return {"status": "ok"}


@app.get("/privacy", response_class=HTMLResponse)
async def privacy_page():
    return legal.render(legal.PRIVACY)


@app.get("/terms", response_class=HTMLResponse)
async def terms_page():
    return legal.render(legal.TERMS)


def require_cron(request: Request) -> None:
    secret = os.getenv("CRON_SECRET", "")
    if not secret or not compare_digest(request.headers.get("Authorization", ""), "Bearer " + secret):
        raise HTTPException(403)


@app.get("/api/maintenance/expire")
async def expire(request: Request):
    require_cron(request)
    async with httpx.AsyncClient() as client:
        count = await Database(client).expire_queued_jobs()
    return {"expired": count}


@app.get("/api/maintenance/daily")
async def daily(request: Request):
    require_cron(request)
    async with httpx.AsyncClient() as client:
        db = Database(client)
        expired = await db.expire_queued_jobs()
        cleaned = await db.cleanup_old_data()
    return {"expired": expired, "cleanup": cleaned}


@app.post("/api/telegram")
async def webhook(request: Request):
    secret = os.environ.get("TELEGRAM_WEBHOOK_SECRET", "")
    if not secret or not compare_digest(request.headers.get("X-Telegram-Bot-Api-Secret-Token", ""), secret):
        raise HTTPException(403)
    payload = await request.json()
    async with httpx.AsyncClient() as client:
        token = current_client.set(client)
        try:
            store = RedisStore(client)
            update_id = int(payload.get("update_id", 0))
            # Telegram redelivers on timeouts: drop duplicates while one copy is processing or done.
            if update_id and not await store.once(f"upd:{update_id}", 3600):
                return {"ok": True}
            async with make_bot().context() as bot:
                update = Update.model_validate(payload, context={"bot": bot})
                try:
                    await dispatcher().feed_update(bot, update, db=Database(client), store=store, http=client)
                except Exception:
                    await store.delete(f"upd:{update_id}")
                    raise
        finally:
            current_client.reset(token)
    return {"ok": True}
