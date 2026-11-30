import unittest
from unittest.mock import patch
from uuid import uuid4
from app.worker import verify_job

class WorkerTests(unittest.TestCase):
    def test_missing_signature(self):
        with self.assertRaises(ValueError):
            verify_job("", b"{}")

    def test_verified_payload(self):
        job = uuid4()
        with patch.dict("os.environ", {"QSTASH_CURRENT_SIGNING_KEY":"a","QSTASH_NEXT_SIGNING_KEY":"b","APP_BASE_URL":"https://example.com"}):
            with patch("app.worker.Receiver") as receiver:
                receiver.return_value.verify.return_value = None
                self.assertEqual(verify_job("signature", ('{"job_id":"'+str(job)+'"}').encode()), job)
                receiver.return_value.verify.assert_called_once()

    def test_invalid_signature(self):
        with patch.dict("os.environ", {"QSTASH_CURRENT_SIGNING_KEY":"a","QSTASH_NEXT_SIGNING_KEY":"b","APP_BASE_URL":"https://example.com"}):
            with patch("app.worker.Receiver") as receiver:
                receiver.return_value.verify.return_value = False
                with self.assertRaises(ValueError):
                    verify_job("bad", b"{}")
