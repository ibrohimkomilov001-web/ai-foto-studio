import os
import unittest
from unittest.mock import patch
import httpx
from app.database import Database

class DatabaseTests(unittest.IsolatedAsyncioTestCase):
    async def test_register(self):
        def handler(request):
            self.assertEqual(request.headers["apikey"], "test")
            self.assertIn("ignore-duplicates", request.headers["Prefer"])
            return httpx.Response(201)
        with patch.dict(os.environ, {"SUPABASE_URL":"https://example.supabase.co","SUPABASE_SECRET_KEY":"test"}):
            async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
                await Database(client).register_user(123)
