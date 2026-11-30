-- Behavioural checks for the database functions. Fails on the first error.
\set ON_ERROR_STOP on
\o /dev/null
begin;
set local role service_role;
create temp table t_assert(ok boolean) on commit drop;
create or replace function pg_temp.check(cond boolean, msg text) returns void language plpgsql as $$
begin if cond is not true then raise exception 'ASSERTION FAILED: %', msg; end if; end $$;

-- registration with welcome bonus and referral
select pg_temp.check((public.register_user(100, 'alice', 'Alice', 'ru', null)->>'is_new')::boolean, 'new user');
select pg_temp.check((select credits from public.users where telegram_id = 100) = 3, 'welcome bonus');
select pg_temp.check(not (public.register_user(100, 'alice', 'Alice', 'en', null)->>'is_new')::boolean, 'existing user');
select pg_temp.check((select language from public.users where telegram_id = 100) = 'ru', 'language kept');
select pg_temp.check((public.register_user(200, 'bob', 'Bob', 'uz', 100)->>'referral_pending')::boolean, 'referral pending');
select pg_temp.check((public.register_user(300, null, 'Self', 'xx', 300)->>'referral_pending')::boolean is false, 'no self referral');
select pg_temp.check(public.reward_referral(200) = 100, 'referral rewarded');
select pg_temp.check(public.reward_referral(200) is null, 'referral once');
select pg_temp.check((select credits from public.users where telegram_id = 100) = 8, 'referrer bonus');
select pg_temp.check((select credits from public.users where telegram_id = 200) = 5, 'referred bonus');

-- generation reservation, claim, refund
select pg_temp.check(public.reserve_job(100, 1, 'm', 'photoshoot', 'file', 'p')->>'status' = 'ok', 'reserve ok');
select pg_temp.check((select credits from public.users where telegram_id = 100) = 6, 'cost 2 deducted');
select pg_temp.check(public.reserve_job(100, 1, 'm', 'photoshoot', 'file', 'p')->>'status' = 'duplicate', 'duplicate update');
select pg_temp.check(public.reserve_job(100, 2, 'm', 'generate', null, 'p')->>'status' = 'ok', 'text job ok');
select pg_temp.check(public.reserve_job(100, 3, 'm', 'generate', null, 'p')->>'status' = 'busy', 'max active');
select pg_temp.check(public.claim_job((select id from public.generations where update_id = 1)) = 'ok', 'claim');
select pg_temp.check(public.claim_job((select id from public.generations where update_id = 1)) = 'not_queued', 'claim once');
select pg_temp.check(public.finish_generation((select id from public.generations where update_id = 1), false), 'fail');
select pg_temp.check((select credits from public.users where telegram_id = 100) = 7, 'refund cost 2');
select pg_temp.check(not public.finish_generation((select id from public.generations where update_id = 1), false), 'refund once');
select pg_temp.check(public.reserve_job(999, 5, 'm', 'generate', null, 'p')->>'status' = 'no_user', 'no user');
update public.settings set value = 'false' where key = 'generation_enabled';
select pg_temp.check(public.reserve_job(200, 6, 'm', 'generate', null, 'p')->>'status' = 'disabled', 'disabled');
update public.settings set value = 'true' where key = 'generation_enabled';
update public.users set credits = 0 where telegram_id = 300;
select pg_temp.check(public.reserve_job(300, 7, 'm', 'generate', null, 'p')->>'status' = 'no_credits', 'no credits');

-- payments are idempotent and refundable
select pg_temp.check(public.credit_payment('ch1', 300, 'premium', 1000)->>'status' = 'ok', 'payment');
select pg_temp.check(public.credit_payment('ch1', 300, 'premium', 1000)->>'status' = 'duplicate', 'payment once');
select pg_temp.check((select credits from public.users where telegram_id = 300) = 300, 'payment credits');
select pg_temp.check((select premium_until > now() + interval '29 days' from public.users where telegram_id = 300), 'premium');
select pg_temp.check(public.refund_payment('ch1')->>'status' = 'ok', 'refund');
select pg_temp.check(public.refund_payment('ch1')->>'status' = 'already_refunded', 'refund once');
select pg_temp.check((select credits from public.users where telegram_id = 300) = 0, 'refund credits removed');

-- promo codes
insert into public.promo_codes(code, kind, value, max_uses) values ('GIFT10', 'credits', 10, 1), ('SALE20', 'discount', 20, 5);
select pg_temp.check(public.redeem_promo(300, 'gift10')->>'status' = 'ok', 'promo ok');
select pg_temp.check(public.redeem_promo(300, 'GIFT10')->>'status' = 'exhausted', 'promo exhausted');
select pg_temp.check(public.redeem_promo(200, 'SALE20')->>'status' = 'ok', 'discount ok');
select pg_temp.check(public.redeem_promo(200, 'SALE20')->>'status' = 'used', 'discount once');
select pg_temp.check((select discount_percent from public.users where telegram_id = 200) = 20, 'discount stored');
select pg_temp.check(public.redeem_promo(200, 'NOPE')->>'status' = 'invalid', 'invalid promo');

-- broadcasts, stats, profile, cleanup
insert into public.broadcasts(id, admin_id, from_chat_id, message_id) values ('00000000-0000-0000-0000-000000000001', 1, 1, 1);
select pg_temp.check((public.start_broadcast('00000000-0000-0000-0000-000000000001')->>'total')::int = 3, 'broadcast total');
select pg_temp.check(public.broadcast_progress('00000000-0000-0000-0000-000000000001', 300, 2, 0, 1, true) = 'done', 'broadcast done');
select pg_temp.check((public.admin_stats()->>'users')::int = 3, 'stats users');
select pg_temp.check((public.user_profile(100)->>'invited')::int = 1, 'profile invited');
select pg_temp.check(public.user_profile(12345) is null, 'profile missing');
select pg_temp.check((select count(*) from public.top_referrers(10)) = 1, 'top referrers');
select pg_temp.check(public.cleanup_old_data() ? 'anonymized_generations', 'cleanup');
select pg_temp.check(public.expire_queued_jobs() >= 0, 'expire');
rollback;
\o
\echo 'SQL function tests passed'
