from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton

def main_menu():
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🎨 AI rasm yaratish", callback_data="studio:generate")],
        [InlineKeyboardButton(text="📸 AI fotosessiya", callback_data="studio:portrait"), InlineKeyboardButton(text="✨ Sifatni oshirish", callback_data="studio:enhance")],
        [InlineKeyboardButton(text="🖼 Fon almashtirish", callback_data="studio:background"), InlineKeyboardButton(text="👤 Kabinet", callback_data="studio:account")],
    ])
