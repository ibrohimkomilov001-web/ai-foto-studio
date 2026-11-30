import base64
import logging
import os
import httpx
from app.ai import ImageRequest, ImageResult, ProviderUnavailable
from app.config import default_model

logger = logging.getLogger("ai_foto_studio")
MAX_SOURCE = 7_000_000
SIGNATURES = ((b"\xff\xd8\xff", "image/jpeg"), (b"\x89PNG\r\n\x1a\n", "image/png"))


def detect_mime(data: bytes) -> str | None:
    for magic, mime in SIGNATURES:
        if data.startswith(magic):
            return mime
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


class GatewayProvider:
    """Vercel AI Gateway (OpenAI-compatible chat completions with image output)."""

    def __init__(self, client: httpx.AsyncClient, model: str | None = None, token: str | None = None):
        self.client = client
        self.model = model or default_model()
        # On Vercel the per-request OIDC token (x-vercel-oidc-token) authenticates AI Gateway without a key.
        self.token = token

    async def generate(self, request: ImageRequest) -> ImageResult:
        key = os.getenv("AI_GATEWAY_API_KEY") or self.token or os.getenv("VERCEL_OIDC_TOKEN")
        if not key or not request.prompt.strip() or len(request.prompt) > 4000:
            raise ProviderUnavailable("Missing configuration or invalid prompt")
        content = [{"type": "text", "text": request.prompt}]
        if request.source:
            mime = detect_mime(request.source)
            if len(request.source) > MAX_SOURCE or mime is None:
                raise ValueError("Only JPEG, PNG or WEBP images up to 7 MB are supported")
            content.append({"type": "image_url", "image_url": {"url": f"data:{mime};base64," + base64.b64encode(request.source).decode("ascii")}})
        try:
            response = await self.client.post(
                "https://ai-gateway.vercel.sh/v1/chat/completions",
                headers={"Authorization": "Bearer " + key},
                json={"model": self.model, "messages": [{"role": "user", "content": content}],
                      "modalities": ["text", "image"], "stream": False},
                timeout=120.0,
            )
            if response.is_error:
                logger.error("AI Gateway HTTP %s: %s", response.status_code, response.text[:500])
            response.raise_for_status()
            message = response.json()["choices"][0]["message"]
            for item in message.get("images", []):
                url = item.get("image_url", {}).get("url", "")
                for mime in ("image/png", "image/jpeg", "image/webp"):
                    prefix = "data:" + mime + ";base64,"
                    if url.startswith(prefix):
                        raw = base64.b64decode(url[len(prefix):], validate=True)
                        if 0 < len(raw) <= 20_000_000:
                            return ImageResult(raw, mime)
            logger.error("AI Gateway returned no image: %s", str(message)[:500])
            raise ProviderUnavailable("No supported image returned")
        except (httpx.HTTPError, ValueError, KeyError, IndexError, TypeError) as exc:
            raise ProviderUnavailable("Image generation failed") from exc


TRANSLATE_MODEL = "google/gemini-2.5-flash-lite"


async def english_prompt(client: httpx.AsyncClient, text: str, token: str | None = None) -> str:
    """Rewrite a prompt in any language as a concise English image prompt (free-tier text model). Falls back to input."""
    key = os.getenv("AI_GATEWAY_API_KEY") or token or os.getenv("VERCEL_OIDC_TOKEN")
    if not key:
        return text
    try:
        response = await client.post(
            "https://ai-gateway.vercel.sh/v1/chat/completions", headers={"Authorization": "Bearer " + key},
            json={"model": os.getenv("AI_TRANSLATE_MODEL", TRANSLATE_MODEL), "max_tokens": 300, "temperature": 0.2,
                  "messages": [{"role": "system", "content": "Translate the user's image description into one concise, "
                                "vivid English prompt for an image generator. Reply with the prompt only."},
                               {"role": "user", "content": text[:1500]}]},
            timeout=20.0)
        response.raise_for_status()
        result = response.json()["choices"][0]["message"]["content"].strip()
        return result[:1000] if result else text
    except (httpx.HTTPError, ValueError, KeyError, IndexError, TypeError, AttributeError):
        return text


class PollinationsProvider:
    """Free, keyless text-to-image (pollinations.ai). Cannot edit photos."""

    def __init__(self, client: httpx.AsyncClient, token: str | None = None):
        self.client = client
        self.token = token

    async def generate(self, request: ImageRequest) -> ImageResult:
        from urllib.parse import quote
        import secrets
        if request.source:
            raise ProviderUnavailable("Pollinations cannot edit photos")
        prompt = await english_prompt(self.client, request.prompt, self.token)
        url = "https://image.pollinations.ai/prompt/" + quote(prompt[:1000], safe="")
        params = {"width": "1024", "height": "1024", "model": os.getenv("POLLINATIONS_MODEL", "flux"),
                  "nologo": "true", "enhance": "true", "seed": str(secrets.randbelow(2**31))}
        import asyncio
        headers = {}
        if os.getenv("POLLINATIONS_TOKEN"):
            headers["Authorization"] = "Bearer " + os.environ["POLLINATIONS_TOKEN"]
        import re
        import time
        deadline = time.monotonic() + float(os.getenv("POLLINATIONS_MAX_WAIT", "100"))
        while True:
            try:
                response = await self.client.get(url, params=params, headers=headers, timeout=90.0,
                                                 follow_redirects=True)
            except httpx.HTTPError as exc:
                raise ProviderUnavailable("Pollinations request failed") from exc
            if response.status_code in (402, 429, 502, 503):
                # Anonymous tier: busy (503) or per-IP limit (402/429) with "Retry after Ns".
                match = re.search(r"[Rr]etry after (\d+)\s*s", response.text)
                wait = min(int(match.group(1)) + 2 if match else 11, 50)
                if time.monotonic() + wait < deadline:
                    await asyncio.sleep(wait)
                    continue
            if response.is_error:
                logger.error("Pollinations HTTP %s: %s", response.status_code, response.text[:300])
                raise ProviderUnavailable(f"Pollinations HTTP {response.status_code}")
            mime = detect_mime(response.content)
            if mime is None or not 0 < len(response.content) <= 20_000_000:
                raise ProviderUnavailable("Pollinations returned no image")
            return ImageResult(response.content, mime)


class FallbackProvider:
    """Try providers in order; the first image wins."""

    def __init__(self, *providers):
        self.providers = providers

    async def generate(self, request: ImageRequest) -> ImageResult:
        last: Exception | None = None
        for provider in self.providers:
            try:
                return await provider.generate(request)
            except (ProviderUnavailable, ValueError) as exc:
                last = exc
        raise ProviderUnavailable("All providers failed") from last


def provider_for(client: httpx.AsyncClient, model: str, has_source: bool, token: str | None = None):
    """Order: free Cloudflare (if configured) -> Gemini via AI Gateway -> free Pollinations (text only).
    AI_TEXT_PROVIDER=gateway|pollinations|cloudflare forces a single provider for text-to-image."""
    gateway = GatewayProvider(client, model, token)
    chain = [CloudflareProvider(client, token)] if cloudflare_configured() else []
    if has_source:
        return FallbackProvider(*chain, gateway)
    mode = os.getenv("AI_TEXT_PROVIDER", "auto").lower()
    if mode == "gateway":
        return gateway
    if mode == "pollinations":
        return PollinationsProvider(client, token)
    if mode == "cloudflare":
        return CloudflareProvider(client, token)
    return FallbackProvider(*chain, gateway, PollinationsProvider(client, token))

def cloudflare_configured() -> bool:
    return bool(os.getenv("CLOUDFLARE_ACCOUNT_ID") and os.getenv("CLOUDFLARE_API_TOKEN"))


def fit_image(data: bytes, max_side: int) -> bytes:
    """Downscale an image to fit max_side x max_side and re-encode it as JPEG."""
    import io
    from PIL import Image, ImageOps
    with Image.open(io.BytesIO(data)) as img:
        img = ImageOps.exif_transpose(img).convert("RGB")
        img.thumbnail((max_side, max_side))
        out = io.BytesIO()
        img.save(out, format="JPEG", quality=92)
        return out.getvalue()


class CloudflareProvider:
    """Cloudflare Workers AI (FLUX.2 klein): free daily allocation, text-to-image and photo editing."""

    def __init__(self, client: httpx.AsyncClient, token: str | None = None):
        self.client = client
        self.token = token
        self.model = os.getenv("CF_IMAGE_MODEL", "@cf/black-forest-labs/flux-2-klein-4b")

    async def generate(self, request: ImageRequest) -> ImageResult:
        import secrets
        account, api_token = os.getenv("CLOUDFLARE_ACCOUNT_ID", ""), os.getenv("CLOUDFLARE_API_TOKEN", "")
        if not account or not api_token:
            raise ProviderUnavailable("Cloudflare is not configured")
        prompt = await english_prompt(self.client, request.prompt, self.token)
        url = f"https://api.cloudflare.com/client/v4/accounts/{account}/ai/run/{self.model}"
        fields = {"prompt": (None, prompt[:2000]), "width": (None, "1024"), "height": (None, "1024"),
                  "seed": (None, str(secrets.randbelow(2**31)))}
        if request.source:
            # FLUX.2 on Workers AI accepts input images up to 512x512.
            fields["input_image_0"] = ("input.jpg", fit_image(request.source, 512), "image/jpeg")
        try:
            response = await self.client.post(url, headers={"Authorization": "Bearer " + api_token},
                                              files=fields, timeout=120.0)
        except httpx.HTTPError as exc:
            raise ProviderUnavailable("Cloudflare request failed") from exc
        if response.is_error:
            logger.error("Cloudflare HTTP %s: %s", response.status_code, response.text[:500])
            raise ProviderUnavailable(f"Cloudflare HTTP {response.status_code}")
        raw = response.content
        if response.headers.get("content-type", "").startswith("application/json"):
            try:
                body = response.json()
                image = (body.get("result") or {}).get("image") or body.get("image")
                raw = base64.b64decode(image, validate=False) if image else b""
            except (ValueError, TypeError, AttributeError):
                raw = b""
        mime = detect_mime(raw)
        if mime is None or not 0 < len(raw) <= 20_000_000:
            logger.error("Cloudflare returned no image: %s", response.text[:300])
            raise ProviderUnavailable("Cloudflare returned no image")
        return ImageResult(raw, mime)
