begin;
create table public.users (
 telegram_id bigint primary key check (telegram_id > 0),
 credits integer not null default 0 check (credits >= 0),
 created_at timestamptz not null default now()
);
create table public.generations (
 id uuid primary key default gen_random_uuid(),
 telegram_id bigint not null references public.users(telegram_id),
 update_id bigint not null unique,
 status text not null default 'queued' check (status in ('queued','running','succeeded','failed')),
 model text,
 created_at timestamptz not null default now()
);
create table public.credit_transactions (
 id uuid primary key default gen_random_uuid(),
 telegram_id bigint not null references public.users(telegram_id),
 amount integer not null check (amount <> 0),
 reference text not null unique,
 created_at timestamptz not null default now()
);
create table public.payments (
 telegram_charge_id text primary key,
 telegram_id bigint not null references public.users(telegram_id),
 stars integer not null check (stars > 0),
 created_at timestamptz not null default now()
);
create table public.referrals (
 referred_id bigint primary key references public.users(telegram_id),
 referrer_id bigint not null references public.users(telegram_id),
 check (referred_id <> referrer_id)
);
create table public.settings (
 key text primary key,
 value jsonb not null
);
create index generations_user_idx on public.generations(telegram_id, created_at desc);
alter table public.users enable row level security;
alter table public.generations enable row level security;
alter table public.credit_transactions enable row level security;
alter table public.payments enable row level security;
alter table public.referrals enable row level security;
alter table public.settings enable row level security;
revoke all on public.users, public.generations, public.credit_transactions, public.payments, public.referrals, public.settings from anon, authenticated;
grant select, insert, update, delete on public.users, public.generations, public.credit_transactions, public.payments, public.referrals, public.settings to service_role;
commit;
