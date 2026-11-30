"""Test doubles: an in-memory Redis store and a recording Telegram session."""
import datetime
import json
from typing import Any
from unittest.mock import AsyncMock, MagicMock
from aiogram import Bot
from aiogram.client.session.base import BaseSession
from aiogram.methods import TelegramMethod
from aiogram.types import Chat, ChatMemberLeft, ChatMemberMember, Message, MessageId, User

CHAT = Chat(id=1, type="private")


class FakeStore:
    def __init__(self):
        self.data: dict[str, Any] = {}
        self.allow = True
        self.flood_ok = True

    async def get_json(self, key):
        raw = self.data.get(key)
        return json.loads(raw) if raw else None

    async def set_json(self, key, value, seconds):
        self.data[key] = json.dumps(value)

    async def delete(self, *keys):
        for k in keys:
            self.data.pop(k, None)

    async def once(self, key, seconds):
        if key in self.data:
            return False
        self.data[key] = "1"
        return True

    async def allow_request(self, user_id, seconds=3):
        return self.allow

    async def flood_check(self, user_id, **kwargs):
        return self.flood_ok


class RecordingSession(BaseSession):
    def __init__(self, member_status: str = "member"):
        super().__init__()
        self.calls: list[TelegramMethod] = []
        self.member_status = member_status

    async def close(self):
        pass

    async def stream_content(self, *args, **kwargs):
        yield b""

    async def make_request(self, bot: Bot, method: TelegramMethod, timeout: int | None = None):
        self.calls.append(method)
        name = type(method).__name__
        user = User(id=1, is_bot=False, first_name="U")
        if name == "GetChatMember":
            if self.member_status == "left":
                return ChatMemberLeft(user=user)
            return ChatMemberMember(user=user)
        if name == "CopyMessage":
            return MessageId(message_id=5)
        if name in {"SendMessage", "SendInvoice", "SendDocument", "SendPhoto"}:
            return Message(message_id=10, date=datetime.datetime.now(), chat=CHAT, text="x")
        if name == "GetMe":
            return User(id=99, is_bot=True, first_name="Bot", username="test_bot")
        return True

    def named(self, name: str) -> list[TelegramMethod]:
        return [c for c in self.calls if type(c).__name__ == name]

    def texts(self) -> list[str]:
        return [c.text for c in self.calls if hasattr(c, "text") and isinstance(getattr(c, "text"), str)]


def make_db(**overrides) -> MagicMock:
    db = MagicMock()
    defaults = dict(
        get_settings={"daily_generation_limit": 100}, channels=[], admins=[],
        register_user={"is_new": True, "language": "uz", "is_banned": False, "credits": 3, "referral_pending": False},
        get_credits=3, reserve_job={"status": "ok", "job_id": "00000000-0000-0000-0000-000000000001", "credits": 2},
        packages=[{"id": "start", "title": "Start", "credits": 10, "stars": 50, "premium_days": 0, "active": True}],
        get_package={"id": "start", "title": "Start", "credits": 10, "stars": 50, "premium_days": 0, "active": True},
        user_discount=0, credit_payment={"status": "ok", "credits": 10, "balance": 13},
        user_profile={"credits": 3, "succeeded": 0, "invited": 0, "invited_rewarded": 0, "discount_percent": 0},
        statistics={}, reward_referral=None, create_broadcast="00000000-0000-0000-0000-0000000000bb",
        start_broadcast={"status": "ok", "total": 2}, redeem_promo={"status": "ok", "kind": "credits", "value": 5},
    )
    defaults.update(overrides)
    for name, value in defaults.items():
        setattr(db, name, AsyncMock(return_value=value))
    for name in ("set_setting", "set_language", "set_bot_blocked", "set_banned", "set_broadcast_status"):
        setattr(db, name, AsyncMock())
    return db
