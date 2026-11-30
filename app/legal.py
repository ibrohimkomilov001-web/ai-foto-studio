"""Public privacy policy and terms of use, served at /privacy and /terms."""
import html

UPDATED = "2026-11-30"

PRIVACY = {
    "title": "AI Foto Studio — Maxfiylik siyosati / Privacy Policy",
    "sections": [
        ("Qanday ma’lumotlar yig‘iladi / What we collect",
         "Telegram ID, ism va username, tanlangan til, kredit balansi, to‘lovlar (Telegram Stars tranzaksiya ID, summa), "
         "generatsiya yozuvlari (turi, holati, vaqti, tavsif matni), referal bog‘lanishlari. "
         "Telegram ID, name and username, language, credit balance, payments (Telegram Stars charge ID, amount), "
         "generation records (type, status, time, prompt) and referral links."),
        ("Rasmlar / Photos",
         "Yuborilgan rasmlar faqat tanlangan AI xizmatini bajarish uchun Vercel AI Gateway orqali AI provayderga "
         "(Google Gemini) uzatiladi. Biz rasmlarni o‘z serverimizda saqlamaymiz; natija Telegram orqali yetkaziladi. "
         "Photos are sent to the AI provider only to perform the requested service and are not stored on our servers."),
        ("Saqlash muddati / Retention",
         "Tavsif matnlari va rasm havolalari sozlangan muddatdan (standart 30 kun) keyin avtomatik o‘chiriladi. "
         "Hisob va to‘lov yozuvlari buxgalteriya va firibgarlikka qarshi kurash uchun saqlanadi. "
         "Prompts and photo references are deleted automatically after the retention period (default 30 days)."),
        ("Uchinchi tomonlar / Third parties",
         "Infratuzilma: Vercel (hosting, AI Gateway), Supabase (ma’lumotlar bazasi), Upstash (kesh va navbat), "
         "Telegram (xabarlar va to‘lovlar). Ma’lumotlar sotilmaydi va reklama uchun ishlatilmaydi. "
         "Data is never sold or used for advertising."),
        ("Huquqlaringiz / Your rights",
         "Ma’lumotlaringizni ko‘rish yoki o‘chirishni botdagi /paysupport orqali so‘rashingiz mumkin. "
         "You can request access to or deletion of your data via /paysupport in the bot."),
    ],
}

TERMS = {
    "title": "AI Foto Studio — Foydalanish shartlari / Terms of Use",
    "sections": [
        ("Xizmat / Service",
         "AI Foto Studio — sun’iy intellekt yordamida rasm yaratish va tahrirlash xizmati. Natijalar AI tomonidan "
         "yaratiladi va har doim ham kutilganidek bo‘lmasligi mumkin. Results are AI-generated and may vary."),
        ("Taqiqlangan foydalanish / Prohibited use",
         "Noqonuniy, zo‘ravonlik, kattalar uchun mo‘ljallangan, kamsituvchi kontent, boshqa shaxslarning roziligisiz "
         "ularning rasmlarini o‘zgartirish, firibgarlik yoki shaxsni soxtalashtirish taqiqlanadi. "
         "Illegal, violent, sexual or hateful content, editing people without consent, fraud and impersonation are prohibited."),
        ("Kreditlar va to‘lovlar / Credits and payments",
         "Kreditlar Telegram Stars orqali sotib olinadi va faqat bot ichida ishlatiladi. Muvaffaqiyatsiz generatsiyalar "
         "uchun kredit avtomatik qaytariladi. To‘lovni qaytarish so‘rovlari /paysupport orqali 14 kun ichida ko‘rib "
         "chiqiladi; ishlatilgan kreditlar qaytarilmaydi. Credits are bought with Telegram Stars and usable only in the bot. "
         "Failed generations are refunded automatically. Refund requests via /paysupport are reviewed within 14 days."),
        ("Javobgarlik / Liability",
         "Xizmat “boricha” taqdim etiladi. Foydalanuvchi yuklagan va yaratgan kontent uchun o‘zi javobgar. "
         "The service is provided “as is”; users are responsible for the content they upload and create."),
        ("Bloklash / Termination",
         "Qoidalar buzilganda hisob ogohlantirishsiz bloklanishi mumkin. "
         "Accounts violating these terms may be blocked without notice."),
    ],
}


def render(doc: dict) -> str:
    body = "".join(f"<h2>{html.escape(h)}</h2><p>{html.escape(p)}</p>" for h, p in doc["sections"])
    return ("<!doctype html><html lang=\"uz\"><head><meta charset=\"utf-8\">"
            "<meta name=\"viewport\" content=\"width=device-width,initial-scale=1\">"
            f"<title>{html.escape(doc['title'])}</title>"
            "<style>body{font:16px/1.6 system-ui,sans-serif;max-width:760px;margin:0 auto;padding:24px 16px;"
            "color:#1d1d1f;background:#fff}h1{font-size:1.6em}h2{font-size:1.15em;margin-top:1.6em}"
            "@media(prefers-color-scheme:dark){body{color:#eee;background:#111}}</style></head><body>"
            f"<h1>{html.escape(doc['title'])}</h1><p><small>Yangilangan / Updated: {UPDATED}</small></p>"
            f"{body}</body></html>")
