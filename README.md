# DayGlass (@daywidget_bot) — Готов к BotHost.ru и локальному запуску

Все секреты хранятся строго в `.env` (или ENV-переменных панели BotHost.ru) и закрыты в `.gitignore`.
Порт определяется автоматически (`PORT` / `SERVER_PORT` / `APP_PORT` / `BOTHOST_PORT` / `8000`).

## Заливка на BotHost.ru
1. Загрузи этот ZIP-архив прямо в панель BotHost.ru (`main.py` и `requirements.txt` лежат в корне).
2. В разделе **Переменные окружения (ENV)** укажи:
   - `BOT_TOKEN`
   - `BOT_USERNAME=daywidget_bot`
   - `ADMIN_ID` (узнай командой `/myid` прямо в боте)
   - `PUBLIC_URL` (домен от BotHost, например `https://твой-бот.bothost.ru`)
   - `ANYMODEL_BASE_URL=https://anymodel.org/v1`
   - `ANYMODEL_API_KEY`
   - `ANYMODEL_MODEL=ag/gemini-3.1-flash-lite-preview`
3. Запусти проект — одновременно поднимутся Telegram-бот, Mini App и API виджетов.
