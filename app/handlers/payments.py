import logging
from aiogram import Bot, F, Router
from aiogram.types import CallbackQuery, LabeledPrice, Message, PreCheckoutQuery
from app.database import Database
from app.i18n import t
from app.keyboards import back_menu, main_menu, packages_menu
from app.monitoring import report_error
from app.payments import discounted_price, effective_discount, parse_payload
from app.redis_store import RedisStore
from app.runtime import invalidate_profile

logger = logging.getLogger("ai_foto_studio")
router = Router(name="payments")


@router.callback_query(F.data == "u:buy")
async def show_packages(query: CallbackQuery, db: Database, settings: dict, lang: str = "uz"):
    await query.answer()
    await send_packages(query.message, query.from_user.id, db, settings, lang)


async def send_packages(message: Message, user_id: int, db: Database, settings: dict, lang: str):
    packages = await db.packages()
    if not packages:
        await message.answer(t(lang, "no_packages"), reply_markup=back_menu(lang))
        return
    discount = effective_discount(await db.user_discount(user_id), settings.get("global_discount"))
    note = t(lang, "discount_note", percent=discount) if discount else ""
    await message.answer(t(lang, "buy_title", discount=note), reply_markup=packages_menu(lang, packages, discount))


@router.callback_query(F.data.startswith("buy:"))
async def buy(query: CallbackQuery, db: Database, bot: Bot, settings: dict, lang: str = "uz"):
    package = await db.get_package(query.data.split(":", 1)[1])
    await query.answer()
    if not package or not package["active"]:
        await query.message.answer(t(lang, "no_packages"), reply_markup=back_menu(lang))
        return
    discount = effective_discount(await db.user_discount(query.from_user.id), settings.get("global_discount"))
    price = discounted_price(int(package["stars"]), discount)
    description = t(lang, "invoice_desc", credits=package["credits"])
    if package.get("premium_days"):
        description += t(lang, "invoice_premium", days=package["premium_days"])
    await bot.send_invoice(
        chat_id=query.from_user.id, title=f"AI Foto Studio — {package['title']}"[:32], description=description[:255],
        payload=f"pkg:{package['id']}", currency="XTR", provider_token="",
        prices=[LabeledPrice(label=f"{package['credits']} credits", amount=price)])


@router.pre_checkout_query()
async def pre_checkout(query: PreCheckoutQuery, db: Database, settings: dict, lang: str = "uz"):
    package_id = parse_payload(query.invoice_payload)
    package = await db.get_package(package_id) if package_id else None
    if query.currency != "XTR" or not package or not package["active"]:
        await query.answer(ok=False, error_message=t(lang, "checkout_changed"))
        return
    discount = effective_discount(await db.user_discount(query.from_user.id), settings.get("global_discount"))
    if query.total_amount != discounted_price(int(package["stars"]), discount):
        await query.answer(ok=False, error_message=t(lang, "checkout_changed"))
        return
    await query.answer(ok=True)


@router.message(F.successful_payment)
async def successful_payment(message: Message, db: Database, store: RedisStore, bot: Bot, lang: str = "uz"):
    payment = message.successful_payment
    package_id = parse_payload(payment.invoice_payload) or "unknown"
    # Raising here makes the webhook return 500 so Telegram redelivers; credit_payment is idempotent.
    result = await db.credit_payment(payment.telegram_payment_charge_id, message.from_user.id, package_id,
                                     payment.total_amount)
    await invalidate_profile(store, message.from_user.id)
    status = result.get("status")
    if status == "ok":
        await message.answer(t(lang, "paid", credits=result["credits"], balance=result["balance"]),
                             reply_markup=main_menu(lang))
    elif status == "unknown_package":
        await message.answer(t(lang, "paid_unknown"))
        await report_error(bot, store, "payment with unknown package",
                           RuntimeError(f"charge={payment.telegram_payment_charge_id} user={message.from_user.id}"))
