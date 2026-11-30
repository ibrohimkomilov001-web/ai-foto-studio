import unittest
from unittest.mock import AsyncMock, MagicMock, patch
from fastapi import HTTPException
from app.main import expire, recover

class MaintenanceTests(unittest.IsolatedAsyncioTestCase):
    async def test_unauthorized(self):
        request = MagicMock(headers={})
        with patch.dict("os.environ", {"CRON_SECRET": "test-secret"}), patch("app.main.Database") as db:
            with self.assertRaises(HTTPException) as err:
                await expire(request)
            self.assertEqual(err.exception.status_code, 403)
            db.assert_not_called()

    async def test_authorized(self):
        request = MagicMock(headers={"Authorization": "Bearer test-secret"})
        with patch.dict("os.environ", {"CRON_SECRET": "test-secret"}), patch("app.main.Database") as db:
            db.return_value.expire_queued_jobs = AsyncMock(return_value=2)
            self.assertEqual(await expire(request), {"expired": 2})

    async def test_non_admin(self):
        msg = MagicMock()
        msg.chat.type = "private"
        msg.from_user.id = 123
        msg.answer = AsyncMock()
        with patch("app.main.is_admin", return_value=False), patch("app.main.Database") as db:
            await recover(msg)
            db.assert_not_called()
