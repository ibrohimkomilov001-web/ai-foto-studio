import base64
import os
import httpx
from app.ai import ImageRequest, ImageResult, ProviderUnavailable

class GatewayProvider:
    def __init__(self, client: httpx.AsyncClient):
        self.client = client

    async def generate(self, request: ImageRequest) -> ImageResult:
        key = os.getenv("AI_GATEWAY_API_KEY")
        if not key or not request.prompt.strip() or len(request.prompt) > 2000:
            raise ProviderUnavailable("Missing configuration or invalid prompt")
        content = [{"type": "text", "text": request.prompt}]
        if request.source:
            if len(request.source) > 4_000_000 or not request.source.startswith(b"\xff\xd8\xff"):
                raise ValueError("Only JPEG images up to 4 MB are supported")
            content.append({"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + base64.b64encode(request.source).decode("ascii")}})
        try:
            response = await self.client.post(
                "https://ai-gateway.vercel.sh/v1/chat/completions",
                headers={"Authorization": "Bearer " + key},
                json={"model": os.getenv("AI_IMAGE_MODEL", "google/gemini-2.5-flash-image"),
                      "messages": [{"role": "user", "content": content}],
                      "modalities": ["text", "image"], "stream": False},
                timeout=90.0,
            )
            response.raise_for_status()
            message = response.json()["choices"][0]["message"]
            for item in message.get("images", []):
                url = item.get("image_url", {}).get("url", "")
                for mime in ("image/png", "image/jpeg", "image/webp"):
                    prefix = "data:" + mime + ";base64,"
                    if url.startswith(prefix):
                        raw = base64.b64decode(url[len(prefix):], validate=True)
                        if 0 < len(raw) <= 10_000_000:
                            return ImageResult(raw, mime)
            raise ProviderUnavailable("No supported image returned")
        except (httpx.HTTPError, ValueError, KeyError, IndexError, TypeError) as exc:
            raise ProviderUnavailable("Image generation failed") from exc
