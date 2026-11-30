import base64
import os
import unittest
from unittest.mock import patch
import httpx
from app.ai import ImageRequest, ProviderUnavailable
from app.gateway import GatewayProvider

class GatewayTests(unittest.IsolatedAsyncioTestCase):
    async def test_image_response(self):
        def handler(request):
            self.assertEqual(request.headers["Authorization"], "Bearer test")
            return httpx.Response(200, json={"choices":[{"message":{"images":[{"image_url":{"url":"data:image/png;base64," + base64.b64encode(b"sample").decode()}}]}}]})
        with patch.dict(os.environ, {"AI_GATEWAY_API_KEY":"test"}):
            async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
                result = await GatewayProvider(client).generate(ImageRequest("apple"))
                self.assertEqual(result.data, b"sample")
    async def test_missing_key(self):
        with patch.dict(os.environ, {"AI_GATEWAY_API_KEY":""}):
            async with httpx.AsyncClient() as client:
                with self.assertRaises(ProviderUnavailable):
                    await GatewayProvider(client).generate(ImageRequest("apple"))
