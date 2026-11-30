from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

from app.database import DAYS_ORDER, db


DAY_NAMES_RU = {
    0: ("Понедельник", "Пн"),
    1: ("Вторник", "Вт"),
    2: ("Среда", "Ср"),
    3: ("Четверг", "Чт"),
    4: ("Пятница", "Пт"),
    5: ("Суббота", "Сб"),
    6: ("Воскресенье", "Вс"),
}

THEME_PRESETS: Dict[str, Dict[str, str]] = {
    "liquid_glass": {
        "name": "Liquid Glass",
        "bg": "#11151E",
        "card": "#1B2230",
        "border": "#FFFFFF26",
        "text": "#F5F7FA",
        "muted": "#9AA4B5",
    },
    "amoled": {
        "name": "AMOLED Pure",
        "bg": "#000000",
        "card": "#0D0F12",
        "border": "#FFFFFF18",
        "text": "#FFFFFF",
        "muted": "#7D8590",
    },
    "minimal": {
        "name": "Soft Minimal",
        "bg": "#F4F5F7",
        "card": "#FFFFFF",
        "border": "#0F172A14",
        "text": "#111318",
        "muted": "#6B7280",
    },
    "cyber": {
        "name": "Cyber Graphite",
        "bg": "#0C0D11",
        "card": "#161822",
        "border": "#A3E63533",
        "text": "#F8FAFC",
        "muted": "#8B93A7",
    },
    "pastel": {
        "name": "Pastel Mist",
        "bg": "#1D1A26",
        "card": "#282336",
        "border": "#E9D5FF26",
        "text": "#FAF5FF",
        "muted": "#B8ACC9",
    },
}


def _to_minutes(hhmm: str) -> Optional[int]:
    if not hhmm or ":" not in hhmm:
        return None
    try:
        h, m = hhmm.split(":")
        return int(h) * 60 + int(m)
    except ValueError:
        return None


def _get_week_parity(target_d: date, parity_mode: str) -> Optional[str]:
    if parity_mode == "none":
        return None
    iso_week = target_d.isocalendar()[1]
    is_odd = (iso_week % 2) == 1
    if parity_mode == "upper_odd":
        return "upper" if is_odd else "lower"
    if parity_mode == "lower_odd":
        return "lower" if is_odd else "upper"
    return None


def _filter_by_parity(lessons: List[Dict[str, Any]], parity: Optional[str]) -> List[Dict[str, Any]]:
    if not parity:
        return lessons
    return [l for l in lessons if l.get("week", "all") in ("all", parity)]


def _compute_countdown(countdown_cfg: Dict[str, Any], today_d: date) -> Optional[Dict[str, Any]]:
    label = (countdown_cfg or {}).get("label", "").strip()
    date_str = (countdown_cfg or {}).get("date", "").strip()
    if not label or not date_str:
        return None
    try:
        target = date.fromisoformat(date_str)
    except ValueError:
        return None
    days_left = (target - today_d).days
    if days_left < 0:
        return {"label": label, "days_left": 0, "text": f"{label}: сегодня"}
    if days_left == 0:
        return {"label": label, "days_left": 0, "text": f"{label}: сегодня"}
    return {"label": label, "days_left": days_left, "text": f"{label}: {days_left} дн."}


async def build_widget_payload(user: Dict[str, Any]) -> Dict[str, Any]:
    """
    Computes the smart real-time widget state for Android & iOS clients.
    Handles synced class schedules, daily overrides, current lesson countdown,
    and automatic switch to tomorrow after lessons end or after switch_hour.
    """
    source_id = user["synced_owner_id"] or user["tg_id"]
    week, sched_updated = await db.get_schedule(source_id)

    tz = timezone(timedelta(hours=int(user.get("tz_offset", 3))))
    now = datetime.now(tz)
    today_d = now.date()
    now_mins = now.hour * 60 + now.minute
    switch_hour = int(user.get("switch_hour", 16))
    parity_mode = user.get("parity_mode", "none")

    async def get_day_lessons(d: date) -> Tuple[List[Dict[str, Any]], Optional[str], bool]:
        iso = d.isoformat()
        ov = await db.get_override(source_id, iso)
        parity = _get_week_parity(d, parity_mode)
        if ov and isinstance(ov.get("lessons"), list):
            return ov["lessons"], ov.get("note") or None, True
        if d.weekday() >= 6:
            return [], (ov.get("note") if ov else None), bool(ov)
        day_key = DAYS_ORDER[d.weekday()]
        base = _filter_by_parity(week.get(day_key, []), parity)
        return base, (ov.get("note") if ov else None), bool(ov)

    today_lessons, today_note, today_is_ov = await get_day_lessons(today_d)

    # Decide if today is still active or we should auto-switch to next school day
    show_today = False
    if today_lessons:
        end_times = [_to_minutes(l.get("end", "")) for l in today_lessons]
        valid_ends = [t for t in end_times if t is not None]
        if valid_ends:
            last_end = max(valid_ends)
            if now_mins < last_end and now.hour < 22:
                show_today = True
        else:
            if now.hour < switch_hour:
                show_today = True
    elif today_note and now.hour < switch_hour:
        show_today = True

    if show_today:
        target_d = today_d
        lessons = today_lessons
        note = today_note
        is_override = today_is_ov
    else:
        # Look ahead up to 7 days for the next day with lessons (skips Sunday / empty Saturday)
        target_d = today_d + timedelta(days=1)
        lessons, note, is_override = await get_day_lessons(target_d)
        for offset in range(1, 8):
            cand = today_d + timedelta(days=offset)
            cand_lessons, cand_note, cand_ov = await get_day_lessons(cand)
            if cand_lessons or cand_note:
                target_d = cand
                lessons, note, is_override = cand_lessons, cand_note, cand_ov
                break

    delta_days = (target_d - today_d).days
    full_ru, short_ru = DAY_NAMES_RU[target_d.weekday()]
    if delta_days == 0:
        day_label = f"Сегодня · {short_ru}"
    elif delta_days == 1:
        day_label = f"Завтра · {short_ru}"
    else:
        day_label = f"{full_ru} · {target_d.strftime('%d.%m')}"

    parity = _get_week_parity(target_d, parity_mode)
    parity_label = "Числитель" if parity == "upper" else ("Знаменатель" if parity == "lower" else "")

    # Compute real-time lesson status
    state = "tomorrow" if delta_days > 0 else "upcoming"
    headline = f"{len(lessons)} ур." if lessons else "Выходной"
    progress = 0.0
    active_index = -1

    enriched_lessons: List[Dict[str, Any]] = []
    if delta_days == 0 and lessons:
        found_current = False
        next_start_mins: Optional[int] = None
        next_room = ""
        for idx, l in enumerate(lessons):
            s_m = _to_minutes(l.get("start", ""))
            e_m = _to_minutes(l.get("end", ""))
            is_current = False
            is_past = False
            if s_m is not None and e_m is not None:
                if s_m <= now_mins < e_m:
                    is_current = True
                    found_current = True
                    active_index = idx
                    state = "in_lesson"
                    left = e_m - now_mins
                    duration = max(1, e_m - s_m)
                    progress = round(min(1.0, max(0.0, (now_mins - s_m) / duration)), 3)
                    headline = f"До звонка {left} мин"
                elif now_mins >= e_m:
                    is_past = True
                elif next_start_mins is None:
                    next_start_mins = s_m
                    next_room = l.get("room", "")
            enriched_lessons.append({**l, "is_current": is_current, "is_past": is_past})

        if not found_current and next_start_mins is not None:
            wait = next_start_mins - now_mins
            state = "break" if wait <= 30 else "upcoming"
            room_hint = f" · каб. {next_room}" if next_room else ""
            if wait >= 60:
                h, m = divmod(wait, 60)
                headline = f"Через {h}ч {m}м{room_hint}"
            else:
                headline = f"Перемена · {wait} мин{room_hint}" if wait <= 30 else f"Через {wait} мин{room_hint}"
    else:
        for l in lessons:
            enriched_lessons.append({**l, "is_current": False, "is_past": False})

    theme = user["theme"]
    preset_key = theme.get("preset", "liquid_glass")
    palette = THEME_PRESETS.get(preset_key, THEME_PRESETS["liquid_glass"])

    countdown = (
        _compute_countdown(user.get("countdown", {}), today_d)
        if theme.get("show_countdown", True)
        else None
    )

    return {
        "meta": {
            "day_label": day_label,
            "date": target_d.isoformat(),
            "parity": parity_label,
            "is_today": delta_days == 0,
            "is_override": is_override,
            "note": note or "",
            "synced": bool(user["synced_owner_id"]),
            "updated_at": max(int(user.get("updated_at", 0)), sched_updated),
        },
        "status": {
            "state": state,
            "headline": headline,
            "active_index": active_index,
            "progress": progress,
        },
        "countdown": countdown,
        "theme": {
            **theme,
            "palette": palette,
        },
        "lessons": enriched_lessons,
    }


def generate_ios_scriptable_code(api_url: str) -> str:
    """Generates a turnkey iOS Scriptable widget script bound to the user's token."""
    return f"""// DayGlass — Автоматический виджет расписания для iPhone (Scriptable)
// Установи один раз: дальше бот сам обновляет уроки, замены и тему.

const API_URL = "{api_url}";

async function fetchData() {{
  const fm = FileManager.local();
  const cachePath = fm.joinPath(fm.cacheDirectory(), "dayglass_cache.json");
  try {{
    const req = new Request(API_URL);
    req.timeoutInterval = 10;
    const data = await req.loadJSON();
    fm.writeString(cachePath, JSON.stringify(data));
    return data;
  }} catch (e) {{
    if (fm.fileExists(cachePath)) {{
      return JSON.parse(fm.readString(cachePath));
    }}
    return null;
  }}
}}

function hexColor(hex, alpha = 1) {{
  const clean = (hex || "#11151E").replace("#", "").slice(0, 6);
  return new Color(clean, alpha);
}}

async function createWidget() {{
  const data = await fetchData();
  const w = new ListWidget();
  w.setPadding(14, 15, 14, 15);
  w.refreshAfterDate = new Date(Date.now() + 15 * 60 * 1000);

  if (!data) {{
    w.backgroundColor = new Color("11151E");
    const err = w.addText("DayGlass: нет связи с сервером");
    err.textColor = Color.white();
    err.font = Font.mediumSystemFont(13);
    return w;
  }}

  const theme = data.theme || {{}};
  const pal = theme.palette || {{}};
  const accent = hexColor(theme.accent || "#4DA3FF");
  const textCol = hexColor(pal.text || "#F5F7FA");
  const mutedCol = hexColor(pal.muted || "#9AA4B5");
  const opacity = typeof theme.opacity === "number" ? Math.max(0.45, theme.opacity) : 0.85;

  const grad = new LinearGradient();
  grad.locations = [0, 1];
  grad.colors = [hexColor(pal.bg || "#11151E", opacity), hexColor(pal.card || "#1B2230", opacity)];
  w.backgroundGradient = grad;

  // Header
  const header = w.addStack();
  header.centerAlignContent();
  const dayTxt = header.addText(data.meta.day_label || "Расписание");
  dayTxt.font = Font.semiboldSystemFont(14);
  dayTxt.textColor = textCol;

  header.addSpacer();

  const badgeText = (data.countdown && data.countdown.text)
    ? data.countdown.text
    : (data.status.headline || "");
  if (badgeText) {{
    const badge = header.addStack();
    badge.backgroundColor = hexColor(theme.accent || "#4DA3FF", 0.18);
    badge.cornerRadius = 8;
    badge.setPadding(3, 7, 3, 7);
    const bt = badge.addText(badgeText);
    bt.font = Font.mediumSystemFont(10.5);
    bt.textColor = accent;
  }}

  if (data.meta.note) {{
    w.addSpacer(6);
    const noteBox = w.addStack();
    noteBox.backgroundColor = new Color("F59E0B", 0.18);
    noteBox.cornerRadius = 7;
    noteBox.setPadding(4, 8, 4, 8);
    const nt = noteBox.addText("Замена: " + data.meta.note);
    nt.font = Font.mediumSystemFont(11);
    nt.textColor = new Color("FBBF24");
    nt.lineLimit = 1;
  }}

  w.addSpacer(8);

  const lessons = data.lessons || [];
  if (!lessons.length) {{
    const empty = w.addText("Уроков нет — можно отдыхать");
    empty.font = Font.regularSystemFont(13);
    empty.textColor = mutedCol;
    return w;
  }}

  const isLarge = config.widgetFamily === "large";
  const maxRows = isLarge ? 8 : 4;
  let visible = lessons.filter(l => !l.is_past);
  if (visible.length === 0) visible = lessons;
  visible = visible.slice(0, maxRows);

  for (let i = 0; i < visible.length; i++) {{
    const l = visible[i];
    const row = w.addStack();
    row.centerAlignContent();
    row.setPadding(4, 6, 4, 6);
    row.cornerRadius = 8;
    if (l.is_current) {{
      row.backgroundColor = hexColor(theme.accent || "#4DA3FF", 0.18);
    }}

    const numTxt = row.addText(String(l.num));
    numTxt.font = Font.boldSystemFont(11);
    numTxt.textColor = l.is_current ? accent : mutedCol;
    row.addSpacer(7);

    const nameTxt = row.addText(l.name);
    nameTxt.font = l.is_current ? Font.semiboldSystemFont(12.5) : Font.mediumSystemFont(12.5);
    nameTxt.textColor = textCol;
    nameTxt.lineLimit = 1;

    row.addSpacer();

    if (theme.show_rooms !== false && l.room) {{
      const rm = row.addText(l.room);
      rm.font = Font.mediumSystemFont(11);
      rm.textColor = l.is_current ? accent : mutedCol;
      row.addSpacer(6);
    }}

    if (theme.show_times !== false && l.start) {{
      const tm = row.addText(l.start);
      tm.font = Font.regularMonospacedSystemFont(10.5);
      tm.textColor = mutedCol;
    }}

    if (i < visible.length - 1) w.addSpacer(3);
  }}

  return w;
}}

const widget = await createWidget();
if (config.runsInWidget) {{
  Script.setWidget(widget);
}} else {{
  await widget.presentMedium();
}}
Script.complete();
"""
