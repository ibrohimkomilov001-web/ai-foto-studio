import os
from app.database import Database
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
    if not await db.claim_generation(str(job_id)):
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
        verify_job(request.headers.get("Upstash-Signature", ""), body)
    except Exception:
        raise HTTPException(403, "Invalid job signature or payload") from None
    # Fail closed until job input persistence, quota and delivery are wired.
    raise HTTPException(503, "Generation worker disabled")
