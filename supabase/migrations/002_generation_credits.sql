create function public.reserve_generation(p_user bigint,p_update bigint,p_model text)
returns uuid language plpgsql security invoker set search_path = '' as $$
declare j uuid;
begin
  perform 1 from public.users where telegram_id=p_user for update;
  if not found then return null; end if;
  select id into j from public.generations where update_id=p_update and telegram_id=p_user;
  if j is not null then return j; end if;
  if exists(select 1 from public.generations where update_id=p_update) then return null; end if;
  if not exists(select 1 from public.users where telegram_id=p_user and credits>=1) then return null; end if;
  insert into public.generations(telegram_id,update_id,model) values(p_user,p_update,p_model) returning id into j;
  update public.users set credits=credits-1 where telegram_id=p_user;
  insert into public.credit_transactions(telegram_id,amount,reference) values(p_user,-1,'reserve:'||j::text);
  return j;
end $$;
create function public.claim_generation(p_job uuid)
returns boolean language plpgsql security invoker set search_path = '' as $$
begin
  update public.generations set status='running' where id=p_job and status='queued';
  return found;
end $$;
create function public.finish_generation(p_job uuid,p_success boolean)
returns boolean language plpgsql security invoker set search_path = '' as $$
declare u bigint;
begin
  if p_success is null then raise exception 'missing outcome'; end if;
  update public.generations set status=case when p_success then 'succeeded' else 'failed' end
  where id=p_job and (status='running' or (not p_success and status='queued'))
  returning telegram_id into u;
  if not found then return false; end if;
  if not p_success then
    insert into public.credit_transactions(telegram_id,amount,reference) values(u,1,'refund:'||p_job::text);
    update public.users set credits=credits+1 where telegram_id=u;
  end if;
  return true;
end $$;
revoke all on function public.reserve_generation(bigint,bigint,text),public.claim_generation(uuid),public.finish_generation(uuid,boolean) from public,anon,authenticated;
grant execute on function public.reserve_generation(bigint,bigint,text),public.claim_generation(uuid),public.finish_generation(uuid,boolean) to service_role;
