import json
import os
import unittest
from unittest.mock import patch
import httpx
from app.database import Database

ENV = {"SUPABASE_URL": "https://example.supabase.co", "SUPABASE_SECRET_KEY": "test"}


class DatabaseTests(unittest.IsolatedAsyncioTestCase):
    async def run_with(self, handler, call):
        with patch.dict(os.environ, ENV):
            async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
                return await call(Database(client))

    async def test_register_uses_rpc(self):
        def handler(request):
            self.assertEqual(request.headers["apikey"], "test")
            self.assertEqual(request.url.path, "/rest/v1/rpc/register_user")
            body = json.loads(request.content)
            self.assertEqual((body["p_user"], body["p_referrer"]), (123, 5))
            return httpx.Response(200, json={"is_new": True, "language": "uz"})
        result = await self.run_with(handler, lambda db: db.register_user(123, "u", "U", "uz", 5))
        self.assertTrue(result["is_new"])

    async def test_find_users_rejects_injection(self):
        def handler(request):
            raise AssertionError("must not query")
        self.assertEqual(await self.run_with(handler, lambda db: db.find_users("a,b)or(1.eq.1")), [])

    async def test_find_users_by_id(self):
        def handler(request):
            self.assertEqual(request.url.params["telegram_id"], "eq.42")
            return httpx.Response(200, json=[{"telegram_id": 42}])
        self.assertEqual(await self.run_with(handler, lambda db: db.find_users("42")), [{"telegram_id": 42}])

    async def test_setting_key_validated(self):
        with patch.dict(os.environ, ENV):
            async with httpx.AsyncClient() as client:
                with self.assertRaises(ValueError):
                    await Database(client).set_setting("bad key;", 1)

    async def test_rejects_non_supabase_url(self):
        with patch.dict(os.environ, {**ENV, "SUPABASE_URL": "https://evil.example.com"}):
            with self.assertRaises(ValueError):
                Database(httpx.AsyncClient())


class AuthHeaderTests(unittest.TestCase):
    def test_legacy_jwt_sent_as_bearer(self):
        with patch.dict(os.environ, {**ENV, "SUPABASE_SECRET_KEY": "eyJabc"}):
            self.assertEqual(Database(httpx.AsyncClient()).headers["Authorization"], "Bearer eyJabc")

    def test_new_secret_key_only_apikey(self):
        with patch.dict(os.environ, {**ENV, "SUPABASE_SECRET_KEY": "sb_secret_x"}):
            self.assertNotIn("Authorization", Database(httpx.AsyncClient()).headers)


class VoidRpcTests(unittest.IsolatedAsyncioTestCase):
    async def test_void_rpc_returns_none(self):
        def handler(request):
            return httpx.Response(204)
        with patch.dict(os.environ, ENV):
            async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
                self.assertIsNone(await Database(client)._rpc("kv_del", {"p_keys": ["a"]}))
