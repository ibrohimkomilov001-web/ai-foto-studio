"""Persistent bottom keyboard. Runs before every other router so a button press always wins over an open step."""
from aiogram import Bot, F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import Message
from app.database import Database
from app.keyboards import menu_actions

router = Router(name="menu")
router.message.filter(F.chat.type == "private")
ACTIONS = menu_actions()


@router.message(F.text.in_(set(ACTIONS)))
async def menu_button(message: Message, state: FSMContext, db: Database, bot: Bot, settings: dict,
                      lang: str = "uz"):
    action = ACTIONS[message.text]
    await state.clear()
    user_id = message.from_user.id
    if action.startswith("gen:"):
        from app.handlers.generation import start_kind
        await start_kind(message, state, settings, lang, action[4:])
    elif action == "u:account":
        from app.handlers.user import send_account
        await send_account(message, user_id, db, lang)
    elif action == "u:buy":
        from app.handlers.payments import send_packages
        await send_packages(message, user_id, db, settings, lang)
    elif action == "u:referral":
        from app.handlers.user import send_referral
        await send_referral(message, user_id, db, bot, settings, lang)
    elif action == "u:help":
        from app.handlers.user import send_help
        await send_help(message, lang)
