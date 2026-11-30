import os
import httpx
from urllib.parse import urlsplit

class Database:
    def __init__(self, client: httpx.AsyncClient):
        url = os.environ["SUPABASE_URL"].rstrip("/")
        parsed = urlsplit(url)
        if parsed.scheme != "https" or not parsed.hostname or not parsed.hostname.endswith(".supabase.co") or parsed.netloc != parsed.hostname or parsed.path or parsed.query or parsed.fragment:
            raise ValueError("Invalid Supabase project URL")
        self.url = url + "/rest/v1"
        self.client = client
        self.headers = {"apikey": os.environ["SUPABASE_SECRET_KEY"]}

    async def register_user(self, telegram_id: int):
        if telegram_id <= 0:
            raise ValueError("Invalid Telegram ID")
        response = await self.client.post(
            self.url + "/users",
            params={"on_conflict": "telegram_id"},
            headers={**self.headers, "Prefer": "resolution=ignore-duplicates,return=minimal"},
            json={"telegram_id": telegram_id},
            timeout=5.0,
        )
        response.raise_for_status()

    async def get_credits(self, telegram_id: int) -> int | None:
        response = await self.client.get(
            self.url + "/users",
            params={"telegram_id": f"eq.{telegram_id}", "select": "credits", "limit": "1"},
            headers=self.headers,
            timeout=5.0,
        )
        response.raise_for_status()
        rows = response.json()
        return int(rows[0]["credits"]) if rows else None
