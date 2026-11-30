"""Webhook load test for a STAGING deployment (never production).

Sends signed synthetic /start and menu updates concurrently and reports latency percentiles.
Synthetic users are registered in the target database (IDs 9_000_000_000+), so point it at staging and
remove them afterwards with: delete from users where telegram_id >= 9000000000;

Usage:
  LOAD_TEST_URL=https://staging.example.com TELEGRAM_WEBHOOK_SECRET=... \
  python -m scripts.load_test --users 200 --concurrency 20
"""
import argparse
import asyncio
import os
import statistics
import time
import httpx

BASE_ID = 9_000_000_000


def update(update_id: int, user_id: int, text: str) -> dict:
    return {"update_id": update_id, "message": {
        "message_id": update_id, "date": int(time.time()), "text": text,
        "chat": {"id": user_id, "type": "private"},
        "from": {"id": user_id, "is_bot": False, "first_name": "Load", "language_code": "uz"}}}


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--users", type=int, default=100)
    parser.add_argument("--concurrency", type=int, default=10)
    args = parser.parse_args()
    url = os.environ["LOAD_TEST_URL"].rstrip("/") + "/api/telegram"
    if "ai-foto-studio.vercel.app" in url:
        raise SystemExit("Refusing to load-test production")
    headers = {"X-Telegram-Bot-Api-Secret-Token": os.environ["TELEGRAM_WEBHOOK_SECRET"]}
    semaphore = asyncio.Semaphore(args.concurrency)
    latencies, errors = [], 0
    seed = int(time.time()) * 1000

    async def one(client: httpx.AsyncClient, i: int, text: str):
        nonlocal errors
        async with semaphore:
            started = time.perf_counter()
            try:
                response = await client.post(url, json=update(seed + i, BASE_ID + i % args.users, text),
                                             headers=headers, timeout=30)
                response.raise_for_status()
                latencies.append(time.perf_counter() - started)
            except httpx.HTTPError:
                errors += 1

    async with httpx.AsyncClient() as client:
        started = time.perf_counter()
        await asyncio.gather(*(one(client, i, "/start" if i < args.users else "/help") for i in range(args.users * 2)))
        total = time.perf_counter() - started
    if latencies:
        q = statistics.quantiles(latencies, n=100)
        print(f"requests={len(latencies) + errors} errors={errors} rps={len(latencies) / total:.1f}")
        print(f"p50={q[49] * 1000:.0f}ms p95={q[94] * 1000:.0f}ms p99={q[98] * 1000:.0f}ms max={max(latencies) * 1000:.0f}ms")
    else:
        print(f"all {errors} requests failed")


if __name__ == "__main__":
    asyncio.run(main())
