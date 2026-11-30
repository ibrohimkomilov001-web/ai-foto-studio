"""Deploy without GitHub Actions: Supabase migration -> Vercel env -> Vercel deploy -> Telegram setup.

Credentials are read from the environment (in a Claude cloud session the network proxy injects them):
  VERCEL_TOKEN           Vercel access token (Authorization: Bearer)
  SUPABASE_ACCESS_TOKEN  Supabase personal access token for the Management API
Usage: python -m scripts.deploy [--skip-migrate] [--skip-deploy]
"""
import argparse
import json
import os
import pathlib
import secrets
import subprocess
import sys
import time
import httpx

TEAM = "team_FswDyeCKtpKjSCOyhint56sR"
PROJECT = "prj_1eGqWyxW1Ng01L7oFgAtw398eivq"
SUPABASE_REF = "qeasguwvmznlmdervmcr"
BASE = "https://ai-foto-studio.vercel.app"
VERCEL_CLI = "vercel@39.3.0"
ROOT = pathlib.Path(__file__).resolve().parent.parent


def migrate(client: httpx.Client) -> None:
    url = f"https://api.supabase.com/v1/projects/{SUPABASE_REF}/database/query"
    headers = {"Authorization": "Bearer " + os.environ["SUPABASE_ACCESS_TOKEN"]}
    def query(sql: str):
        r = client.post(url, headers=headers, json={"query": sql}, timeout=120)
        if r.status_code >= 400:
            sys.exit(f"Supabase query failed: HTTP {r.status_code} {r.text[:500]}")
        return r.json()
    query("""create table if not exists public.schema_migrations (name text primary key, applied_at timestamptz not null default now());
alter table public.schema_migrations enable row level security;
revoke all on public.schema_migrations from public, anon, authenticated;
insert into public.schema_migrations(name)
select n from unnest(array['001_initial.sql','002_generation_credits.sql','003_image_jobs.sql','004_expire_queued_jobs.sql','005_admin_credits.sql']) n
where to_regclass('public.users') is not null and to_regprocedure('public.admin_adjust_credits(bigint,bigint,bigint,integer)') is not null
on conflict do nothing;""")
    applied = {row["name"] for row in query("select name from public.schema_migrations")}
    for path in sorted((ROOT / "supabase" / "migrations").glob("*.sql")):
        if path.name in applied:
            print("skip", path.name)
            continue
        print("apply", path.name)
        query(path.read_text())
        query(f"insert into public.schema_migrations(name) values ('{path.name}')")
    query("notify pgrst, 'reload schema'")
    check = query("select to_regprocedure('public.reserve_job(bigint,bigint,text,text,text,text)') is not null as ok")
    if not check or not check[0].get("ok"):
        sys.exit("Migration verification failed")
    print("Database ready")


def vercel_env(client: httpx.Client, setup_secret: str) -> None:
    headers = {"Authorization": "Bearer " + os.environ["VERCEL_TOKEN"]}
    url = f"https://api.vercel.com/v10/projects/{PROJECT}/env?teamId={TEAM}&upsert=true"
    for key, value, kind in (("GENERATION_ENABLED", os.getenv("GENERATION_ENABLED", "true"), "plain"),
                             ("APP_BASE_URL", BASE, "plain"), ("SETUP_SECRET", setup_secret, "sensitive")):
        r = client.post(url, headers=headers, json={"key": key, "value": value, "type": kind, "target": ["production"]})
        if r.status_code >= 400:
            sys.exit(f"Vercel env {key} failed: HTTP {r.status_code}")
        print("env set:", key)


def deploy() -> None:
    link = ROOT / ".vercel" / "project.json"
    link.parent.mkdir(exist_ok=True)
    link.write_text(json.dumps({"orgId": TEAM, "projectId": PROJECT}))
    result = subprocess.run(["npx", "-y", VERCEL_CLI, "deploy", "--prod", "--yes", "--token", os.environ["VERCEL_TOKEN"]],
                            cwd=ROOT, text=True, capture_output=True)
    print(result.stdout[-2000:])
    if result.returncode != 0:
        print(result.stderr[-3000:])
        sys.exit("Vercel deploy failed")


def setup(client: httpx.Client, setup_secret: str) -> None:
    for _ in range(30):
        try:
            if client.get(BASE + "/", timeout=10).json().get("status") == "ok":
                break
        except Exception:
            pass
        time.sleep(5)
    else:
        sys.exit("Health check failed")
    r = client.post(BASE + "/api/maintenance/setup", headers={"Authorization": "Bearer " + setup_secret}, timeout=60)
    print("setup:", r.status_code, json.dumps(r.json() if r.headers.get("content-type", "").startswith("application/json") else r.text, ensure_ascii=False))
    if r.status_code != 200:
        sys.exit("Setup failed")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--skip-migrate", action="store_true")
    parser.add_argument("--skip-deploy", action="store_true")
    args = parser.parse_args()
    setup_secret = secrets.token_urlsafe(32)
    with httpx.Client() as client:
        if not args.skip_migrate:
            migrate(client)
        vercel_env(client, setup_secret)
        if not args.skip_deploy:
            deploy()
        setup(client, setup_secret)


if __name__ == "__main__":
    main()
