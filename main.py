import asyncio
import logging
import os
import sqlite3
import time

from dotenv import load_dotenv
from telegram import (
    Update,
    KeyboardButton,
    ReplyKeyboardMarkup,
    ReplyKeyboardRemove,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
)
from telegram.ext import (
    Application,
    CommandHandler,
    MessageHandler,
    CallbackQueryHandler,
    ContextTypes,
    filters,
)

load_dotenv()
BOT_TOKEN = os.getenv("BOT_TOKEN", "")
DB_PATH = os.getenv("DB_PATH", "selfsaz.sqlite3")

INITIAL_DIAMONDS = 600
ACTIVATION_COST = 50
HOURLY_COST = 50
BILLING_INTERVAL = 3600

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO,
)
log = logging.getLogger("selfsaz")


def db():
    conn = sqlite3.connect(DB_PATH, timeout=20)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    with db() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS users (
                user_id INTEGER PRIMARY KEY,
                diamonds INTEGER NOT NULL DEFAULT 600,
                contact_verified INTEGER NOT NULL DEFAULT 0,
                active INTEGER NOT NULL DEFAULT 0,
                next_charge_at INTEGER,
                created_at INTEGER NOT NULL
            )
        """)
        conn.commit()


def ensure_user(user_id: int):
    with db() as conn:
        conn.execute(
            "INSERT OR IGNORE INTO users(user_id, diamonds, created_at) VALUES (?, ?, ?)",
            (user_id, INITIAL_DIAMONDS, int(time.time())),
        )
        conn.commit()


def get_user(user_id: int):
    ensure_user(user_id)
    with db() as conn:
        return conn.execute(
            "SELECT * FROM users WHERE user_id = ?", (user_id,)
        ).fetchone()


def verify_contact(user_id: int):
    with db() as conn:
        conn.execute(
            "UPDATE users SET contact_verified = 1 WHERE user_id = ?",
            (user_id,),
        )
        conn.commit()


def activate(user_id: int):
    now = int(time.time())
    with db() as conn:
        row = conn.execute(
            "SELECT diamonds, contact_verified, active FROM users WHERE user_id = ?",
            (user_id,),
        ).fetchone()
        if row is None:
            return "missing", 0
        if not row["contact_verified"]:
            return "need_contact", row["diamonds"]
        if row["active"]:
            return "already_active", row["diamonds"]
        if row["diamonds"] < ACTIVATION_COST:
            return "not_enough", row["diamonds"]

        balance = row["diamonds"] - ACTIVATION_COST
        conn.execute(
            "UPDATE users SET diamonds = ?, active = 1, next_charge_at = ? WHERE user_id = ?",
            (balance, now + BILLING_INTERVAL, user_id),
        )
        conn.commit()
        return "activated", balance


def stop(user_id: int):
    with db() as conn:
        conn.execute(
            "UPDATE users SET active = 0, next_charge_at = NULL WHERE user_id = ?",
            (user_id,),
        )
        conn.commit()


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    ensure_user(user_id)
    row = get_user(user_id)
    contact_keyboard = ReplyKeyboardMarkup(
        [[KeyboardButton("اشتراک‌گذاری شماره تلفن", request_contact=True)]],
        resize_keyboard=True,
        one_time_keyboard=True,
    )
    await update.message.reply_text(
        "به SelfSaz-Bidandon خوش آمدی.\n"
        f"اعتبار اولیه حساب: {INITIAL_DIAMONDS} الماس\n"
        f"موجودی فعلی: {row['diamonds']} الماس\n\n"
        "برای ادامه، شماره متعلق به همین حساب تلگرام را با دکمه زیر تأیید کن. "
        "شماره دریافت‌شده ذخیره نمی‌شود.",
        reply_markup=contact_keyboard,
    )


async def contact_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    contact = update.message.contact
    user_id = update.effective_user.id
    if not contact or contact.user_id != user_id:
        await update.message.reply_text(
            "لطفاً فقط شماره خودت را با دکمه اشتراک‌گذاری شماره ارسال کن."
        )
        return

    ensure_user(user_id)
    verify_contact(user_id)
    keyboard = InlineKeyboardMarkup([
        [InlineKeyboardButton("فعال‌سازی سلف‌بات (۵۰ الماس)", callback_data="activate")],
        [InlineKeyboardButton("مشاهده موجودی", callback_data="balance")],
    ])
    await update.message.reply_text(
        "شماره متعلق به حساب خودت تأیید شد.\n"
        "برای فعال‌سازی، ۵۰ الماس کسر می‌شود و پس از آن هر ساعت ۵۰ الماس هزینه دارد.",
        reply_markup=ReplyKeyboardRemove(),
    )
    await update.message.reply_text("یکی از گزینه‌ها را انتخاب کن:", reply_markup=keyboard)


async def callbacks(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    user_id = query.from_user.id
    ensure_user(user_id)

    if query.data == "activate":
        status, balance = activate(user_id)
        if status == "activated":
            message = (
                "فعال‌سازی انجام شد. ۵۰ الماس کسر شد.\n"
                f"موجودی فعلی: {balance} الماس\n"
                "اولین هزینه ساعتی یک ساعت دیگر کسر می‌شود."
            )
        elif status == "already_active":
            message = f"سلف‌بات از قبل فعال است. موجودی: {balance} الماس"
        elif status == "need_contact":
            message = "ابتدا شماره متعلق به حساب خودت را تأیید کن."
        else:
            message = f"الماس کافی نیست. موجودی: {balance} الماس"
        await query.edit_message_text(message)

    elif query.data == "balance":
        row = get_user(user_id)
        state = "فعال" if row["active"] else "غیرفعال"
        await query.edit_message_text(
            f"موجودی: {row['diamonds']} الماس\nوضعیت: {state}"
        )


async def balance_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    row = get_user(update.effective_user.id)
    state = "فعال" if row["active"] else "غیرفعال"
    await update.message.reply_text(
        f"موجودی: {row['diamonds']} الماس\nوضعیت: {state}"
    )


async def stop_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    stop(update.effective_user.id)
    await update.message.reply_text(
        "اشتراک متوقف شد؛ هزینه ساعتی دیگری کسر نمی‌شود."
    )


async def billing_loop(app: Application):
    while True:
        now = int(time.time())
        notifications = []
        with db() as conn:
            due = conn.execute(
                "SELECT user_id, diamonds FROM users "
                "WHERE active = 1 AND next_charge_at <= ?",
                (now,),
            ).fetchall()

            for row in due:
                user_id = row["user_id"]
                balance = row["diamonds"]
                if balance < HOURLY_COST:
                    conn.execute(
                        "UPDATE users SET active = 0, next_charge_at = NULL WHERE user_id = ?",
                        (user_id,),
                    )
                    notifications.append(
                        (user_id, "موجودی الماس کافی نیست؛ اشتراک متوقف شد.")
                    )
                else:
                    new_balance = balance - HOURLY_COST
                    if new_balance == 0:
                        conn.execute(
                            "UPDATE users SET diamonds = 0, active = 0, next_charge_at = NULL WHERE user_id = ?",
                            (user_id,),
                        )
                        note = "۵۰ الماس بابت یک ساعت کسر شد. موجودی صفر است و اشتراک متوقف شد."
                    else:
                        conn.execute(
                            "UPDATE users SET diamonds = ?, next_charge_at = ? WHERE user_id = ?",
                            (new_balance, now + BILLING_INTERVAL, user_id),
                        )
                        note = f"۵۰ الماس بابت یک ساعت کسر شد. موجودی: {new_balance} الماس"
                    notifications.append((user_id, note))
            conn.commit()

        for user_id, note in notifications:
            try:
                await app.bot.send_message(chat_id=user_id, text=note)
            except Exception:
                log.exception("Could not notify Telegram user %s", user_id)
        await asyncio.sleep(10)


async def post_init(app: Application):
    app.create_task(billing_loop(app))


def main():
    if not BOT_TOKEN:
        raise RuntimeError("BOT_TOKEN تنظیم نشده است. آن را در فایل .env قرار بده.")

    init_db()
    app = Application.builder().token(BOT_TOKEN).post_init(post_init).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("balance", balance_command))
    app.add_handler(CommandHandler("stop", stop_command))
    app.add_handler(MessageHandler(filters.CONTACT, contact_handler))
    app.add_handler(CallbackQueryHandler(callbacks))
    log.info("SelfSaz-Bidandon bot is starting")
    app.run_polling()


if __name__ == "__main__":
    main()
