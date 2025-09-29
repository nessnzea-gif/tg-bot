# Простой бот: /start, /help, /kb_add (записывает в knowledge.txt),
# /kb_search <запрос>, /remind "текст" YYYY-MM-DD HH:MM
# (напоминание работает, пока бот запущен)

import os
import logging
from datetime import datetime
from dateutil import tz

from dotenv import load_dotenv
from telegram import Update, constants
from telegram.ext import (
    ApplicationBuilder, CommandHandler, MessageHandler,
    ContextTypes, filters, ConversationHandler
)

load_dotenv()
BOT_TOKEN = os.getenv("BOT_TOKEN", "")
DEFAULT_TZ = os.getenv("DEFAULT_TZ", "Europe/Moscow")
ADMIN_IDS = [int(x) for x in os.getenv("ADMIN_IDS", "").split(",") if x.strip().isdigit()]

KNOWLEDGE_PATH = "knowledge.txt"
KB_ADD_TITLE, KB_ADD_TEXT = range(2)

logging.basicConfig(
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    level=logging.INFO
)
log = logging.getLogger("kb-bot")

def ensure_kb():
    if not os.path.exists(KNOWLEDGE_PATH):
        with open(KNOWLEDGE_PATH, "w", encoding="utf-8") as f:
            f.write("# База знаний\n\n")

def is_admin(user_id: int) -> bool:
    return user_id in ADMIN_IDS if ADMIN_IDS else True  # если пусто — считаем всех админами для старта

def append_kb(title: str, text: str):
    ensure_kb()
    with open(KNOWLEDGE_PATH, "a", encoding="utf-8") as f:
        f.write(f"### {title}\n{text.strip()}\n\n")

def search_kb(query: str, limit: int = 5):
    ensure_kb()
    q = query.lower().strip()
    results = []
    with open(KNOWLEDGE_PATH, "r", encoding="utf-8", errors="ignore") as f:
        title = ""
        block = []
        for line in f:
            if line.startswith("### "):
                if title and block:
                    text = "".join(block)
                    if q in (title.lower() + " " + text.lower()):
                        results.append((title, text.strip()))
                        if len(results) >= limit:
                            break
                title = line[4:].strip()
                block = []
            else:
                block.append(line)
        if title and block and len(results) < limit:
            text = "".join(block)
            if q in (title.lower() + " " + text.lower()):
                results.append((title, text.strip()))
    return results

# простое хранение TZ в памяти
USER_TZ = {}

def get_user_tz(uid: int) -> str:
    return USER_TZ.get(uid, DEFAULT_TZ)

def set_user_tz(uid: int, tzname: str):
    USER_TZ[uid] = tzname

def parse_local_dt(s: str, tzname: str):
    try:
        naive = datetime.strptime(s, "%Y-%m-%d %H:%M")
        loc = tz.gettz(tzname) if tzname else tz.gettz(DEFAULT_TZ)
        return naive.replace(tzinfo=loc)
    except Exception:
        return None

# ---------- handlers ----------
async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "Привет! Я бот базы знаний и напоминаний.\n\n"
        "Команды:\n"
        "/help — подсказки\n"
        "/kb_add — добавить запись (админ)\n"
        "/kb_search <запрос> — поиск\n"
        "/remind \"текст\" 2025-10-01 10:00 — напоминание\n"
        "/tz Asia/Novosibirsk — установить таймзону"
    )

async def cmd_help(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "📚 База знаний:\n"
        "/kb_add — добавить запись (админ)\n"
        "/kb_search гарантия — поиск\n\n"
        "⏰ Напоминание:\n"
        "/remind \"Позвонить\" 2025-10-01 10:00\n"
        "/tz Europe/Moscow"
    )

async def cmd_kb_add(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id):
        await update.message.reply_text("Добавлять записи могут только администраторы.")
        return ConversationHandler.END
    await update.message.reply_text("Введи заголовок записи:")
    return KB_ADD_TITLE

async def kb_add_title(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data["kb_title"] = (update.message.text or "").strip()
    await update.message.reply_text("Теперь отправь текст записи:")
    return KB_ADD_TEXT

async def kb_add_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
    title = context.user_data.get("kb_title", "Без названия").strip()
    text = (update.message.text or "").strip()
    if not text:
        await update.message.reply_text("Пустой текст. Отмена.")
        return ConversationHandler.END
    append_kb(title, text)
    await update.message.reply_text(f"Добавлено: {title}")
    return ConversationHandler.END

async def cmd_kb_search(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = " ".join(context.args) if context.args else ""
    if not query:
        await update.message.reply_text("Напиши так: /kb_search гарантия")
        return
    hits = search_kb(query, limit=5)
    if not hits:
        await update.message.reply_text("Ничего не нашёл. Попробуй другое слово.")
        return
    parts = [f"Нашёл по запросу «{query}»:"] + [
        f"• {t}\n{txt[:300]}{'...' if len(txt)>300 else ''}" for t, txt in hits
    ]
    await update.message.reply_text("\n\n".join(parts))

async def cmd_remind(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if len(context.args) < 2:
        await update.message.reply_text('Пример: /remind "Сдать отчёт" 2025-10-01 10:00')
        return
    joined = " ".join(context.args)
    if joined.count('"') < 2:
        await update.message.reply_text('Нужны кавычки: /remind "Сдать отчёт" 2025-10-01 10:00')
        return
    text_part = joined.split('"')[1]
    dt_part = joined.split('"')[-1].strip()
    tzname = get_user_tz(update.effective_user.id)
    run_at = parse_local_dt(dt_part, tzname)
    if not run_at:
        await update.message.reply_text("Неверный формат даты. Пример: 2025-10-01 10:00")
        return
    from datetime import timedelta
    now = datetime.now(run_at.tzinfo)
    seconds = max(1, int((run_at - now).total_seconds()))
    context.job_queue.run_once(
        notify_once,
        when=seconds,
        data={"chat_id": update.effective_chat.id, "text": text_part}
    )
    await update.message.reply_text(f"Ок! Напомню {run_at.strftime('%Y-%m-%d %H:%M %Z')} — «{text_part}»")

async def notify_once(ctx: ContextTypes.DEFAULT_TYPE):
    data = ctx.job.data
    try:
        await ctx.bot.send_message(chat_id=data["chat_id"], text=f"🔔 Напоминание: {data['text']}")
    except Exception as e:
        log.warning(f"notify failed: {e}")

async def cmd_tz(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not context.args:
        await update.message.reply_text("Использование: /tz Europe/Moscow")
        return
    tzname = context.args[0]
    if tz.gettz(tzname) is None:
        await update.message.reply_text("Некорректная таймзона. Пример: Europe/Moscow")
        return
    set_user_tz(update.effective_user.id, tzname)
    await update.message.reply_text(f"Таймзона установлена: {tzname}")

async def on_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.message or not update.message.text:
        return
    q = update.message.text.strip()
    hits = search_kb(q, limit=3)
    if not hits:
        await update.message.reply_text("Не нашёл в базе. Попробуй /kb_search <слово>.")
        return
    parts = [f"Нашёл по запросу «{q}»:"] + [
        f"• {t}\n{txt[:300]}{'...' if len(txt)>300 else ''}" for t, txt in hits
    ]
    await update.message.reply_text("\n\n".join(parts))

def main():
    if not BOT_TOKEN:
        raise RuntimeError("Заполни BOT_TOKEN в .env")
    ensure_kb()

    app = ApplicationBuilder().token(BOT_TOKEN).build()
    app.add_handler(CommandHandler("start", cmd_start))
    app.add_handler(CommandHandler("help", cmd_help))
    app.add_handler(CommandHandler("kb_search", cmd_kb_search))
    app.add_handler(CommandHandler("remind", cmd_remind))
    app.add_handler(CommandHandler("tz", cmd_tz))

    conv = ConversationHandler(
        entry_points=[CommandHandler("kb_add", cmd_kb_add)],
        states={
            KB_ADD_TITLE: [MessageHandler(filters.TEXT & ~filters.COMMAND, kb_add_title)],
            KB_ADD_TEXT: [MessageHandler(filters.TEXT & ~filters.COMMAND, kb_add_text)],
        },
        fallbacks=[],
    )
    app.add_handler(conv)
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, on_message))
    app.run_polling(close_loop=False)

if __name__ == "__main__":
    main()



