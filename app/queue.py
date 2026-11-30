import os
import httpx
from uuid import UUID
from urllib.parse import urlsplit

QSTASH_HOSTS = {"https://qstash-eu-central-1.upstash.io", "https://qstash-us-east-1.upstash.io", "https://qstash.upstash.io"}


def qstash_configured() -> bool:
    return bool(os.getenv("QSTASH_TOKEN") and os.getenv("QSTASH_CURRENT_SIGNING_KEY") and os.getenv("APP_BASE_URL"))


class JobPublisher:
    """Publishes signed jobs to QStash; QStash delivers them to our worker endpoints."""

    def __init__(self, client: httpx.AsyncClient):
        self.client = client
        self.base = os.getenv("QSTASH_URL", "https://qstash-eu-central-1.upstash.io").rstrip("/")
        if self.base not in QSTASH_HOSTS:
            raise ValueError("Invalid QStash region")
        self.app = os.environ["APP_BASE_URL"].rstrip("/")
        parsed = urlsplit(self.app + "/api/jobs/generate")
        if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment:
            raise ValueError("Invalid worker URL")
        self.destination = self.app + "/api/jobs/generate"
        self.token = os.environ["QSTASH_TOKEN"]

    async def _publish(self, path: str, body: dict, headers: dict) -> str:
        response = await self.client.post(
            self.base + "/v2/publish/" + self.app + path,
            headers={"Authorization": "Bearer " + self.token, **headers}, json=body, timeout=10.0)
        response.raise_for_status()
        return response.json()["messageId"]

    async def publish(self, job_id: UUID) -> str:
        parallelism = max(1, min(int(os.getenv("AI_PARALLELISM", "5") or 5), 50))
        return await self._publish("/api/jobs/generate", {"job_id": str(job_id)}, {
            "Upstash-Deduplication-Id": str(job_id),
            "Upstash-Retries": "0",
            # Caps concurrent AI calls across all instances (AI API rate limits and cost control).
            "Upstash-Flow-Control-Key": "ai-generation",
            "Upstash-Flow-Control-Value": f"parallelism={parallelism}",
        })

    async def publish_broadcast(self, broadcast_id: UUID, cursor: int, delay_seconds: int = 1) -> str:
        return await self._publish("/api/jobs/broadcast", {"broadcast_id": str(broadcast_id), "cursor": cursor}, {
            "Upstash-Deduplication-Id": f"bc-{broadcast_id}-{cursor}",
            "Upstash-Retries": "3",
            "Upstash-Delay": f"{max(0, min(delay_seconds, 60))}s",
            "Upstash-Flow-Control-Key": f"broadcast-{broadcast_id}",
            "Upstash-Flow-Control-Value": "parallelism=1",
        })
