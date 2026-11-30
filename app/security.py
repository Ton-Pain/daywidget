import hashlib
import hmac
import json
import secrets
import time
from typing import Any, Dict, Optional
from urllib.parse import parse_qsl


SHARE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"


def generate_widget_token() -> str:
    """Cryptographically strong URL-safe token for widget endpoints."""
    return secrets.token_urlsafe(24)


def generate_share_code(length: int = 6) -> str:
    """Human-friendly unambiguous class sharing code."""
    return "".join(secrets.choice(SHARE_ALPHABET) for _ in range(length))


def mask_secret(val: str) -> str:
    if not val:
        return "(не задан)"
    if len(val) <= 10:
        return "***"
    return f"{val[:6]}...{val[-4:]}"


def verify_telegram_init_data(
    init_data: str,
    bot_token: str,
    max_age_seconds: int = 86400,
) -> Optional[Dict[str, Any]]:
    """
    Validates Telegram WebApp initData using official HMAC-SHA256 verification.
    Returns parsed user dict on success, None on invalid or expired signature.
    """
    if not init_data or not bot_token:
        return None

    try:
        pairs = dict(parse_qsl(init_data, keep_blank_values=True))
    except Exception:
        return None

    received_hash = pairs.pop("hash", None)
    if not received_hash:
        return None

    auth_date_raw = pairs.get("auth_date")
    if auth_date_raw:
        try:
            auth_date = int(auth_date_raw)
            if abs(time.time() - auth_date) > max_age_seconds:
                return None
        except ValueError:
            return None

    data_check_string = "\n".join(f"{k}={v}" for k, v in sorted(pairs.items()))
    secret_key = hmac.new(b"WebAppData", bot_token.encode("utf-8"), hashlib.sha256).digest()
    expected_hash = hmac.new(
        secret_key,
        data_check_string.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()

    if not hmac.compare_digest(expected_hash, received_hash):
        return None

    user_raw = pairs.get("user")
    if not user_raw:
        return None

    try:
        user_data = json.loads(user_raw)
        if not isinstance(user_data, dict) or "id" not in user_data:
            return None
        return user_data
    except json.JSONDecodeError:
        return None


def clean_str(val: Any, max_len: int = 60) -> str:
    if val is None:
        return ""
    s = str(val).strip()
    s = " ".join(s.split())
    return s[:max_len]


def clean_time(val: Any) -> str:
    s = clean_str(val, 10)
    if not s:
        return ""
    s = s.replace(".", ":").replace("-", ":")
    parts = s.split(":")
    if len(parts) != 2:
        return ""
    try:
        h, m = int(parts[0]), int(parts[1])
        if 0 <= h <= 23 and 0 <= m <= 59:
            return f"{h:02d}:{m:02d}"
    except ValueError:
        pass
    return ""
