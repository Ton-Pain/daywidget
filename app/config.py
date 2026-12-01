import os
from dataclasses import dataclass
from pathlib import Path
from typing import Tuple
from dotenv import load_dotenv

# Load .env from project root without overriding real container env vars
_ENV_FILE = Path(__file__).resolve().parent.parent / ".env"
load_dotenv(dotenv_path=_ENV_FILE, override=False)


def _env_ci(name: str, default: str = "") -> str:
    """Case-insensitive environment variable lookup (supports BotHost lowercase vars)."""
    val = os.getenv(name)
    if val is not None and val.strip() != "":
        return val.strip()
    low = name.lower()
    for k, v in os.environ.items():
        if k.lower() == low and v.strip() != "":
            return v.strip()
    return default


def _int_env(name: str, default: int) -> int:
    raw = _env_ci(name)
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError:
        return default


def _parse_admin_ids() -> Tuple[int, ...]:
    ids = []
    for key in ("ADMIN_IDS", "ADMIN_ID"):
        raw = _env_ci(key)
        if not raw:
            continue
        for part in raw.replace(";", ",").replace(" ", ",").split(","):
            part = part.strip()
            if part.lstrip("-").isdigit():
                val = int(part)
                if val > 0 and val not in ids:
                    ids.append(val)
    return tuple(ids)


def _detect_port(default: int = 3000) -> int:
    for key in ("PORT", "SERVER_PORT", "APP_PORT", "BOTHOST_PORT", "WEB_PORT"):
        raw = _env_ci(key)
        if raw.isdigit():
            val = int(raw)
            if 1 <= val <= 65535:
                return val
    return default


def _detect_public_url(port: int) -> str:
    for key in ("PUBLIC_URL", "BOTHOST_URL", "BOTHOST_DOMAIN", "APP_URL", "DOMAIN", "WEBHOOK_HOST"):
        raw = _env_ci(key).rstrip("/")
        if raw:
            if not raw.startswith(("http://", "https://")):
                raw = f"https://{raw}"
            return raw
    return f"http://127.0.0.1:{port}"


def _detect_db_path() -> str:
    explicit = _env_ci("DB_PATH")
    if explicit:
        return explicit
    data_dir = _env_ci("DATA_DIR")
    if data_dir:
        return os.path.join(data_dir, "database.db")
    return "data/database.db"


def _normalize_anymodel_url(raw: str) -> str:
    url = (raw or "https://anymodel.org/v1").strip().rstrip("/")
    if not url.startswith(("http://", "https://")):
        url = "https://" + url
    if url.endswith("anymodel.org"):
        url += "/v1"
    return url


def _bool_env(name: str, default: bool = False) -> bool:
    raw = _env_ci(name).lower()
    if not raw:
        return default
    return raw in ("1", "true", "yes", "on")


@dataclass
class Settings:
    bot_token: str
    bot_username: str
    admin_ids: Tuple[int, ...]
    public_url: str
    host: str
    port: int
    anymodel_base_url: str
    anymodel_api_key: str
    anymodel_model: str
    ai_max_per_minute: int
    ai_max_per_day: int
    max_image_mb: int
    max_album_images: int
    allow_local_preview: bool
    android_apk_file_id: str
    db_path: str
    default_tz_offset: int

    @property
    def admin_id(self) -> int:
        return self.admin_ids[0] if self.admin_ids else 0

    def is_admin(self, user_id: int) -> bool:
        return bool(user_id and user_id in self.admin_ids)

    @property
    def webapp_url(self) -> str:
        return self.public_url.rstrip("/")

    @property
    def is_https(self) -> bool:
        return self.webapp_url.startswith("https://")


def load_settings() -> Settings:
    port = _detect_port(3000)
    return Settings(
        bot_token=_env_ci("BOT_TOKEN"),
        bot_username=_env_ci("BOT_USERNAME").lstrip("@"),
        admin_ids=_parse_admin_ids(),
        public_url=_detect_public_url(port),
        host=_env_ci("HOST", "0.0.0.0") or "0.0.0.0",
        port=port,
        anymodel_base_url=_normalize_anymodel_url(_env_ci("ANYMODEL_BASE_URL", "https://anymodel.org/v1")),
        anymodel_api_key=_env_ci("ANYMODEL_API_KEY"),
        anymodel_model=_env_ci("ANYMODEL_MODEL", "ag/gemini-3.1-flash-lite-preview"),
        ai_max_per_minute=_int_env("AI_MAX_PER_MINUTE", 3),
        ai_max_per_day=_int_env("AI_MAX_PER_DAY", 25),
        max_image_mb=_int_env("MAX_IMAGE_MB", 8),
        max_album_images=_int_env("MAX_ALBUM_IMAGES", 6),
        allow_local_preview=_bool_env("ALLOW_LOCAL_PREVIEW", False),
        android_apk_file_id=_env_ci("ANDROID_APK_FILE_ID"),
        db_path=_detect_db_path(),
        default_tz_offset=_int_env("DEFAULT_TZ_OFFSET", 3),
    )


settings = load_settings()
