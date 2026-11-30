from aiogram import F, Router
from aiogram.types import Message
from app.i18n import t
from app.keyboards import main_menu

router = Router(name="fallback")
router.message.filter(F.chat.type == "private")


@router.message()
async def unknown(message: Message, lang: str = "uz"):
    await message.answer(t(lang, "unknown"), reply_markup=main_menu(lang))
