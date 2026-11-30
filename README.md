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
