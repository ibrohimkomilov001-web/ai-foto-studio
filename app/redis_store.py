import os
import httpx
from urllib.parse import urlsplit

class RedisStore:
    def __init__(self, client: httpx.AsyncClient):
        self.client = client
        self.url = os.environ["UPSTASH_REDIS_REST_URL"].rstrip("/")
        parsed = urlsplit(self.url)
        if parsed.scheme != "https" or not parsed.hostname or not parsed.hostname.endswith(".upstash.io") or parsed.netloc != parsed.hostname or parsed.path or parsed.query or parsed.fragment:
            raise ValueError("Invalid Redis URL")
        self.headers = {"Authorization": "Bearer " + os.environ["UPSTASH_REDIS_REST_TOKEN"]}

    async def command(self, *args):
        response = await self.client.post(self.url, headers=self.headers, json=list(args), timeout=5.0)
        response.raise_for_status()
        data = response.json()
        if "error" in data or "result" not in data:
            raise RuntimeError("Redis command failed")
        return data["result"]

    async def allow_request(self, user_id: int, seconds: int = 3) -> bool:
        if user_id <= 0 or not 1 <= seconds <= 60:
            raise ValueError("Invalid rate limit")
        return await self.command("SET", f"studio:rate:{user_id}", "1", "NX", "EX", seconds) == "OK"
