import unittest
from unittest.mock import AsyncMock, MagicMock
from app.delivery import generate_and_deliver
from app.ai import ImageResult

class DeliveryTests(unittest.IsolatedAsyncioTestCase):
    async def test_delivery(self):
        bot = MagicMock()
        bot.get_file = AsyncMock(return_value=MagicMock(file_path="photos/a.jpg", file_size=5))
        async def download(path, destination, timeout):
            destination.write(b"\xff\xd8\xffab")
        bot.download_file = AsyncMock(side_effect=download)
        bot.send_document = AsyncMock()
        provider = MagicMock()
        provider.generate = AsyncMock(return_value=ImageResult(b"result", "image/png"))
        await generate_and_deliver(bot, provider, 123, "file", "Improve lighting")
        self.assertEqual(provider.generate.call_args.args[0].source, b"\xff\xd8\xffab")
        bot.send_document.assert_awaited_once()

    async def test_reject_oversize(self):
        bot = MagicMock()
        bot.get_file = AsyncMock(return_value=MagicMock(file_path="a.jpg", file_size=4000001))
        provider = MagicMock()
        provider.generate = AsyncMock()
        with self.assertRaises(ValueError):
            await generate_and_deliver(bot, provider, 123, "file", "Improve lighting")
        provider.generate.assert_not_awaited()
