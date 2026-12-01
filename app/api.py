import html
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, Optional
from urllib.parse import quote
from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, Response
from fastapi.responses import HTMLResponse, PlainTextResponse
from pydantic import BaseModel, Field

from app.config import settings
from app.database import DAYS_ORDER, DEFAULT_BELL_PRESETS, db
from app.security import clean_str, clean_time, verify_telegram_init_data
from app.widget_engine import THEME_PRESETS, build_widget_payload, generate_ios_scriptable_code


router = APIRouter()


class LessonIn(BaseModel):
    num: int = Field(ge=1, le=14)
    start: str = ""
    end: str = ""
    name: str = Field(min_length=1, max_length=60)
    room: str = Field(default="", max_length=20)
    teacher: str = Field(default="", max_length=40)
    week: str = Field(default="all")


class SchedulePayload(BaseModel):
    week: Dict[str, List[LessonIn]]


class SettingsPayload(BaseModel):
    theme: Optional[Dict[str, Any]] = None
    bells: Optional[List[List[str]]] = None
    countdown: Optional[Dict[str, Any]] = None
    tz_offset: Optional[int] = None
    switch_hour: Optional[int] = None
    parity_mode: Optional[str] = None


class OverridePayload(BaseModel):
    target_date: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    note: str = Field(default="", max_length=120)
    lessons: Optional[List[LessonIn]] = None


class JoinClassPayload(BaseModel):
    share_code: str = Field(min_length=4, max_length=12)
    live_sync: bool = True


def _resolve_public_url(request: Request) -> str:
    """Returns real external HTTPS URL even if PUBLIC_URL env var was omitted on rebuild."""
    if settings.is_https:
        return settings.public_url.rstrip("/")

    host = (
        request.headers.get("x-forwarded-host")
        or request.headers.get("host")
        or ""
    ).split(",")[0].strip()
    proto = (
        request.headers.get("x-forwarded-proto")
        or request.url.scheme
        or "http"
    ).split(",")[0].strip().lower()

    if host and not host.startswith(("127.0.0.1", "localhost", "0.0.0.0")):
        detected = f"{'https' if proto == 'https' or host.endswith('.bothost.tech') else proto}://{host}"
        if detected.startswith("https://"):
            settings.public_url = detected
        return detected.rstrip("/")

    return settings.public_url.rstrip("/")


async def get_current_user(
    request: Request,
    x_telegram_init_data: str = Header(default="", alias="X-Telegram-Init-Data"),
) -> Dict[str, Any]:
    tg_user = verify_telegram_init_data(x_telegram_init_data, settings.bot_token)
    if tg_user:
        return await db.get_or_create_user(
            tg_id=int(tg_user["id"]),
            username=tg_user.get("username", ""),
            first_name=tg_user.get("first_name", ""),
        )

    # Strictly loopback-only local browser preview (impossible on HTTPS / BotHost)
    client_host = request.client.host if request.client else ""
    if (
        settings.allow_local_preview
        and not settings.is_https
        and client_host in ("127.0.0.1", "::1", "localhost")
    ):
        local_id = settings.admin_id if settings.admin_id else 1
        return await db.get_or_create_user(
            tg_id=local_id,
            username="local_preview",
            first_name="Local Preview",
        )

    raise HTTPException(status_code=401, detail="Открой студию внутри Telegram-бота")


@router.get("/api/health")
async def health(request: Request) -> Dict[str, Any]:
    return {
        "status": "ok",
        "service": "dayglass",
        "port": settings.port,
        "public_url": _resolve_public_url(request),
    }


@router.get("/api/me")
async def get_me(
    request: Request,
    response: Response,
    user: Dict[str, Any] = Depends(get_current_user),
) -> Dict[str, Any]:
    response.headers["Cache-Control"] = "no-store"
    source_id = user["synced_owner_id"] or user["tg_id"]
    week, _ = await db.get_schedule(source_id)
    tz = timezone(timedelta(hours=int(user.get("tz_offset", 3))))
    today_iso = datetime.now(tz).date().isoformat()
    overrides = await db.list_upcoming_overrides(source_id, today_iso)
    followers = await db.count_class_followers(user["tg_id"])
    preview = await build_widget_payload(user)

    return {
        "user": user,
        "week": week,
        "overrides": overrides,
        "followers": followers,
        "preview": preview,
        "presets": THEME_PRESETS,
        "bell_presets": DEFAULT_BELL_PRESETS,
        "bot_username": settings.bot_username,
        "public_url": _resolve_public_url(request),
    }


@router.put("/api/schedule")
async def save_schedule(payload: SchedulePayload, user: Dict[str, Any] = Depends(get_current_user)) -> Dict[str, Any]:
    cleaned_week: Dict[str, List[Dict[str, Any]]] = {}
    for day in DAYS_ORDER:
        items = payload.week.get(day, [])
        day_list = []
        for idx, l in enumerate(items[:14]):
            week_flag = l.week if l.week in ("all", "upper", "lower") else "all"
            day_list.append(
                {
                    "num": l.num or (idx + 1),
                    "start": clean_time(l.start),
                    "end": clean_time(l.end),
                    "name": clean_str(l.name, 60),
                    "room": clean_str(l.room, 20),
                    "teacher": clean_str(l.teacher, 40),
                    "week": week_flag,
                }
            )
        day_list.sort(key=lambda x: x["num"])
        cleaned_week[day] = day_list

    await db.save_schedule(user["tg_id"], cleaned_week, detach_sync=True)
    updated_user = await db.get_or_create_user(user["tg_id"])
    return {"ok": True, "preview": await build_widget_payload(updated_user)}


@router.put("/api/settings")
async def save_settings(payload: SettingsPayload, user: Dict[str, Any] = Depends(get_current_user)) -> Dict[str, Any]:
    cleaned_theme = None
    if payload.theme is not None:
        preset = str(payload.theme.get("preset", "liquid_glass"))
        if preset not in THEME_PRESETS:
            preset = "liquid_glass"
        accent = clean_str(payload.theme.get("accent", "#4DA3FF"), 9)
        if not accent.startswith("#") or len(accent) not in (4, 7):
            accent = "#4DA3FF"
        try:
            opacity = max(0.2, min(1.0, float(payload.theme.get("opacity", 0.72))))
        except (TypeError, ValueError):
            opacity = 0.72
        cleaned_theme = {
            "preset": preset,
            "accent": accent,
            "opacity": round(opacity, 2),
            "show_rooms": bool(payload.theme.get("show_rooms", True)),
            "show_times": bool(payload.theme.get("show_times", True)),
            "show_teacher": bool(payload.theme.get("show_teacher", False)),
            "show_progress": bool(payload.theme.get("show_progress", True)),
            "show_countdown": bool(payload.theme.get("show_countdown", True)),
        }

    cleaned_countdown = None
    if payload.countdown is not None:
        lbl = clean_str(payload.countdown.get("label", ""), 32)
        dt = clean_str(payload.countdown.get("date", ""), 10)
        if lbl and dt:
            try:
                date.fromisoformat(dt)
                cleaned_countdown = {"label": lbl, "date": dt}
            except ValueError:
                cleaned_countdown = {}
        else:
            cleaned_countdown = {}

    cleaned_bells = None
    if payload.bells is not None:
        cleaned_bells = [
            [clean_time(pair[0]), clean_time(pair[1])]
            for pair in payload.bells[:12]
            if isinstance(pair, list) and len(pair) == 2
        ]

    await db.update_user_settings(
        tg_id=user["tg_id"],
        theme=cleaned_theme,
        bells=cleaned_bells,
        countdown=cleaned_countdown,
        tz_offset=payload.tz_offset,
        switch_hour=payload.switch_hour,
        parity_mode=payload.parity_mode,
    )
    updated_user = await db.get_or_create_user(user["tg_id"])
    return {"ok": True, "user": updated_user, "preview": await build_widget_payload(updated_user)}


@router.post("/api/override")
async def save_override(payload: OverridePayload, user: Dict[str, Any] = Depends(get_current_user)) -> Dict[str, Any]:
    lessons = None
    if payload.lessons is not None:
        lessons = [
            {
                "num": l.num,
                "start": clean_time(l.start),
                "end": clean_time(l.end),
                "name": clean_str(l.name, 60),
                "room": clean_str(l.room, 20),
                "teacher": clean_str(l.teacher, 40),
                "week": "all",
            }
            for l in payload.lessons[:14]
        ]
    await db.save_override(
        user["tg_id"],
        payload.target_date,
        {"note": clean_str(payload.note, 120), "lessons": lessons},
    )
    updated_user = await db.get_or_create_user(user["tg_id"])
    return {"ok": True, "preview": await build_widget_payload(updated_user)}


@router.delete("/api/override/{target_date}")
async def remove_override(target_date: str, user: Dict[str, Any] = Depends(get_current_user)) -> Dict[str, Any]:
    await db.delete_override(user["tg_id"], target_date)
    updated_user = await db.get_or_create_user(user["tg_id"])
    return {"ok": True, "preview": await build_widget_payload(updated_user)}


@router.post("/api/class/join")
async def join_class(payload: JoinClassPayload, user: Dict[str, Any] = Depends(get_current_user)) -> Dict[str, Any]:
    owner = await db.join_class(user["tg_id"], payload.share_code, live_sync=payload.live_sync)
    if not owner:
        raise HTTPException(status_code=404, detail="Код класса не найден или это твой собственный код")
    updated_user = await db.get_or_create_user(user["tg_id"])
    week, _ = await db.get_schedule(owner["tg_id"])
    return {
        "ok": True,
        "owner_name": owner.get("first_name") or "Староста",
        "user": updated_user,
        "week": week,
        "preview": await build_widget_payload(updated_user),
    }


@router.post("/api/class/detach")
async def detach_class(user: Dict[str, Any] = Depends(get_current_user)) -> Dict[str, Any]:
    await db.detach_class_sync(user["tg_id"])
    updated_user = await db.get_or_create_user(user["tg_id"])
    return {"ok": True, "user": updated_user}


@router.post("/api/token/rotate")
async def rotate_token(user: Dict[str, Any] = Depends(get_current_user)) -> Dict[str, Any]:
    new_token = await db.rotate_widget_token(user["tg_id"])
    return {"ok": True, "widget_token": new_token}


@router.get("/w/{token}/json")
async def widget_json(token: str, response: Response) -> Dict[str, Any]:
    response.headers["Cache-Control"] = "no-store"
    user = await db.get_user_by_token(token)
    if not user:
        raise HTTPException(status_code=404, detail="Widget token not found")
    return await build_widget_payload(user)


@router.get("/w/{token}/scriptable.js", response_class=PlainTextResponse)
async def widget_scriptable(token: str, request: Request) -> PlainTextResponse:
    user = await db.get_user_by_token(token)
    if not user:
        raise HTTPException(status_code=404, detail="Widget token not found")
    base = _resolve_public_url(request)
    api_url = f"{base}/w/{token}/json"
    code = generate_ios_scriptable_code(api_url)
    return PlainTextResponse(content=code, media_type="application/javascript; charset=utf-8")


@router.get("/bind", response_class=HTMLResponse)
async def android_bind_bridge(
    request: Request,
    token: str = Query(..., min_length=8, max_length=128),
) -> HTMLResponse:
    """HTTPS bridge that reliably launches DayGlass Android app from Chrome/system browser."""
    user = await db.get_user_by_token(token)
    if not user:
        raise HTTPException(status_code=404, detail="Widget token not found")

    base = _resolve_public_url(request)
    q_api = quote(base, safe="")
    q_tok = quote(token, safe="")
    custom_scheme_url = f"dayglass://bind?api={q_api}&token={q_tok}"
    intent_url = f"intent://bind?api={q_api}&token={q_tok}#Intent;scheme=dayglass;package=com.dayglass.widget;end"
    json_url = f"{base}/w/{token}/json"

    page = f"""<!DOCTYPE html>
<html lang="ru">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>DayGlass — Подключение виджета</title>
  <style>
    body {{
      margin: 0; min-height: 100vh; display: flex; align-items: center; justify-content: center;
      background: #07090e; color: #f5f7fa; font-family: -apple-system, BlinkMacSystemFont, "Inter", sans-serif;
      padding: 24px; box-sizing: border-box;
    }}
    .card {{
      width: 100%; max-width: 420px; background: #121722; border: 1px solid rgba(255,255,255,0.12);
      border-radius: 24px; padding: 26px; text-align: center;
    }}
    h1 {{ margin: 0 0 8px; font-size: 22px; }}
    p {{ margin: 0 0 20px; color: #9aa4b5; font-size: 14px; line-height: 1.45; }}
    .btn {{
      display: block; width: 100%; box-sizing: border-box; padding: 14px 16px; border-radius: 14px;
      text-decoration: none; font-weight: 600; font-size: 15px; margin-bottom: 10px;
    }}
    .primary {{ background: #4da3ff; color: #06101d; }}
    .secondary {{ background: rgba(255,255,255,0.08); color: #f5f7fa; border: 1px solid rgba(255,255,255,0.12); }}
    code {{
      display: block; word-break: break-all; font-size: 11px; color: #9ec5ff;
      background: rgba(0,0,0,0.35); padding: 10px; border-radius: 10px; margin-top: 12px;
    }}
  </style>
</head>
<body>
  <div class="card">
    <h1>Подключение DayGlass</h1>
    <p>Нажми кнопку ниже, чтобы передать расписание в установленное Android-приложение и добавить виджет.</p>
    <a class="btn primary" href="{html.escape(intent_url)}">Открыть приложение DayGlass</a>
    <a class="btn secondary" href="{html.escape(custom_scheme_url)}">Запасной запуск (dayglass://)</a>
    <code>{html.escape(json_url)}</code>
  </div>
  <script>
    setTimeout(function() {{
      window.location.href = {custom_scheme_url!r};
    }}, 250);
  </script>
</body>
</html>"""
    return HTMLResponse(content=page, headers={"Cache-Control": "no-store"})
