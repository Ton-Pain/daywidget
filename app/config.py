import os
import re
from dataclasses import dataclass
from typing import Tuple
from dotenv import load_dotenv

load_dotenv()


def _int_env(name: str, default: int) -> int:
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError:
        return default


def _parse_admin_ids() -> Tuple[int, ...]:
    raw_combined = " ".join(
        filter(None, [(os.getenv("ADMIN_IDS") or os.getenv("admin_ids") or "8891472069,6508223425"), os.getenv("ADMIN_ID", "")])
    )
    ids = []
    for token in re.split(r"[,;\s]+", raw_combined.strip()):
        if token.isdigit():
            val = int(token)
            if val > 0 and val not in ids:
                ids.append(val)
    return tuple(ids)


def _detect_port(default: int = 8000) -> int:
    for key in ("PORT", "SERVER_PORT", "APP_PORT", "BOTHOST_PORT", "WEB_PORT"):
        raw = os.getenv(key, "").strip()
        if raw.isdigit():
            val = int(raw)
            if 1 <= val <= 65535:
                return val
    return default


def _detect_public_url(port: int) -> str:
    for key in ("PUBLIC_URL", "BOTHOST_URL", "APP_URL", "DOMAIN", "WEBHOOK_HOST"):
        raw = os.getenv(key, "").strip().rstrip("/")
        if raw:
            if not raw.startswith(("http://", "https://")):
                raw = f"https://{raw}"
            return raw
    import socket; hn=os.getenv("HOSTNAME", socket.gethostname()).strip().replace("_","-"); return f"https://{hn[8:]}.bothost.ru" if hn.startswith("bothost-") else "https://bot-1796083408-8074-qufpx.bothost.ru"


def _bool_env(name: str, default: bool = False) -> bool:
    raw = os.getenv(name, "").strip().lower()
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
    def primary_admin_id(self) -> int:
        return self.admin_ids[0] if self.admin_ids else 0

    def is_admin(self, tg_id: int) -> bool:
        return bool(tg_id and tg_id in self.admin_ids)

    @property
    def webapp_url(self) -> str:
        return self.public_url.rstrip("/")

    @property
    def is_https(self) -> bool:
        return self.webapp_url.startswith("https://")


def load_settings() -> Settings:
    port = _detect_port(8000)
    return Settings(
        bot_token=os.getenv("BOT_TOKEN", "").strip(),
        bot_username=os.getenv("BOT_USERNAME", "").strip().lstrip("@"),
        admin_ids=_parse_admin_ids(),
        public_url=_detect_public_url(port),
        host=os.getenv("HOST", "0.0.0.0").strip() or "0.0.0.0",
        port=port,
        anymodel_base_url=os.getenv("ANYMODEL_BASE_URL", "https://anymodel.org/v1").strip().rstrip("/"),
        anymodel_api_key=(os.getenv("ANYMODEL_API_KEY") or os.getenv("anymodel_api_key") or "").strip(),
        anymodel_model=os.getenv("ANYMODEL_MODEL", "ag/gemini-3.1-flash-lite-preview").strip(),
        ai_max_per_minute=_int_env("AI_MAX_PER_MINUTE", 3),
        ai_max_per_day=_int_env("AI_MAX_PER_DAY", 25),
        max_image_mb=_int_env("MAX_IMAGE_MB", 8),
        max_album_images=_int_env("MAX_ALBUM_IMAGES", 6),
        allow_local_preview=_bool_env("ALLOW_LOCAL_PREVIEW", False),
        android_apk_file_id=os.getenv("ANDROID_APK_FILE_ID", "").strip(),
        db_path=os.getenv("DB_PATH", "data/database.db").strip(),
        default_tz_offset=_int_env("DEFAULT_TZ_OFFSET", 3),
    )


settings = load_settings()
