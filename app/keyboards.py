from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton as B, KeyboardButton, ReplyKeyboardMarkup
from app.i18n import LANGUAGES, t
from app.prompts import BACKGROUNDS, STYLES, TEMPLATES, label


def _rows(buttons: list[B], width: int = 2) -> list[list[B]]:
    return [buttons[i:i + width] for i in range(0, len(buttons), width)]


# Persistent bottom keyboard: label key -> action (same actions as the inline callbacks).
MENU_LAYOUT = [
    [("btn_generate", "gen:generate"), ("btn_edit", "gen:edit")],
    [("btn_photoshoot", "gen:photoshoot"), ("btn_template", "gen:template")],
    [("btn_enhance", "gen:enhance"), ("btn_restore", "gen:restore")],
    [("btn_background", "gen:background"), ("btn_remove_bg", "gen:remove_bg")],
    [("btn_account", "u:account"), ("btn_buy", "u:buy")],
    [("btn_referral", "u:referral"), ("btn_help", "u:help")],
]


def menu_actions() -> dict[str, str]:
    """Map every localized button label to its action."""
    from app.i18n import LANGUAGES
    return {t(code, key): action for row in MENU_LAYOUT for key, action in row for code in LANGUAGES}


def main_menu(lang: str) -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[[KeyboardButton(text=t(lang, key)) for key, _ in row] for row in MENU_LAYOUT],
        resize_keyboard=True, is_persistent=True, input_field_placeholder="AI Foto Studio")


def account_menu(lang: str) -> InlineKeyboardMarkup:
    def b(key, data):
        return B(text=t(lang, key), callback_data=data)
    return InlineKeyboardMarkup(inline_keyboard=[
        [b("btn_buy", "u:buy"), b("btn_promo", "u:promo")],
        [b("btn_history", "u:history"), b("btn_payments", "u:payments")],
        [b("btn_referral", "u:referral"), b("btn_language", "u:language")],
        [b("btn_support", "u:support"), b("btn_menu", "u:menu")],
    ])


def back_menu(lang: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[B(text=t(lang, "btn_menu"), callback_data="u:menu")]])


def cancel_menu(lang: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[B(text=t(lang, "btn_cancel"), callback_data="u:cancel")]])


def result_menu(lang: str, kind: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[B(text=t(lang, "btn_again"), callback_data=f"gen:{kind}"),
                                                  B(text=t(lang, "btn_menu"), callback_data="u:menu")]])


def options_menu(lang: str, options: dict, prefix: str) -> InlineKeyboardMarkup:
    rows = _rows([B(text=label(options, k, lang), callback_data=f"{prefix}:{k}") for k in options])
    rows.append([B(text=t(lang, "btn_cancel"), callback_data="u:cancel")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def styles_menu(lang: str) -> InlineKeyboardMarkup:
    return options_menu(lang, STYLES, "style")


def templates_menu(lang: str) -> InlineKeyboardMarkup:
    return options_menu(lang, TEMPLATES, "tpl")


def backgrounds_menu(lang: str) -> InlineKeyboardMarkup:
    return options_menu(lang, BACKGROUNDS, "bg")


def language_menu() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[B(text=name, callback_data=f"lang:{code}")]
                                                 for code, name in LANGUAGES.items()])


def packages_menu(lang: str, packages: list[dict], discount: int) -> InlineKeyboardMarkup:
    from app.payments import discounted_price
    rows = []
    for p in packages:
        price = discounted_price(int(p["stars"]), discount)
        extra = f" + ⭐{p['premium_days']}d" if p.get("premium_days") else ""
        old = " 🏷" if price != int(p["stars"]) else ""
        rows.append([B(text=f"{p['title']}: {p['credits']} 💎{extra} — {price} ⭐{old}", callback_data=f"buy:{p['id']}")])
    rows.append([B(text=t(lang, "btn_promo"), callback_data="u:promo"), B(text=t(lang, "btn_menu"), callback_data="u:menu")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def subscription_menu(lang: str, channels: list[dict]) -> InlineKeyboardMarkup:
    rows = []
    for c in channels:
        url = c.get("invite_link") or (f"https://t.me/{c['username']}" if c.get("username") else None)
        if url:
            rows.append([B(text="📢 " + c["title"], url=url)])
    rows.append([B(text=t(lang, "btn_check_sub"), callback_data="sub:check")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def referral_menu(lang: str, link: str) -> InlineKeyboardMarkup:
    from urllib.parse import quote
    share = f"https://t.me/share/url?url={quote(link)}&text={quote(t(lang, 'referral_share'))}"
    return InlineKeyboardMarkup(inline_keyboard=[[B(text=t(lang, "btn_share"), url=share)],
                                                 [B(text=t(lang, "btn_menu"), callback_data="u:menu")]])


def history_menu(lang: str, rows_: list[dict]) -> InlineKeyboardMarkup:
    rows = [[B(text=f"📥 #{i + 1}", callback_data=f"hist:{r['id']}")]
            for i, r in enumerate(rows_) if r.get("result_file_id")]
    rows = _rows([r[0] for r in rows], 5)
    rows.append([B(text=t(lang, "btn_menu"), callback_data="u:menu")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


# ---------- admin ----------
ADMIN_SECTIONS = [
    ("📊 Statistika", "adm:stats", "stats"), ("🔎 Foydalanuvchilar", "adm:users", "users"),
    ("💳 To‘lovlar", "adm:payments", "payments"), ("📦 Kredit paketlari", "adm:packages", "payments"),
    ("🎟 Promokodlar", "adm:promo", "promo"), ("🎁 Referal", "adm:referrals", "referrals"),
    ("📢 Majburiy obuna", "adm:channels", "channels"), ("📨 Xabar yuborish", "adm:broadcast", "broadcast"),
    ("🤖 AI va limitlar", "adm:ai", "settings"), ("⚙️ Sozlamalar", "adm:settings", "settings"),
    ("👮 Adminlar", "adm:admins", "super"), ("🔄 Navbatni tiklash", "adm:recover", "settings"),
]


def admin_menu(perms: frozenset[str] | None = None) -> InlineKeyboardMarkup:
    perms = perms if perms is not None else frozenset({"super", "stats", "users", "payments", "promo", "referrals",
                                                       "channels", "broadcast", "settings"})
    buttons = [B(text=title, callback_data=data) for title, data, perm in ADMIN_SECTIONS if perm in perms]
    return InlineKeyboardMarkup(inline_keyboard=_rows(buttons))


def admin_back() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[B(text="⬅️ Admin panel", callback_data="adm:home")]])


def admin_kb(rows: list[list[tuple[str, str]]], back: bool = True) -> InlineKeyboardMarkup:
    kb = [[B(text=text, callback_data=data) for text, data in row] for row in rows]
    if back:
        kb.append([B(text="⬅️ Admin panel", callback_data="adm:home")])
    return InlineKeyboardMarkup(inline_keyboard=kb)
