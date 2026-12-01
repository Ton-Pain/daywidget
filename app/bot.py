import asyncio
import io
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional
from aiogram import Bot, Dispatcher, F, Router
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.filters import Command, CommandStart
from aiogram.types import (
    CallbackQuery,
    FSInputFile,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
    WebAppInfo,
)

from app.ai_parser import parse_override_ai, parse_schedule_ai
from app.config import settings
from app.database import DAYS_ORDER, db
from app.security import mask_secret
from app.widget_engine import DAY_NAMES_RU

router = Router()

# Media group (album) collector so multi-screenshot uploads are parsed in a single AI request
_album_buffers: Dict[str, List[Message]] = {}
_album_tasks: Dict[str, asyncio.Task] = {}

DAY_SHORT_MAP = {
    "mon": "Пн",
    "tue": "Вт",
    "wed": "Ср",
    "thu": "Чт",
    "fri": "Пт",
    "sat": "Сб",
}


def main_keyboard() -> InlineKeyboardMarkup:
    rows = []
    if settings.webapp_url.startswith("https://"):
        rows.append(
            [
                InlineKeyboardButton(
                    text="Открыть студию виджетов",
                    web_app=WebAppInfo(url=settings.webapp_url),
                )
            ]
        )
    rows.append(
        [
            InlineKeyboardButton(text="Скачать для Android", callback_data="get_android"),
            InlineKeyboardButton(text="Настроить на iPhone", callback_data="get_iphone"),
        ]
    )
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _format_week_summary(week: Dict[str, list]) -> str:
    lines = []
    for key in DAYS_ORDER:
        items = week.get(key, [])
        if not items:
            continue
        names = ", ".join(l["name"] for l in items[:6])
        if len(items) > 6:
            names += f" +{len(items) - 6}"
        lines.append(f"<b>{DAY_SHORT_MAP[key]}</b> ({len(items)}): {names}")
    return "\n".join(lines) if lines else "Пусто"


async def _download_image_bytes(bot: Bot, message: Message) -> Optional[bytes]:
    if message.photo:
        photo = message.photo[-1]
        if photo.file_size and photo.file_size > settings.max_image_mb * 1024 * 1024:
            return None
        buf = io.BytesIO()
        await bot.download(photo, destination=buf)
        return buf.getvalue()

    if message.document and message.document.mime_type and message.document.mime_type.startswith("image/"):
        doc = message.document
        if doc.file_size and doc.file_size > settings.max_image_mb * 1024 * 1024:
            return None
        buf = io.BytesIO()
        await bot.download(doc, destination=buf)
        return buf.getvalue()

    return None


@router.message(CommandStart())
async def cmd_start(message: Message) -> None:
    user = await db.get_or_create_user(
        tg_id=message.from_user.id,
        username=message.from_user.username or "",
        first_name=message.from_user.first_name or "",
    )

    # Check deep link: /start join_XXXXXX
    parts = (message.text or "").split(maxsplit=1)
    if len(parts) == 2 and parts[1].startswith("join_"):
        code = parts[1].replace("join_", "").strip().upper()
        owner = await db.join_class(user["tg_id"], code, live_sync=True)
        if owner:
            await message.answer(
                f"<b>Расписание подключено</b>\n\n"
                f"Синхронизация с классом <code>{code}</code> активна. "
                f"Когда владелец кода добавит замену, твой виджет обновится сам.\n\n"
                f"Открой студию, чтобы выбрать тему и поставить виджет на экран.",
                reply_markup=main_keyboard(),
            )
            return
        await message.answer("Код класса не найден или уже принадлежит тебе.")

    await message.answer(
        "<b>DayGlass — живые виджеты расписания</b>\n\n"
        "<b>Как настроить за 30 секунд:</b>\n"
        "1. Пришли прямо сюда скриншот(ы) из дневника, фото расписания или текст.\n"
        "2. ИИ сам соберёт аккуратную сетку по дням и звонкам.\n"
        "3. Нажми «Открыть студию виджетов», выбери стиль (Liquid Glass, AMOLED и др.) и привяжи телефон.\n\n"
        "<b>Полный автопилот:</b> если завтра замена — просто перешли сообщение или фото замен в этот чат, и виджет обновится сам.",
        reply_markup=main_keyboard(),
    )


@router.message(Command("myid"))
async def cmd_myid(message: Message) -> None:
    await message.answer(f"Твой Telegram ID: <code>{message.from_user.id}</code>")


@router.message(Command("admin"))
async def cmd_admin(message: Message) -> None:
    if not settings.is_admin(message.from_user.id):
        return
    s = await db.get_stats()
    apk_id = await db.get_setting("android_apk_file_id", settings.android_apk_file_id)
    await message.answer(
        "<b>Панель администратора DayGlass</b>\n\n"
        f"Пользователей: <b>{s['users']}</b>\n"
        f"Замен в базе: <b>{s['overrides']}</b>\n"
        f"Вызовов ИИ: <b>{s['ai_calls']}</b>\n"
        f"URL: <code>{settings.public_url}</code> (порт <code>{settings.port}</code>)\n"
        f"ИИ ключ: <code>{mask_secret(settings.anymodel_api_key)}</code>\n"
        f"Модель: <code>{settings.anymodel_model}</code>\n"
        f"Android APK: <b>{'привязан' if apk_id else 'не загружен'}</b>\n\n"
        "<b>Команды:</b>\n"
        "• Просто отправь `.apk` файл в чат (или ответь <code>/setapk</code> на APK)\n"
        "• <code>/stats</code> — статистика\n"
        "• <code>/backup</code> — выгрузка SQLite БД"
    )


@router.message(Command("stats"))
async def cmd_stats(message: Message) -> None:
    if not settings.is_admin(message.from_user.id):
        return
    s = await db.get_stats()
    await message.answer(
        f"<b>Статистика DayGlass</b>\n"
        f"Пользователей: <b>{s['users']}</b>\n"
        f"Замен в базе: <b>{s['overrides']}</b>\n"
        f"Вызовов ИИ: <b>{s['ai_calls']}</b>"
    )


@router.message(Command("backup"))
async def cmd_backup(message: Message) -> None:
    if not settings.is_admin(message.from_user.id):
        return
    await message.answer_document(
        FSInputFile(settings.db_path, filename="dayglass_backup.db"),
        caption="Резервная копия базы данных SQLite",
    )


@router.message(Command("setapk"))
async def cmd_setapk(message: Message) -> None:
    """Reply to an uploaded .apk document with /setapk or send APK with caption /setapk."""
    if not settings.is_admin(message.from_user.id):
        return
    doc = message.document or (message.reply_to_message.document if message.reply_to_message else None)
    if not doc:
        await message.answer("Ответь командой <code>/setapk</code> на сообщение с APK-файлом или отправь APK с подписью <code>/setapk</code>.")
        return
    await db.set_setting("android_apk_file_id", doc.file_id)
    await message.answer(f"APK сохранён и готов к выдаче пользователям.\n<code>{doc.file_id}</code>")


@router.message(F.document)
async def handle_document(message: Message, bot: Bot) -> None:
    doc = message.document
    if not doc:
        return

    file_name = (doc.file_name or "").lower()
    caption = (message.caption or "").strip()
    if file_name.endswith(".apk") and settings.is_admin(message.from_user.id):
        if caption.startswith("/setapk") or not caption:
            await db.set_setting("android_apk_file_id", doc.file_id)
            await message.answer(
                "<b>Android APK автоматически сохранён</b>\n"
                f"Файл: <code>{doc.file_name}</code>\n"
                "Теперь он выдаётся по кнопке «Скачать для Android»."
            )
            return

    if doc.mime_type and doc.mime_type.startswith("image/"):
        if message.media_group_id:
            gid = message.media_group_id
            _album_buffers.setdefault(gid, []).append(message)
            if gid in _album_tasks:
                _album_tasks[gid].cancel()
            _album_tasks[gid] = asyncio.create_task(_flush_album(bot, gid))
            return

        data = await _download_image_bytes(bot, message)
        if not data:
            await message.answer(f"Файл слишком большой (лимит {settings.max_image_mb} МБ).")
            return
        await _process_schedule_or_override(
            bot=bot,
            chat_id=message.chat.id,
            user_id=message.from_user.id,
            username=message.from_user.username or "",
            first_name=message.from_user.first_name or "",
            images=[data],
            text=caption,
        )


@router.callback_query(F.data == "get_android")
async def cb_android(call: CallbackQuery) -> None:
    user = await db.get_or_create_user(call.from_user.id, call.from_user.username or "", call.from_user.first_name or "")
    file_id = await db.get_setting("android_apk_file_id", settings.android_apk_file_id)
    bind_bridge_url = f"{settings.public_url}/bind?token={user['widget_token']}"

    kb_rows = []
    if settings.is_https:
        kb_rows.append([InlineKeyboardButton(text="Подключить виджет в 1 тап", url=bind_bridge_url)])
    kb = InlineKeyboardMarkup(inline_keyboard=kb_rows) if kb_rows else None

    if file_id:
        await call.message.answer_document(
            document=file_id,
            caption=(
                "<b>Приложение DayGlass для Android</b>\n\n"
                "1. Установи APK-файл.\n"
                "2. Нажми кнопку <b>«Подключить виджет в 1 тап»</b> ниже — откроется браузер и сразу привяжет приложение к твоему расписанию."
            ),
            reply_markup=kb,
        )
    else:
        await call.message.answer(
            "<b>Подключение Android</b>\n\n"
            "APK-файл ещё не загружен администратором (просто отправь .apk боту).\n"
            f"Твоя JSON-ссылка виджета уже работает:\n<code>{settings.public_url}/w/{user['widget_token']}/json</code>",
            reply_markup=kb,
        )
    await call.answer()


@router.callback_query(F.data == "get_iphone")
async def cb_iphone(call: CallbackQuery) -> None:
    user = await db.get_or_create_user(call.from_user.id, call.from_user.username or "", call.from_user.first_name or "")
    script_url = f"{settings.public_url}/w/{user['widget_token']}/scriptable.js"
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="1. Скачать Scriptable (App Store)", url="https://apps.apple.com/app/scriptable/id1405459188")],
            [InlineKeyboardButton(text="2. Открыть свой готовый скрипт", url=script_url)],
        ]
    )
    await call.message.answer(
        "<b>Подключение iPhone (30 секунд, один раз)</b>\n\n"
        "1. Установи бесплатное приложение <b>Scriptable</b> из App Store.\n"
        "2. Открой свой скрипт по кнопке ниже, скопируй его и вставь в новый скрипт внутри Scriptable.\n"
        "3. Зажми экран iPhone → «+» → <b>Scriptable</b> → выбери созданный скрипт.\n\n"
        "Готово: дальше бот сам обновляет уроки, замены и выбранную тему в реальном времени.",
        reply_markup=kb,
    )
    await call.answer()


async def _process_schedule_or_override(
    bot: Bot,
    chat_id: int,
    user_id: int,
    username: str,
    first_name: str,
    images: List[bytes],
    text: str,
    force_mode: Optional[str] = None,
) -> None:
    user = await db.get_or_create_user(user_id, username, first_name)
    allowed, reason = await db.check_and_record_ai_usage(user_id, "parse")
    if not allowed:
        await bot.send_message(chat_id, reason)
        return

    current_week, _ = await db.get_schedule(user["synced_owner_id"] or user_id)
    has_existing = any(len(v) > 0 for v in current_week.values())

    lower = (text or "").lower()
    override_keywords = ("замен", "завтра", "отменил", "нет 1", "нет 2", "ко 2", "ко втор", "вместо", "кабинет", "принести", "сокращ")
    is_override = (
        force_mode == "override"
        or (
            force_mode != "full"
            and has_existing
            and (
                any(k in lower for k in override_keywords)
                or (not images and len(text) < 220)
            )
        )
    )

    status_msg = await bot.send_message(
        chat_id,
        "Применяю замену через ИИ..." if is_override else "Распознаю расписание через ИИ...",
    )

    try:
        if is_override:
            tz = timezone(timedelta(hours=int(user.get("tz_offset", 3))))
            today_d = datetime.now(tz).date()
            today_ru = DAY_NAMES_RU[today_d.weekday()][0]
            res = await parse_override_ai(
                images_bytes=images,
                text=text,
                today_iso=today_d.isoformat(),
                today_weekday_ru=today_ru,
                current_week=current_week,
                user_bells=user["bells"],
            )
            await db.save_override(
                user_id,
                res["target_date"],
                {"note": res["note"], "lessons": res["lessons"]},
            )
            followers = await db.count_class_followers(user_id)
            sync_note = f"\nОбновлено также у {followers} одноклассников." if followers else ""
            lessons_info = (
                f"Изменено уроков: {len(res['lessons'])}"
                if isinstance(res["lessons"], list)
                else "Базовый список уроков сохранён, добавлена плашка заметки."
            )
            await status_msg.edit_text(
                f"<b>Замена применена на {res['target_date']}</b>\n"
                f"Плашка: <i>{res['note'] or 'Без текста'}</i>\n"
                f"{lessons_info}{sync_note}\n\n"
                f"Послезавтра виджет сам вернётся к обычному расписанию.",
                reply_markup=main_keyboard(),
            )
        else:
            res = await parse_schedule_ai(images_bytes=images, text=text, user_bells=user["bells"])
            if res["total_lessons"] == 0:
                await status_msg.edit_text(
                    "Не получилось найти уроки на этом скрине/в тексте. "
                    "Попробуй прислать более чёткое фото или введи уроки в студии виджетов.",
                    reply_markup=main_keyboard(),
                )
                return
            await db.save_schedule(user_id, res["week"], detach_sync=True)
            if res["has_parity"] and user["parity_mode"] == "none":
                await db.update_user_settings(user_id, parity_mode="upper_odd")

            summary = _format_week_summary(res["week"])
            parity_hint = "\n<i>Обнаружены числитель/знаменатель — автопереключение недель включено.</i>" if res["has_parity"] else ""
            await status_msg.edit_text(
                f"<b>Расписание готово ({res['total_lessons']} ур.)</b>\n\n"
                f"{summary}{parity_hint}\n\n"
                f"Если нужно что-то подправить, выбрать тему или подключить телефон — открой студию ниже.",
                reply_markup=main_keyboard(),
            )
    except Exception as exc:
        await status_msg.edit_text(
            f"Не удалось обработать запрос. Попробуй ещё раз через пару секунд.\n<code>{str(exc)[:220]}</code>"
        )


async def _flush_album(bot: Bot, group_id: str) -> None:
    await asyncio.sleep(1.3)
    msgs = _album_buffers.pop(group_id, [])
    _album_tasks.pop(group_id, None)
    if not msgs:
        return
    msgs.sort(key=lambda m: m.message_id)
    first = msgs[0]
    images: List[bytes] = []
    captions: List[str] = []
    for m in msgs[: settings.max_album_images]:
        data = await _download_image_bytes(bot, m)
        if data:
            images.append(data)
        if m.caption:
            captions.append(m.caption)
    if not images:
        return
    await _process_schedule_or_override(
        bot=bot,
        chat_id=first.chat.id,
        user_id=first.from_user.id,
        username=first.from_user.username or "",
        first_name=first.from_user.first_name or "",
        images=images,
        text="\n".join(captions),
    )


@router.message(F.photo)
async def handle_photo(message: Message, bot: Bot) -> None:
    if message.media_group_id:
        gid = message.media_group_id
        _album_buffers.setdefault(gid, []).append(message)
        if gid in _album_tasks:
            _album_tasks[gid].cancel()
        _album_tasks[gid] = asyncio.create_task(_flush_album(bot, gid))
        return

    data = await _download_image_bytes(bot, message)
    if not data:
        await message.answer(f"Файл слишком большой (лимит {settings.max_image_mb} МБ).")
        return
    await _process_schedule_or_override(
        bot=bot,
        chat_id=message.chat.id,
        user_id=message.from_user.id,
        username=message.from_user.username or "",
        first_name=message.from_user.first_name or "",
        images=[data],
        text=message.caption or "",
    )


@router.message(F.text & ~F.text.startswith("/"))
async def handle_text(message: Message, bot: Bot) -> None:
    text = (message.text or "").strip()
    if len(text) < 4:
        return
    await _process_schedule_or_override(
        bot=bot,
        chat_id=message.chat.id,
        user_id=message.from_user.id,
        username=message.from_user.username or "",
        first_name=message.from_user.first_name or "",
        images=[],
        text=text,
    )


def create_bot_and_dp() -> tuple[Bot, Dispatcher]:
    bot = Bot(
        token=settings.bot_token,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )
    dp = Dispatcher()
    dp.include_router(router)
    return bot, dp
