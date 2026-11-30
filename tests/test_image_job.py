import unittest
from unittest.mock import AsyncMock, patch
from uuid import uuid4
from app.worker import execute_image_job

class ImageJobTests(unittest.IsolatedAsyncioTestCase):
    async def test_success(self):
        db = AsyncMock()
        db.claim_generation.return_value = True
        db.finish_generation.return_value = True
        bot, provider, job = object(), object(), uuid4()
        with patch("app.worker.generate_and_deliver", new_callable=AsyncMock) as deliver:
            result = await execute_image_job(db, bot, provider, job, 123, "file", "Edit photo")
            deliver.assert_awaited_once_with(bot, provider, 123, "file", "Edit photo")
        self.assertEqual(result, "succeeded")
        db.finish_generation.assert_awaited_once_with(str(job), True)

    async def test_failure_refunds(self):
        db = AsyncMock()
        db.claim_generation.return_value = True
        db.finish_generation.return_value = True
        job = uuid4()
        with patch("app.worker.generate_and_deliver", new_callable=AsyncMock) as deliver:
            deliver.side_effect = RuntimeError("provider unavailable")
            result = await execute_image_job(db, object(), object(), job, 123, "file", "Edit photo")
        self.assertEqual(result, "failed_refunded")
        db.finish_generation.assert_awaited_once_with(str(job), False)
