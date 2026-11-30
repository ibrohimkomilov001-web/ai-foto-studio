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
