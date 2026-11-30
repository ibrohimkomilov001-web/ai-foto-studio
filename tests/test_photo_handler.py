import unittest
from unittest.mock import AsyncMock, MagicMock, patch
from app.main import photo

class PhotoHandlerTests(unittest.IsolatedAsyncioTestCase):
    async def test_rate_limited(self):
        message = MagicMock()
        message.from_user.id = 123
        message.answer = AsyncMock()
        with patch("app.main.RedisStore") as store:
            store.return_value.allow_request = AsyncMock(return_value=False)
            await photo(message)
        message.answer.assert_awaited_once()
        self.assertIn("3 soniya", message.answer.call_args.args[0])

    async def test_redis_failure(self):
        message = MagicMock()
        message.from_user.id = 123
        message.answer = AsyncMock()
        with patch("app.main.RedisStore", side_effect=KeyError("missing config")):
            await photo(message)
        message.answer.assert_awaited_once()
        self.assertIn("vaqtincha", message.answer.call_args.args[0])

    async def test_disabled_no_credit_reservation(self):
        message = MagicMock()
        message.from_user.id = 123
        message.answer = AsyncMock()
        with patch.dict("os.environ", {"GENERATION_ENABLED": "false"}), patch("app.main.RedisStore") as store, patch("app.main.Database") as db:
            store.return_value.allow_request = AsyncMock(return_value=True)
            await photo(message)
            db.assert_not_called()
        self.assertIn("Kredit yechilmadi", message.answer.call_args.args[0])
