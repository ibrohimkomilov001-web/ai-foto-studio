import os
import re
from uuid import UUID
import httpx
from urllib.parse import urlsplit

USERNAME_RE = re.compile(r"^[A-Za-z0-9_]{1,32}$")


class Database:
    """Supabase PostgREST adapter. All tables are restricted to the service role."""

    def __init__(self, client: httpx.AsyncClient):
        url = os.environ["SUPABASE_URL"].rstrip("/")
        parsed = urlsplit(url)
        if parsed.scheme != "https" or not parsed.hostname or not parsed.hostname.endswith(".supabase.co") or parsed.netloc != parsed.hostname or parsed.path or parsed.query or parsed.fragment:
            raise ValueError("Invalid Supabase project URL")
        self.url = url + "/rest/v1"
        self.client = client
        key = os.environ["SUPABASE_SECRET_KEY"].strip()
        self.headers = {"apikey": key}
        if key.startswith("eyJ"):
            # Legacy JWT service_role keys must also be sent as a bearer token, or PostgREST runs as anon.
            self.headers["Authorization"] = "Bearer " + key

    # ---------- low level ----------
    async def _rpc(self, name: str, args: dict, timeout: float = 8.0):
        response = await self.client.post(self.url + "/rpc/" + name, headers=self.headers, json=args, timeout=timeout)
        response.raise_for_status()
        # Functions returning void answer 204 with an empty body.
        return response.json() if response.content.strip() else None

    async def _select(self, table: str, params: dict, timeout: float = 8.0) -> list[dict]:
        response = await self.client.get(self.url + "/" + table, params=params, headers=self.headers, timeout=timeout)
        response.raise_for_status()
        return response.json()

    async def _write(self, method: str, table: str, params: dict | None = None, json=None,
                     prefer: str = "return=minimal") -> list[dict] | None:
        response = await self.client.request(method, self.url + "/" + table, params=params or {}, json=json,
                                             headers={**self.headers, "Prefer": prefer}, timeout=8.0)
        response.raise_for_status()
        return response.json() if "representation" in prefer and response.content else None

    # ---------- users ----------
    async def register_user(self, telegram_id: int, username: str | None = None, first_name: str | None = None,
                            language: str | None = None, referrer: int | None = None) -> dict:
        if telegram_id <= 0:
            raise ValueError("Invalid Telegram ID")
        return await self._rpc("register_user", {"p_user": telegram_id, "p_username": username,
                                                 "p_first": first_name, "p_lang": language, "p_referrer": referrer})

    async def get_credits(self, telegram_id: int) -> int | None:
        rows = await self._select("users", {"telegram_id": f"eq.{telegram_id}", "select": "credits", "limit": "1"})
        return int(rows[0]["credits"]) if rows else None

    async def user_profile(self, telegram_id: int) -> dict | None:
        return await self._rpc("user_profile", {"p_user": telegram_id})

    async def find_users(self, query: str) -> list[dict]:
        query = query.strip().lstrip("@")
        select = "telegram_id,username,first_name,credits,is_banned"
        if query.isdigit() and 0 < int(query) < 2**63:
            return await self._select("users", {"telegram_id": f"eq.{int(query)}", "select": select, "limit": "1"})
        if not USERNAME_RE.fullmatch(query):
            return []
        return await self._select("users", {"username": f"ilike.*{query}*", "select": select, "limit": "10",
                                            "order": "last_active_at.desc"})

    async def set_banned(self, telegram_id: int, banned: bool) -> None:
        await self._write("PATCH", "users", {"telegram_id": f"eq.{telegram_id}"}, {"is_banned": banned})

    async def set_language(self, telegram_id: int, language: str) -> None:
        if language not in {"uz", "ru", "en"}:
            raise ValueError("Invalid language")
        await self._write("PATCH", "users", {"telegram_id": f"eq.{telegram_id}"}, {"language": language})

    async def set_bot_blocked(self, telegram_ids: list[int], blocked: bool = True) -> None:
        ids = [int(i) for i in telegram_ids if int(i) > 0]
        if ids:
            await self._write("PATCH", "users", {"telegram_id": "in.(" + ",".join(map(str, ids)) + ")"},
                              {"bot_blocked": blocked})

    async def reward_referral(self, telegram_id: int) -> int | None:
        return await self._rpc("reward_referral", {"p_user": telegram_id})

    async def top_referrers(self, limit: int = 10) -> list[dict]:
        return await self._rpc("top_referrers", {"p_limit": limit})

    # ---------- generations ----------
    async def reserve_job(self, user_id: int, update_id: int, model: str, kind: str,
                          file_id: str | None, prompt: str) -> dict:
        return await self._rpc("reserve_job", {"p_user": user_id, "p_update": update_id, "p_model": model,
                                               "p_kind": kind, "p_file": file_id, "p_prompt": prompt})

    async def claim_job(self, job_id: str) -> str:
        return await self._rpc("claim_job", {"p_job": str(UUID(job_id))})

    async def finish_generation(self, job_id: str, success: bool) -> bool:
        return await self._rpc("finish_generation", {"p_job": str(UUID(job_id)), "p_success": success})

    async def get_image_job(self, job_id: str) -> dict | None:
        rows = await self._select("generations", {
            "id": "eq." + str(UUID(job_id)), "limit": "1",
            "select": "telegram_id,source_file_id,prompt,status,model,kind,cost,users(language)"})
        return rows[0] if rows else None

    async def set_job_result(self, job_id: str, file_id: str | None = None, error: str | None = None) -> None:
        body = {k: v for k, v in {"result_file_id": file_id, "error": (error or "")[:500] or None}.items() if v}
        if body:
            await self._write("PATCH", "generations", {"id": "eq." + str(UUID(job_id))}, body)

    async def user_generations(self, telegram_id: int, limit: int = 10) -> list[dict]:
        return await self._select("generations", {
            "telegram_id": f"eq.{telegram_id}", "select": "id,kind,status,cost,created_at,result_file_id",
            "order": "created_at.desc", "limit": str(limit)})

    async def get_generation_result(self, telegram_id: int, job_id: str) -> str | None:
        rows = await self._select("generations", {"id": "eq." + str(UUID(job_id)), "telegram_id": f"eq.{telegram_id}",
                                                  "select": "result_file_id", "limit": "1"})
        return rows[0]["result_file_id"] if rows else None

    async def expire_queued_jobs(self) -> int:
        return await self._rpc("expire_queued_jobs", {}, timeout=20.0)

    async def cleanup_old_data(self) -> dict:
        result = await self._rpc("cleanup_old_data", {}, timeout=25.0)
        try:
            result["deleted_kv"] = await self._rpc("kv_cleanup", {}, timeout=25.0)
        except httpx.HTTPStatusError:
            pass  # migration 007 not applied
        return result

    # ---------- statistics & admin credit tools ----------
    async def statistics(self) -> dict:
        return await self._rpc("admin_stats", {}, timeout=15.0)

    async def adjust_credits(self, admin_id: int, update_id: int, user_id: int, amount: int) -> int | None:
        return await self._rpc("admin_adjust_credits", {"p_admin": admin_id, "p_update": update_id,
                                                        "p_user": user_id, "p_amount": amount})

    # ---------- settings ----------
    async def get_settings(self) -> dict:
        rows = await self._select("settings", {"select": "key,value"})
        return {r["key"]: r["value"] for r in rows}

    async def set_setting(self, key: str, value) -> None:
        if not re.fullmatch(r"[a-z_]{1,48}", key):
            raise ValueError("Invalid setting key")
        await self._write("POST", "settings", {"on_conflict": "key"}, {"key": key, "value": value},
                          prefer="resolution=merge-duplicates,return=minimal")

    async def daily_limit(self) -> int:
        rows = await self._select("settings", {"key": "eq.daily_generation_limit", "select": "value", "limit": "1"})
        return int(rows[0]["value"]) if rows else 0

    async def set_daily_limit(self, limit: int) -> None:
        if type(limit) is not int or not 0 <= limit <= 10000:
            raise ValueError("Invalid daily limit")
        await self.set_setting("daily_generation_limit", limit)

    # ---------- channels & admins ----------
    async def channels(self) -> list[dict]:
        return await self._select("channels", {"select": "chat_id,title,username,invite_link,enabled", "order": "created_at"})

    async def upsert_channel(self, chat_id: int, title: str, username: str | None, invite_link: str | None) -> None:
        await self._write("POST", "channels", {"on_conflict": "chat_id"},
                          {"chat_id": chat_id, "title": title[:256], "username": username, "invite_link": invite_link},
                          prefer="resolution=merge-duplicates,return=minimal")

    async def delete_channel(self, chat_id: int) -> None:
        await self._write("DELETE", "channels", {"chat_id": f"eq.{int(chat_id)}"})

    async def set_channel_enabled(self, chat_id: int, enabled: bool) -> None:
        await self._write("PATCH", "channels", {"chat_id": f"eq.{int(chat_id)}"}, {"enabled": enabled})

    async def admins(self) -> list[dict]:
        return await self._select("admins", {"select": "telegram_id,permissions", "order": "created_at"})

    async def upsert_admin(self, telegram_id: int, permissions: list[str], added_by: int) -> None:
        await self._write("POST", "admins", {"on_conflict": "telegram_id"},
                          {"telegram_id": telegram_id, "permissions": permissions, "added_by": added_by},
                          prefer="resolution=merge-duplicates,return=minimal")

    async def delete_admin(self, telegram_id: int) -> None:
        await self._write("DELETE", "admins", {"telegram_id": f"eq.{int(telegram_id)}"})

    # ---------- packages, payments, promo ----------
    async def packages(self, active_only: bool = True) -> list[dict]:
        params = {"select": "id,title,credits,stars,premium_days,active", "order": "sort,stars"}
        if active_only:
            params["active"] = "eq.true"
        return await self._select("credit_packages", params)

    async def get_package(self, package_id: str) -> dict | None:
        if not re.fullmatch(r"[a-z0-9_]{1,32}", package_id or ""):
            return None
        rows = await self._select("credit_packages", {"id": f"eq.{package_id}", "limit": "1",
                                                      "select": "id,title,credits,stars,premium_days,active"})
        return rows[0] if rows else None

    async def upsert_package(self, package: dict) -> None:
        await self._write("POST", "credit_packages", {"on_conflict": "id"}, package,
                          prefer="resolution=merge-duplicates,return=minimal")

    async def set_package_active(self, package_id: str, active: bool) -> None:
        await self._write("PATCH", "credit_packages", {"id": f"eq.{package_id}"}, {"active": active})

    async def delete_package(self, package_id: str) -> None:
        await self._write("DELETE", "credit_packages", {"id": f"eq.{package_id}"})

    async def user_discount(self, telegram_id: int) -> int:
        rows = await self._select("users", {"telegram_id": f"eq.{telegram_id}", "select": "discount_percent", "limit": "1"})
        return int(rows[0]["discount_percent"]) if rows else 0

    async def credit_payment(self, charge_id: str, user_id: int, package_id: str, stars: int) -> dict:
        return await self._rpc("credit_payment", {"p_charge": charge_id, "p_user": user_id,
                                                  "p_package": package_id, "p_stars": stars})

    async def refund_payment(self, charge_id: str) -> dict:
        return await self._rpc("refund_payment", {"p_charge": charge_id})

    async def get_payment(self, charge_id: str) -> dict | None:
        rows = await self._select("payments", {"telegram_charge_id": f"eq.{charge_id}", "limit": "1",
                                               "select": "telegram_charge_id,telegram_id,stars,credits,status"})
        return rows[0] if rows else None

    async def user_payments(self, telegram_id: int, limit: int = 10) -> list[dict]:
        return await self._select("payments", {"telegram_id": f"eq.{telegram_id}", "order": "created_at.desc",
                                               "select": "stars,credits,status,created_at,package_id", "limit": str(limit)})

    async def recent_payments(self, limit: int = 10) -> list[dict]:
        return await self._select("payments", {"order": "created_at.desc", "limit": str(limit),
                                               "select": "telegram_charge_id,telegram_id,stars,credits,status,created_at"})

    async def redeem_promo(self, telegram_id: int, code: str) -> dict:
        return await self._rpc("redeem_promo", {"p_user": telegram_id, "p_code": code})

    async def create_promo(self, code: str, kind: str, value: int, max_uses: int, expires_at: str | None,
                           created_by: int) -> None:
        await self._write("POST", "promo_codes", json={"code": code, "kind": kind, "value": value, "max_uses": max_uses,
                                                       "expires_at": expires_at, "created_by": created_by})

    async def promos(self) -> list[dict]:
        return await self._select("promo_codes", {"select": "code,kind,value,max_uses,used,expires_at,active",
                                                  "order": "created_at.desc", "limit": "20"})

    async def set_promo_active(self, code: str, active: bool) -> None:
        await self._write("PATCH", "promo_codes", {"code": f"eq.{code}"}, {"active": active})

    # ---------- broadcasts ----------
    async def create_broadcast(self, admin_id: int, chat_id: int, message_id: int, markup: dict | None) -> str:
        rows = await self._write("POST", "broadcasts", json={"admin_id": admin_id, "from_chat_id": chat_id,
                                                             "message_id": message_id, "reply_markup": markup},
                                 prefer="return=representation")
        return rows[0]["id"]

    async def get_broadcast(self, broadcast_id: str) -> dict | None:
        rows = await self._select("broadcasts", {"id": "eq." + str(UUID(broadcast_id)), "limit": "1", "select": "*"})
        return rows[0] if rows else None

    async def start_broadcast(self, broadcast_id: str) -> dict:
        return await self._rpc("start_broadcast", {"p_id": str(UUID(broadcast_id))})

    async def set_broadcast_status(self, broadcast_id: str, status: str, only_from: tuple[str, ...]) -> None:
        await self._write("PATCH", "broadcasts", {"id": "eq." + str(UUID(broadcast_id)),
                                                  "status": "in.(" + ",".join(only_from) + ")"}, {"status": status})

    async def broadcast_progress(self, broadcast_id: str, cursor: int, sent: int, failed: int, blocked: int,
                                 done: bool) -> str:
        return await self._rpc("broadcast_progress", {"p_id": str(UUID(broadcast_id)), "p_cursor": cursor,
                                                      "p_sent": sent, "p_failed": failed, "p_blocked": blocked,
                                                      "p_done": done})

    async def broadcast_recipients(self, after_id: int, limit: int) -> list[int]:
        rows = await self._select("users", {"select": "telegram_id", "telegram_id": f"gt.{after_id}",
                                            "is_banned": "eq.false", "bot_blocked": "eq.false",
                                            "order": "telegram_id", "limit": str(limit)})
        return [int(r["telegram_id"]) for r in rows]

    async def recent_broadcasts(self, limit: int = 5) -> list[dict]:
        return await self._select("broadcasts", {"select": "id,status,total,sent,failed,blocked,created_at",
                                                 "order": "created_at.desc", "limit": str(limit)})

