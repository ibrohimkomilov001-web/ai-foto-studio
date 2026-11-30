import os
import unittest
from unittest.mock import patch
from app.config import is_admin

class AdminTests(unittest.TestCase):
    def test_allowlist(self):
        with patch.dict(os.environ, {"ADMIN_IDS": "123,456"}):
            self.assertTrue(is_admin(123))
            self.assertFalse(is_admin(789))

    def test_invalid_config(self):
        with patch.dict(os.environ, {"ADMIN_IDS": "123,invalid"}):
            self.assertFalse(is_admin(123))
