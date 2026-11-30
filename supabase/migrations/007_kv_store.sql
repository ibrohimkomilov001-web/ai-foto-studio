-- 007: Postgres key-value store used when Upstash Redis is not configured.
-- Holds short-lived cache, FSM state, update dedupe and flood counters. Idempotent.
begin;

create table if not exists public.kv (
  key text primary key check (length(key) between 1 and 256),
  value jsonb,
  counter integer not null default 0,
  expires_at timestamptz not null
);
create index if not exists kv_expires_idx on public.kv(expires_at);
alter table public.kv enable row level security;
revoke all on public.kv from public, anon, authenticated;
grant select, insert, update, delete on public.kv to service_role;

create or replace function public.kv_get(p_key text)
returns jsonb language sql stable security invoker set search_path = '' as $$
  select value from public.kv where key = p_key and expires_at > now()
$$;

create or replace function public.kv_set(p_key text, p_value jsonb, p_ttl integer)
returns void language sql security invoker set search_path = '' as $$
  insert into public.kv(key, value, counter, expires_at)
  values (p_key, p_value, 0, now() + make_interval(secs => greatest(p_ttl, 1)))
  on conflict (key) do update set value = excluded.value, counter = 0, expires_at = excluded.expires_at
$$;

-- True only for the first caller while the key is alive.
create or replace function public.kv_set_nx(p_key text, p_ttl integer)
returns boolean language plpgsql security invoker set search_path = '' as $$
begin
  insert into public.kv(key, value, expires_at)
  values (p_key, 'true'::jsonb, now() + make_interval(secs => greatest(p_ttl, 1)))
  on conflict (key) do update set value = excluded.value, counter = 0, expires_at = excluded.expires_at
    where public.kv.expires_at <= now();
  return found;
end $$;

create or replace function public.kv_del(p_keys text[])
returns void language sql security invoker set search_path = '' as $$
  delete from public.kv where key = any(p_keys)
$$;

-- Fixed-window flood control: false when the user must be ignored.
create or replace function public.kv_flood(p_user bigint, p_limit integer, p_window integer, p_ban integer)
returns boolean language plpgsql security invoker set search_path = '' as $$
declare k text := 'studio:flood:' || p_user; n integer;
begin
  if exists (select 1 from public.kv where key = 'studio:flood:ban:' || p_user and expires_at > now()) then
    return false;
  end if;
  insert into public.kv(key, counter, expires_at) values (k, 1, now() + make_interval(secs => p_window))
  on conflict (key) do update set
    counter = case when public.kv.expires_at <= now() then 1 else public.kv.counter + 1 end,
    expires_at = case when public.kv.expires_at <= now() then excluded.expires_at else public.kv.expires_at end
  returning counter into n;
  if n > p_limit * 3 then
    perform public.kv_set('studio:flood:ban:' || p_user, 'true'::jsonb, p_ban);
    return false;
  end if;
  return n <= p_limit;
end $$;

create or replace function public.kv_cleanup()
returns integer language plpgsql security invoker set search_path = '' as $$
declare n integer;
begin
  delete from public.kv where expires_at < now() - interval '1 minute';
  get diagnostics n = row_count;
  return n;
end $$;

do $$
declare f text;
begin
  foreach f in array array['public.kv_get(text)', 'public.kv_set(text,jsonb,integer)', 'public.kv_set_nx(text,integer)',
                           'public.kv_del(text[])', 'public.kv_flood(bigint,integer,integer,integer)', 'public.kv_cleanup()']
  loop
    execute 'revoke all on function ' || f || ' from public, anon, authenticated';
    execute 'grant execute on function ' || f || ' to service_role';
  end loop;
end $$;

commit;
