"""Cached runtime configuration (settings, channels, admins) and user profiles.

Layering: per-instance memory (short TTL) -> Upstash Redis (shared) -> Supabase.
Admin changes call ``invalidate`` so every instance picks them up within seconds.
"""
import time
from app.config import ALL_PERMISSIONS, admin_ids
from app.database import Database
from app.redis_store import RedisStore

DEFAULTS = {
    "generation_enabled": True, "maintenance": False, "daily_generation_limit": 0,
    "user_daily_limit": 30, "premium_daily_limit": 100, "max_active_jobs": 2,
    "welcome_bonus": 3, "referral_bonus": 5, "referral_new_bonus": 2, "referral_daily_cap": 20,
    "subscription_enabled": False, "subscription_text": "", "global_discount": 0,
    "ai_cost_usd": 0.039, "ai_model": "", "retention_days": 30,
    "cost_generate": 1, "cost_edit": 1, "cost_photoshoot": 2, "cost_enhance": 1,
    "cost_background": 1, "cost_remove_bg": 1, "cost_restore": 1, "cost_template": 1,
}
BUNDLE_KEY, BUNDLE_TTL, LOCAL_TTL, PROFILE_TTL = "bundle:v1", 60, 10, 600
_local: dict = {"at": 0.0, "value": None}


def _normalize(raw: dict) -> dict:
    settings = dict(DEFAULTS)
    settings.update(raw.get("settings") or {})
    return {"settings": settings, "channels": raw.get("channels") or [],
            "admins": {str(a["telegram_id"]): a.get("permissions") or [] for a in raw.get("admins") or []}}


async def load_bundle(db: Database, store: RedisStore | None) -> dict:
    now = time.monotonic()
    if _local["value"] is not None and now - _local["at"] < LOCAL_TTL:
        return _local["value"]
    raw = None
    if store is not None:
        try:
            raw = await store.get_json(BUNDLE_KEY)
        except Exception:
            raw = None
    if raw is None:
        settings, channels, admins = await db.get_settings(), await db.channels(), await db.admins()
        raw = {"settings": settings, "channels": channels, "admins": admins}
        if store is not None:
            try:
                await store.set_json(BUNDLE_KEY, raw, BUNDLE_TTL)
            except Exception:
                pass
    bundle = _normalize(raw)
    _local.update(at=now, value=bundle)
    return bundle


async def invalidate(store: RedisStore | None) -> None:
    _local.update(at=0.0, value=None)
    if store is not None:
        await store.delete(BUNDLE_KEY)


def permissions(bundle: dict, user_id: int) -> frozenset[str]:
    if user_id in admin_ids():
        return frozenset(ALL_PERMISSIONS) | {"super"}
    perms = bundle["admins"].get(str(user_id))
    if perms is None:
        return frozenset()
    return frozenset(p for p in perms if p in ALL_PERMISSIONS) | {"admin"}


def active_model(bundle: dict) -> str:
    from app.config import allowed_models, default_model
    model = bundle["settings"].get("ai_model") or ""
    return model if model in allowed_models() else default_model()


async def get_profile(db: Database, store: RedisStore, user, referrer: int | None = None) -> dict:
    key = f"profile:{user.id}"
    if referrer is None:
        cached = await store.get_json(key)
        if cached is not None:
            return cached
    lang = (user.language_code or "uz")[:2]
    profile = await db.register_user(user.id, user.username, user.first_name,
                                     lang if lang in {"uz", "ru", "en"} else "uz", referrer)
    await store.set_json(key, profile, PROFILE_TTL)
    return profile


async def invalidate_profile(store: RedisStore, user_id: int) -> None:
    await store.delete(f"profile:{user_id}")
