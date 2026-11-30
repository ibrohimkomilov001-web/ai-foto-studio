import os

ALL_PERMISSIONS = ("stats", "users", "credits", "payments", "promo", "channels", "broadcast", "settings", "referrals")


def admin_ids() -> frozenset[int]:
    """Super administrators configured through the ADMIN_IDS environment variable."""
    try:
        ids = frozenset(int(v.strip()) for v in os.getenv("ADMIN_IDS", "").split(",") if v.strip())
        return ids if all(v > 0 for v in ids) else frozenset()
    except ValueError:
        return frozenset()


def is_admin(user_id: int) -> bool:
    return user_id in admin_ids()


def env_flag(name: str, default: bool = False) -> bool:
    return os.getenv(name, "true" if default else "false").strip().lower() in {"1", "true", "yes", "on"}


def generation_enabled() -> bool:
    """Deployment-level kill switch; the admin panel controls the database switch."""
    return env_flag("GENERATION_ENABLED", False)


def default_model() -> str:
    return os.getenv("AI_IMAGE_MODEL", "google/gemini-2.5-flash-image")


def allowed_models() -> tuple[str, ...]:
    raw = os.getenv("AI_ALLOWED_MODELS", "")
    models = [m.strip() for m in raw.split(",") if m.strip()] or [default_model()]
    if default_model() not in models:
        models.insert(0, default_model())
    return tuple(models)


def base_url() -> str:
    return os.environ["APP_BASE_URL"].rstrip("/")


def support_contact() -> str:
    return os.getenv("SUPPORT_USERNAME", "").strip().lstrip("@")


def log_chat_id() -> int | None:
    try:
        return int(os.getenv("LOG_CHAT_ID", "")) or None
    except ValueError:
        return None
