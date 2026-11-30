"""Telegram Stars pricing helpers."""
import re

PAYLOAD_RE = re.compile(r"^pkg:([a-z0-9_]{1,32})$")


def discounted_price(stars: int, discount_percent: int) -> int:
    discount = max(0, min(int(discount_percent or 0), 90))
    return max(1, (stars * (100 - discount) + 50) // 100)


def effective_discount(user_discount: int, global_discount) -> int:
    try:
        return max(0, min(max(int(user_discount or 0), int(global_discount or 0)), 90))
    except (TypeError, ValueError):
        return 0


def parse_payload(payload: str) -> str | None:
    match = PAYLOAD_RE.fullmatch(payload or "")
    return match.group(1) if match else None
