import io
from aiogram import Bot
from aiogram.types import BufferedInputFile
from app.ai import ImageRequest
from app.gateway import GatewayProvider

async def generate_and_deliver(bot: Bot, provider: GatewayProvider, user_id: int, file_id: str, prompt: str) -> None:
    if user_id <= 0 or not file_id or not prompt.strip() or len(prompt) > 2000:
        raise ValueError("Invalid generation input")
    file = await bot.get_file(file_id)
    if not file.file_path or file.file_size is None or not 0 < file.file_size <= 4_000_000:
        raise ValueError("Invalid source size")
    buffer = io.BytesIO()
    await bot.download_file(file.file_path, destination=buffer, timeout=30)
    source = buffer.getvalue()
    if not 0 < len(source) <= 4_000_000:
        raise ValueError("Invalid downloaded size")
    result = await provider.generate(ImageRequest(prompt=prompt, source=source))
    extensions = {"image/png": "png", "image/jpeg": "jpg", "image/webp": "webp"}
    extension = extensions[result.mime_type]
    if not 0 < len(result.data) <= 10_000_000:
        raise ValueError("Invalid result size")
    await bot.send_document(user_id, BufferedInputFile(result.data, filename="studio."+extension), caption="Tayyor! AI Foto Studio")
