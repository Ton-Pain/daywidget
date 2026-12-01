import asyncio
import base64
import io
import json
import logging
import re
import time
from typing import Any, Dict, List, Optional

import requests
from PIL import Image

from app.config import settings
from app.database import DAYS_ORDER, DEFAULT_BELL_PRESETS
from app.security import clean_str, clean_time

logger = logging.getLogger("dayglass.ai")

MAX_IMAGE_SIDE = 1400
JPEG_QUALITY = 82

# Proven fallback order matching working AnyModel configuration
VISION_FALLBACK_MODELS = [
    "ag/gemini-3.1-flash-lite-preview",
    "ag/gemini-2.5-flash-lite",
    "ag/gemini-2.5-flash",
    "ds/deepseek-v4-flash-vision",
    "glm/glm-4.6v",
    "am/nemotron-3-nano-omni-30b-a3b-reasoning",
]

TEXT_FALLBACK_MODELS = [
    "ag/gemini-3.1-flash-lite-preview",
    "ag/gemini-2.5-flash-lite",
    "ag/gemini-2.5-flash",
    "glm/glm-5.3-flash",
    "ds/deepseek-v4-flash-vision",
    "am/nemotron-3-nano-omni-30b-a3b-reasoning",
]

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


def _fix_mojibake(s: str) -> str:
    if "Ð" in s or "Ñ" in s:
        try:
            return s.encode("latin1").decode("utf-8")
        except Exception:
            pass
    return s


def _strip_think_tags(text: str) -> str:
    text = _fix_mojibake(text or "")
    if "<think>" in text:
        if "</think>" in text:
            text = re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL).strip()
        else:
            return ""
    return text.strip()


def _extract_json(raw: str) -> Dict[str, Any]:
    text = _strip_think_tags(raw)
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text, flags=re.IGNORECASE)
        text = re.sub(r"\s*```$", "", text)
    try:
        parsed = json.loads(text)
        if isinstance(parsed, dict):
            return parsed
    except json.JSONDecodeError:
        pass

    start = text.find("{")
    end = text.rfind("}")
    if start != -1 and end > start:
        parsed = json.loads(text[start : end + 1])
        if isinstance(parsed, dict):
            return parsed
    raise ValueError("Ответ модели не содержит валидный JSON-объект")


def _prepare_image_data_url(raw: bytes) -> str:
    try:
        img = Image.open(io.BytesIO(raw)).convert("RGB")
        img.thumbnail((MAX_IMAGE_SIDE, MAX_IMAGE_SIDE), Image.Resampling.LANCZOS)
        buf = io.BytesIO()
        img.save(buf, "JPEG", quality=JPEG_QUALITY, optimize=True)
        encoded = base64.b64encode(buf.getvalue()).decode("ascii")
        return f"data:image/jpeg;base64,{encoded}"
    except Exception:
        encoded = base64.b64encode(raw).decode("ascii")
        return f"data:image/jpeg;base64,{encoded}"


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
        name = clean_str(item.get("name") or item.get("subject") or item.get("title"), 60)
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


def _parse_anymodel_response(r: requests.Response) -> str:
    r.encoding = "utf-8"
    if r.status_code != 200:
        err_text = r.content.decode("utf-8", errors="replace").strip()[:220]
        raise RuntimeError(f"HTTP {r.status_code}: {err_text or 'empty error body'}")

    raw_body = r.text.strip()
    if raw_body.startswith("data:"):
        pieces: List[str] = []
        for line in raw_body.splitlines():
            line = line.strip()
            if not line.startswith("data:"):
                continue
            data_str = line[5:].strip()
            if data_str == "[DONE]":
                break
            try:
                chunk = json.loads(data_str)
                choices = chunk.get("choices") or []
                if not choices:
                    continue
                delta = choices[0].get("delta") or choices[0].get("message") or {}
                c = delta.get("content") or ""
                if c:
                    pieces.append(_fix_mojibake(c))
            except Exception:
                continue
        res = _strip_think_tags("".join(pieces))
        if res:
            return res
        raise RuntimeError("Пустой content в SSE-ответе")

    data = r.json()
    if isinstance(data, dict) and data.get("error"):
        raise RuntimeError(f"API Error: {data['error']}")
    choices = data.get("choices") or []
    if not choices:
        raise RuntimeError(f"Нет choices в ответе: {raw_body[:160]}")
    msg_obj = choices[0].get("message") or choices[0].get("delta") or {}
    content = msg_obj.get("content")
    if isinstance(content, list):
        content = "\n".join(
            part.get("text", "") for part in content if isinstance(part, dict)
        )
    content = _strip_think_tags(content or "")
    if not content:
        raise RuntimeError("Пустой content (модель потратила токены на reasoning)")
    return content


def _call_anymodel_json_sync(
    messages: List[Dict[str, Any]],
    has_images: bool,
    max_tokens: int = 3500,
) -> Dict[str, Any]:
    if not settings.anymodel_api_key:
        raise RuntimeError("ANYMODEL_API_KEY не задан в переменных окружения или .env")

    url = f"{settings.anymodel_base_url.rstrip('/')}/chat/completions"
    headers = {
        "Authorization": f"Bearer {settings.anymodel_api_key}",
        "Content-Type": "application/json",
    }

    fallback_pool = VISION_FALLBACK_MODELS if has_images else TEXT_FALLBACK_MODELS
    model_order: List[str] = []
    if settings.anymodel_model:
        model_order.append(settings.anymodel_model)
    for m in fallback_pool:
        if m not in model_order:
            model_order.append(m)

    errors: List[str] = []
    for model in model_order:
        payload = {
            "model": model,
            "messages": messages,
            "temperature": 0.1,
            "max_tokens": max_tokens,
            "stream": False,
        }
        try:
            with requests.post(url, headers=headers, json=payload, timeout=(10, 45)) as resp:
                raw_content = _parse_anymodel_response(resp)
            parsed = _extract_json(raw_content)
            logger.info("AnyModel parse succeeded with model: %s", model)
            return parsed
        except Exception as exc:
            err_detail = f"{model} -> {type(exc).__name__}: {exc}"
            logger.warning("AnyModel attempt failed: %s", err_detail)
            errors.append(err_detail[:140])
            time.sleep(0.35)

    summary = " | ".join(errors[:2]) if errors else "нет ответа от моделей"
    raise RuntimeError(f"Ошибка обращения к AnyModel API: {summary}")


def _build_user_content(images_bytes: List[bytes], text: str) -> Any:
    if not images_bytes:
        return text
    content: List[Dict[str, Any]] = []
    for img in images_bytes[: settings.max_album_images]:
        content.append(
            {
                "type": "image_url",
                "image_url": {"url": _prepare_image_data_url(img), "detail": "high"},
            }
        )
    if text:
        content.append({"type": "text", "text": text})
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
    user_content = await asyncio.to_thread(_build_user_content, images_bytes, prompt_text)
    messages = [
        {"role": "system", "content": SCHEDULE_SYSTEM_PROMPT},
        {"role": "user", "content": user_content},
    ]
    parsed = await asyncio.to_thread(_call_anymodel_json_sync, messages, bool(images_bytes), 4000)

    detected_type = parsed.get("detected_type", "school")
    fallback_bells = (
        user_bells
        if user_bells
        else DEFAULT_BELL_PRESETS["college_90" if detected_type == "college" else "school_45"]
    )

    days_raw = parsed.get("days", parsed)
    if not isinstance(days_raw, dict):
        days_raw = {}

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
    user_content = await asyncio.to_thread(_build_user_content, images_bytes, context)
    messages = [
        {"role": "system", "content": OVERRIDE_SYSTEM_PROMPT},
        {"role": "user", "content": user_content},
    ]
    parsed = await asyncio.to_thread(_call_anymodel_json_sync, messages, bool(images_bytes), 2000)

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
