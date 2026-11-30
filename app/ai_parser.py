import asyncio
import base64
import json
import re
from typing import Any, Dict, List, Optional
import httpx

from app.config import settings
from app.database import DAYS_ORDER, DEFAULT_BELL_PRESETS
from app.security import clean_str, clean_time


SCHEDULE_SYSTEM_PROMPT = """Ты — точный парсер школьного и студенческого расписания.
Пользователь присылает 1 или несколько скриншотов / фото / текстовых сообщений с расписанием уроков или пар.

Твоя задача — вернуть СТРОГО валидный JSON без пояснений и markdown-разметки следующего формата:
{
  "detected_type": "school" | "college",
  "has_parity": false,
  "days": {
    "mon": [
      {"num": 1, "start": "08:30", "end": "09:15", "name": "Математика", "room": "204", "teacher": "", "week": "all"}
    ],
    "tue": [],
    "wed": [],
    "thu": [],
    "fri": [],
    "sat": []
  }
}

Правила:
1. Ничего не выдумывай. Если какого-то дня нет на фото/в тексте — оставь пустой массив [].
2. Если время уроков не указано — оставь "start": "" и "end": "".
3. Названия предметов делай аккуратными и компактными для телефонного виджета:
   - "Физическая культура" -> "Физ-ра"
   - "Иностранный язык (английский)" -> "Английский"
   - "Основы безопасности и защиты Родины" -> "ОБЗР"
   - "Вероятность и статистика" -> "Вер. и стат."
   - "Информатика и ИКТ" -> "Информатика"
   - "Обществознание" -> "Обществозн."
   - "Русский язык" -> "Русский"
   - "Литературное чтение" -> "Литература"
4. Если в вузе/колледже есть числитель (верхняя/нечётная) и знаменатель (нижняя/чётная) недели:
   - ставь "has_parity": true
   - для пары ставь "week": "upper" (числитель) или "lower" (знаменатель), иначе "all".
5. Поле "room" — только номер кабинета или "Спортзал", без слова "каб.".
6. Поле "num" — порядковый номер урока/пары (1, 2, 3...).
7. Выводи ТОЛЬКО JSON-объект."""


OVERRIDE_SYSTEM_PROMPT = """Ты — помощник по разбору школьных и студенческих замен расписания.
Пользователь переслал сообщение или фото с заменами/изменениями на конкретный день.

Тебе даны:
- текущая дата и день недели
- текущее расписание пользователя на неделю (JSON)

Верни СТРОГО валидный JSON без пояснений:
{
  "target_date": "YYYY-MM-DD",
  "note": "Короткая заметка для плашки виджета (до 70 символов, например: 'Ко 2 уроку · Нет физики')",
  "lessons": [
    {"num": 1, "start": "08:30", "end": "09:15", "name": "Алгебра", "room": "204", "teacher": ""}
  ]
}

Правила:
1. Если сказано "завтра" — вычисли завтрашнюю дату от текущей. Если указан день недели ("в пятницу") — ближайший такой день. Если дата неясна — бери завтрашний день (или понедельник, если завтра воскресенье).
2. Возьми базовые уроки этого дня из переданного расписания и аккуратно примени все правки (отмена, замена предмета, перенос кабинета, "ко 2 уроку" -> убрать 1 урок).
3. Если человек просто написал заметку без изменения списка уроков (например: "завтра принести сменку" или "сокращённые уроки") — оставь "lessons": null (чтобы использовалось обычное расписание + заметка).
4. Выводи ТОЛЬКО JSON-объект."""


def _extract_json(raw: str) -> Dict[str, Any]:
    text = (raw or "").strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        match = re.search(r"\{[\s\S]*\}", text)
        if match:
            return json.loads(match.group(0))
        raise


def normalize_lessons(
    raw_lessons: Any,
    fallback_bells: Optional[List[List[str]]] = None,
) -> List[Dict[str, Any]]:
    if not isinstance(raw_lessons, list):
        return []
    bells = fallback_bells or []
    result: List[Dict[str, Any]] = []
    for idx, item in enumerate(raw_lessons[:14]):
        if not isinstance(item, dict):
            continue
        name = clean_str(item.get("name"), 60)
        if not name:
            continue
        try:
            num = int(item.get("num") or (idx + 1))
        except (TypeError, ValueError):
            num = idx + 1
        num = max(1, min(14, num))

        start = clean_time(item.get("start"))
        end = clean_time(item.get("end"))
        if not start and not end and 1 <= num <= len(bells):
            start, end = bells[num - 1][0], bells[num - 1][1]

        week_flag = str(item.get("week") or "all").lower()
        if week_flag not in ("all", "upper", "lower"):
            week_flag = "all"

        result.append(
            {
                "num": num,
                "start": start,
                "end": end,
                "name": name,
                "room": clean_str(item.get("room"), 20),
                "teacher": clean_str(item.get("teacher"), 40),
                "week": week_flag,
            }
        )
    result.sort(key=lambda x: (x["num"], x["start"]))
    return result


async def _call_anymodel(messages: List[Dict[str, Any]], max_tokens: int = 3500) -> str:
    if not settings.anymodel_api_key:
        raise RuntimeError("ANYMODEL_API_KEY не задан в .env")

    url = f"{settings.anymodel_base_url}/chat/completions"
    headers = {
        "Authorization": f"Bearer {settings.anymodel_api_key}",
        "Content-Type": "application/json",
    }
    payload = {
        "model": settings.anymodel_model,
        "messages": messages,
        "temperature": 0.1,
        "max_tokens": max_tokens,
    }

    last_err: Optional[Exception] = None
    async with httpx.AsyncClient(timeout=65.0) as client:
        for attempt in range(3):
            try:
                resp = await client.post(url, headers=headers, json=payload)
                if resp.status_code in (429, 502, 503, 504, 529):
                    await asyncio.sleep(1.5 * (attempt + 1))
                    continue
                resp.raise_for_status()
                data = resp.json()
                content = data["choices"][0]["message"]["content"]
                if isinstance(content, list):
                    return "".join(part.get("text", "") for part in content if isinstance(part, dict))
                return str(content)
            except Exception as exc:
                last_err = exc
                if attempt < 2:
                    await asyncio.sleep(1.2 * (attempt + 1))
    raise RuntimeError(f"Ошибка обращения к AnyModel API: {last_err}")


def _build_user_content(images_bytes: List[bytes], text: str) -> Any:
    if not images_bytes:
        return text
    content: List[Dict[str, Any]] = []
    if text:
        content.append({"type": "text", "text": text})
    for img in images_bytes[: settings.max_album_images]:
        b64 = base64.b64encode(img).decode("ascii")
        content.append(
            {
                "type": "image_url",
                "image_url": {"url": f"data:image/jpeg;base64,{b64}"},
            }
        )
    return content


async def parse_schedule_ai(
    images_bytes: List[bytes],
    text: str = "",
    user_bells: Optional[List[List[str]]] = None,
) -> Dict[str, Any]:
    prompt_text = (
        f"Распознай расписание и верни JSON.\nКомментарий пользователя: {text}"
        if text
        else "Распознай расписание со скриншотов/фото и верни строго JSON."
    )
    messages = [
        {"role": "system", "content": SCHEDULE_SYSTEM_PROMPT},
        {"role": "user", "content": _build_user_content(images_bytes, prompt_text)},
    ]
    raw = await _call_anymodel(messages, max_tokens=4000)
    parsed = _extract_json(raw)

    detected_type = parsed.get("detected_type", "school")
    fallback_bells = (
        user_bells
        if user_bells
        else DEFAULT_BELL_PRESETS["college_90" if detected_type == "college" else "school_45"]
    )

    days_raw = parsed.get("days", parsed)
    week: Dict[str, List[Dict[str, Any]]] = {}
    total_lessons = 0
    for day in DAYS_ORDER:
        lessons = normalize_lessons(days_raw.get(day, []), fallback_bells=fallback_bells)
        week[day] = lessons
        total_lessons += len(lessons)

    return {
        "detected_type": detected_type,
        "has_parity": bool(parsed.get("has_parity", False)),
        "week": week,
        "total_lessons": total_lessons,
    }


async def parse_override_ai(
    images_bytes: List[bytes],
    text: str,
    today_iso: str,
    today_weekday_ru: str,
    current_week: Dict[str, List[Dict[str, Any]]],
    user_bells: Optional[List[List[str]]] = None,
) -> Dict[str, Any]:
    context = (
        f"Сегодня: {today_iso} ({today_weekday_ru}).\n"
        f"Текущее расписание пользователя:\n{json.dumps(current_week, ensure_ascii=False)}\n\n"
        f"Сообщение пользователя о замене: {text or '(см. изображение)'}"
    )
    messages = [
        {"role": "system", "content": OVERRIDE_SYSTEM_PROMPT},
        {"role": "user", "content": _build_user_content(images_bytes, context)},
    ]
    raw = await _call_anymodel(messages, max_tokens=2000)
    parsed = _extract_json(raw)

    target_date = clean_str(parsed.get("target_date"), 10)
    if not re.match(r"^\d{4}-\d{2}-\d{2}$", target_date):
        target_date = today_iso

    note = clean_str(parsed.get("note"), 90)
    raw_lessons = parsed.get("lessons")
    lessons = normalize_lessons(raw_lessons, fallback_bells=user_bells) if isinstance(raw_lessons, list) else None

    return {
        "target_date": target_date,
        "note": note,
        "lessons": lessons,
    }
