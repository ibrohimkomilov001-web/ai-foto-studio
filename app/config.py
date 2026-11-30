import os

def admin_ids() -> frozenset[int]:
    try:
        ids = frozenset(int(v.strip()) for v in os.getenv("ADMIN_IDS", "").split(",") if v.strip())
        return ids if all(v > 0 for v in ids) else frozenset()
    except ValueError:
        return frozenset()

def is_admin(user_id: int) -> bool:
    return user_id in admin_ids()
