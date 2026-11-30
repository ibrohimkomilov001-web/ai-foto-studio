import unittest
from unittest.mock import AsyncMock
from uuid import uuid4
from app.worker import process_reserved_job


class LifecycleTests(unittest.IsolatedAsyncioTestCase):
    async def test_duplicate(self):
        db = AsyncMock()
        db.claim_job.return_value = "not_queued"
        perform = AsyncMock()
        self.assertEqual(await process_reserved_job(db, uuid4(), perform), "already_claimed")
        perform.assert_not_awaited()
        db.finish_generation.assert_not_awaited()

    async def test_quota_refunds_without_running(self):
        db = AsyncMock()
        db.claim_job.return_value = "quota"
        db.finish_generation.return_value = True
        job, perform = uuid4(), AsyncMock()
        self.assertEqual(await process_reserved_job(db, job, perform), "quota_refunded")
        perform.assert_not_awaited()
        db.finish_generation.assert_awaited_once_with(str(job), False)

    async def test_success(self):
        db = AsyncMock()
        db.claim_job.return_value = "ok"
        db.finish_generation.return_value = True
        job = uuid4()
        self.assertEqual(await process_reserved_job(db, job, AsyncMock(return_value=None)), "succeeded")
        db.finish_generation.assert_awaited_once_with(str(job), True)

    async def test_failure(self):
        db = AsyncMock()
        db.claim_job.return_value = "ok"
        db.finish_generation.return_value = True
        job = uuid4()
        self.assertEqual(await process_reserved_job(db, job, AsyncMock(side_effect=RuntimeError())), "failed_refunded")
        db.finish_generation.assert_awaited_once_with(str(job), False)

    async def test_refund_settlement_failure_raises(self):
        db = AsyncMock()
        db.claim_job.return_value = "ok"
        db.finish_generation.return_value = False
        with self.assertRaises(RuntimeError):
            await process_reserved_job(db, uuid4(), AsyncMock(side_effect=RuntimeError()))
