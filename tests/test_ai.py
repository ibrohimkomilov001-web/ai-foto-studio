import asyncio
import unittest
from app.ai import DisabledProvider, ImageRequest, ProviderUnavailable

class ProviderTest(unittest.TestCase):
    def test_disabled_provider(self):
        with self.assertRaises(ProviderUnavailable):
            asyncio.run(DisabledProvider().generate(ImageRequest("test")))
