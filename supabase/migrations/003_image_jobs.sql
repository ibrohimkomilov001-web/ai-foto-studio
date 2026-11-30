alter table public.generations add column source_file_id text, add column prompt text;
alter table public.generations add constraint generation_input_valid check ((source_file_id is null and prompt is null) or (source_file_id is not null and prompt is not null and length(source_file_id) between 1 and 512 and length(trim(prompt)) between 1 and 2000));
create table public.generation_daily_quota(day date primary key, attempts integer not null default 0 check(attempts>=0));
alter table public.generation_daily_quota enable row level security;
revoke all on public.generation_daily_quota from public,anon,authenticated;
grant select,insert,update on public.generation_daily_quota to service_role;
create function public.reserve_image_job(p_user bigint,p_update bigint,p_model text,p_file text,p_prompt text)
returns uuid language plpgsql security invoker set search_path='' as $$
declare j uuid;
begin
 if p_file is null or p_prompt is null or length(p_file) not between 1 and 512 or length(trim(p_prompt)) not between 1 and 2000 then raise exception 'invalid input'; end if;
 j:=public.reserve_generation(p_user,p_update,p_model);
 if j is null then return null; end if;
 update public.generations set source_file_id=p_file,prompt=p_prompt where id=j and status='queued' and source_file_id is null;
 return j;
end $$;
create function public.claim_image_job(p_job uuid)
returns boolean language plpgsql security invoker set search_path='' as $$
declare d date := (now() at time zone 'UTC')::date; n integer; lim integer;
begin
 select (value #>> '{}')::integer into lim from public.settings where key='daily_generation_limit';
 if lim is null or lim<=0 then return false; end if;
 perform 1 from public.generations where id=p_job and status='queued' and source_file_id is not null for update;
 if not found then return false; end if;
 insert into public.generation_daily_quota(day,attempts) values(d,0) on conflict(day) do nothing;
 update public.generation_daily_quota set attempts=attempts+1 where day=d and attempts<lim returning attempts into n;
 if n is null then return false; end if;
 update public.generations set status='running' where id=p_job;
 return true;
end $$;
insert into public.settings(key,value) values('daily_generation_limit','0'::jsonb) on conflict(key) do nothing;
revoke all on function public.reserve_image_job(bigint,bigint,text,text,text),public.claim_image_job(uuid) from public,anon,authenticated;
grant execute on function public.reserve_image_job(bigint,bigint,text,text,text),public.claim_image_job(uuid) to service_role;
