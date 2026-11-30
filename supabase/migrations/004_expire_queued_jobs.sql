create index generations_pending_idx on public.generations(created_at) where status='queued';
create function public.expire_queued_jobs()
returns integer language plpgsql security invoker set search_path='' as $$
declare j uuid; n integer:=0;
begin
 for j in select id from public.generations where status='queued' and created_at < now()-interval '30 minutes' order by created_at limit 100 for update skip locked
 loop
  if public.finish_generation(j,false) then n:=n+1; end if;
 end loop;
 return n;
end $$;
revoke all on function public.expire_queued_jobs() from public,anon,authenticated;
grant execute on function public.expire_queued_jobs() to service_role;
