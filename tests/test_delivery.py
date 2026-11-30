import unittest
from unittest.mock import AsyncMock, MagicMock
from app.delivery import generate_and_deliver
from app.ai import ImageResult


class DeliveryTests(unittest.IsolatedAsyncioTestCase):
    def bot(self, size=5):
        bot = MagicMock()
        bot.get_file = AsyncMock(return_value=MagicMock(file_path="photos/a.jpg", file_size=size))
        async def download(path, destination, timeout):
            destination.write(b"\xff\xd8\xffab")
        bot.download_file = AsyncMock(side_effect=download)
        bot.send_photo = AsyncMock()
        bot.send_document = AsyncMock(return_value=MagicMock(document=MagicMock(file_id="DOC")))
        return bot

    async def test_delivery_preview_and_full_quality(self):
        bot, provider = self.bot(), MagicMock()
        provider.generate = AsyncMock(return_value=ImageResult(b"result", "image/png"))
        file_id = await generate_and_deliver(bot, provider, 123, "file", "Improve lighting")
        self.assertEqual(provider.generate.call_args.args[0].source, b"\xff\xd8\xffab")
        bot.send_photo.assert_awaited_once()
        bot.send_document.assert_awaited_once()
        self.assertEqual(file_id, "DOC")

    async def test_text_to_image_skips_download(self):
        bot, provider = self.bot(), MagicMock()
        provider.generate = AsyncMock(return_value=ImageResult(b"result", "image/jpeg"))
        await generate_and_deliver(bot, provider, 123, None, "A red apple")
        bot.get_file.assert_not_awaited()
        self.assertIsNone(provider.generate.call_args.args[0].source)

    async def test_preview_failure_still_delivers(self):
        bot, provider = self.bot(), MagicMock()
        bot.send_photo = AsyncMock(side_effect=RuntimeError("photo too big"))
        provider.generate = AsyncMock(return_value=ImageResult(b"result", "image/png"))
        self.assertEqual(await generate_and_deliver(bot, provider, 123, "file", "x y z"), "DOC")

    async def test_reject_oversize(self):
        bot, provider = self.bot(size=7_000_001), MagicMock()
        provider.generate = AsyncMock()
        with self.assertRaises(ValueError):
            await generate_and_deliver(bot, provider, 123, "file", "Improve lighting")
        provider.generate.assert_not_awaited()
