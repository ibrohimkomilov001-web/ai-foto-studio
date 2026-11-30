import unittest
from unittest.mock import AsyncMock
from uuid import uuid4
from app.worker import process_reserved_job

class LifecycleTests(unittest.IsolatedAsyncioTestCase):
    async def test_duplicate(self):
        db = AsyncMock()
        db.claim_generation.return_value = False
        perform = AsyncMock()
        self.assertEqual(await process_reserved_job(db, uuid4(), perform), "already_claimed")
        perform.assert_not_awaited()
        db.finish_generation.assert_not_awaited()

    async def test_success(self):
        db = AsyncMock()
        db.claim_generation.return_value = True
        db.finish_generation.return_value = True
        job = uuid4()
        perform = AsyncMock()
        self.assertEqual(await process_reserved_job(db, job, perform), "succeeded")
        db.finish_generation.assert_awaited_once_with(str(job), True)

    async def test_failure(self):
        db = AsyncMock()
        db.claim_generation.return_value = True
        db.finish_generation.return_value = True
        job = uuid4()
        self.assertEqual(await process_reserved_job(db, job, AsyncMock(side_effect=RuntimeError())), "failed_refunded")
        db.finish_generation.assert_awaited_once_with(str(job), False)
