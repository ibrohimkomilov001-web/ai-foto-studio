import json
import os
from contextvars import ContextVar
import httpx
from urllib.parse import urlsplit

current_client: ContextVar[httpx.AsyncClient | None] = ContextVar("current_client", default=None)


class RedisStore:
    """Minimal Upstash Redis REST client."""

    def __init__(self, client: httpx.AsyncClient):
        self.client = client
        self.url = (os.getenv("UPSTASH_REDIS_REST_URL") or os.environ["KV_REST_API_URL"]).rstrip("/")
        parsed = urlsplit(self.url)
        if parsed.scheme != "https" or not parsed.hostname or not parsed.hostname.endswith(".upstash.io") or parsed.netloc != parsed.hostname or parsed.path or parsed.query or parsed.fragment:
            raise ValueError("Invalid Redis URL")
        self.headers = {"Authorization": "Bearer " + (os.getenv("UPSTASH_REDIS_REST_TOKEN") or os.environ["KV_REST_API_TOKEN"])}

    async def command(self, *args):
        response = await self.client.post(self.url, headers=self.headers, json=list(args), timeout=5.0)
        response.raise_for_status()
        data = response.json()
        if "error" in data or "result" not in data:
            raise RuntimeError("Redis command failed")
        return data["result"]

    async def pipeline(self, *commands: list) -> list:
        response = await self.client.post(self.url + "/pipeline", headers=self.headers,
                                          json=[list(c) for c in commands], timeout=5.0)
        response.raise_for_status()
        results = response.json()
        if not isinstance(results, list) or any("error" in r for r in results):
            raise RuntimeError("Redis pipeline failed")
        return [r["result"] for r in results]

    async def allow_request(self, user_id: int, seconds: int = 3) -> bool:
        if user_id <= 0 or not 1 <= seconds <= 60:
            raise ValueError("Invalid rate limit")
        return await self.command("SET", f"studio:rate:{user_id}", "1", "NX", "EX", seconds) == "OK"

    async def flood_check(self, user_id: int, limit: int = 20, window: int = 10, ban_seconds: int = 120) -> bool:
        """Sliding-ish fixed window flood control. Returns False when the user must be ignored."""
        if user_id <= 0:
            raise ValueError("Invalid user")
        ban_key, key = f"studio:flood:ban:{user_id}", f"studio:flood:{user_id}"
        banned, count, _ = await self.pipeline(["EXISTS", ban_key], ["INCR", key], ["EXPIRE", key, window, "NX"])
        if banned:
            return False
        if int(count) > limit * 3:
            await self.command("SET", ban_key, "1", "EX", ban_seconds)
            return False
        return int(count) <= limit

    async def once(self, key: str, seconds: int) -> bool:
        """True the first time a key is seen inside the TTL."""
        return await self.command("SET", "studio:" + key, "1", "NX", "EX", seconds) == "OK"

    async def delete(self, *keys: str) -> None:
        if keys:
            await self.command("DEL", *("studio:" + k for k in keys))

    async def get_json(self, key: str):
        raw = await self.command("GET", "studio:" + key)
        return json.loads(raw) if raw else None

    async def set_json(self, key: str, value, seconds: int) -> None:
        await self.command("SET", "studio:" + key, json.dumps(value, separators=(",", ":")), "EX", seconds)
