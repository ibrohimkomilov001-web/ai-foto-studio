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

    async def _rpc(self, name: str, args: dict):
        response = await self.client.post(
            self.url + "/rpc/" + name, headers=self.headers,
            json=args, timeout=5.0,
        )
        response.raise_for_status()
        return response.json()

    async def reserve_generation(self, user_id: int, update_id: int, model: str) -> str | None:
        return await self._rpc("reserve_generation", {"p_user": user_id, "p_update": update_id, "p_model": model})

    async def claim_generation(self, job_id: str) -> bool:
        return await self._rpc("claim_generation", {"p_job": job_id})

    async def finish_generation(self, job_id: str, success: bool) -> bool:
        return await self._rpc("finish_generation", {"p_job": job_id, "p_success": success})

    async def reserve_image_job(self, user_id: int, update_id: int, model: str, file_id: str, prompt: str) -> str | None:
        return await self._rpc("reserve_image_job", {"p_user": user_id, "p_update": update_id, "p_model": model, "p_file": file_id, "p_prompt": prompt})

    async def claim_image_job(self, job_id: str) -> bool:
        return await self._rpc("claim_image_job", {"p_job": job_id})

    async def get_image_job(self, job_id: str) -> dict | None:
        from uuid import UUID
        response = await self.client.get(self.url + "/generations",
            params={"id": "eq." + str(UUID(job_id)), "select": "telegram_id,source_file_id,prompt,status,model", "limit": 1},
            headers=self.headers, timeout=5.0)
        response.raise_for_status()
        rows = response.json()
        return rows[0] if rows else None

    async def expire_queued_jobs(self) -> int:
        return await self._rpc("expire_queued_jobs", {})

    async def count_rows(self, table: str, status: str | None = None) -> int:
        if table not in {"users", "generations", "payments", "referrals"}:
            raise ValueError("Invalid statistics table")
        params = {"select": "*", "limit": "1"}
        if status is not None:
            if table != "generations" or status not in {"queued","running","succeeded","failed"}:
                raise ValueError("Invalid status")
            params["status"] = "eq." + status
        response = await self.client.head(self.url + "/" + table, params=params,
            headers={**self.headers, "Prefer": "count=exact"}, timeout=10.0)
        response.raise_for_status()
        return int(response.headers["content-range"].rsplit("/", 1)[1])

    async def statistics(self) -> dict:
        import asyncio
        keys = ["users", "queued", "running", "succeeded", "failed", "payments", "referrals"]
        values = await asyncio.gather(self.count_rows("users"),
            *(self.count_rows("generations", status) for status in keys[1:5]),
            self.count_rows("payments"), self.count_rows("referrals"))
        return dict(zip(keys, values))

    async def adjust_credits(self, admin_id: int, update_id: int, user_id: int, amount: int) -> int | None:
        return await self._rpc("admin_adjust_credits", {"p_admin": admin_id, "p_update": update_id, "p_user": user_id, "p_amount": amount})

    async def daily_limit(self) -> int:
        response = await self.client.get(self.url + "/settings",
            params={"key": "eq.daily_generation_limit", "select": "value", "limit": 1},
            headers=self.headers, timeout=5.0)
        response.raise_for_status()
        rows = response.json()
        return int(rows[0]["value"]) if rows else 0

    async def set_daily_limit(self, limit: int) -> None:
        if type(limit) is not int or not 0 <= limit <= 10000:
            raise ValueError("Invalid daily limit")
        response = await self.client.post(self.url + "/settings",
            params={"on_conflict": "key"},
            headers={**self.headers, "Prefer": "resolution=merge-duplicates,return=minimal"},
            json={"key": "daily_generation_limit", "value": limit}, timeout=5.0)
        response.raise_for_status()
