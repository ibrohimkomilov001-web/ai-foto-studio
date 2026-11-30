import os
import httpx
from app.database import Database
from app.delivery import generate_and_deliver
from app.gateway import GatewayProvider
from aiogram import Bot
from typing import Awaitable, Callable
from uuid import UUID
from fastapi import APIRouter, Request, HTTPException
from qstash import Receiver

router = APIRouter()

def verify_job(signature: str, body: bytes) -> UUID:
    import json
    if not signature or len(body) > 4096:
        raise ValueError("Invalid job")
    receiver = Receiver(
        current_signing_key=os.environ["QSTASH_CURRENT_SIGNING_KEY"],
        next_signing_key=os.environ["QSTASH_NEXT_SIGNING_KEY"],
    )
    result = receiver.verify(
        signature=signature, body=body.decode("utf-8"),
        url=os.environ["APP_BASE_URL"].rstrip("/") + "/api/jobs/generate",
    )
    if result is False:
        raise ValueError("Invalid signature")
    payload = json.loads(body)
    return UUID(payload["job_id"])

async def process_reserved_job(db: Database, job_id: UUID, perform: Callable[[], Awaitable[None]]) -> str:
    """Claim once, settle once. A failed settlement requires reconciliation."""
    if not await db.claim_image_job(str(job_id)):
        return "already_claimed"
    try:
        await perform()
    except Exception:
        if not await db.finish_generation(str(job_id), False):
            raise RuntimeError("Refund settlement failed") from None
        return "failed_refunded"
    if not await db.finish_generation(str(job_id), True):
        raise RuntimeError("Success settlement failed")
    return "succeeded"

@router.post("/api/jobs/generate")
async def generate(request: Request):
    body = await request.body()
    try:
        job_id = verify_job(request.headers.get("Upstash-Signature", ""), body)
    except Exception:
        raise HTTPException(403, "Invalid job signature or payload") from None
    if os.getenv("GENERATION_ENABLED", "false").lower() != "true":
        raise HTTPException(503, "Generation worker disabled")
    async with httpx.AsyncClient() as client:
        db = Database(client)
        job = await db.get_image_job(str(job_id))
        if not job or job["status"] != "queued":
            return {"status": "ignored"}
        if job["model"] != os.getenv("AI_IMAGE_MODEL", "google/gemini-2.5-flash-image"):
            return {"status": "model_mismatch"}
        async with Bot(os.environ["BOT_TOKEN"]).context() as bot:
            result = await execute_image_job(db, bot, GatewayProvider(client),
                job_id, job["telegram_id"], job["source_file_id"], job["prompt"])
        return {"status": result}

async def execute_image_job(db: Database, bot: Bot, provider: GatewayProvider,
                            job_id: UUID, user_id: int, file_id: str, prompt: str) -> str:
    """Internal orchestration; caller must load trusted job data; claim enforces quota."""
    async def perform():
        await generate_and_deliver(bot, provider, user_id, file_id, prompt)
    return await process_reserved_job(db, job_id, perform)

