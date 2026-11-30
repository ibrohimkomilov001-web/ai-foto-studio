import os
import unittest
from unittest.mock import AsyncMock, patch
from fastapi.testclient import TestClient
from app import main as app_main
from tests.helpers import FakeStore

ENV = {"TELEGRAM_WEBHOOK_SECRET": "s3cret", "BOT_TOKEN": "42:TEST", "CRON_SECRET": "cron-secret-0123456789"}


class WebhookTests(unittest.TestCase):
    def setUp(self):
        self.env = patch.dict(os.environ, ENV)
        self.env.start()
        self.client = TestClient(app_main.app)
        self.store = FakeStore()

    def tearDown(self):
        self.env.stop()

    def post(self, body, secret="s3cret"):
        return self.client.post("/api/telegram", json=body, headers={"X-Telegram-Bot-Api-Secret-Token": secret})

    def test_rejects_bad_secret(self):
        self.assertEqual(self.post({"update_id": 1}, secret="nope").status_code, 403)

    def test_duplicate_updates_processed_once(self):
        dp = AsyncMock()
        with patch("app.main.RedisStore", return_value=self.store), patch("app.main.Database"), \
                patch("app.main.dispatcher", return_value=dp):
            self.assertEqual(self.post({"update_id": 10}).json(), {"ok": True})
            self.assertEqual(self.post({"update_id": 10}).json(), {"ok": True})
        self.assertEqual(dp.feed_update.await_count, 1)

    def test_failure_allows_redelivery(self):
        dp = AsyncMock()
        dp.feed_update.side_effect = RuntimeError("payment db down")
        client = TestClient(app_main.app, raise_server_exceptions=False)
        with patch("app.main.RedisStore", return_value=self.store), patch("app.main.Database"), \
                patch("app.main.dispatcher", return_value=dp):
            response = client.post("/api/telegram", json={"update_id": 11},
                                   headers={"X-Telegram-Bot-Api-Secret-Token": "s3cret"})
        self.assertEqual(response.status_code, 500)
        self.assertNotIn("upd:11", self.store.data)

    def test_health_has_no_side_effects(self):
        with patch.dict(os.environ, {"BOOTSTRAP_TELEGRAM": "true"}):
            self.assertEqual(self.client.get("/").json(), {"status": "ok"})

    def test_cron_requires_secret(self):
        self.assertEqual(self.client.get("/api/maintenance/daily").status_code, 403)
        with patch("app.main.Database") as db, patch("app.main.configure_telegram", AsyncMock(return_value={"telegram": "ok"})):
            db.return_value.expire_queued_jobs = AsyncMock(return_value=1)
            db.return_value.cleanup_old_data = AsyncMock(return_value={"anonymized_generations": 0})
            response = self.client.get("/api/maintenance/daily", headers={"Authorization": "Bearer cron-secret-0123456789"})
        self.assertEqual(response.json(), {"expired": 1, "cleanup": {"anonymized_generations": 0}, "telegram": "ok"})

    def test_setup_requires_strong_secret(self):
        with patch.dict(os.environ, {"CRON_SECRET": "short", "SETUP_SECRET": ""}):
            self.assertEqual(self.client.post("/api/maintenance/setup", headers={"Authorization": "Bearer short"}).status_code, 403)
        with patch("app.main.configure_telegram", AsyncMock(return_value={"telegram": "ok"})):
            response = self.client.post("/api/maintenance/setup", headers={"Authorization": "Bearer cron-secret-0123456789"})
        self.assertEqual(response.json(), {"telegram": "ok"})


class LegalPagesTests(unittest.TestCase):
    def test_pages(self):
        client = TestClient(app_main.app)
        for path in ("/privacy", "/terms"):
            response = client.get(path)
            self.assertEqual(response.status_code, 200)
            self.assertIn("AI Foto Studio", response.text)
