import json
import os
import httpx
from typing import Awaitable, Callable
from uuid import UUID
from aiogram import Bot
from aiogram.client.default import DefaultBotProperties
from aiogram.types import InlineKeyboardMarkup
from fastapi import APIRouter, Request, HTTPException
from qstash import Receiver
from app.broadcast import BATCH_SIZE, send_batch
from app.config import allowed_models, default_model, generation_enabled
from app.database import Database
from app.delivery import generate_and_deliver
from app.gateway import GatewayProvider
from app.i18n import t
from app.keyboards import back_menu, result_menu
from app.monitoring import report_error
from app.queue import JobPublisher
from app.redis_store import RedisStore

router = APIRouter()


def make_bot() -> Bot:
    return Bot(os.environ["BOT_TOKEN"], default=DefaultBotProperties(parse_mode="HTML"))


def verify_signature(signature: str, body: bytes, path: str) -> dict:
    if not signature or len(body) > 4096:
        raise ValueError("Invalid job")
    receiver = Receiver(current_signing_key=os.environ["QSTASH_CURRENT_SIGNING_KEY"],
                        next_signing_key=os.environ["QSTASH_NEXT_SIGNING_KEY"])
    result = receiver.verify(signature=signature, body=body.decode("utf-8"),
                             url=os.environ["APP_BASE_URL"].rstrip("/") + path)
    if result is False:
        raise ValueError("Invalid signature")
    payload = json.loads(body)
    if not isinstance(payload, dict):
        raise ValueError("Invalid payload")
    return payload


def verify_job(signature: str, body: bytes) -> UUID:
    return UUID(verify_signature(signature, body, "/api/jobs/generate")["job_id"])


async def process_reserved_job(db: Database, job_id: UUID, perform: Callable[[], Awaitable[str | None]]) -> str:
    """Claim once, settle once. A failed settlement requires reconciliation (expire_queued_jobs)."""
    claim = await db.claim_job(str(job_id))
    if claim == "quota":
        if not await db.finish_generation(str(job_id), False):
            raise RuntimeError("Refund settlement failed")
        return "quota_refunded"
    if claim != "ok":
        return "already_claimed"
    try:
        file_id = await perform()
    except Exception as exc:
        if not await db.finish_generation(str(job_id), False):
            raise RuntimeError("Refund settlement failed") from None
        try:
            await db.set_job_result(str(job_id), error=type(exc).__name__)
        except Exception:
            pass
        return "failed_refunded"
    if not await db.finish_generation(str(job_id), True):
        raise RuntimeError("Success settlement failed")
    if file_id:
        try:
            await db.set_job_result(str(job_id), file_id=file_id)
        except Exception:
            pass
    return "succeeded"


async def execute_image_job(db: Database, bot: Bot, provider: GatewayProvider, job_id: UUID, user_id: int,
                            file_id: str | None, prompt: str, lang: str = "uz", kind: str = "edit") -> str:
    """Internal orchestration; caller must load trusted job data; claim enforces quota."""
    async def perform():
        return await generate_and_deliver(bot, provider, user_id, file_id, prompt,
                                          caption=t(lang, "result_caption"), markup=result_menu(lang, kind))
    return await process_reserved_job(db, job_id, perform)


@router.post("/api/jobs/generate")
async def generate(request: Request):
    body = await request.body()
    try:
        job_id = verify_job(request.headers.get("Upstash-Signature", ""), body)
    except Exception:
        raise HTTPException(403, "Invalid job signature or payload") from None
    if not generation_enabled():
        raise HTTPException(503, "Generation worker disabled")
    async with httpx.AsyncClient() as client:
        db = Database(client)
        job = await db.get_image_job(str(job_id))
        if not job or job["status"] != "queued":
            return {"status": "ignored"}
        model = job.get("model") if job.get("model") in allowed_models() else default_model()
        lang = ((job.get("users") or {}).get("language")) or "uz"
        kind, cost = job.get("kind") or "edit", int(job.get("cost") or 0)
        async with make_bot().context() as bot:
            try:
                result = await execute_image_job(db, bot, GatewayProvider(client, model), job_id, job["telegram_id"],
                                                 job["source_file_id"], job["prompt"], lang, kind)
            except Exception as exc:
                await report_error(bot, _store(client), "generation settlement", exc)
                raise
            notice = {"failed_refunded": "result_failed", "quota_refunded": "result_quota"}.get(result)
            if notice:
                try:
                    await bot.send_message(job["telegram_id"], t(lang, notice, cost=cost), reply_markup=back_menu(lang))
                except Exception:
                    pass
        return {"status": result}


def _store(client: httpx.AsyncClient) -> RedisStore | None:
    try:
        return RedisStore(client)
    except (KeyError, ValueError):
        return None


@router.post("/api/jobs/broadcast")
async def broadcast(request: Request):
    body = await request.body()
    try:
        payload = verify_signature(request.headers.get("Upstash-Signature", ""), body, "/api/jobs/broadcast")
        broadcast_id, cursor = UUID(payload["broadcast_id"]), int(payload["cursor"])
    except Exception:
        raise HTTPException(403, "Invalid job signature or payload") from None
    async with httpx.AsyncClient() as client:
        db = Database(client)
        record = await db.get_broadcast(str(broadcast_id))
        if not record or record["status"] != "running":
            return {"status": record["status"] if record else "missing"}
        if cursor < int(record["cursor_id"]):
            return {"status": "stale"}
        recipients = await db.broadcast_recipients(cursor, BATCH_SIZE)
        markup = InlineKeyboardMarkup.model_validate(record["reply_markup"]) if record.get("reply_markup") else None
        async with make_bot().context() as bot:
            result = await send_batch(bot, int(record["from_chat_id"]), int(record["message_id"]), markup,
                                      recipients, cursor)
            if result["blocked"]:
                await db.set_bot_blocked(result["blocked"])
            done = len(recipients) < BATCH_SIZE and result["processed"] == len(recipients)
            status = await db.broadcast_progress(str(broadcast_id), result["cursor"], result["sent"],
                                                 result["failed"], len(result["blocked"]), done)
            if status == "running" and not done:
                await JobPublisher(client).publish_broadcast(broadcast_id, result["cursor"])
            elif status == "done":
                final = await db.get_broadcast(str(broadcast_id))
                try:
                    await bot.send_message(int(record["admin_id"]), broadcast_report(final))
                except Exception:
                    pass
        return {"status": status, "processed": result["processed"]}


def broadcast_report(b: dict) -> str:
    return (f"📨 <b>Xabar yuborish yakunlandi</b>\n\nJami: {b['total']}\n✅ Yetkazildi: {b['sent']}\n"
            f"🚫 Botni bloklagan: {b['blocked']}\n⚠️ Xatolik: {b['failed']}")
