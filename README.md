# AI Foto Studio

Telegram bot: sun’iy intellekt yordamida rasm yaratish va tahrirlash. Python · aiogram 3 · FastAPI (Vercel) ·
Supabase · Upstash Redis + QStash · Vercel AI Gateway (Google Gemini image) · Telegram Stars.

## Imkoniyatlar

**Foydalanuvchi uchun** (o‘zbek, rus, ingliz tillarida)
- 🎨 Matndan rasm, 🖌 rasmni matn orqali tahrirlash, 📸 AI fotosessiya (8 uslub), 🧩 tayyor shablonlar (8 ta)
- ✨ Sifatni oshirish, 🖼 fonni almashtirish (matn yoki tayyor fon), ✂️ fonni olib tashlash, 🕰 eski rasmni tiklash
- Natija: tezkor ko‘rish uchun foto + to‘liq sifatdagi fayl; generatsiyalar tarixi va natijani qayta yuklab olish
- 👤 Kabinet: balans, Premium, chegirma, to‘lovlar tarixi, promokod, til, qo‘llab-quvvatlash
- 💎 Telegram Stars orqali kredit paketlari, Premium (ko‘proq kunlik limit), promokod va chegirmalar
- 🎁 Referal havola, bonuslar, statistika
- Xatolikda kredit avtomatik qaytariladi; 30 daqiqada bajarilmagan vazifalar avtomatik bekor qilinadi

**Admin panel** (`/admin`, tugmali)
- 📊 Statistika: kunlik/haftalik/oylik yangi va faol foydalanuvchilar, generatsiyalar, daromad (⭐), AI xarajati
- 🔎 Foydalanuvchi qidirish (ID / @username), kredit qo‘shish/ayirish, bloklash/ochish
- 💳 To‘lovlar va qaytarish (`/refund CHARGE_ID`), 📦 kredit paketlari, 🎟 promokodlar
- 🎁 Referal bonuslari va top, 📢 majburiy obuna (ochiq/yopiq kanal va guruhlar)
- 📨 Ommaviy xabar: matn/rasm/video/istalgan xabar, inline tugmalar, oldindan ko‘rish, tasdiqlash,
  navbat orqali yuborish, to‘xtatish, yetkazilgan/bloklagan statistikasi
- 🤖 AI modeli, generatsiyani yoqish/o‘chirish, kunlik limitlar, narxlar; ⚙️ texnik rejim, bonuslar, chegirma
- 👮 Adminlar va huquqlar (faqat `ADMIN_IDS` dagi super adminlar)
- Buyruqlar: `/stats`, `/limit`, `/balance ID`, `/credits ID ±N`, `/recover`, `/refund`, `/reply ID matn`

## Arxitektura

```
Telegram ──webhook──▶ /api/telegram (FastAPI on Vercel)
                        │  dedupe (Redis) → flood limit → profil kesh → ban / texnik rejim / majburiy obuna
                        │  FSM holatlari Upstash Redis’da (serverless uchun)
                        ├─ reserve_job (Supabase RPC: kredit, limitlar, idempotentlik)
                        └─ QStash publish ──▶ /api/jobs/generate (imzo tekshiriladi, parallelism cheklangan)
                                               └─ AI Gateway → Telegram (foto + fayl) → finish_generation
Admin broadcast ──▶ QStash ──▶ /api/jobs/broadcast (300 tadan partiya, 25 xabar/s, keyingi partiyani o‘zi navbatga qo‘yadi)
Vercel cron (kunlik) ──▶ /api/maintenance/daily   ·  QStash schedule (10 daqiqa) ──▶ /api/maintenance/expire
```

Pul bilan bog‘liq barcha amallar Postgres funksiyalarida bitta tranzaksiyada va `credit_transactions.reference`
orqali idempotent: takroriy to‘lov, takroriy refund va takroriy bonus imkonsiz.

## Ishga tushirish (production)

1. **GitHub Secrets** (Settings → Secrets → Actions):
   `VERCEL_TOKEN`, `BOT_TOKEN`, `ADMIN_IDS`, `TELEGRAM_WEBHOOK_SECRET`, `SUPABASE_SECRET_KEY`, `AI_GATEWAY_API_KEY`,
   `UPSTASH_REDIS_REST_URL`, `UPSTASH_REDIS_REST_TOKEN`, `QSTASH_URL`, `QSTASH_TOKEN`, `QSTASH_CURRENT_SIGNING_KEY`,
   `QSTASH_NEXT_SIGNING_KEY`, `CRON_SECRET`, `SUPABASE_DB_URL` (Postgres ulanish satri, migratsiya va backup uchun),
   `BACKUP_PASSPHRASE` (backuplarni shifrlash), ixtiyoriy `LOG_CHAT_ID` (xatolik xabarlari uchun chat).
2. **GitHub Variables** (ixtiyoriy): `BOT_USERNAME`, `SUPPORT_USERNAME`, `AI_IMAGE_MODEL`, `AI_ALLOWED_MODELS`,
   `AI_PARALLELISM`, `GENERATION_ENABLED` (standart `true`).
3. `main` ga merge qiling. Avtomatik ravishda:
   - **Database migrations** — backup oladi va `006_production.sql` ni qo‘llaydi;
   - **Sync production configuration** — Vercel env, production deploy, webhook (`pre_checkout_query` bilan),
     bot buyruqlari (uz/ru/en) va 10 daqiqalik QStash tiklash jadvali.
   Generatsiya faqat AI, Redis va QStash kalitlarining barchasi mavjud bo‘lsa yoqiladi.
4. Botda `/admin` → 🤖 AI va limitlar: kunlik limitni tekshiring (migratsiya 0 bo‘lsa 300 ga o‘rnatadi),
   📢 majburiy obuna kanallarini qo‘shing, 📦 paket narxlarini tasdiqlang.

## Ma’lumotlar bazasi

`supabase/migrations/` — 001–005 avval qo‘lda bajarilgan, `migrate.yml` ularni baseline sifatida belgilaydi.
Barcha jadvallarda RLS yoqilgan va faqat `service_role` ga ruxsat; funksiyalar `security invoker`,
`search_path = ''`, `anon`/`authenticated` dan `execute` olib tashlangan.
Kunlik `cleanup_old_data` sozlangan muddatdan eski tavsif va rasm havolalarini o‘chiradi.

**Backup:** `backup.yml` har kuni shifrlangan `pg_dump` ni artifact sifatida saqlaydi (30 kun).
Tiklash: artifactni yuklab, `gpg -d backup.dump.gpg > backup.dump && pg_restore --clean --no-owner -d "$SUPABASE_DB_URL" backup.dump`.

## Ishlab chiqish va testlar

```bash
pip install -r requirements.txt
python -m unittest discover -s tests          # 60+ test: oqimlar, to‘lovlar, admin, broadcast, webhook
# SQL funksiyalar testi (CI’da postgres:16 bilan avtomatik):
psql -f tests/sql/setup_roles.sql && for f in supabase/migrations/*.sql; do psql -f $f; done && psql -f tests/sql/test_functions.sql
python -m scripts.smoke_gateway               # bitta haqiqiy (pullik) AI so‘rovi
LOAD_TEST_URL=https://staging... python -m scripts.load_test --users 200 --concurrency 20   # faqat staging
```

## Hujjatlar

- [Foydalanuvchi qo‘llanmasi](docs/USER_GUIDE.md)
- Maxfiylik siyosati: `https://ai-foto-studio.vercel.app/privacy` · Foydalanish shartlari: `/terms`
  (botda `/privacy`, `/terms`, `/paysupport`)

Hech qachon kalitlarni repozitoriyga commit qilmang.
