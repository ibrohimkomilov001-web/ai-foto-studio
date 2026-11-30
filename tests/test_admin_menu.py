import unittest
from unittest.mock import AsyncMock, MagicMock, patch
from app.main import admin_action
from aiogram.types import Message

class AdminMenuTests(unittest.IsolatedAsyncioTestCase):
    def query(self):
        query = MagicMock()
        query.message = MagicMock(spec=Message)
        query.message.chat.type = "private"
        query.message.answer = AsyncMock()
        query.answer = AsyncMock()
        query.from_user.id = 123
        query.data = "admin:limit"
        return query

    async def test_denied(self):
        query = self.query()
        with patch("app.main.is_admin", return_value=False), patch("app.main.Database") as db:
            await admin_action(query)
            db.assert_not_called()
        query.answer.assert_awaited_once_with("Ruxsat yo‘q.", show_alert=True)

    async def test_limit(self):
        query = self.query()
        with patch("app.main.is_admin", return_value=True), patch("app.main.Database") as db:
            db.return_value.daily_limit = AsyncMock(return_value=20)
            await admin_action(query)
        self.assertIn("20", query.message.answer.call_args.args[0])
