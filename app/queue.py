import os
import httpx
from uuid import UUID
from urllib.parse import urlsplit

class JobPublisher:
    def __init__(self, client: httpx.AsyncClient):
        self.client = client
        self.base = os.getenv("QSTASH_URL", "https://qstash-eu-central-1.upstash.io").rstrip("/")
        if self.base not in {"https://qstash-eu-central-1.upstash.io", "https://qstash-us-east-1.upstash.io", "https://qstash.upstash.io"}:
            raise ValueError("Invalid QStash region")
        self.destination = os.environ["APP_BASE_URL"].rstrip("/") + "/api/jobs/generate"
        parsed = urlsplit(self.destination)
        if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment:
            raise ValueError("Invalid worker URL")
        self.token = os.environ["QSTASH_TOKEN"]

    async def publish(self, job_id: UUID) -> str:
        response = await self.client.post(
            self.base + "/v2/publish/" + self.destination,
            headers={"Authorization": "Bearer " + self.token,
                     "Upstash-Deduplication-Id": str(job_id),
                     "Upstash-Retries": "0"},
            json={"job_id": str(job_id)},
            timeout=10.0,
        )
        response.raise_for_status()
        return response.json()["messageId"]
