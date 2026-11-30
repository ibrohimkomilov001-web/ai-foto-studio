import os
import unittest
from unittest.mock import AsyncMock, MagicMock, patch
import httpx
from aiogram.exceptions import TelegramForbiddenError
from app.broadcast import parse_buttons, send_batch
from app.config import allowed_models
from app.i18n import TEXTS, t
from app.payments import discounted_price, effective_discount, parse_payload
from app.prompts import KINDS, STYLES, TEMPLATES, BACKGROUNDS, build_prompt
from app.handlers.admin import parse_setting


class I18nTests(unittest.TestCase):
    def test_all_languages_present(self):
        for key, entry in TEXTS.items():
            self.assertEqual(set(entry), {"uz", "ru", "en"}, key)

    def test_placeholders_consistent(self):
        import string
        for key, entry in TEXTS.items():
            fields = [{f for _, f, _, _ in string.Formatter().parse(v) if f} for v in entry.values()]
            self.assertTrue(all(f == fields[0] for f in fields), key)

    def test_fallback_language(self):
        self.assertEqual(t("de", "cancelled"), TEXTS["cancelled"]["uz"])


class PromptTests(unittest.TestCase):
    def test_every_kind_builds(self):
        for kind in KINDS:
            self.assertTrue(build_prompt(kind, "a cat", None))

    def test_options_used(self):
        self.assertIn(STYLES["wedding"][1], build_prompt("photoshoot", "", "wedding"))
        self.assertIn(TEMPLATES["sketch"][1], build_prompt("template", "", "sketch"))
        self.assertIn(BACKGROUNDS["beach"][1], build_prompt("background", "", "beach"))

    def test_unknown_kind(self):
        with self.assertRaises(ValueError):
            build_prompt("hack")


class PaymentTests(unittest.TestCase):
    def test_discount(self):
        self.assertEqual(discounted_price(100, 20), 80)
        self.assertEqual(discounted_price(1, 90), 1)
        self.assertEqual(discounted_price(100, 200), 10)

    def test_effective_discount(self):
        self.assertEqual(effective_discount(10, 25), 25)
        self.assertEqual(effective_discount(0, "bad"), 0)

    def test_payload(self):
        self.assertEqual(parse_payload("pkg:start"), "start")
        self.assertIsNone(parse_payload("pkg:../x"))


class SettingParseTests(unittest.TestCase):
    def test_ranges(self):
        self.assertEqual(parse_setting("user_daily_limit", "10"), 10)
        self.assertEqual(parse_setting("ai_cost_usd", "0,05"), 0.05)
        self.assertEqual(parse_setting("subscription_text", "-"), "")
        for key, raw in (("global_discount", "91"), ("user_daily_limit", "x"), ("unknown", "1")):
            with self.assertRaises(ValueError):
                parse_setting(key, raw)


class ConfigTests(unittest.TestCase):
    def test_allowed_models_include_default(self):
        with patch.dict(os.environ, {"AI_IMAGE_MODEL": "a/b", "AI_ALLOWED_MODELS": "c/d"}):
            self.assertEqual(allowed_models(), ("a/b", "c/d"))


class BroadcastTests(unittest.IsolatedAsyncioTestCase):
    def test_parse_buttons(self):
        markup = parse_buttons("Site | https://example.com ; Chat | https://t.me/x\nOne | https://a.b")
        self.assertEqual([len(r) for r in markup.inline_keyboard], [2, 1])
        with self.assertRaises(ValueError):
            parse_buttons("Bad | javascript:alert(1)")
        self.assertIsNone(parse_buttons(""))

    async def test_send_batch_counts(self):
        bot = MagicMock()
        async def copy(uid, *args, **kwargs):
            if uid == 2:
                raise TelegramForbiddenError(method=MagicMock(), message="blocked")
            if uid == 3:
                raise RuntimeError("x")
        bot.copy_message = AsyncMock(side_effect=copy)
        with patch("app.broadcast.asyncio.sleep", new=AsyncMock()):
            result = await send_batch(bot, 1, 1, None, [1, 2, 3, 4], 0, rate=2)
        self.assertEqual((result["sent"], result["failed"], result["blocked"], result["cursor"]), (2, 1, [2], 4))


class RedisFloodTests(unittest.IsolatedAsyncioTestCase):
    async def test_flood(self):
        from app.redis_store import RedisStore
        counts = iter([5, 21, 70])
        def handler(request):
            if request.url.path.endswith("/pipeline"):
                return httpx.Response(200, json=[{"result": 0}, {"result": next(counts)}, {"result": 1}])
            return httpx.Response(200, json={"result": "OK"})
        with patch.dict(os.environ, {"UPSTASH_REDIS_REST_URL": "https://t.upstash.io", "UPSTASH_REDIS_REST_TOKEN": "x"}):
            async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
                store = RedisStore(client)
                self.assertTrue(await store.flood_check(1))
                self.assertFalse(await store.flood_check(1))
                self.assertFalse(await store.flood_check(1))


class GatewayAuthTests(unittest.IsolatedAsyncioTestCase):
    async def test_oidc_token_used_without_api_key(self):
        import base64
        from app.ai import ImageRequest
        from app.gateway import GatewayProvider
        def handler(request):
            self.assertEqual(request.headers["Authorization"], "Bearer oidc-token")
            return httpx.Response(200, json={"choices": [{"message": {"images": [{"image_url": {
                "url": "data:image/png;base64," + base64.b64encode(b"x").decode()}}]}}]})
        with patch.dict(os.environ, {"AI_GATEWAY_API_KEY": "", "VERCEL_OIDC_TOKEN": ""}):
            async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
                result = await GatewayProvider(client, token="oidc-token").generate(ImageRequest("apple"))
        self.assertEqual(result.data, b"x")

    def test_kv_env_names_accepted(self):
        from app.redis_store import RedisStore
        with patch.dict(os.environ, {"UPSTASH_REDIS_REST_URL": "", "UPSTASH_REDIS_REST_TOKEN": "",
                                     "KV_REST_API_URL": "https://x.upstash.io", "KV_REST_API_TOKEN": "t"}):
            self.assertEqual(RedisStore(httpx.AsyncClient()).url, "https://x.upstash.io")


class PostgresStoreTests(unittest.IsolatedAsyncioTestCase):
    async def test_rpc_mapping(self):
        import json
        from app.redis_store import PostgresStore, make_store
        calls = []
        def handler(request):
            calls.append((request.url.path.rsplit("/", 1)[1], json.loads(request.content)))
            return httpx.Response(200, json=True)
        env = {"SUPABASE_URL": "https://x.supabase.co", "SUPABASE_SECRET_KEY": "k",
               "UPSTASH_REDIS_REST_URL": "", "KV_REST_API_URL": ""}
        with patch.dict(os.environ, env):
            async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
                store = make_store(client)
                self.assertIsInstance(store, PostgresStore)
                self.assertTrue(await store.once("upd:1", 60))
                self.assertTrue(await store.flood_check(5))
                await store.delete("a", "b")
        self.assertEqual(calls[0], ("kv_set_nx", {"p_key": "studio:upd:1", "p_ttl": 60}))
        self.assertEqual(calls[1][0], "kv_flood")
        self.assertEqual(calls[2], ("kv_del", {"p_keys": ["studio:a", "studio:b"]}))


class FreeProviderTests(unittest.IsolatedAsyncioTestCase):
    async def test_fallback_to_pollinations_with_translation(self):
        from app.ai import ImageRequest
        from app.gateway import provider_for
        seen = []
        def handler(request):
            seen.append(request.url.host)
            if request.url.host == "ai-gateway.vercel.sh":
                body = json.loads(request.content)
                if body["model"].endswith("flash-image"):
                    return httpx.Response(403, json={"error": {"message": "Free tier users do not have access"}})
                return httpx.Response(200, json={"choices": [{"message": {"content": "a red apple on a table"}}]})
            self.assertIn("a%20red%20apple", str(request.url))
            return httpx.Response(200, content=b"\xff\xd8\xff\xe0jpeg")
        import json
        with patch.dict(os.environ, {"AI_GATEWAY_API_KEY": "k", "AI_TEXT_PROVIDER": "auto"}):
            async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
                result = await provider_for(client, "google/gemini-2.5-flash-image", False).generate(ImageRequest("qizil olma"))
        self.assertEqual(result.mime_type, "image/jpeg")
        self.assertEqual(seen, ["ai-gateway.vercel.sh", "ai-gateway.vercel.sh", "image.pollinations.ai"])

    def test_photo_jobs_never_use_pollinations(self):
        from app.gateway import CloudflareProvider, GatewayProvider, provider_for
        with patch.dict(os.environ, {"CLOUDFLARE_ACCOUNT_ID": "", "CLOUDFLARE_API_TOKEN": ""}):
            chain = provider_for(httpx.AsyncClient(), "m", True).providers
            self.assertEqual([type(p) for p in chain], [GatewayProvider])
        with patch.dict(os.environ, {"CLOUDFLARE_ACCOUNT_ID": "a", "CLOUDFLARE_API_TOKEN": "t"}):
            chain = provider_for(httpx.AsyncClient(), "m", True).providers
            self.assertEqual([type(p) for p in chain], [CloudflareProvider, GatewayProvider])


class PollinationsRetryTests(unittest.IsolatedAsyncioTestCase):
    async def test_waits_for_free_limit(self):
        from app.ai import ImageRequest
        from app.gateway import PollinationsProvider
        responses = iter([httpx.Response(402, text='{"message":"Free limit reached. Retry after 31s"}'),
                          httpx.Response(200, content=b"\xff\xd8\xff\xe0x")])
        sleep = AsyncMock()
        with patch.dict(os.environ, {"AI_GATEWAY_API_KEY": "", "VERCEL_OIDC_TOKEN": ""}), patch("asyncio.sleep", sleep):
            async with httpx.AsyncClient(transport=httpx.MockTransport(lambda r: next(responses))) as client:
                result = await PollinationsProvider(client).generate(ImageRequest("apple"))
        self.assertEqual(result.mime_type, "image/jpeg")
        sleep.assert_awaited_once_with(33)


class CloudflareTests(unittest.IsolatedAsyncioTestCase):
    def jpeg(self, size):
        import io
        from PIL import Image
        out = io.BytesIO()
        Image.new("RGB", size, (200, 30, 30)).save(out, format="JPEG")
        return out.getvalue()

    async def test_edit_sends_resized_input_and_decodes_json(self):
        import base64
        from PIL import Image
        import io
        from app.ai import ImageRequest
        from app.gateway import CloudflareProvider
        seen = {}
        result_jpeg = self.jpeg((64, 64))
        def handler(request):
            seen["url"] = str(request.url)
            seen["auth"] = request.headers["Authorization"]
            body = request.content
            seen["has_image"] = b'name="input_image_0"' in body
            start = body.index(b"\xff\xd8\xff")
            seen["size"] = Image.open(io.BytesIO(body[start:])).size
            return httpx.Response(200, json={"result": {"image": base64.b64encode(result_jpeg).decode()}, "success": True})
        env = {"CLOUDFLARE_ACCOUNT_ID": "acc", "CLOUDFLARE_API_TOKEN": "tok", "AI_GATEWAY_API_KEY": "", "VERCEL_OIDC_TOKEN": ""}
        with patch.dict(os.environ, env):
            async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
                result = await CloudflareProvider(client).generate(ImageRequest("make it blue", self.jpeg((2000, 1000))))
        self.assertEqual(result.data, result_jpeg)
        self.assertIn("/accounts/acc/ai/run/@cf/black-forest-labs/flux-2-klein-4b", seen["url"])
        self.assertEqual(seen["auth"], "Bearer tok")
        self.assertTrue(seen["has_image"])
        self.assertEqual(seen["size"], (512, 256))

    async def test_error_raises_provider_unavailable(self):
        from app.ai import ImageRequest, ProviderUnavailable
        from app.gateway import CloudflareProvider
        env = {"CLOUDFLARE_ACCOUNT_ID": "acc", "CLOUDFLARE_API_TOKEN": "tok", "AI_GATEWAY_API_KEY": ""}
        with patch.dict(os.environ, env):
            async with httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(429, text="limit"))) as client:
                with self.assertRaises(ProviderUnavailable):
                    await CloudflareProvider(client).generate(ImageRequest("apple"))
