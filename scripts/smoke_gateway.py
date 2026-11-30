import asyncio
import pathlib
import httpx
from app.ai import ImageRequest
from app.gateway import GatewayProvider

async def main():
    async with httpx.AsyncClient() as client:
        result = await GatewayProvider(client).generate(ImageRequest("A small red apple on a white table"))
    ext = {"image/png": "png", "image/jpeg": "jpg", "image/webp": "webp"}[result.mime_type]
    pathlib.Path("smoke-result." + ext).write_bytes(result.data)

if __name__ == "__main__":
    asyncio.run(main())
