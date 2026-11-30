# AI Foto Studio

Python / Aiogram / FastAPI webhook starter. Not production ready.

## Setup
Install dependencies with `pip install -r requirements.txt`. Set `BOT_TOKEN` and `TELEGRAM_WEBHOOK_SECRET` in the environment. Run `uvicorn main:app` locally, or import the project into Vercel and configure these environment variables. Register the HTTPS `/api/telegram` endpoint using Telegram setWebhook with the matching secret_token. Never commit secrets.

## Roadmap
- Durable queue and idempotent update processing
- Per-user and global budget limits
- Async AI provider adapters
- Image retention and privacy policy
- Database, payments, admin panel and load tests

The photo handler currently acknowledges receipt only. No AI calls or image storage occur.

## Gateway development
Set `AI_GATEWAY_API_KEY` locally and run `python -m scripts.smoke_gateway` for a real, potentially billed image request. Run `python -m unittest discover -s tests` for mocked tests. Gateway adapter currently expects image data URLs from Chat Completions; live compatibility must be verified. Public Telegram generation remains disabled until durable quotas and queue are implemented.

## Admin access
Set ADMIN_IDS to your numeric Telegram user ID (or comma-separated IDs). /admin is restricted to allowlisted users in private chats. Configure BOT_TOKEN, ADMIN_IDS, TELEGRAM_WEBHOOK_SECRET and AI_GATEWAY_API_KEY in Vercel Environment Variables; GitHub Actions secrets alone do not configure runtime. Never commit credentials.

## Database setup
Run `supabase/migrations/001_initial.sql` once in the project's SQL Editor. Configure `SUPABASE_URL` and `SUPABASE_SECRET_KEY` in the server environment. Tables are restricted to the service role. The async database adapter supports user registration and credit lookup; Telegram handlers and transactional job/credit processing are not wired yet. Initial balance is zero until budget controls are implemented.
