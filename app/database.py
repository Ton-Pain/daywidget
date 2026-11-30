import json
import os
import time
from typing import Any, Dict, List, Optional, Tuple
import aiosqlite

from app.config import settings
from app.security import generate_share_code, generate_widget_token


DAYS_ORDER = ["mon", "tue", "wed", "thu", "fri", "sat"]

DEFAULT_THEME: Dict[str, Any] = {
    "preset": "liquid_glass",
    "accent": "#4DA3FF",
    "opacity": 0.72,
    "show_rooms": True,
    "show_times": True,
    "show_teacher": False,
    "show_progress": True,
    "show_countdown": True,
}

DEFAULT_BELL_PRESETS: Dict[str, List[List[str]]] = {
    "school_45": [
        ["08:30", "09:15"],
        ["09:25", "10:10"],
        ["10:25", "11:10"],
        ["11:25", "12:10"],
        ["12:25", "13:10"],
        ["13:20", "14:05"],
        ["14:15", "15:00"],
        ["15:10", "15:55"],
    ],
    "school_40": [
        ["08:30", "09:10"],
        ["09:20", "10:00"],
        ["10:15", "10:55"],
        ["11:10", "11:50"],
        ["12:05", "12:45"],
        ["12:55", "13:35"],
        ["13:45", "14:25"],
        ["14:35", "15:15"],
    ],
    "college_90": [
        ["08:30", "10:00"],
        ["10:10", "11:40"],
        ["12:00", "13:30"],
        ["13:40", "15:10"],
        ["15:20", "16:50"],
        ["17:00", "18:30"],
    ],
}

EMPTY_WEEK: Dict[str, List[Dict[str, Any]]] = {day: [] for day in DAYS_ORDER}


class Database:
    def __init__(self, path: str = settings.db_path):
        self.path = path

    async def _connect(self) -> aiosqlite.Connection:
        os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
        conn = await aiosqlite.connect(self.path)
        conn.row_factory = aiosqlite.Row
        await conn.execute("PRAGMA journal_mode=WAL;")
        await conn.execute("PRAGMA synchronous=NORMAL;")
        await conn.execute("PRAGMA foreign_keys=ON;")
        return conn

    async def init(self) -> None:
        conn = await self._connect()
        try:
            await conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS users (
                    tg_id INTEGER PRIMARY KEY,
                    username TEXT DEFAULT '',
                    first_name TEXT DEFAULT '',
                    widget_token TEXT UNIQUE NOT NULL,
                    share_code TEXT UNIQUE NOT NULL,
                    synced_owner_id INTEGER DEFAULT NULL,
                    tz_offset INTEGER DEFAULT 3,
                    switch_hour INTEGER DEFAULT 16,
                    parity_mode TEXT DEFAULT 'none',
                    theme_json TEXT NOT NULL,
                    bells_json TEXT NOT NULL,
                    countdown_json TEXT DEFAULT '{}',
                    created_at INTEGER NOT NULL,
                    updated_at INTEGER NOT NULL
                );

                CREATE TABLE IF NOT EXISTS schedules (
                    tg_id INTEGER PRIMARY KEY,
                    week_json TEXT NOT NULL,
                    updated_at INTEGER NOT NULL,
                    FOREIGN KEY (tg_id) REFERENCES users(tg_id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS overrides (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    tg_id INTEGER NOT NULL,
                    target_date TEXT NOT NULL,
                    override_json TEXT NOT NULL,
                    updated_at INTEGER NOT NULL,
                    UNIQUE(tg_id, target_date),
                    FOREIGN KEY (tg_id) REFERENCES users(tg_id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS ai_usage (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    tg_id INTEGER NOT NULL,
                    action TEXT NOT NULL,
                    created_at INTEGER NOT NULL
                );

                CREATE TABLE IF NOT EXISTS app_settings (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                );

                CREATE INDEX IF NOT EXISTS idx_users_token ON users(widget_token);
                CREATE INDEX IF NOT EXISTS idx_users_share ON users(share_code);
                CREATE INDEX IF NOT EXISTS idx_overrides_user_date ON overrides(tg_id, target_date);
                CREATE INDEX IF NOT EXISTS idx_ai_usage_user_time ON ai_usage(tg_id, created_at);
                """
            )
            await conn.commit()
        finally:
            await conn.close()

    async def get_or_create_user(
        self,
        tg_id: int,
        username: str = "",
        first_name: str = "",
    ) -> Dict[str, Any]:
        now = int(time.time())
        conn = await self._connect()
        try:
            cur = await conn.execute("SELECT * FROM users WHERE tg_id = ?", (tg_id,))
            row = await cur.fetchone()
            if row:
                if (username and row["username"] != username) or (first_name and row["first_name"] != first_name):
                    await conn.execute(
                        "UPDATE users SET username = ?, first_name = ?, updated_at = ? WHERE tg_id = ?",
                        (username or row["username"], first_name or row["first_name"], now, tg_id),
                    )
                    await conn.commit()
                return self._deserialize_user(dict(row))

            token = generate_widget_token()
            share_code = generate_share_code()
            for _ in range(10):
                check = await conn.execute("SELECT 1 FROM users WHERE share_code = ?", (share_code,))
                if not await check.fetchone():
                    break
                share_code = generate_share_code()

            await conn.execute(
                """
                INSERT INTO users (
                    tg_id, username, first_name, widget_token, share_code,
                    tz_offset, switch_hour, parity_mode, theme_json, bells_json,
                    countdown_json, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    tg_id,
                    username or "",
                    first_name or "",
                    token,
                    share_code,
                    settings.default_tz_offset,
                    16,
                    "none",
                    json.dumps(DEFAULT_THEME, ensure_ascii=False),
                    json.dumps(DEFAULT_BELL_PRESETS["school_45"], ensure_ascii=False),
                    json.dumps({}, ensure_ascii=False),
                    now,
                    now,
                ),
            )
            await conn.execute(
                "INSERT INTO schedules (tg_id, week_json, updated_at) VALUES (?, ?, ?)",
                (tg_id, json.dumps(EMPTY_WEEK, ensure_ascii=False), now),
            )
            await conn.commit()

            cur = await conn.execute("SELECT * FROM users WHERE tg_id = ?", (tg_id,))
            return self._deserialize_user(dict(await cur.fetchone()))
        finally:
            await conn.close()

    def _deserialize_user(self, row: Dict[str, Any]) -> Dict[str, Any]:
        theme = dict(DEFAULT_THEME)
        try:
            theme.update(json.loads(row.get("theme_json") or "{}"))
        except json.JSONDecodeError:
            pass
        try:
            bells = json.loads(row.get("bells_json") or "[]")
        except json.JSONDecodeError:
            bells = DEFAULT_BELL_PRESETS["school_45"]
        try:
            countdown = json.loads(row.get("countdown_json") or "{}")
        except json.JSONDecodeError:
            countdown = {}

        return {
            "tg_id": row["tg_id"],
            "username": row["username"],
            "first_name": row["first_name"],
            "widget_token": row["widget_token"],
            "share_code": row["share_code"],
            "synced_owner_id": row["synced_owner_id"],
            "tz_offset": row["tz_offset"],
            "switch_hour": row["switch_hour"],
            "parity_mode": row["parity_mode"],
            "theme": theme,
            "bells": bells,
            "countdown": countdown,
            "updated_at": row["updated_at"],
        }

    async def get_user_by_token(self, token: str) -> Optional[Dict[str, Any]]:
        conn = await self._connect()
        try:
            cur = await conn.execute("SELECT * FROM users WHERE widget_token = ?", (token,))
            row = await cur.fetchone()
            return self._deserialize_user(dict(row)) if row else None
        finally:
            await conn.close()

    async def get_user_by_share_code(self, code: str) -> Optional[Dict[str, Any]]:
        conn = await self._connect()
        try:
            cur = await conn.execute("SELECT * FROM users WHERE share_code = ?", (code.upper().strip(),))
            row = await cur.fetchone()
            return self._deserialize_user(dict(row)) if row else None
        finally:
            await conn.close()

    async def get_schedule(self, tg_id: int) -> Tuple[Dict[str, List[Dict[str, Any]]], int]:
        conn = await self._connect()
        try:
            cur = await conn.execute("SELECT week_json, updated_at FROM schedules WHERE tg_id = ?", (tg_id,))
            row = await cur.fetchone()
            if not row:
                return ({d: [] for d in DAYS_ORDER}, 0)
            data = json.loads(row["week_json"])
            week = {d: data.get(d, []) for d in DAYS_ORDER}
            return week, int(row["updated_at"])
        finally:
            await conn.close()

    async def save_schedule(self, tg_id: int, week: Dict[str, List[Dict[str, Any]]], detach_sync: bool = True) -> None:
        now = int(time.time())
        normalized = {d: week.get(d, []) for d in DAYS_ORDER}
        conn = await self._connect()
        try:
            await conn.execute(
                """
                INSERT INTO schedules (tg_id, week_json, updated_at) VALUES (?, ?, ?)
                ON CONFLICT(tg_id) DO UPDATE SET week_json = excluded.week_json, updated_at = excluded.updated_at
                """,
                (tg_id, json.dumps(normalized, ensure_ascii=False), now),
            )
            if detach_sync:
                await conn.execute(
                    "UPDATE users SET synced_owner_id = NULL, updated_at = ? WHERE tg_id = ?",
                    (now, tg_id),
                )
            else:
                await conn.execute("UPDATE users SET updated_at = ? WHERE tg_id = ?", (now, tg_id))
            await conn.commit()
        finally:
            await conn.close()

    async def update_user_settings(
        self,
        tg_id: int,
        theme: Optional[Dict[str, Any]] = None,
        bells: Optional[List[List[str]]] = None,
        countdown: Optional[Dict[str, Any]] = None,
        tz_offset: Optional[int] = None,
        switch_hour: Optional[int] = None,
        parity_mode: Optional[str] = None,
    ) -> None:
        now = int(time.time())
        updates = ["updated_at = ?"]
        params: List[Any] = [now]

        if theme is not None:
            merged = dict(DEFAULT_THEME)
            merged.update(theme)
            updates.append("theme_json = ?")
            params.append(json.dumps(merged, ensure_ascii=False))
        if bells is not None:
            updates.append("bells_json = ?")
            params.append(json.dumps(bells, ensure_ascii=False))
        if countdown is not None:
            updates.append("countdown_json = ?")
            params.append(json.dumps(countdown, ensure_ascii=False))
        if tz_offset is not None:
            updates.append("tz_offset = ?")
            params.append(max(-12, min(14, int(tz_offset))))
        if switch_hour is not None:
            updates.append("switch_hour = ?")
            params.append(max(12, min(23, int(switch_hour))))
        if parity_mode in ("none", "upper_odd", "lower_odd"):
            updates.append("parity_mode = ?")
            params.append(parity_mode)

        params.append(tg_id)
        conn = await self._connect()
        try:
            await conn.execute(f"UPDATE users SET {', '.join(updates)} WHERE tg_id = ?", params)
            await conn.commit()
        finally:
            await conn.close()

    async def rotate_widget_token(self, tg_id: int) -> str:
        new_token = generate_widget_token()
        now = int(time.time())
        conn = await self._connect()
        try:
            await conn.execute(
                "UPDATE users SET widget_token = ?, updated_at = ? WHERE tg_id = ?",
                (new_token, now, tg_id),
            )
            await conn.commit()
            return new_token
        finally:
            await conn.close()

    async def join_class(self, tg_id: int, share_code: str, live_sync: bool = True) -> Optional[Dict[str, Any]]:
        owner = await self.get_user_by_share_code(share_code)
        if not owner or owner["tg_id"] == tg_id:
            return None
        owner_week, _ = await self.get_schedule(owner["tg_id"])
        now = int(time.time())
        conn = await self._connect()
        try:
            await conn.execute(
                """
                INSERT INTO schedules (tg_id, week_json, updated_at) VALUES (?, ?, ?)
                ON CONFLICT(tg_id) DO UPDATE SET week_json = excluded.week_json, updated_at = excluded.updated_at
                """,
                (tg_id, json.dumps(owner_week, ensure_ascii=False), now),
            )
            await conn.execute(
                "UPDATE users SET synced_owner_id = ?, bells_json = ?, parity_mode = ?, updated_at = ? WHERE tg_id = ?",
                (
                    owner["tg_id"] if live_sync else None,
                    json.dumps(owner["bells"], ensure_ascii=False),
                    owner["parity_mode"],
                    now,
                    tg_id,
                ),
            )
            await conn.commit()
            return owner
        finally:
            await conn.close()

    async def detach_class_sync(self, tg_id: int) -> None:
        now = int(time.time())
        conn = await self._connect()
        try:
            await conn.execute(
                "UPDATE users SET synced_owner_id = NULL, updated_at = ? WHERE tg_id = ?",
                (now, tg_id),
            )
            await conn.commit()
        finally:
            await conn.close()

    async def count_class_followers(self, owner_tg_id: int) -> int:
        conn = await self._connect()
        try:
            cur = await conn.execute(
                "SELECT COUNT(*) AS cnt FROM users WHERE synced_owner_id = ?",
                (owner_tg_id,),
            )
            row = await cur.fetchone()
            return int(row["cnt"]) if row else 0
        finally:
            await conn.close()

    async def save_override(self, tg_id: int, target_date: str, override_data: Dict[str, Any]) -> None:
        now = int(time.time())
        conn = await self._connect()
        try:
            await conn.execute(
                """
                INSERT INTO overrides (tg_id, target_date, override_json, updated_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(tg_id, target_date) DO UPDATE
                SET override_json = excluded.override_json, updated_at = excluded.updated_at
                """,
                (tg_id, target_date, json.dumps(override_data, ensure_ascii=False), now),
            )
            await conn.commit()
        finally:
            await conn.close()

    async def get_override(self, tg_id: int, target_date: str) -> Optional[Dict[str, Any]]:
        conn = await self._connect()
        try:
            cur = await conn.execute(
                "SELECT override_json, updated_at FROM overrides WHERE tg_id = ? AND target_date = ?",
                (tg_id, target_date),
            )
            row = await cur.fetchone()
            if not row:
                return None
            data = json.loads(row["override_json"])
            data["updated_at"] = int(row["updated_at"])
            return data
        finally:
            await conn.close()

    async def list_upcoming_overrides(self, tg_id: int, from_date: str) -> List[Dict[str, Any]]:
        conn = await self._connect()
        try:
            cur = await conn.execute(
                "SELECT target_date, override_json FROM overrides WHERE tg_id = ? AND target_date >= ? ORDER BY target_date ASC LIMIT 14",
                (tg_id, from_date),
            )
            rows = await cur.fetchall()
            out = []
            for r in rows:
                d = json.loads(r["override_json"])
                d["date"] = r["target_date"]
                out.append(d)
            return out
        finally:
            await conn.close()

    async def delete_override(self, tg_id: int, target_date: str) -> None:
        conn = await self._connect()
        try:
            await conn.execute(
                "DELETE FROM overrides WHERE tg_id = ? AND target_date = ?",
                (tg_id, target_date),
            )
            await conn.commit()
        finally:
            await conn.close()

    async def check_and_record_ai_usage(self, tg_id: int, action: str) -> Tuple[bool, str]:
        if settings.is_admin(tg_id):
            return True, ""
        now = int(time.time())
        conn = await self._connect()
        try:
            cur_min = await conn.execute(
                "SELECT COUNT(*) AS cnt FROM ai_usage WHERE tg_id = ? AND created_at > ?",
                (tg_id, now - 60),
            )
            if int((await cur_min.fetchone())["cnt"]) >= settings.ai_max_per_minute:
                return False, "Слишком частые запросы. Подожди минуту и попробуй снова."

            cur_day = await conn.execute(
                "SELECT COUNT(*) AS cnt FROM ai_usage WHERE tg_id = ? AND created_at > ?",
                (tg_id, now - 86400),
            )
            if int((await cur_day.fetchone())["cnt"]) >= settings.ai_max_per_day:
                return False, f"Достигнут дневной лимит распознаваний ({settings.ai_max_per_day}/сутки)."

            await conn.execute(
                "INSERT INTO ai_usage (tg_id, action, created_at) VALUES (?, ?, ?)",
                (tg_id, action, now),
            )
            await conn.commit()
            return True, ""
        finally:
            await conn.close()

    async def set_setting(self, key: str, value: str) -> None:
        conn = await self._connect()
        try:
            await conn.execute(
                "INSERT INTO app_settings (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (key, value),
            )
            await conn.commit()
        finally:
            await conn.close()

    async def get_setting(self, key: str, default: str = "") -> str:
        conn = await self._connect()
        try:
            cur = await conn.execute("SELECT value FROM app_settings WHERE key = ?", (key,))
            row = await cur.fetchone()
            return row["value"] if row else default
        finally:
            await conn.close()

    async def get_stats(self) -> Dict[str, int]:
        conn = await self._connect()
        try:
            u = int((await (await conn.execute("SELECT COUNT(*) AS c FROM users")).fetchone())["c"])
            o = int((await (await conn.execute("SELECT COUNT(*) AS c FROM overrides")).fetchone())["c"])
            a = int((await (await conn.execute("SELECT COUNT(*) AS c FROM ai_usage")).fetchone())["c"])
            return {"users": u, "overrides": o, "ai_calls": a}
        finally:
            await conn.close()


db = Database()
