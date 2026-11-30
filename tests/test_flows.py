import datetime
import os
import unittest
from unittest.mock import AsyncMock, patch
from aiogram import Bot
from aiogram.client.default import DefaultBotProperties
from aiogram.types import Update
from app import main as app_main
from app import runtime
from tests.helpers import FakeStore, RecordingSession, make_db

ENV = {"ADMIN_IDS": "777", "GENERATION_ENABLED": "true", "BOT_USERNAME": "test_bot",
       "QSTASH_TOKEN": "q", "QSTASH_CURRENT_SIGNING_KEY": "k", "APP_BASE_URL": "https://example.com"}


def message_update(update_id: int, text: str | None = None, user_id: int = 1, **extra) -> Update:
    message = {"message_id": update_id, "date": int(datetime.datetime.now().timestamp()),
               "chat": {"id": user_id, "type": "private"},
               "from": {"id": user_id, "is_bot": False, "first_name": "U", "language_code": "uz"}}
    if text is not None:
        message["text"] = text
    message.update(extra)
    return Update.model_validate({"update_id": update_id, "message": message})


def callback_update(update_id: int, data: str, user_id: int = 1) -> Update:
    return Update.model_validate({"update_id": update_id, "callback_query": {
        "id": str(update_id), "chat_instance": "c", "data": data,
        "from": {"id": user_id, "is_bot": False, "first_name": "U"},
        "message": {"message_id": 1, "date": 0, "chat": {"id": user_id, "type": "private"}, "text": "menu"}}})


class FlowTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        runtime._local.update(at=0.0, value=None)
        self.env = patch.dict(os.environ, ENV)
        self.env.start()
        self.store = FakeStore()
        self.session = RecordingSession()
        self.bot = Bot("42:TEST", session=self.session, default=DefaultBotProperties(parse_mode="HTML"))
        self.http = AsyncMock()

    def tearDown(self):
        self.env.stop()

    async def feed(self, update: Update, db):
        with patch("app.fsm_storage.UpstashStorage._store", return_value=self.store):
            await app_main.dispatcher().feed_update(self.bot, update, db=db, store=self.store, http=self.http)

    async def test_start_registers_with_referral(self):
        db = make_db()
        await self.feed(message_update(1, "/start ref_555"), db)
        db.register_user.assert_awaited_once()
        self.assertEqual(db.register_user.call_args.args[-1], 555)
        self.assertIn("AI Foto Studio", self.session.texts()[-1])

    async def test_start_shows_persistent_reply_keyboard(self):
        from aiogram.types import ReplyKeyboardMarkup
        db = make_db()
        await self.feed(message_update(50, "/start"), db)
        markup = self.session.named("SendMessage")[-1].reply_markup
        self.assertIsInstance(markup, ReplyKeyboardMarkup)
        self.assertTrue(markup.is_persistent)
        self.assertEqual(markup.keyboard[0][0].text, "🎨 Matndan rasm")

    async def test_reply_button_overrides_open_step(self):
        db = make_db()
        await self.feed(callback_update(51, "u:promo"), db)
        await self.feed(message_update(52, "🎨 Matndan rasm"), db)
        db.redeem_promo.assert_not_awaited()
        self.assertIn("Qanday rasm", self.session.texts()[-1])
        with patch("app.handlers.generation.JobPublisher") as publisher:
            publisher.return_value.publish = AsyncMock(return_value="m1")
            await self.feed(message_update(53, "a cat in space"), db)
        self.assertEqual(db.reserve_job.call_args.args[3], "generate")

    async def test_reply_button_other_language(self):
        db = make_db()
        await self.feed(message_update(54, "💎 Купить кредиты"), db)
        self.assertEqual(self.session.named("SendMessage")[-1].reply_markup.inline_keyboard[0][0].callback_data, "buy:start")

    async def test_banned_user_is_blocked(self):
        db = make_db(register_user={"language": "uz", "is_banned": True})
        await self.feed(message_update(2, "/start"), db)
        self.assertIn("bloklangan", self.session.texts()[-1])
        db.get_credits.assert_not_awaited()

    async def test_maintenance_blocks_users_not_admins(self):
        db = make_db(get_settings={"maintenance": True})
        await self.feed(message_update(3, "/start"), db)
        self.assertIn("texnik", self.session.texts()[-1].lower())
        await self.feed(message_update(4, "/admin", user_id=777), db)
        self.assertIn("Admin panel", self.session.texts()[-1])

    async def test_forced_subscription(self):
        self.session.member_status = "left"
        db = make_db(get_settings={"subscription_enabled": True},
                     channels=[{"chat_id": -1001, "title": "News", "username": "news", "invite_link": None, "enabled": True}])
        await self.feed(message_update(5, "/start"), db)
        last = self.session.named("SendMessage")[-1]
        self.assertIn("obuna", last.text)
        self.assertEqual(last.reply_markup.inline_keyboard[-1][0].callback_data, "sub:check")
        self.session.member_status = "member"
        await self.feed(callback_update(6, "sub:check"), db)
        self.assertIn("menyu", self.session.texts()[-1].lower())

    async def test_referral_reward_after_gate(self):
        db = make_db(register_user={"language": "uz", "is_banned": False, "referral_pending": True}, reward_referral=555)
        await self.feed(message_update(7, "/start"), db)
        db.reward_referral.assert_awaited_once_with(1)
        self.assertTrue(any(c.chat_id == 555 for c in self.session.named("SendMessage")))

    async def test_text_to_image_flow(self):
        db = make_db()
        with patch("app.handlers.generation.JobPublisher") as publisher:
            publisher.return_value.publish = AsyncMock(return_value="m1")
            await self.feed(callback_update(8, "gen:generate"), db)
            await self.feed(message_update(9, "a red apple on a table"), db)
            publisher.return_value.publish.assert_awaited_once()
        args = db.reserve_job.call_args.args
        self.assertEqual(args[3], "generate")
        self.assertIsNone(args[4])
        self.assertIn("red apple", args[5])
        self.assertIn("navbat", self.session.texts()[-1])

    async def test_inline_generation_without_queue(self):
        db = make_db()
        with patch.dict(os.environ, {"QSTASH_TOKEN": ""}), patch("app.worker.run_job", new=AsyncMock(return_value="succeeded")) as run, \
                patch("app.handlers.generation.JobPublisher") as publisher:
            await self.feed(callback_update(40, "gen:generate"), db)
            await self.feed(message_update(41, "a red apple on a table"), db)
            publisher.assert_not_called()
        run.assert_awaited_once()

    async def test_photo_with_caption_is_edit(self):
        db = make_db()
        photo = [{"file_id": "F1", "file_unique_id": "u", "width": 10, "height": 10, "file_size": 1000}]
        with patch("app.handlers.generation.JobPublisher") as publisher:
            publisher.return_value.publish = AsyncMock(return_value="m1")
            await self.feed(message_update(10, None, photo=photo, caption="make it brighter"), db)
        self.assertEqual(db.reserve_job.call_args.args[3:5], ("edit", "F1"))

    async def test_no_credits_shows_packages(self):
        db = make_db(reserve_job={"status": "no_credits", "cost": 2, "credits": 0})
        await self.feed(callback_update(11, "gen:generate"), db)
        await self.feed(message_update(12, "sunset over mountains"), db)
        last = self.session.named("SendMessage")[-1]
        self.assertIn("Kredit yetarli emas", last.text)
        self.assertEqual(last.reply_markup.inline_keyboard[0][0].callback_data, "buy:start")

    async def test_generation_disabled_by_env(self):
        db = make_db()
        with patch.dict(os.environ, {"GENERATION_ENABLED": "false"}):
            await self.feed(callback_update(13, "gen:generate"), db)
            await self.feed(message_update(14, "sunset over mountains"), db)
        db.reserve_job.assert_not_awaited()

    async def test_buy_and_checkout(self):
        db = make_db()
        await self.feed(callback_update(15, "buy:start"), db)
        invoice = self.session.named("SendInvoice")[-1]
        self.assertEqual((invoice.currency, invoice.prices[0].amount, invoice.payload), ("XTR", 50, "pkg:start"))
        def checkout(update_id, amount):
            return Update.model_validate({"update_id": update_id, "pre_checkout_query": {
                "id": "q", "from": {"id": 1, "is_bot": False, "first_name": "U"}, "currency": "XTR",
                "total_amount": amount, "invoice_payload": "pkg:start"}})
        await self.feed(checkout(16, 49), db)
        self.assertFalse(self.session.named("AnswerPreCheckoutQuery")[-1].ok)
        await self.feed(checkout(17, 50), db)
        self.assertTrue(self.session.named("AnswerPreCheckoutQuery")[-1].ok)

    async def test_successful_payment_credits_and_retries_on_failure(self):
        payment = {"currency": "XTR", "total_amount": 50, "invoice_payload": "pkg:start",
                   "telegram_payment_charge_id": "CH1", "provider_payment_charge_id": "p"}
        db = make_db()
        await self.feed(message_update(18, None, successful_payment=payment), db)
        db.credit_payment.assert_awaited_once_with("CH1", 1, "start", 50)
        self.assertIn("+10", self.session.texts()[-1])
        failing = make_db()
        failing.credit_payment = AsyncMock(side_effect=RuntimeError("db down"))
        with self.assertRaises(RuntimeError):
            await self.feed(message_update(19, None, successful_payment=payment), failing)

    async def test_admin_denied_for_regular_user(self):
        db = make_db()
        await self.feed(message_update(20, "/admin"), db)
        self.assertEqual(self.session.texts()[-1], "Ruxsat yo‘q.")
        await self.feed(callback_update(21, "adm:stats"), db)
        db.statistics.assert_not_awaited()

    async def test_admin_setting_flow(self):
        db = make_db()
        await self.feed(callback_update(22, "set:user_daily_limit", user_id=777), db)
        await self.feed(message_update(23, "50", user_id=777), db)
        db.set_setting.assert_awaited_once_with("user_daily_limit", 50)

    async def test_admin_rejects_out_of_range_setting(self):
        db = make_db()
        await self.feed(callback_update(24, "set:global_discount", user_id=777), db)
        await self.feed(message_update(25, "95", user_id=777), db)
        db.set_setting.assert_not_awaited()

    async def test_broadcast_flow(self):
        db = make_db()
        await self.feed(callback_update(26, "bc:new", user_id=777), db)
        await self.feed(message_update(27, "Hello everyone", user_id=777), db)
        await self.feed(message_update(28, "Channel | https://t.me/news", user_id=777), db)
        db.create_broadcast.assert_awaited_once()
        self.assertEqual(len(self.session.named("CopyMessage")), 1)
        markup = db.create_broadcast.call_args.args[3]
        self.assertEqual(markup["inline_keyboard"][0][0]["url"], "https://t.me/news")
        with patch("app.handlers.admin.JobPublisher") as publisher:
            publisher.return_value.publish_broadcast = AsyncMock(return_value="m")
            await self.feed(callback_update(29, "bc:go:00000000-0000-0000-0000-0000000000bb", user_id=777), db)
            publisher.return_value.publish_broadcast.assert_awaited_once()

    async def test_promo_redeem(self):
        db = make_db()
        await self.feed(callback_update(30, "u:promo"), db)
        await self.feed(message_update(31, "gift5"), db)
        db.redeem_promo.assert_awaited_once_with(1, "GIFT5")
        self.assertIn("+5", self.session.texts()[-1])

    async def test_language_change(self):
        db = make_db()
        await self.feed(callback_update(32, "lang:ru"), db)
        db.set_language.assert_awaited_once_with(1, "ru")
        self.assertIn("Главное меню", self.session.texts()[-1])

    async def test_flood_is_dropped(self):
        db = make_db()
        self.store.flood_ok = False
        await self.feed(message_update(33, "/start"), db)
        self.assertEqual(self.session.calls, [])

    async def test_blocked_bot_marks_user(self):
        db = make_db()
        update = Update.model_validate({"update_id": 34, "my_chat_member": {
            "chat": {"id": 1, "type": "private"}, "from": {"id": 1, "is_bot": False, "first_name": "U"}, "date": 0,
            "old_chat_member": {"status": "member", "user": {"id": 99, "is_bot": True, "first_name": "B"}},
            "new_chat_member": {"status": "kicked", "until_date": 0, "user": {"id": 99, "is_bot": True, "first_name": "B"}}}})
        await self.feed(update, db)
        db.set_bot_blocked.assert_awaited_once_with([1], True)
