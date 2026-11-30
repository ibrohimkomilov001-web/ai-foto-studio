import unittest
from unittest.mock import AsyncMock, MagicMock, patch
from app.main import admin_limit

class AdminLimitTests(unittest.IsolatedAsyncioTestCase):
    async def test_denied(self):
        msg = MagicMock()
        msg.chat.type = "private"
        msg.answer = AsyncMock()
        with patch("app.main.is_admin", return_value=False), patch("app.main.Database") as db:
            await admin_limit(msg)
            db.assert_not_called()

    async def test_set(self):
        msg = MagicMock()
        msg.chat.type = "private"
        msg.text = "/limit 10"
        msg.answer = AsyncMock()
        with patch("app.main.is_admin", return_value=True), patch("app.main.Database") as db:
            db.return_value.set_daily_limit = AsyncMock()
            db.return_value.daily_limit = AsyncMock(return_value=10)
            await admin_limit(msg)
            db.return_value.set_daily_limit.assert_awaited_once_with(10)

    async def test_invalid(self):
        msg = MagicMock()
        msg.chat.type = "private"
        msg.text = "/limit -1"
        msg.answer = AsyncMock()
        with patch("app.main.is_admin", return_value=True), patch("app.main.Database") as db:
            await admin_limit(msg)
            db.assert_not_called()
