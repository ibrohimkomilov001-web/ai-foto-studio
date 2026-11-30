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
from app.handlers import admin, fallback, generation, menu, payments, user
from app.middlewares import ContextMiddleware
from app.monitoring import report_error
from app.redis_store import RedisStore, current_client, make_store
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
    dp.include_routers(menu.router, admin.router, payments.router, user.router, generation.router, fallback.router)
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
    header = request.headers.get("Authorization", "")
    secrets = [s for s in (os.getenv("CRON_SECRET", ""), os.getenv("SETUP_SECRET", "")) if len(s) >= 16]
    if not any(compare_digest(header, "Bearer " + s) for s in secrets):
        raise HTTPException(403)


REQUIRED_ENV = ["BOT_TOKEN", "TELEGRAM_WEBHOOK_SECRET", "ADMIN_IDS", "SUPABASE_URL", "SUPABASE_SECRET_KEY", "APP_BASE_URL"]
GENERATION_ENV = ["QSTASH_TOKEN", "QSTASH_CURRENT_SIGNING_KEY", "QSTASH_NEXT_SIGNING_KEY"]
COMMANDS = {
    "uz": [("start", "Asosiy menyu"), ("help", "Yordam"), ("paysupport", "To‘lov yordami"),
           ("privacy", "Maxfiylik siyosati"), ("terms", "Foydalanish shartlari")],
    "ru": [("start", "Главное меню"), ("help", "Помощь"), ("paysupport", "Помощь с оплатой"),
           ("privacy", "Конфиденциальность"), ("terms", "Условия")],
    "en": [("start", "Main menu"), ("help", "Help"), ("paysupport", "Payment support"),
           ("privacy", "Privacy policy"), ("terms", "Terms of use")],
}


async def configure_telegram() -> dict:
    """Idempotently register the webhook, bot commands and the QStash recovery schedule."""
    import re
    from aiogram.types import BotCommand
    from app.redis_store import redis_configured
    result: dict = {"missing_env": [k for k in REQUIRED_ENV if not os.getenv(k)],
                    "store": "upstash_redis" if redis_configured() else "supabase",
                    "ai_auth": "api_key" if os.getenv("AI_GATEWAY_API_KEY") else "vercel_oidc",
                    "missing_generation_env": [k for k in GENERATION_ENV if not os.getenv(k)],
                    "generation_enabled_env": os.getenv("GENERATION_ENABLED", "false")}
    secret = os.getenv("TELEGRAM_WEBHOOK_SECRET", "")
    if not os.getenv("BOT_TOKEN") or not re.fullmatch(r"[A-Za-z0-9_-]{1,256}", secret):
        result["telegram"] = "not_configured"
        return result
    target = os.getenv("APP_BASE_URL", "https://ai-foto-studio.vercel.app").rstrip("/") + "/api/telegram"
    async with make_bot().context() as bot:
        info = await bot.get_webhook_info()
        if info.url != target or set(info.allowed_updates or []) != set(ALLOWED_UPDATES):
            await bot.set_webhook(url=target, secret_token=secret, allowed_updates=ALLOWED_UPDATES,
                                  drop_pending_updates=False)
        for lang, items in COMMANDS.items():
            await bot.set_my_commands([BotCommand(command=c, description=d) for c, d in items],
                                      language_code=None if lang == "uz" else lang)
        info = await bot.get_webhook_info()
        me = await bot.me()
        result.update(telegram="ok" if info.url == target else "not_registered", bot=me.username,
                      allowed_updates=info.allowed_updates, pending_updates=info.pending_update_count,
                      last_error=info.last_error_message)
    if os.getenv("QSTASH_TOKEN") and len(os.getenv("CRON_SECRET", "")) >= 16:
        base = os.getenv("QSTASH_URL", "https://qstash-eu-central-1.upstash.io").rstrip("/")
        app_url = os.getenv("APP_BASE_URL", "").rstrip("/")
        try:
            async with httpx.AsyncClient() as client:
                response = await client.post(base + "/v2/schedules/" + app_url + "/api/maintenance/expire", headers={
                    "Authorization": "Bearer " + os.environ["QSTASH_TOKEN"], "Upstash-Cron": "*/10 * * * *",
                    "Upstash-Method": "GET", "Upstash-Schedule-Id": "ai-foto-studio-expire",
                    "Upstash-Forward-Authorization": "Bearer " + os.environ["CRON_SECRET"]}, timeout=10.0)
                result["recovery_schedule"] = "ok" if response.is_success else f"http_{response.status_code}"
        except httpx.HTTPError:
            result["recovery_schedule"] = "failed"
    return result


@app.post("/api/maintenance/setup")
async def setup(request: Request):
    require_cron(request)
    result = await configure_telegram()
    result["ai_oidc_header"] = bool(request.headers.get("x-vercel-oidc-token"))
    key = os.getenv("SUPABASE_SECRET_KEY", "").strip()
    result["supabase_key_kind"] = ("legacy_jwt" if key.startswith("eyJ") else "secret" if key.startswith("sb_secret_")
                                   else "publishable" if key.startswith("sb_publishable_") else "unknown")
    try:
        async with httpx.AsyncClient() as client:
            settings = await Database(client).get_settings()
        result["database"] = "ok" if settings else "empty"
    except httpx.HTTPStatusError as exc:
        result["database"] = f"http_{exc.response.status_code}"
    except Exception as exc:
        result["database"] = "error: " + type(exc).__name__
    return result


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
    try:
        telegram = (await configure_telegram()).get("telegram")
    except Exception as exc:
        telegram = "error: " + type(exc).__name__
    return {"expired": expired, "cleanup": cleaned, "telegram": telegram}


@app.post("/api/telegram")
async def webhook(request: Request):
    secret = os.environ.get("TELEGRAM_WEBHOOK_SECRET", "")
    if not secret or not compare_digest(request.headers.get("X-Telegram-Bot-Api-Secret-Token", ""), secret):
        raise HTTPException(403)
    payload = await request.json()
    async with httpx.AsyncClient() as client:
        token = current_client.set(client)
        try:
            store = make_store(client)
            update_id = int(payload.get("update_id", 0))
            # Telegram redelivers on timeouts: drop duplicates while one copy is processing or done.
            if update_id and not await store.once(f"upd:{update_id}", 3600):
                return {"ok": True}
            async with make_bot().context() as bot:
                update = Update.model_validate(payload, context={"bot": bot})
                try:
                    await dispatcher().feed_update(bot, update, db=Database(client), store=store, http=client,
                                                   ai_token=request.headers.get("x-vercel-oidc-token"))
                except Exception:
                    await store.delete(f"upd:{update_id}")
                    raise
        finally:
            current_client.reset(token)
    return {"ok": True}
