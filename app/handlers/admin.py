"""Button-driven admin panel. Every handler re-checks permissions; ADMIN_IDS are super administrators."""
import html
import logging
import re
from datetime import datetime, timedelta, timezone
from uuid import UUID
import httpx
from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramAPIError
from aiogram.filters import Command, CommandObject
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message, Update
from app.broadcast import parse_buttons
from app.config import ALL_PERMISSIONS, allowed_models, default_model
from app.database import Database
from app.i18n import t
from app.keyboards import admin_back, admin_kb, admin_menu
from app.queue import JobPublisher, qstash_configured
from app.redis_store import RedisStore
from app.runtime import active_model, invalidate, invalidate_profile

logger = logging.getLogger("ai_foto_studio")
router = Router(name="admin")
router.message.filter(F.chat.type == "private")

INT_SETTINGS = {
    "daily_generation_limit": (0, 100000, "Kunlik umumiy generatsiya limiti"),
    "user_daily_limit": (0, 1000, "Foydalanuvchi kunlik limiti"),
    "premium_daily_limit": (0, 5000, "Premium kunlik limiti"),
    "max_active_jobs": (1, 10, "Bir vaqtdagi vazifalar (foydalanuvchiga)"),
    "welcome_bonus": (0, 1000, "Yangi foydalanuvchi bonusi"),
    "referral_bonus": (0, 1000, "Taklif qiluvchiga bonus"),
    "referral_new_bonus": (0, 1000, "Taklif qilinganga bonus"),
    "referral_daily_cap": (0, 1000, "Kunlik referal bonus limiti"),
    "global_discount": (0, 90, "Umumiy chegirma (%)"),
    "retention_days": (1, 365, "Ma’lumot saqlash muddati (kun)"),
    **{f"cost_{k}": (0, 100, f"Narx: {k}") for k in
       ("generate", "edit", "photoshoot", "enhance", "background", "remove_bg", "restore", "template")},
}
FLOAT_SETTINGS = {"ai_cost_usd": (0.0, 10.0, "Bitta rasm AI narxi (USD)")}
TEXT_SETTINGS = {"subscription_text": (0, 1000, "Majburiy obuna xabari")}
BOOL_SETTINGS = {"generation_enabled": "AI generatsiya", "maintenance": "Texnik rejim",
                 "subscription_enabled": "Majburiy obuna"}
SECTION_PERMS = {"stats": "stats", "users": "users", "payments": "payments", "packages": "payments", "promo": "promo",
                 "referrals": "referrals", "channels": "channels", "broadcast": "broadcast", "ai": "settings",
                 "settings": "settings", "admins": "super", "recover": "settings", "home": None}


class Adm(StatesGroup):
    search = State()
    credit = State()
    setting = State()
    package = State()
    promo = State()
    channel = State()
    admin = State()
    bc_message = State()
    bc_buttons = State()


def can(perms: frozenset, need: str | None) -> bool:
    return bool(perms) and (need is None or need in perms)


def flag(value) -> str:
    return "✅ yoqilgan" if value else "❌ o‘chirilgan"


async def deny_message(message: Message, perms: frozenset, need: str | None) -> bool:
    if can(perms, need):
        return False
    await message.answer("Ruxsat yo‘q.")
    return True


async def deny_query(query: CallbackQuery, perms: frozenset, need: str | None) -> bool:
    if can(perms, need):
        return False
    await query.answer("Ruxsat yo‘q.", show_alert=True)
    return True


# ---------------- entry points ----------------
@router.message(Command("admin"))
async def admin(message: Message, state: FSMContext, perms: frozenset = frozenset()):
    if await deny_message(message, perms, None):
        return
    await state.clear()
    await message.answer("🛠 <b>AI Foto Studio — Admin panel</b>\nBo‘limni tanlang:", reply_markup=admin_menu(perms))


@router.callback_query(F.data.startswith("adm:"))
async def section(query: CallbackQuery, state: FSMContext, db: Database, store: RedisStore, bundle: dict,
                  perms: frozenset = frozenset()):
    name = query.data.split(":", 1)[1]
    if name not in SECTION_PERMS or await deny_query(query, perms, SECTION_PERMS[name]):
        if name not in SECTION_PERMS:
            await query.answer()
        return
    await query.answer()
    await state.clear()
    if name == "users":
        await state.set_state(Adm.search)
    text, markup = await render_section(name, db, store, bundle, perms)
    await query.message.answer(text, reply_markup=markup, disable_web_page_preview=True)


async def render_section(name: str, db: Database, store: RedisStore, bundle: dict, perms: frozenset):
    s = bundle.get("settings", {})
    if name == "home":
        return "🛠 <b>Admin panel</b>", admin_menu(perms)
    if name == "stats":
        return stats_text(await db.statistics(), s), admin_kb([[("🔄 Yangilash", "adm:stats")]])
    if name == "users":
        return ("🔎 Foydalanuvchi ID raqami yoki @username yuboring.\n"
                "Buyruqlar: /balance ID, /credits ID ±MIQDOR"), admin_back()
    if name == "payments":
        rows = await db.recent_payments(10)
        lines = ["💳 <b>So‘nggi to‘lovlar</b>"] + [
            f"{'↩️' if r['status'] == 'refunded' else '✅'} <code>{r['telegram_id']}</code> · {r['stars']}⭐ → "
            f"{r['credits']}💎 · {r['created_at'][:16].replace('T', ' ')}\n   <code>{html.escape(r['telegram_charge_id'])}</code>"
            for r in rows] + ["\nQaytarish: <code>/refund CHARGE_ID</code>"]
        return "\n".join(lines), admin_kb([[("📦 Kredit paketlari", "adm:packages")]])
    if name == "packages":
        packages = await db.packages(active_only=False)
        lines = ["📦 <b>Kredit paketlari</b>"]
        rows = []
        for p in packages:
            extra = f" +{p['premium_days']}k premium" if p["premium_days"] else ""
            lines.append(f"{'✅' if p['active'] else '⛔️'} <code>{p['id']}</code> {html.escape(p['title'])}: "
                         f"{p['credits']}💎 = {p['stars']}⭐{extra}")
            rows.append([(("⛔️ " if p["active"] else "✅ ") + p["id"], f"pk:t:{p['id']}"), ("🗑 " + p["id"], f"pk:d:{p['id']}")])
        rows.append([("➕ Paket qo‘shish / tahrirlash", "pk:add")])
        return "\n".join(lines), admin_kb(rows)
    if name == "promo":
        promos = await db.promos()
        lines = ["🎟 <b>Promokodlar</b>"]
        rows = []
        for p in promos:
            unit = "💎" if p["kind"] == "credits" else "%"
            exp = f" · {p['expires_at'][:10]} gacha" if p.get("expires_at") else ""
            lines.append(f"{'✅' if p['active'] else '⛔️'} <code>{p['code']}</code> {p['value']}{unit} · "
                         f"{p['used']}/{p['max_uses']}{exp}")
            if p["active"]:
                rows.append([("⛔️ " + p["code"], f"pr:off:{p['code']}")])
        rows.append([("➕ Promokod yaratish", "pr:add")])
        return "\n".join(lines), admin_kb(rows)
    if name == "referrals":
        top = await db.top_referrers(10)
        lines = ["🎁 <b>Referal tizimi</b>",
                 f"Taklif qiluvchiga: {s['referral_bonus']}💎", f"Yangi foydalanuvchiga: {s['referral_new_bonus']}💎",
                 f"Kunlik limit (bitta referrer): {s['referral_daily_cap']}",
                 "Bonus faqat taklif qilingan foydalanuvchi majburiy obunadan o‘tgach beriladi.", "\n🏆 <b>Top</b>"]
        lines += [f"{i}. <code>{r['referrer_id']}</code> — {r['invited']} ({r['rewarded']} ✅)" for i, r in enumerate(top, 1)]
        return "\n".join(lines), admin_kb([[("✏️ Bonus", "set:referral_bonus"), ("✏️ Yangi bonus", "set:referral_new_bonus")],
                                            [("✏️ Kunlik limit", "set:referral_daily_cap")]])
    if name == "channels":
        lines = [f"📢 <b>Majburiy obuna</b>: {flag(s['subscription_enabled'])}"]
        rows = [[("🔁 Yoqish/o‘chirish", "tg:subscription_enabled"), ("✏️ Xabar matni", "set:subscription_text")]]
        for c in bundle["channels"]:
            lines.append(f"{'✅' if c['enabled'] else '⛔️'} {html.escape(c['title'])} <code>{c['chat_id']}</code>")
            rows.append([(("⛔️ " if c["enabled"] else "✅ ") + c["title"][:20], f"ch:t:{c['chat_id']}"),
                         ("🗑", f"ch:d:{c['chat_id']}")])
        rows.append([("➕ Kanal/guruh qo‘shish", "ch:add")])
        lines.append("\nBot kanal/guruhda <b>administrator</b> bo‘lishi shart (yopiq kanallar uchun ham).")
        return "\n".join(lines), admin_kb(rows)
    if name == "broadcast":
        recent = await db.recent_broadcasts(5)
        lines = ["📨 <b>Ommaviy xabar</b>\nMatn, rasm, video yoki istalgan xabar yuborish mumkin."]
        rows = [[("✍️ Yangi xabar", "bc:new")]]
        for b in recent:
            lines.append(f"• {b['status']} · {b['sent']}/{b['total']} ✅ · {b['blocked']} 🚫 · {b['failed']} ⚠️ · "
                         f"{b['created_at'][:16].replace('T', ' ')}")
            if b["status"] == "running":
                rows.append([("⏸ To‘xtatish", f"bc:stop:{b['id']}"), ("🔄 Holat", f"bc:st:{b['id']}")])
        return "\n".join(lines), admin_kb(rows)
    if name == "ai":
        model = active_model(bundle)
        lines = ["🤖 <b>AI va limitlar</b>", f"Generatsiya: {flag(s['generation_enabled'])}",
                 f"Model: <code>{html.escape(model)}</code>",
                 f"Kunlik umumiy limit: {s['daily_generation_limit']}", f"Foydalanuvchi limiti: {s['user_daily_limit']}",
                 f"Premium limiti: {s['premium_daily_limit']}", f"Bir vaqtdagi vazifalar: {s['max_active_jobs']}",
                 f"AI narxi: ${s['ai_cost_usd']}/rasm",
                 "Narxlar (kredit): " + ", ".join(f"{k[5:]}={s[k]}" for k in INT_SETTINGS if k.startswith("cost_"))]
        rows = [[("🔁 Generatsiya", "tg:generation_enabled")]]
        rows += [[(("✅ " if m == model else "") + m.split("/")[-1][:28], f"ai:m:{i}")] for i, m in enumerate(allowed_models())]
        rows += [[("Umumiy limit", "set:daily_generation_limit"), ("User limit", "set:user_daily_limit")],
                 [("Premium limit", "set:premium_daily_limit"), ("Parallel", "set:max_active_jobs")],
                 [("AI narxi $", "set:ai_cost_usd")]]
        costs = [(k[5:], "set:" + k) for k in INT_SETTINGS if k.startswith("cost_")]
        rows += [costs[i:i + 4] for i in range(0, len(costs), 4)]
        return "\n".join(lines), admin_kb(rows)
    if name == "settings":
        lines = ["⚙️ <b>Sozlamalar</b>", f"Texnik rejim: {flag(s['maintenance'])}",
                 f"Yangi foydalanuvchi bonusi: {s['welcome_bonus']}💎", f"Umumiy chegirma: {s['global_discount']}%",
                 f"Ma’lumot saqlash: {s['retention_days']} kun"]
        return "\n".join(lines), admin_kb([[("🛠 Texnik rejim", "tg:maintenance")],
                                           [("Bonus", "set:welcome_bonus"), ("Chegirma %", "set:global_discount")],
                                           [("Saqlash muddati", "set:retention_days")]])
    if name == "admins":
        lines = ["👮 <b>Adminlar</b>", "Super adminlar ADMIN_IDS orqali belgilanadi.",
                 "Huquqlar: " + ", ".join(ALL_PERMISSIONS)]
        rows = []
        for a in await db.admins():
            lines.append(f"• <code>{a['telegram_id']}</code>: {', '.join(a['permissions']) or '—'}")
            rows.append([("🗑 " + str(a["telegram_id"]), f"ad:d:{a['telegram_id']}")])
        rows.append([("➕ Admin qo‘shish / huquqlarni o‘zgartirish", "ad:add")])
        return "\n".join(lines), admin_kb(rows)
    if name == "recover":
        count = await db.expire_queued_jobs()
        return f"🔄 Tiklangan (bekor qilinib, kreditlari qaytarilgan) vazifalar: {count}", admin_back()
    raise ValueError("Unknown section")


def stats_text(s: dict, settings: dict) -> str:
    cost = float(settings.get("ai_cost_usd") or 0)
    return (
        "📊 <b>Statistika</b>\n\n"
        f"👥 Foydalanuvchilar: <b>{s['users']}</b>\n"
        f"   Yangi: bugun {s['users_today']} · 7 kun {s['users_week']} · 30 kun {s['users_month']}\n"
        f"   Faol: bugun {s['active_today']} · 7 kun {s['active_week']} · 30 kun {s['active_month']}\n"
        f"   Premium {s['premium']} · Bloklangan {s['banned']} · Botni bloklagan {s['bot_blocked']}\n\n"
        f"🎨 Generatsiyalar: bugun {s['gen_today']} · 7 kun {s['gen_week']} · 30 kun {s['gen_month']}\n"
        f"   ✅ {s['succeeded']} · ❌ {s['failed']} · ⏳ {s['queued']} · ⚙️ {s['running']}\n\n"
        f"💰 Daromad: jami <b>{s['stars_total']}⭐</b> ({s['payments']} to‘lov, {s['refunded']} qaytarilgan)\n"
        f"   bugun {s['stars_today']}⭐ · 7 kun {s['stars_week']}⭐ · 30 kun {s['stars_month']}⭐\n"
        f"🤖 AI xarajati (taxminiy): jami ${s['succeeded'] * cost:.2f} · bugun ${s['ok_today'] * cost:.2f} · "
        f"7 kun ${s['ok_week'] * cost:.2f} · 30 kun ${s['ok_month'] * cost:.2f}\n"
        f"💎 Foydalanuvchilardagi kreditlar: {s['credits_outstanding']}\n"
        f"🎁 Referallar: {s['referrals']} ({s['referrals_rewarded']} bonusli)")


# ---------------- settings ----------------
@router.callback_query(F.data.startswith("tg:"))
async def toggle_setting(query: CallbackQuery, db: Database, store: RedisStore, bundle: dict,
                         perms: frozenset = frozenset()):
    key = query.data[3:]
    need = "channels" if key == "subscription_enabled" else "settings"
    if key not in BOOL_SETTINGS or await deny_query(query, perms, need):
        return
    value = not bool(bundle["settings"].get(key))
    await db.set_setting(key, value)
    await invalidate(store)
    await query.answer(f"{BOOL_SETTINGS[key]}: {flag(value)}", show_alert=True)


@router.callback_query(F.data.startswith("set:"))
async def ask_setting(query: CallbackQuery, state: FSMContext, bundle: dict, perms: frozenset = frozenset()):
    key = query.data[4:]
    spec = INT_SETTINGS.get(key) or FLOAT_SETTINGS.get(key) or TEXT_SETTINGS.get(key)
    need = "referrals" if key.startswith("referral") else "channels" if key == "subscription_text" else "settings"
    if spec is None or await deny_query(query, perms, need):
        return
    await query.answer()
    await state.set_state(Adm.setting)
    await state.update_data(key=key)
    current = bundle["settings"].get(key)
    hint = "matn (bo‘sh qoldirish uchun -)" if key in TEXT_SETTINGS else f"{spec[0]}–{spec[1]}"
    await query.message.answer(f"✏️ {spec[2]}\nJoriy qiymat: <code>{html.escape(str(current))}</code>\n"
                               f"Yangi qiymat yuboring ({hint}):", reply_markup=admin_back())


def parse_setting(key: str, raw: str):
    raw = raw.strip()
    if key in INT_SETTINGS:
        lo, hi, _ = INT_SETTINGS[key]
        value = int(raw)
    elif key in FLOAT_SETTINGS:
        lo, hi, _ = FLOAT_SETTINGS[key]
        value = round(float(raw.replace(",", ".")), 4)
    elif key in TEXT_SETTINGS:
        value = "" if raw == "-" else raw
        lo, hi = 0, TEXT_SETTINGS[key][1]
        if len(value) > hi:
            raise ValueError("Too long")
        return value
    else:
        raise ValueError("Unknown setting")
    if not lo <= value <= hi:
        raise ValueError("Out of range")
    return value


@router.message(Adm.setting, F.text)
async def save_setting(message: Message, state: FSMContext, db: Database, store: RedisStore,
                       perms: frozenset = frozenset()):
    key = (await state.get_data()).get("key", "")
    if await deny_message(message, perms, "settings" if not key.startswith("referral") and key != "subscription_text"
                          else ("referrals" if key.startswith("referral") else "channels")):
        return
    try:
        value = parse_setting(key, message.html_text if key in TEXT_SETTINGS else message.text)
    except ValueError:
        await message.answer("❌ Noto‘g‘ri qiymat. Qayta yuboring.")
        return
    await db.set_setting(key, value)
    await invalidate(store)
    await state.clear()
    await message.answer(f"✅ Saqlandi: <code>{key}</code> = <code>{html.escape(str(value))[:200]}</code>",
                         reply_markup=admin_menu(perms))


@router.callback_query(F.data.startswith("ai:m:"))
async def choose_model(query: CallbackQuery, db: Database, store: RedisStore, perms: frozenset = frozenset()):
    if await deny_query(query, perms, "settings"):
        return
    models = allowed_models()
    try:
        model = models[int(query.data.split(":")[2])]
    except (ValueError, IndexError):
        await query.answer()
        return
    await db.set_setting("ai_model", "" if model == default_model() else model)
    await invalidate(store)
    await query.answer(f"Model: {model}", show_alert=True)


@router.message(Command("limit"))
async def admin_limit(message: Message, db: Database, store: RedisStore, perms: frozenset = frozenset()):
    if await deny_message(message, perms, "settings"):
        return
    try:
        args = (message.text or "").split()
        if len(args) > 2:
            raise ValueError("Invalid command")
        limit = int(args[1]) if len(args) == 2 else None
        if limit is not None and not 0 <= limit <= 10000:
            raise ValueError("Invalid limit")
    except ValueError:
        await message.answer("Foydalanish: /limit yoki /limit 100 (0–10000).")
        return
    if limit is not None:
        await db.set_daily_limit(limit)
        await invalidate(store)
    await message.answer(f"Kunlik generatsiya limiti: {await db.daily_limit()}. 0 — generatsiya bloklangan.")


@router.message(Command("stats"))
async def stats(message: Message, db: Database, bundle: dict, perms: frozenset = frozenset()):
    if await deny_message(message, perms, "stats"):
        return
    await message.answer(stats_text(await db.statistics(), bundle["settings"]))


@router.message(Command("recover"))
async def recover(message: Message, db: Database, perms: frozenset = frozenset()):
    if await deny_message(message, perms, "settings"):
        return
    await message.answer(f"Tiklangan vazifalar: {await db.expire_queued_jobs()}")


# ---------------- users ----------------
def profile_text(p: dict) -> str:
    name = html.escape(p.get("first_name") or "—")
    username = f" @{html.escape(p['username'])}" if p.get("username") else ""
    premium = p["premium_until"][:10] if p.get("premium_until") else "yo‘q"
    return (f"👤 <b>{name}</b>{username}\nID: <code>{p['telegram_id']}</code>\n"
            f"💎 Balans: <b>{p['credits']}</b> · Chegirma {p['discount_percent']}% · Premium: {premium}\n"
            f"🌐 Til: {p['language']} · Holat: {'🚫 bloklangan' if p['is_banned'] else '✅ faol'}"
            f"{' · botni bloklagan' if p['bot_blocked'] else ''}\n"
            f"🎨 Generatsiyalar: {p['generations']} ({p['succeeded']} ✅)\n"
            f"⭐ To‘lovlar: {p['stars']} · 👥 Taklif qilgan: {p['invited']} ({p['invited_rewarded']} ✅)\n"
            f"📅 Ro‘yxatdan: {p['created_at'][:10]} · Oxirgi faollik: {p['last_active_at'][:16].replace('T', ' ')}")


def profile_kb(p: dict):
    uid = p["telegram_id"]
    return admin_kb([[("➕ Kredit qo‘shish", f"uc:add:{uid}"), ("➖ Kredit ayirish", f"uc:sub:{uid}")],
                     [("✅ Blokdan chiqarish" if p["is_banned"] else "🚫 Bloklash", f"ub:{0 if p['is_banned'] else 1}:{uid}"),
                      ("🔄 Yangilash", f"up:{uid}")]])


@router.message(Adm.search, F.text)
async def search_user(message: Message, db: Database, perms: frozenset = frozenset()):
    if await deny_message(message, perms, "users"):
        return
    rows = await db.find_users(message.text)
    if not rows:
        await message.answer("Topilmadi. Boshqa ID yoki username yuboring.", reply_markup=admin_back())
        return
    if len(rows) == 1:
        p = await db.user_profile(int(rows[0]["telegram_id"]))
        await message.answer(profile_text(p), reply_markup=profile_kb(p))
        return
    await message.answer("Natijalar:", reply_markup=admin_kb([[
        (f"{r['telegram_id']} @{r.get('username') or '-'} · {r['credits']}💎", f"up:{r['telegram_id']}")] for r in rows]))


@router.callback_query(F.data.startswith("up:"))
async def show_user(query: CallbackQuery, db: Database, perms: frozenset = frozenset()):
    if await deny_query(query, perms, "users"):
        return
    await query.answer()
    p = await db.user_profile(int(query.data[3:]))
    if p:
        await query.message.answer(profile_text(p), reply_markup=profile_kb(p))


@router.callback_query(F.data.startswith("ub:"))
async def ban_user(query: CallbackQuery, db: Database, store: RedisStore, perms: frozenset = frozenset()):
    if await deny_query(query, perms, "users"):
        return
    _, banned, uid = query.data.split(":")
    await db.set_banned(int(uid), banned == "1")
    await invalidate_profile(store, int(uid))
    await query.answer("🚫 Bloklandi" if banned == "1" else "✅ Blokdan chiqarildi", show_alert=True)
    p = await db.user_profile(int(uid))
    if p:
        await query.message.answer(profile_text(p), reply_markup=profile_kb(p))


@router.callback_query(F.data.startswith("uc:"))
async def ask_credit(query: CallbackQuery, state: FSMContext, perms: frozenset = frozenset()):
    if await deny_query(query, perms, "credits"):
        return
    _, sign, uid = query.data.split(":")
    await query.answer()
    await state.set_state(Adm.credit)
    await state.update_data(uid=int(uid), sign=-1 if sign == "sub" else 1)
    await query.message.answer(f"{'➖ Ayiriladigan' if sign == 'sub' else '➕ Qo‘shiladigan'} kredit miqdorini yuboring (1–10000):",
                               reply_markup=admin_back())


@router.message(Adm.credit, F.text)
async def save_credit(message: Message, state: FSMContext, db: Database, store: RedisStore, bot: Bot,
                      event_update: Update, perms: frozenset = frozenset()):
    if await deny_message(message, perms, "credits"):
        return
    info = await state.get_data()
    try:
        amount = int(message.text.strip())
        if not 0 < amount <= 10000:
            raise ValueError
    except ValueError:
        await message.answer("❌ 1–10000 oralig‘ida son yuboring.")
        return
    await state.clear()
    await apply_credit(message, db, store, bot, event_update.update_id, info["uid"], info["sign"] * amount)


async def apply_credit(message: Message, db: Database, store: RedisStore, bot: Bot, update_id: int,
                       uid: int, amount: int):
    try:
        balance = await db.adjust_credits(message.from_user.id, update_id, uid, amount)
    except (httpx.HTTPError, KeyError, ValueError, RuntimeError):
        await message.answer("Operatsiya holati noaniq. Takrorlashdan oldin /balance orqali tekshiring.")
        return
    if balance is None:
        await message.answer("Foydalanuvchi topilmadi yoki balans yetarli emas.")
        return
    await invalidate_profile(store, uid)
    await message.answer(f"ID: {uid}\nO‘zgarish: {amount:+d}\nJoriy balans: {balance} kredit", reply_markup=admin_back())
    if amount > 0:
        try:
            profile = await store.get_json(f"profile:{uid}") or {}
            lang = profile.get("language", "uz")
            await bot.send_message(uid, t(lang, "promo_ok_credits", value=amount))
        except Exception:
            pass


@router.message(Command("balance"))
async def admin_balance(message: Message, db: Database, perms: frozenset = frozenset()):
    if await deny_message(message, perms, "users"):
        return
    args = (message.text or "").split()
    if len(args) != 2 or not args[1].isdigit() or not 0 < int(args[1]) < 2**63:
        await message.answer("Foydalanish: /balance TELEGRAM_ID")
        return
    p = await db.user_profile(int(args[1]))
    if not p:
        await message.answer("Foydalanuvchi topilmadi.")
        return
    await message.answer(profile_text(p), reply_markup=profile_kb(p))


@router.message(Command("credits"))
async def admin_credits(message: Message, db: Database, store: RedisStore, bot: Bot, event_update: Update | None = None,
                        perms: frozenset = frozenset()):
    if await deny_message(message, perms, "credits"):
        return
    try:
        args = (message.text or "").split()
        if len(args) != 3 or event_update is None:
            raise ValueError("Invalid command")
        user_id, amount = int(args[1]), int(args[2])
        if not 0 < user_id < 2**63 or not 0 < abs(amount) <= 10000:
            raise ValueError("Invalid adjustment")
    except ValueError:
        await message.answer("Foydalanish: /credits ID 10 yoki /credits ID -10")
        return
    await apply_credit(message, db, store, bot, event_update.update_id, user_id, amount)


@router.message(Command("reply"))
async def support_reply(message: Message, command: CommandObject, bot: Bot, store: RedisStore,
                        perms: frozenset = frozenset()):
    if await deny_message(message, perms, "users"):
        return
    parts = (command.args or "").split(maxsplit=1)
    if len(parts) != 2 or not parts[0].isdigit():
        await message.answer("Foydalanish: /reply ID matn")
        return
    profile = await store.get_json(f"profile:{parts[0]}") or {}
    try:
        await bot.send_message(int(parts[0]), t(profile.get("language", "uz"), "support_reply", text=html.escape(parts[1])))
        await message.answer("✅ Yuborildi.")
    except TelegramAPIError as exc:
        await message.answer(f"❌ Yuborilmadi: {html.escape(str(exc))[:200]}")


# ---------------- payments ----------------
@router.message(Command("refund"))
async def refund(message: Message, command: CommandObject, db: Database, store: RedisStore, bot: Bot,
                 perms: frozenset = frozenset()):
    if await deny_message(message, perms, "payments"):
        return
    charge = (command.args or "").strip()
    payment = await db.get_payment(charge) if 0 < len(charge) <= 256 else None
    if not payment:
        await message.answer("To‘lov topilmadi. Foydalanish: /refund CHARGE_ID")
        return
    if payment["status"] != "paid":
        await message.answer("Bu to‘lov allaqachon qaytarilgan.")
        return
    try:
        await bot.refund_star_payment(user_id=int(payment["telegram_id"]), telegram_payment_charge_id=charge)
    except TelegramAPIError as exc:
        if "CHARGE_ALREADY_REFUNDED" not in str(exc):
            await message.answer(f"❌ Telegram qaytarishni rad etdi: {html.escape(str(exc))[:200]}")
            return
    result = await db.refund_payment(charge)
    await invalidate_profile(store, int(payment["telegram_id"]))
    await message.answer(f"↩️ Qaytarildi: {payment['stars']}⭐, olib tashlangan kredit: {result.get('credits_removed', 0)}")


PACKAGE_RE = re.compile(r"^([a-z0-9_]{1,32})\|([^|]{1,64})\|(\d{1,6})\|(\d{1,6})(?:\|(\d{1,3}))?(?:\|(-?\d{1,4}))?$")


@router.callback_query(F.data.startswith("pk:"))
async def package_action(query: CallbackQuery, state: FSMContext, db: Database, perms: frozenset = frozenset()):
    if await deny_query(query, perms, "payments"):
        return
    parts = query.data.split(":")
    await query.answer()
    if parts[1] == "add":
        await state.set_state(Adm.package)
        await query.message.answer("Format: <code>id|Nomi|kredit|stars|premium_kun|tartib</code>\n"
                                   "Masalan: <code>mega|Mega|500|1500|0|5</code>\nMavjud id yuborilsa tahrirlanadi.",
                                   reply_markup=admin_back())
        return
    package = await db.get_package(parts[2])
    if not package:
        return
    if parts[1] == "t":
        await db.set_package_active(package["id"], not package["active"])
    elif parts[1] == "d":
        await db.delete_package(package["id"])
    text, markup = await render_section("packages", db, None, {}, perms)
    await query.message.answer(text, reply_markup=markup)


@router.message(Adm.package, F.text)
async def save_package(message: Message, state: FSMContext, db: Database, perms: frozenset = frozenset()):
    if await deny_message(message, perms, "payments"):
        return
    match = PACKAGE_RE.fullmatch(message.text.strip())
    if not match or not 0 < int(match.group(3)) <= 100000 or not 0 < int(match.group(4)) <= 100000 \
            or int(match.group(5) or 0) > 365:
        await message.answer("❌ Format noto‘g‘ri.")
        return
    await db.upsert_package({"id": match.group(1), "title": match.group(2).strip(), "credits": int(match.group(3)),
                             "stars": int(match.group(4)), "premium_days": int(match.group(5) or 0),
                             "sort": int(match.group(6) or 0), "active": True})
    await state.clear()
    text, markup = await render_section("packages", db, None, {}, perms)
    await message.answer("✅ Saqlandi.\n\n" + text, reply_markup=markup)


# ---------------- promo codes ----------------
PROMO_RE = re.compile(r"^([A-Za-z0-9_]{3,32})\s+(credits|discount)\s+(\d{1,6})\s+(\d{1,7})(?:\s+(\d{1,4}))?$")


@router.callback_query(F.data.startswith("pr:"))
async def promo_action(query: CallbackQuery, state: FSMContext, db: Database, perms: frozenset = frozenset()):
    if await deny_query(query, perms, "promo"):
        return
    parts = query.data.split(":", 2)
    await query.answer()
    if parts[1] == "add":
        await state.set_state(Adm.promo)
        await query.message.answer(
            "Format: <code>KOD turi qiymat max_foydalanish [kun]</code>\n"
            "turi: <code>credits</code> (kredit) yoki <code>discount</code> (chegirma %, 1–90)\n"
            "Masalan: <code>BONUS10 credits 10 100 30</code> yoki <code>SALE20 discount 20 500</code>",
            reply_markup=admin_back())
        return
    if parts[1] == "off" and re.fullmatch(r"[A-Z0-9_]{3,32}", parts[2]):
        await db.set_promo_active(parts[2], False)
    text, markup = await render_section("promo", db, None, {}, perms)
    await query.message.answer(text, reply_markup=markup)


@router.message(Adm.promo, F.text)
async def save_promo(message: Message, state: FSMContext, db: Database, perms: frozenset = frozenset()):
    if await deny_message(message, perms, "promo"):
        return
    match = PROMO_RE.fullmatch(message.text.strip())
    if not match:
        await message.answer("❌ Format noto‘g‘ri.")
        return
    code, kind, value, uses, days = match.group(1).upper(), match.group(2), int(match.group(3)), int(match.group(4)), match.group(5)
    if value < 1 or uses < 1 or (kind == "discount" and value > 90):
        await message.answer("❌ Qiymat noto‘g‘ri.")
        return
    expires = (datetime.now(timezone.utc) + timedelta(days=int(days))).isoformat() if days else None
    try:
        await db.create_promo(code, kind, value, uses, expires, message.from_user.id)
    except httpx.HTTPStatusError:
        await message.answer("❌ Bunday kod mavjud yoki qiymat noto‘g‘ri.")
        return
    await state.clear()
    text, markup = await render_section("promo", db, None, {}, perms)
    await message.answer(f"✅ <code>{code}</code> yaratildi.\n\n" + text, reply_markup=markup)


# ---------------- forced subscription channels ----------------
@router.callback_query(F.data.startswith("ch:"))
async def channel_action(query: CallbackQuery, state: FSMContext, db: Database, store: RedisStore,
                         perms: frozenset = frozenset()):
    if await deny_query(query, perms, "channels"):
        return
    parts = query.data.split(":")
    await query.answer()
    if parts[1] == "add":
        await state.set_state(Adm.channel)
        await query.message.answer(
            "Kanal yoki guruhni qo‘shish uchun:\n• <code>@username</code> yuboring, yoki\n"
            "• <code>-100…</code> ID yuboring, yoki\n• kanaldan istalgan xabarni forward qiling.\n\n"
            "Avval botni o‘sha kanal/guruhga <b>administrator</b> qiling.", reply_markup=admin_back())
        return
    chat_id = int(parts[2])
    if parts[1] == "t":
        current = next((c for c in (await db.channels()) if int(c["chat_id"]) == chat_id), None)
        if current:
            await db.set_channel_enabled(chat_id, not current["enabled"])
    elif parts[1] == "d":
        await db.delete_channel(chat_id)
    await invalidate(store)
    await query.message.answer("✅ Yangilandi. Bo‘limni qayta oching.", reply_markup=admin_kb([[("📢 Majburiy obuna", "adm:channels")]]))


@router.message(Adm.channel)
async def save_channel(message: Message, state: FSMContext, db: Database, store: RedisStore, bot: Bot,
                       perms: frozenset = frozenset()):
    if await deny_message(message, perms, "channels"):
        return
    target = None
    origin = getattr(message, "forward_origin", None)
    if origin is not None and getattr(origin, "chat", None) is not None:
        target = origin.chat.id
    elif message.text and re.fullmatch(r"@[A-Za-z0-9_]{4,32}|-?\d{5,20}", message.text.strip()):
        raw = message.text.strip()
        target = raw if raw.startswith("@") else int(raw)
    if target is None:
        await message.answer("❌ @username, ID yoki forward qilingan xabar yuboring.")
        return
    try:
        chat = await bot.get_chat(target)
        me = await bot.me()
        member = await bot.get_chat_member(chat.id, me.id)
        status = member.status.value if hasattr(member.status, "value") else str(member.status)
        if status not in {"administrator", "creator"}:
            await message.answer("❌ Bot bu chatda administrator emas. Avval botni admin qiling.")
            return
        invite = chat.invite_link
        if not chat.username and not invite:
            invite = (await bot.create_chat_invite_link(chat.id, name="AI Foto Studio")).invite_link
    except TelegramAPIError as exc:
        await message.answer(f"❌ Chat topilmadi yoki ruxsat yo‘q: {html.escape(str(exc))[:200]}")
        return
    await db.upsert_channel(chat.id, chat.title or chat.username or str(chat.id), chat.username, invite)
    await invalidate(store)
    await state.clear()
    await message.answer(f"✅ Qo‘shildi: {html.escape(chat.title or str(chat.id))}",
                         reply_markup=admin_kb([[("📢 Majburiy obuna", "adm:channels")]]))


# ---------------- admins (super only) ----------------
@router.callback_query(F.data.startswith("ad:"))
async def admins_action(query: CallbackQuery, state: FSMContext, db: Database, store: RedisStore,
                        perms: frozenset = frozenset()):
    if await deny_query(query, perms, "super"):
        return
    parts = query.data.split(":")
    await query.answer()
    if parts[1] == "add":
        await state.set_state(Adm.admin)
        await query.message.answer("Format: <code>ID huquq1,huquq2</code> yoki <code>ID all</code>\n"
                                   "Huquqlar: " + ", ".join(ALL_PERMISSIONS), reply_markup=admin_back())
        return
    if parts[1] == "d":
        await db.delete_admin(int(parts[2]))
        await invalidate(store)
        await query.message.answer("🗑 O‘chirildi.", reply_markup=admin_kb([[("👮 Adminlar", "adm:admins")]]))


@router.message(Adm.admin, F.text)
async def save_admin(message: Message, state: FSMContext, db: Database, store: RedisStore,
                     perms: frozenset = frozenset()):
    if await deny_message(message, perms, "super"):
        return
    parts = message.text.split()
    if len(parts) != 2 or not parts[0].isdigit() or not 0 < int(parts[0]) < 2**63:
        await message.answer("❌ Format noto‘g‘ri.")
        return
    requested = list(ALL_PERMISSIONS) if parts[1] == "all" else [p.strip() for p in parts[1].split(",") if p.strip()]
    if not requested or any(p not in ALL_PERMISSIONS for p in requested):
        await message.answer("❌ Noma’lum huquq.")
        return
    await db.upsert_admin(int(parts[0]), requested, message.from_user.id)
    await invalidate(store)
    await state.clear()
    await message.answer(f"✅ Admin saqlandi: <code>{parts[0]}</code> — {', '.join(requested)}",
                         reply_markup=admin_kb([[("👮 Adminlar", "adm:admins")]]))


# ---------------- broadcast ----------------
@router.callback_query(F.data.startswith("bc:"))
async def broadcast_action(query: CallbackQuery, state: FSMContext, db: Database, http: httpx.AsyncClient,
                           bot: Bot, perms: frozenset = frozenset()):
    if await deny_query(query, perms, "broadcast"):
        return
    parts = query.data.split(":")
    if parts[1] == "new":
        await query.answer()
        await state.set_state(Adm.bc_message)
        await query.message.answer("✍️ Yuboriladigan xabarni jo‘nating (matn, rasm, video, fayl — formatlash saqlanadi).",
                                   reply_markup=admin_back())
        return
    if parts[1] == "skip":
        await query.answer()
        await preview_broadcast(query.message, state, db, bot, query.from_user.id, None)
        return
    try:
        broadcast_id = str(UUID(parts[2]))
    except (IndexError, ValueError):
        await query.answer()
        return
    if parts[1] == "go":
        result = await db.start_broadcast(broadcast_id)
        if result.get("status") != "ok":
            await query.answer("Bu xabar allaqachon yuborilgan yoki bekor qilingan.", show_alert=True)
            return
        await query.answer("🚀 Boshlandi", show_alert=True)
        if not qstash_configured():
            from app.worker import run_broadcast_inline
            await query.message.answer(f"🚀 Yuborish boshlandi (navbatsiz rejim). Qabul qiluvchilar: {result['total']}")
            outcome = await run_broadcast_inline(db, bot, http, UUID(broadcast_id))
            if outcome["status"] == "paused":
                await query.message.answer("⏸ Vaqt tugadi, yuborish to‘xtatildi. Davom ettirish uchun bosing.",
                                           reply_markup=admin_kb([[("▶️ Davom ettirish", f"bc:go:{broadcast_id}")]]))
            return
        await JobPublisher(http).publish_broadcast(UUID(broadcast_id), 0, delay_seconds=0)
        await query.message.answer(f"🚀 Yuborish boshlandi. Qabul qiluvchilar: {result['total']}",
                                   reply_markup=admin_kb([[("⏸ To‘xtatish", f"bc:stop:{broadcast_id}"),
                                                           ("🔄 Holat", f"bc:st:{broadcast_id}")]]))
    elif parts[1] == "cancel":
        await db.set_broadcast_status(broadcast_id, "cancelled", ("draft",))
        await query.answer("Bekor qilindi")
    elif parts[1] == "stop":
        await db.set_broadcast_status(broadcast_id, "cancelled", ("running", "paused"))
        await query.answer("⏸ To‘xtatildi", show_alert=True)
    elif parts[1] == "st":
        b = await db.get_broadcast(broadcast_id)
        await query.answer()
        if b:
            await query.message.answer(f"📨 Holat: <b>{b['status']}</b>\nJami: {b['total']}\n✅ {b['sent']} · "
                                       f"🚫 {b['blocked']} · ⚠️ {b['failed']}",
                                       reply_markup=admin_kb([[("🔄 Holat", f"bc:st:{broadcast_id}")]]))


@router.message(Adm.bc_message)
async def broadcast_message(message: Message, state: FSMContext, perms: frozenset = frozenset()):
    if await deny_message(message, perms, "broadcast"):
        return
    await state.update_data(chat_id=message.chat.id, message_id=message.message_id)
    await state.set_state(Adm.bc_buttons)
    await message.answer("🔘 Inline tugmalar qo‘shish uchun har qatorga <code>Matn | https://havola</code> yozing "
                         "(bir qatorda bir nechta tugma — <code>;</code> bilan).\nTugmasiz yuborish uchun pastdagi tugmani bosing.",
                         reply_markup=admin_kb([[("➡️ Tugmasiz davom etish", "bc:skip")]]))


@router.message(Adm.bc_buttons, F.text)
async def broadcast_buttons(message: Message, state: FSMContext, db: Database, bot: Bot,
                            perms: frozenset = frozenset()):
    if await deny_message(message, perms, "broadcast"):
        return
    try:
        markup = parse_buttons(message.text)
    except ValueError:
        await message.answer("❌ Format noto‘g‘ri. Masalan: <code>Kanal | https://t.me/kanal</code>")
        return
    await preview_broadcast(message, state, db, bot, message.from_user.id, markup)


async def preview_broadcast(message: Message, state: FSMContext, db: Database, bot: Bot, admin_id: int, markup):
    info = await state.get_data()
    if "message_id" not in info:
        await state.clear()
        await message.answer("Xabar topilmadi. Qaytadan boshlang.", reply_markup=admin_back())
        return
    await state.clear()
    await message.answer("👁 <b>Oldindan ko‘rish:</b>")
    await bot.copy_message(admin_id, info["chat_id"], info["message_id"], reply_markup=markup)
    broadcast_id = await db.create_broadcast(admin_id, info["chat_id"], info["message_id"],
                                             markup.model_dump(exclude_none=True) if markup else None)
    await message.answer("Barcha foydalanuvchilarga yuborilsinmi?",
                         reply_markup=admin_kb([[("✅ Tasdiqlash va yuborish", f"bc:go:{broadcast_id}"),
                                                 ("✖️ Bekor qilish", f"bc:cancel:{broadcast_id}")]]))
