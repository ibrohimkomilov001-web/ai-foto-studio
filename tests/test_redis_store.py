import unittest
from unittest.mock import patch
import httpx
from app.redis_store import RedisStore

class RedisTests(unittest.IsolatedAsyncioTestCase):
    async def test_rate_limit(self):
        responses = iter(["OK", None])
        def handler(request):
            return httpx.Response(200, json={"result": next(responses)})
        with patch.dict("os.environ", {"UPSTASH_REDIS_REST_URL":"https://test.upstash.io","UPSTASH_REDIS_REST_TOKEN":"test"}):
            async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
                store = RedisStore(client)
                self.assertTrue(await store.allow_request(123))
                self.assertFalse(await store.allow_request(123))
