import asyncio
import io
from aiogram import Bot
from aiogram.exceptions import TelegramRetryAfter
from aiogram.types import BufferedInputFile, InlineKeyboardMarkup
from app.ai import ImageRequest
from app.gateway import GatewayProvider, MAX_SOURCE

EXTENSIONS = {"image/png": "png", "image/jpeg": "jpg", "image/webp": "webp"}


async def _retry(call):
    try:
        return await call()
    except TelegramRetryAfter as exc:
        await asyncio.sleep(min(exc.retry_after, 30))
        return await call()


async def download_source(bot: Bot, file_id: str) -> bytes:
    file = await bot.get_file(file_id)
    if not file.file_path or file.file_size is None or not 0 < file.file_size <= MAX_SOURCE:
        raise ValueError("Invalid source size")
    buffer = io.BytesIO()
    await bot.download_file(file.file_path, destination=buffer, timeout=30)
    source = buffer.getvalue()
    if not 0 < len(source) <= MAX_SOURCE:
        raise ValueError("Invalid downloaded size")
    return source


async def generate_and_deliver(bot: Bot, provider: GatewayProvider, user_id: int, file_id: str | None, prompt: str,
                               caption: str = "Tayyor! AI Foto Studio",
                               markup: InlineKeyboardMarkup | None = None) -> str | None:
    """Generate an image and send it in full quality. Returns the Telegram file_id of the result."""
    if user_id <= 0 or not prompt.strip() or len(prompt) > 4000:
        raise ValueError("Invalid generation input")
    source = await download_source(bot, file_id) if file_id else None
    result = await provider.generate(ImageRequest(prompt=prompt, source=source))
    extension = EXTENSIONS[result.mime_type]
    if not 0 < len(result.data) <= 20_000_000:
        raise ValueError("Invalid result size")
    if len(result.data) <= 10_000_000:
        # Compressed preview for instant viewing; failures here must not lose the result.
        try:
            await _retry(lambda: bot.send_photo(user_id, BufferedInputFile(result.data, filename="preview." + extension)))
        except Exception:
            pass
    sent = await _retry(lambda: bot.send_document(
        user_id, BufferedInputFile(result.data, filename="ai-foto-studio." + extension),
        caption=caption, reply_markup=markup))
    document = getattr(sent, "document", None)
    return getattr(document, "file_id", None)
