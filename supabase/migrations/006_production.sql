-- 006: production feature set (profiles, payments, referrals, promo codes,
-- forced subscription, admins, broadcasts, statistics, cleanup).
-- Idempotent: safe to re-run.
begin;

-- ---------- users ----------
alter table public.users
  add column if not exists username text,
  add column if not exists first_name text,
  add column if not exists language text not null default 'uz',
  add column if not exists is_banned boolean not null default false,
  add column if not exists bot_blocked boolean not null default false,
  add column if not exists last_active_at timestamptz not null default now(),
  add column if not exists premium_until timestamptz,
  add column if not exists discount_percent integer not null default 0;
do $$ begin
  alter table public.users add constraint users_language_valid check (language in ('uz','ru','en'));
exception when duplicate_object then null; end $$;
do $$ begin
  alter table public.users add constraint users_discount_valid check (discount_percent between 0 and 90);
exception when duplicate_object then null; end $$;
create index if not exists users_last_active_idx on public.users(last_active_at);
create index if not exists users_created_idx on public.users(created_at);
create index if not exists users_username_idx on public.users(lower(username));

-- ---------- generations ----------
alter table public.generations
  add column if not exists kind text not null default 'edit',
  add column if not exists cost integer not null default 1,
  add column if not exists started_at timestamptz,
  add column if not exists finished_at timestamptz,
  add column if not exists result_file_id text,
  add column if not exists error text;
alter table public.generations drop constraint if exists generation_input_valid;
do $$ begin
  alter table public.generations add constraint generation_input_valid_v2 check (
    (source_file_id is null or length(source_file_id) between 1 and 512)
    and (prompt is null or length(trim(prompt)) between 1 and 4000)
    and (source_file_id is null or prompt is not null));
exception when duplicate_object then null; end $$;
do $$ begin
  alter table public.generations add constraint generation_kind_valid check (kind in
    ('generate','edit','photoshoot','enhance','background','remove_bg','restore','template'));
exception when duplicate_object then null; end $$;
do $$ begin
  alter table public.generations add constraint generation_cost_valid check (cost between 0 and 100);
exception when duplicate_object then null; end $$;
create index if not exists generations_status_idx on public.generations(status, created_at);
create index if not exists generations_created_idx on public.generations(created_at);

-- ---------- payments ----------
alter table public.payments
  add column if not exists package_id text,
  add column if not exists credits integer not null default 0,
  add column if not exists status text not null default 'paid',
  add column if not exists refunded_at timestamptz;
do $$ begin
  alter table public.payments add constraint payments_status_valid check (status in ('paid','refunded'));
exception when duplicate_object then null; end $$;
create index if not exists payments_created_idx on public.payments(created_at);
create index if not exists payments_user_idx on public.payments(telegram_id, created_at desc);

-- ---------- referrals ----------
alter table public.referrals
  add column if not exists rewarded boolean not null default false,
  add column if not exists rewarded_at timestamptz,
  add column if not exists created_at timestamptz not null default now();
create index if not exists referrals_referrer_idx on public.referrals(referrer_id, rewarded_at);

-- ---------- new tables ----------
create table if not exists public.credit_packages (
  id text primary key check (id ~ '^[a-z0-9_]{1,32}$'),
  title text not null check (length(title) between 1 and 64),
  credits integer not null check (credits between 1 and 100000),
  stars integer not null check (stars between 1 and 100000),
  premium_days integer not null default 0 check (premium_days between 0 and 365),
  sort integer not null default 0,
  active boolean not null default true
);
create table if not exists public.promo_codes (
  code text primary key check (code ~ '^[A-Z0-9_]{3,32}$'),
  kind text not null check (kind in ('credits','discount')),
  value integer not null check (value between 1 and 100000),
  max_uses integer not null default 1 check (max_uses between 1 and 1000000),
  used integer not null default 0 check (used >= 0),
  expires_at timestamptz,
  active boolean not null default true,
  created_by bigint,
  created_at timestamptz not null default now(),
  check (kind <> 'discount' or value <= 90)
);
create table if not exists public.promo_redemptions (
  code text not null references public.promo_codes(code) on delete cascade,
  telegram_id bigint not null references public.users(telegram_id),
  created_at timestamptz not null default now(),
  primary key (code, telegram_id)
);
create table if not exists public.channels (
  chat_id bigint primary key,
  title text not null check (length(title) between 1 and 256),
  username text,
  invite_link text,
  enabled boolean not null default true,
  created_at timestamptz not null default now()
);
create table if not exists public.admins (
  telegram_id bigint primary key check (telegram_id > 0),
  permissions text[] not null default '{}',
  added_by bigint,
  created_at timestamptz not null default now()
);
create table if not exists public.broadcasts (
  id uuid primary key default gen_random_uuid(),
  admin_id bigint not null,
  from_chat_id bigint not null,
  message_id bigint not null,
  reply_markup jsonb,
  status text not null default 'draft' check (status in ('draft','running','paused','cancelled','done')),
  cursor_id bigint not null default 0,
  total integer not null default 0,
  sent integer not null default 0,
  failed integer not null default 0,
  blocked integer not null default 0,
  created_at timestamptz not null default now(),
  started_at timestamptz,
  finished_at timestamptz
);

-- ---------- RLS: service role only ----------
alter table public.credit_packages enable row level security;
alter table public.promo_codes enable row level security;
alter table public.promo_redemptions enable row level security;
alter table public.channels enable row level security;
alter table public.admins enable row level security;
alter table public.broadcasts enable row level security;
revoke all on public.credit_packages, public.promo_codes, public.promo_redemptions, public.channels,
  public.admins, public.broadcasts from public, anon, authenticated;
grant select, insert, update, delete on public.credit_packages, public.promo_codes, public.promo_redemptions,
  public.channels, public.admins, public.broadcasts to service_role;
grant delete on public.generation_daily_quota to service_role;

-- ---------- defaults ----------
insert into public.settings(key, value) values
  ('generation_enabled', 'true'::jsonb),
  ('maintenance', 'false'::jsonb),
  ('user_daily_limit', '30'::jsonb),
  ('premium_daily_limit', '100'::jsonb),
  ('max_active_jobs', '2'::jsonb),
  ('welcome_bonus', '3'::jsonb),
  ('referral_bonus', '5'::jsonb),
  ('referral_new_bonus', '2'::jsonb),
  ('referral_daily_cap', '20'::jsonb),
  ('subscription_enabled', 'false'::jsonb),
  ('subscription_text', '""'::jsonb),
  ('global_discount', '0'::jsonb),
  ('ai_cost_usd', '0.039'::jsonb),
  ('ai_model', '""'::jsonb),
  ('retention_days', '30'::jsonb),
  ('cost_generate', '1'::jsonb), ('cost_edit', '1'::jsonb), ('cost_photoshoot', '2'::jsonb),
  ('cost_enhance', '1'::jsonb), ('cost_background', '1'::jsonb), ('cost_remove_bg', '1'::jsonb),
  ('cost_restore', '1'::jsonb), ('cost_template', '1'::jsonb)
on conflict (key) do nothing;
-- Generation was blocked (limit 0) during the test phase; open it for release.
update public.settings set value = '300'::jsonb
 where key = 'daily_generation_limit' and (value #>> '{}')::integer <= 0;

insert into public.credit_packages(id, title, credits, stars, premium_days, sort) values
  ('start', 'Start', 10, 50, 0, 1),
  ('standard', 'Standard', 30, 130, 0, 2),
  ('pro', 'Pro', 100, 400, 0, 3),
  ('premium', 'Premium 30 kun', 300, 1000, 30, 4)
on conflict (id) do nothing;

-- ---------- helpers ----------
create or replace function public.setting_int(p_key text, p_default integer)
returns integer language sql stable security invoker set search_path = '' as $$
  select coalesce((select (value #>> '{}')::integer from public.settings where key = p_key), p_default)
$$;
create or replace function public.setting_bool(p_key text, p_default boolean)
returns boolean language sql stable security invoker set search_path = '' as $$
  select coalesce((select (value #>> '{}')::boolean from public.settings where key = p_key), p_default)
$$;

-- Grant credits once per reference. Returns true when applied.
create or replace function public.grant_credits(p_user bigint, p_amount integer, p_ref text)
returns boolean language plpgsql security invoker set search_path = '' as $$
begin
  if p_amount is null or p_amount <= 0 then return false; end if;
  insert into public.credit_transactions(telegram_id, amount, reference)
  values (p_user, p_amount, p_ref) on conflict (reference) do nothing;
  if not found then return false; end if;
  update public.users set credits = credits + p_amount where telegram_id = p_user;
  return true;
end $$;

-- ---------- registration ----------
create or replace function public.register_user(p_user bigint, p_username text, p_first text,
  p_lang text, p_referrer bigint)
returns jsonb language plpgsql security invoker set search_path = '' as $$
declare ins boolean; u public.users; pending boolean;
begin
  if p_user is null or p_user <= 0 then raise exception 'invalid user'; end if;
  insert into public.users(telegram_id, username, first_name, language)
  values (p_user, left(p_username, 64), left(p_first, 128),
          case when p_lang in ('uz','ru','en') then p_lang else 'uz' end)
  on conflict (telegram_id) do update
    set username = excluded.username, first_name = excluded.first_name,
        last_active_at = now(), bot_blocked = false
  returning (xmax = 0) into ins;
  if ins then
    perform public.grant_credits(p_user, public.setting_int('welcome_bonus', 0), 'welcome:' || p_user);
    if p_referrer is not null and p_referrer > 0 and p_referrer <> p_user
       and exists (select 1 from public.users where telegram_id = p_referrer and not is_banned) then
      insert into public.referrals(referred_id, referrer_id) values (p_user, p_referrer)
      on conflict do nothing;
    end if;
  end if;
  select * into u from public.users where telegram_id = p_user;
  pending := exists (select 1 from public.referrals where referred_id = p_user and not rewarded);
  return jsonb_build_object('is_new', ins, 'language', u.language, 'is_banned', u.is_banned,
    'credits', u.credits, 'premium_until', u.premium_until, 'referral_pending', pending);
end $$;

-- Rewards a pending referral once the referred user passes all gates.
create or replace function public.reward_referral(p_user bigint)
returns bigint language plpgsql security invoker set search_path = '' as $$
declare r public.referrals; today integer;
begin
  select * into r from public.referrals where referred_id = p_user and not rewarded for update;
  if not found then return null; end if;
  if exists (select 1 from public.users where telegram_id = r.referrer_id and is_banned) then return null; end if;
  select count(*) into today from public.referrals
   where referrer_id = r.referrer_id and rewarded and rewarded_at >= date_trunc('day', now());
  if today >= public.setting_int('referral_daily_cap', 20) then return null; end if;
  update public.referrals set rewarded = true, rewarded_at = now() where referred_id = p_user;
  perform public.grant_credits(r.referrer_id, public.setting_int('referral_bonus', 0), 'referral:' || p_user);
  perform public.grant_credits(p_user, public.setting_int('referral_new_bonus', 0), 'referral_new:' || p_user);
  return r.referrer_id;
end $$;

-- ---------- generation lifecycle ----------
create or replace function public.reserve_job(p_user bigint, p_update bigint, p_model text,
  p_kind text, p_file text, p_prompt text)
returns jsonb language plpgsql security invoker set search_path = '' as $$
declare u public.users; j uuid; owner bigint; c integer; lim integer; used integer; ulim integer; n integer;
begin
  if p_kind not in ('generate','edit','photoshoot','enhance','background','remove_bg','restore','template') then
    raise exception 'invalid kind'; end if;
  if p_prompt is null or length(trim(p_prompt)) not between 1 and 4000 then raise exception 'invalid prompt'; end if;
  if p_file is not null and length(p_file) not between 1 and 512 then raise exception 'invalid file'; end if;
  if p_kind <> 'generate' and p_file is null then raise exception 'source required'; end if;
  select * into u from public.users where telegram_id = p_user for update;
  if not found then return jsonb_build_object('status', 'no_user'); end if;
  if u.is_banned then return jsonb_build_object('status', 'banned'); end if;
  select id, telegram_id into j, owner from public.generations where update_id = p_update;
  if j is not null then
    return jsonb_build_object('status', case when owner = p_user then 'duplicate' else 'conflict' end, 'job_id', j);
  end if;
  if not public.setting_bool('generation_enabled', true) then return jsonb_build_object('status', 'disabled'); end if;
  lim := public.setting_int('daily_generation_limit', 0);
  select coalesce((select attempts from public.generation_daily_quota where day = (now() at time zone 'UTC')::date), 0) into used;
  if lim <= 0 or used >= lim then return jsonb_build_object('status', 'daily_limit'); end if;
  ulim := case when u.premium_until > now() then public.setting_int('premium_daily_limit', 100)
               else public.setting_int('user_daily_limit', 30) end;
  select count(*) into n from public.generations
   where telegram_id = p_user and created_at >= date_trunc('day', now() at time zone 'UTC') at time zone 'UTC';
  if n >= ulim then return jsonb_build_object('status', 'user_limit', 'limit', ulim); end if;
  select count(*) into n from public.generations where telegram_id = p_user and status in ('queued','running');
  if n >= public.setting_int('max_active_jobs', 2) then return jsonb_build_object('status', 'busy'); end if;
  c := greatest(public.setting_int('cost_' || p_kind, 1), 0);
  if u.credits < c then return jsonb_build_object('status', 'no_credits', 'cost', c, 'credits', u.credits); end if;
  insert into public.generations(telegram_id, update_id, model, kind, cost, source_file_id, prompt)
  values (p_user, p_update, p_model, p_kind, c, p_file, p_prompt) returning id into j;
  if c > 0 then
    update public.users set credits = credits - c where telegram_id = p_user;
    insert into public.credit_transactions(telegram_id, amount, reference) values (p_user, -c, 'reserve:' || j);
  end if;
  return jsonb_build_object('status', 'ok', 'job_id', j, 'cost', c, 'credits', u.credits - c);
end $$;

create or replace function public.claim_job(p_job uuid)
returns text language plpgsql security invoker set search_path = '' as $$
declare s text; d date := (now() at time zone 'UTC')::date; n integer; lim integer;
begin
  select status into s from public.generations where id = p_job for update;
  if not found then return 'missing'; end if;
  if s <> 'queued' then return 'not_queued'; end if;
  lim := public.setting_int('daily_generation_limit', 0);
  if lim <= 0 then return 'quota'; end if;
  insert into public.generation_daily_quota(day, attempts) values (d, 0) on conflict (day) do nothing;
  update public.generation_daily_quota set attempts = attempts + 1 where day = d and attempts < lim
  returning attempts into n;
  if n is null then return 'quota'; end if;
  update public.generations set status = 'running', started_at = now() where id = p_job;
  return 'ok';
end $$;

-- Refunds the reserved cost on failure (replaces the 1-credit version).
create or replace function public.finish_generation(p_job uuid, p_success boolean)
returns boolean language plpgsql security invoker set search_path = '' as $$
declare u bigint; c integer;
begin
  if p_success is null then raise exception 'missing outcome'; end if;
  update public.generations
     set status = case when p_success then 'succeeded' else 'failed' end, finished_at = now()
   where id = p_job and (status = 'running' or (not p_success and status = 'queued'))
  returning telegram_id, cost into u, c;
  if not found then return false; end if;
  if not p_success and c > 0 then
    perform public.grant_credits(u, c, 'refund:' || p_job);
  end if;
  return true;
end $$;

create or replace function public.expire_queued_jobs()
returns integer language plpgsql security invoker set search_path = '' as $$
declare j uuid; n integer := 0;
begin
  for j in select id from public.generations
            where (status = 'queued' and created_at < now() - interval '30 minutes')
               or (status = 'running' and coalesce(started_at, created_at) < now() - interval '20 minutes')
            order by created_at limit 200 for update skip locked
  loop
    if public.finish_generation(j, false) then n := n + 1; end if;
  end loop;
  return n;
end $$;

-- ---------- payments ----------
create or replace function public.credit_payment(p_charge text, p_user bigint, p_package text, p_stars integer)
returns jsonb language plpgsql security invoker set search_path = '' as $$
declare pkg public.credit_packages; b integer;
begin
  if p_charge is null or length(p_charge) not between 1 and 256 or p_stars is null or p_stars <= 0 then
    raise exception 'invalid payment'; end if;
  select * into pkg from public.credit_packages where id = p_package;
  insert into public.payments(telegram_charge_id, telegram_id, stars, package_id, credits)
  values (p_charge, p_user, p_stars, p_package, coalesce(pkg.credits, 0))
  on conflict (telegram_charge_id) do nothing;
  if not found then
    return jsonb_build_object('status', 'duplicate');
  end if;
  if pkg.id is null then
    return jsonb_build_object('status', 'unknown_package');
  end if;
  perform public.grant_credits(p_user, pkg.credits, 'payment:' || p_charge);
  update public.users
     set discount_percent = 0,
         premium_until = case when pkg.premium_days > 0
           then greatest(coalesce(premium_until, now()), now()) + make_interval(days => pkg.premium_days)
           else premium_until end
   where telegram_id = p_user returning credits into b;
  return jsonb_build_object('status', 'ok', 'credits', pkg.credits, 'balance', b, 'premium_days', pkg.premium_days);
end $$;

create or replace function public.refund_payment(p_charge text)
returns jsonb language plpgsql security invoker set search_path = '' as $$
declare p public.payments; take integer;
begin
  select * into p from public.payments where telegram_charge_id = p_charge for update;
  if not found then return jsonb_build_object('status', 'missing'); end if;
  if p.status <> 'paid' then return jsonb_build_object('status', 'already_refunded'); end if;
  update public.payments set status = 'refunded', refunded_at = now() where telegram_charge_id = p_charge;
  select least(credits, p.credits) into take from public.users where telegram_id = p.telegram_id for update;
  if take > 0 then
    insert into public.credit_transactions(telegram_id, amount, reference)
    values (p.telegram_id, -take, 'refund_payment:' || p_charge) on conflict (reference) do nothing;
    if found then update public.users set credits = credits - take where telegram_id = p.telegram_id; end if;
  end if;
  return jsonb_build_object('status', 'ok', 'user', p.telegram_id, 'stars', p.stars, 'credits_removed', coalesce(take, 0));
end $$;

-- ---------- promo codes ----------
create or replace function public.redeem_promo(p_user bigint, p_code text)
returns jsonb language plpgsql security invoker set search_path = '' as $$
declare pc public.promo_codes; c text := upper(trim(p_code));
begin
  select * into pc from public.promo_codes where code = c for update;
  if not found or not pc.active or (pc.expires_at is not null and pc.expires_at < now()) then
    return jsonb_build_object('status', 'invalid'); end if;
  if pc.used >= pc.max_uses then return jsonb_build_object('status', 'exhausted'); end if;
  insert into public.promo_redemptions(code, telegram_id) values (c, p_user) on conflict do nothing;
  if not found then return jsonb_build_object('status', 'used'); end if;
  update public.promo_codes set used = used + 1 where code = c;
  if pc.kind = 'credits' then
    perform public.grant_credits(p_user, pc.value, 'promo:' || c || ':' || p_user);
  else
    update public.users set discount_percent = greatest(discount_percent, pc.value) where telegram_id = p_user;
  end if;
  return jsonb_build_object('status', 'ok', 'kind', pc.kind, 'value', pc.value);
end $$;

-- ---------- broadcasts ----------
create or replace function public.broadcast_progress(p_id uuid, p_cursor bigint, p_sent integer,
  p_failed integer, p_blocked integer, p_done boolean)
returns text language plpgsql security invoker set search_path = '' as $$
declare s text;
begin
  update public.broadcasts
     set cursor_id = greatest(cursor_id, p_cursor), sent = sent + p_sent, failed = failed + p_failed,
         blocked = blocked + p_blocked,
         status = case when p_done and status = 'running' then 'done' else status end,
         finished_at = case when p_done and status = 'running' then now() else finished_at end
   where id = p_id returning status into s;
  return s;
end $$;

create or replace function public.start_broadcast(p_id uuid)
returns jsonb language plpgsql security invoker set search_path = '' as $$
declare t integer;
begin
  select count(*) into t from public.users where not is_banned and not bot_blocked;
  update public.broadcasts set status = 'running', total = t, started_at = now()
   where id = p_id and status in ('draft','paused');
  if not found then return jsonb_build_object('status', 'invalid'); end if;
  return jsonb_build_object('status', 'ok', 'total', t);
end $$;

-- ---------- statistics ----------
create or replace function public.admin_stats()
returns jsonb language sql stable security invoker set search_path = '' as $$
  with g as (select status, created_at from public.generations),
       p as (select stars, status, created_at from public.payments)
  select jsonb_build_object(
    'users', (select count(*) from public.users),
    'users_today', (select count(*) from public.users where created_at >= date_trunc('day', now())),
    'users_week', (select count(*) from public.users where created_at >= now() - interval '7 days'),
    'users_month', (select count(*) from public.users where created_at >= now() - interval '30 days'),
    'active_today', (select count(*) from public.users where last_active_at >= now() - interval '1 day'),
    'active_week', (select count(*) from public.users where last_active_at >= now() - interval '7 days'),
    'active_month', (select count(*) from public.users where last_active_at >= now() - interval '30 days'),
    'banned', (select count(*) from public.users where is_banned),
    'bot_blocked', (select count(*) from public.users where bot_blocked),
    'premium', (select count(*) from public.users where premium_until > now()),
    'credits_outstanding', (select coalesce(sum(credits), 0) from public.users),
    'queued', (select count(*) from g where status = 'queued'),
    'running', (select count(*) from g where status = 'running'),
    'succeeded', (select count(*) from g where status = 'succeeded'),
    'failed', (select count(*) from g where status = 'failed'),
    'gen_today', (select count(*) from g where created_at >= date_trunc('day', now())),
    'gen_week', (select count(*) from g where created_at >= now() - interval '7 days'),
    'gen_month', (select count(*) from g where created_at >= now() - interval '30 days'),
    'ok_today', (select count(*) from g where status = 'succeeded' and created_at >= date_trunc('day', now())),
    'ok_week', (select count(*) from g where status = 'succeeded' and created_at >= now() - interval '7 days'),
    'ok_month', (select count(*) from g where status = 'succeeded' and created_at >= now() - interval '30 days'),
    'payments', (select count(*) from p where status = 'paid'),
    'refunded', (select count(*) from p where status = 'refunded'),
    'stars_total', (select coalesce(sum(stars), 0) from p where status = 'paid'),
    'stars_today', (select coalesce(sum(stars), 0) from p where status = 'paid' and created_at >= date_trunc('day', now())),
    'stars_week', (select coalesce(sum(stars), 0) from p where status = 'paid' and created_at >= now() - interval '7 days'),
    'stars_month', (select coalesce(sum(stars), 0) from p where status = 'paid' and created_at >= now() - interval '30 days'),
    'referrals', (select count(*) from public.referrals),
    'referrals_rewarded', (select count(*) from public.referrals where rewarded)
  )
$$;

create or replace function public.user_profile(p_user bigint)
returns jsonb language sql stable security invoker set search_path = '' as $$
  select case when u.telegram_id is null then null else jsonb_build_object(
    'telegram_id', u.telegram_id, 'username', u.username, 'first_name', u.first_name,
    'credits', u.credits, 'language', u.language, 'is_banned', u.is_banned, 'bot_blocked', u.bot_blocked,
    'created_at', u.created_at, 'last_active_at', u.last_active_at, 'premium_until', u.premium_until,
    'discount_percent', u.discount_percent,
    'generations', (select count(*) from public.generations where telegram_id = u.telegram_id),
    'succeeded', (select count(*) from public.generations where telegram_id = u.telegram_id and status = 'succeeded'),
    'stars', (select coalesce(sum(stars), 0) from public.payments where telegram_id = u.telegram_id and status = 'paid'),
    'invited', (select count(*) from public.referrals where referrer_id = u.telegram_id),
    'invited_rewarded', (select count(*) from public.referrals where referrer_id = u.telegram_id and rewarded),
    'referred_by', (select referrer_id from public.referrals where referred_id = u.telegram_id)
  ) end
  from (select 1) one left join public.users u on u.telegram_id = p_user
$$;

create or replace function public.top_referrers(p_limit integer)
returns table(referrer_id bigint, invited bigint, rewarded bigint)
language sql stable security invoker set search_path = '' as $$
  select referrer_id, count(*), count(*) filter (where rewarded)
    from public.referrals group by referrer_id order by count(*) desc limit least(greatest(p_limit, 1), 50)
$$;

-- ---------- cleanup ----------
create or replace function public.cleanup_old_data()
returns jsonb language plpgsql security invoker set search_path = '' as $$
declare d integer := greatest(public.setting_int('retention_days', 30), 1); a integer; b integer; q integer;
begin
  update public.generations set prompt = null, source_file_id = null
   where created_at < now() - make_interval(days => d) and status in ('succeeded','failed')
     and (prompt is not null or source_file_id is not null);
  get diagnostics a = row_count;
  delete from public.broadcasts where status in ('done','cancelled') and created_at < now() - interval '90 days';
  get diagnostics b = row_count;
  delete from public.generation_daily_quota where day < (now() at time zone 'UTC')::date - 90;
  get diagnostics q = row_count;
  return jsonb_build_object('anonymized_generations', a, 'deleted_broadcasts', b, 'deleted_quota_days', q);
end $$;

-- ---------- function privileges ----------
do $$
declare f text;
begin
  foreach f in array array[
    'public.setting_int(text,integer)', 'public.setting_bool(text,boolean)',
    'public.grant_credits(bigint,integer,text)', 'public.register_user(bigint,text,text,text,bigint)',
    'public.reward_referral(bigint)', 'public.reserve_job(bigint,bigint,text,text,text,text)',
    'public.claim_job(uuid)', 'public.finish_generation(uuid,boolean)', 'public.expire_queued_jobs()',
    'public.credit_payment(text,bigint,text,integer)', 'public.refund_payment(text)',
    'public.redeem_promo(bigint,text)', 'public.broadcast_progress(uuid,bigint,integer,integer,integer,boolean)',
    'public.start_broadcast(uuid)', 'public.admin_stats()', 'public.user_profile(bigint)',
    'public.top_referrers(integer)', 'public.cleanup_old_data()']
  loop
    execute 'revoke all on function ' || f || ' from public, anon, authenticated';
    execute 'grant execute on function ' || f || ' to service_role';
  end loop;
end $$;

commit;
