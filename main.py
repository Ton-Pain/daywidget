import asyncio
import logging
from contextlib import asynccontextmanager
from pathlib import Path

import uvicorn
from aiogram.types import FSInputFile, MenuButtonWebApp, WebAppInfo
from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.api import router as api_router
from app.bot import create_bot_and_dp
from app.config import settings
from app.database import db
from app.security import mask_secret

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)
logger = logging.getLogger("dayglass")

WEBAPP_DIR = Path(__file__).parent / "webapp"


async def nightly_backup_loop(bot) -> None:
    while True:
        await asyncio.sleep(86400)
        try:
            if settings.admin_id and Path(settings.db_path).exists():
                await bot.send_document(
                    chat_id=settings.admin_id,
                    document=FSInputFile(settings.db_path, filename="dayglass_daily_backup.db"),
                    caption="Автобэкап базы данных DayGlass",
                )
        except Exception as exc:
            logger.warning("Backup failed: %s", exc)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    await db.init()
    logger.info(
        "DB ready: %s | AI key: %s | Model: %s | Admins: %s",
        settings.db_path,
        mask_secret(settings.anymodel_api_key),
        settings.anymodel_model,
        settings.admin_ids or "none",
    )

    bot = None
    dp = None
    polling_task = None
    backup_task = None

    if settings.bot_token:
        bot, dp = create_bot_and_dp()
        try:
            me = await bot.get_me()
            if me.username:
                settings.bot_username = me.username
            await bot.delete_webhook(drop_pending_updates=True)
            logger.info(
                "Bot connected: @%s | Public URL: %s | Port: %s",
                settings.bot_username,
                settings.public_url,
                settings.port,
            )
        except Exception as exc:
            logger.error("Telegram connection error: %s", exc)

        if settings.is_https:
            try:
                await bot.set_chat_menu_button(
                    menu_button=MenuButtonWebApp(
                        text="Виджеты",
                        web_app=WebAppInfo(url=settings.webapp_url),
                    )
                )
            except Exception as exc:
                logger.warning("Could not set menu button: %s", exc)
        else:
            logger.info(
                "Local preview: open %s in browser (Telegram Mini App button activates automatically on HTTPS / BotHost).",
                settings.public_url,
            )

        polling_task = asyncio.create_task(
            dp.start_polling(bot, handle_signals=False),
            name="aiogram_polling",
        )
        backup_task = asyncio.create_task(nightly_backup_loop(bot), name="nightly_backup")
    else:
        logger.warning("BOT_TOKEN is empty — running web server only")

    try:
        yield
    finally:
        if backup_task:
            backup_task.cancel()
        if polling_task and dp:
            await dp.stop_polling()
            polling_task.cancel()
        if bot:
            await bot.session.close()


app = FastAPI(title="DayGlass", lifespan=lifespan)
app.include_router(api_router)
app.mount("/static", StaticFiles(directory=str(WEBAPP_DIR)), name="static")


@app.get("/")
async def index() -> FileResponse:
    return FileResponse(WEBAPP_DIR / "index.html", headers={"Cache-Control": "no-store"})


if __name__ == "__main__":
    uvicorn.run(
        "main:app",
        host=settings.host,
        port=settings.port,
        log_level="info",
    )
