create function public.admin_adjust_credits(p_admin bigint,p_update bigint,p_user bigint,p_amount integer)
returns integer language plpgsql security invoker set search_path='' as $$
declare b integer; ref text; old_user bigint; old_amount integer;
begin
 if p_admin is null or p_admin<=0 or p_update is null or p_amount is null or p_amount=0 or p_amount not between -10000 and 10000 then raise exception 'invalid adjustment'; end if;
 ref:='admin:'||p_admin::text||':'||p_update::text;
 select credits into b from public.users where telegram_id=p_user for update;
 if not found then return null; end if;
 select telegram_id,amount into old_user,old_amount from public.credit_transactions where reference=ref;
 if found then
   if old_user<>p_user or old_amount<>p_amount then raise exception 'reference mismatch'; end if;
   return b;
 end if;
 if b::bigint+p_amount<0 or b::bigint+p_amount>2147483647 then return null; end if;
 insert into public.credit_transactions(telegram_id,amount,reference) values(p_user,p_amount,ref);
 update public.users set credits=credits+p_amount where telegram_id=p_user returning credits into b;
 return b;
end $$;
revoke all on function public.admin_adjust_credits(bigint,bigint,bigint,integer) from public,anon,authenticated;
grant execute on function public.admin_adjust_credits(bigint,bigint,bigint,integer) to service_role;
