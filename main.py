import asyncio
import logging
import os
import sqlite3
import time
import secrets

from dotenv import load_dotenv
from telegram import (
    Update, KeyboardButton, ReplyKeyboardMarkup, ReplyKeyboardRemove,
    InlineKeyboardButton, InlineKeyboardMarkup,
)
from telegram_login import start_login_server
from telegram.ext import (
    Application, CommandHandler, MessageHandler, CallbackQueryHandler,
    ContextTypes, filters,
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

MAIN_MENU = ReplyKeyboardMarkup(
    [
        ["اتصال امن حساب تلگرام"],
        ["وضعیت اتصال"],
        ["فعال‌سازی سلف"],
        ["خرید کد الماس رندوم"],
        ["حساب کاربری", "خرید الماس"],
        ["ماموریت روزانه", "زیرمجموعه‌گیری"],
        ["وام، پس‌انداز و ماینر"],
        ["کد هدیه"],
        ["پشتیبانی"],
        ["چنل ما", "گپ پشتیبانی"],
    ],
    resize_keyboard=True,
    is_persistent=True,
)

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
        conn.execute("""CREATE TABLE IF NOT EXISTS login_tickets (
            ticket TEXT PRIMARY KEY, user_id INTEGER NOT NULL, expires_at INTEGER NOT NULL
        )""")
        conn.execute("""CREATE TABLE IF NOT EXISTS oidc_states (
            state TEXT PRIMARY KEY, ticket TEXT NOT NULL, nonce TEXT NOT NULL,
            verifier TEXT NOT NULL, created_at INTEGER NOT NULL
        )""")
        conn.execute("""CREATE TABLE IF NOT EXISTS linked_accounts (
            user_id INTEGER PRIMARY KEY, telegram_sub TEXT NOT NULL,
            username TEXT, display_name TEXT, linked_at INTEGER NOT NULL
        )""")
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
    await update.message.reply_text(
        "🕷 به Spider Self خوش آمدی!\n"
        f"💎 موجودی اولیه: {row['diamonds']} الماس\n"
        "از منوی زیر یکی از بخش‌ها را انتخاب کن.",
        reply_markup=MAIN_MENU,
    )

async def activation_entry(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    row = get_user(user_id)
    if row["active"]:
        await update.message.reply_text(
            f"سلف شما فعال است. موجودی: {row['diamonds']} الماس",
            reply_markup=MAIN_MENU,
        )
        return
    if not row["contact_verified"]:
        contact_keyboard = ReplyKeyboardMarkup(
            [[KeyboardButton("📱 اشتراک‌گذاری شماره", request_contact=True)],
             ["بازگشت به منوی اصلی"]],
            resize_keyboard=True,
            one_time_keyboard=True,
        )
        await update.message.reply_text(
            "برای ادامه، شماره متعلق به حساب خودت را با دکمه زیر به اشتراک بگذار.\n"
            "شماره فقط برای تأیید مالکیت بررسی می‌شود و در دیتابیس ذخیره نمی‌شود.",
            reply_markup=contact_keyboard,
        )
        return

    keyboard = InlineKeyboardMarkup([[
        InlineKeyboardButton("تأیید فعال‌سازی و کسر ۵۰ الماس", callback_data="activate")
    ]])
    await update.message.reply_text(
        f"هزینه فعال‌سازی ۵۰ الماس است.\n"
        f"موجودی پس از فعال‌سازی: {row['diamonds'] - ACTIVATION_COST} الماس\n"
        "هزینه هر ساعت فعالیت نیز ۵۰ الماس خواهد بود.",
        reply_markup=keyboard,
    )

async def contact_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    contact = update.message.contact
    user_id = update.effective_user.id
    if not contact or contact.user_id != user_id:
        await update.message.reply_text(
            "لطفاً فقط شماره متعلق به خودت را با دکمه اشتراک‌گذاری ارسال کن.",
            reply_markup=MAIN_MENU,
        )
        return

    ensure_user(user_id)
    verify_contact(user_id)
    await update.message.reply_text(
        "✅ شماره متعلق به حساب خودت تأیید شد.\n"
        "حالا از منو «فعال‌سازی سلف» را بزن تا هزینه ۵۰ الماس را تأیید کنی.",
        reply_markup=MAIN_MENU,
    )

async def callbacks(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    if query is None:
        return

    user_id = query.from_user.id
    data = query.data or ""
    log.info("Received callback from user %s: %s", user_id, data)

    # Acknowledge the tap first; never leave Telegram's loading spinner running.
    try:
        await query.answer("درخواست دریافت شد")
    except Exception:
        log.exception("Callback acknowledgement failed")

    if data not in {"activate", "activate_subscription"}:
        return

    try:
        status, balance = activate(user_id)
        if status == "activated":
            message = (
                "✅ اشتراک با موفقیت فعال شد؛ ۵۰ الماس کسر شد.\n"
                f"💎 موجودی فعلی: {balance} الماس\n"
                "⏱ اولین هزینه ساعتی یک ساعت دیگر کسر می‌شود."
            )
        elif status == "already_active":
            message = f"اشتراک از قبل فعال است. موجودی: {balance} الماس"
        elif status == "need_contact":
            message = "برای فعال‌سازی، ابتدا شماره متعلق به حساب خودت را با دکمه اشتراک‌گذاری تأیید کن."
        elif status == "not_enough":
            message = f"الماس کافی نیست. موجودی: {balance} الماس"
        else:
            message = "حساب کاربری پیدا نشد. ابتدا /start را بزن."

        # Send a fresh message instead of editing an old inline message.
        await context.bot.send_message(
            chat_id=user_id,
            text=message,
            reply_markup=MAIN_MENU,
        )
        # Remove the old inline button to prevent accidental repeated taps.
        try:
            if query.message:
                await query.edit_message_reply_markup(reply_markup=None)
        except Exception:
            log.info("Could not remove old activation keyboard", exc_info=True)
    except Exception:
        log.exception("Activation callback failed for user %s", user_id)
        try:
            await context.bot.send_message(
                chat_id=user_id,
                text="خطا در فعال‌سازی رخ داد. لطفاً /balance را بزن و در صورت تکرار، گزارش خطای هاست را بررسی کن.",
                reply_markup=MAIN_MENU,
            )
        except Exception:
            log.exception("Could not send activation error message to user %s", user_id)

async def account_section(update: Update, context: ContextTypes.DEFAULT_TYPE):
    row = get_user(update.effective_user.id)
    status = "فعال ✅" if row["active"] else "غیرفعال ❌"
    contact = "تأیید شده" if row["contact_verified"] else "تأیید نشده"
    await update.message.reply_text(
        "👤 حساب کاربری\n"
        f"شناسه: {update.effective_user.id}\n"
        f"💎 موجودی: {row['diamonds']}\n"
        f"وضعیت سلف: {status}\n"
        f"تأیید شماره: {contact}",
        reply_markup=MAIN_MENU,
    )

async def balance_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    row = get_user(update.effective_user.id)
    state = "فعال" if row["active"] else "غیرفعال"
    await update.message.reply_text(
        f"💎 موجودی: {row['diamonds']} الماس\nوضعیت: {state}",
        reply_markup=MAIN_MENU,
    )

async def stop_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    stop(update.effective_user.id)
    await update.message.reply_text(
        "اشتراک متوقف شد؛ هزینه ساعتی دیگری کسر نمی‌شود.",
        reply_markup=MAIN_MENU,
    )

async def coming_soon(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "این بخش در منوی ربات اضافه شده، اما قابلیت آن هنوز پیاده‌سازی نشده است.",
        reply_markup=MAIN_MENU,
    )

async def back_to_menu(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text("منوی اصلی:", reply_markup=MAIN_MENU)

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

async def connect_account(update: Update, context: ContextTypes.DEFAULT_TYPE):
    base_url = os.getenv("PUBLIC_BASE_URL", "").rstrip("/")
    if not base_url or not os.getenv("TELEGRAM_CLIENT_ID") or not os.getenv("TELEGRAM_CLIENT_SECRET"):
        await update.message.reply_text(
            "اتصال امن هنوز روی سرور پیکربندی نشده است. مدیر باید ورود رسمی تلگرام و دامنه سرویس را تنظیم کند.\n"
            "هیچ‌وقت کد ورود یا رمز دومرحله‌ای را در چت ربات نفرست."
        )
        return
    ticket = secrets.token_urlsafe(32)
    now = int(time.time())
    with db() as conn:
        conn.execute("DELETE FROM login_tickets WHERE expires_at <= ?", (now,))
        conn.execute("INSERT INTO login_tickets(ticket, user_id, expires_at) VALUES (?, ?, ?)",
                     (ticket, update.effective_user.id, now + 600))
        conn.commit()
    keyboard = InlineKeyboardMarkup([[
        InlineKeyboardButton("ورود امن با تلگرام", url=f"{base_url}/login?ticket={ticket}")
    ]])
    await update.message.reply_text(
        "برای تأیید هویت، دکمه زیر را بزن. ورود فقط در صفحه رسمی تلگرام انجام می‌شود؛ "
        "ربات هرگز کد ورود یا رمز دومرحله‌ای را از تو نمی‌پرسد.\n"
        "توجه: این روش هویت تلگرامی را تأیید می‌کند، اما نشست حساب شخصی یا دسترسی به چت‌های خصوصی نمی‌سازد.",
        reply_markup=keyboard,
    )

async def connection_status(update: Update, context: ContextTypes.DEFAULT_TYPE):
    with db() as conn:
        row = conn.execute("SELECT username, display_name, linked_at FROM linked_accounts WHERE user_id = ?",
                           (update.effective_user.id,)).fetchone()
    if not row:
        await update.message.reply_text("هنوز هویت تلگرامت متصل نشده است. «اتصال امن حساب تلگرام» را بزن.")
        return
    label = ("@" + row["username"]) if row["username"] else (row["display_name"] or "حساب تلگرام")
    await update.message.reply_text(
        f"✅ هویت تلگرام تأیید شده است.\nحساب: {label}\n"
        "این اتصال دسترسی به پیام‌ها و چت‌های خصوصی نمی‌دهد."
    )

async def post_init(app: Application):
    app.create_task(billing_loop(app))
    await start_login_server(app)

def main():
    if not BOT_TOKEN:
        raise RuntimeError("BOT_TOKEN تنظیم نشده است. آن را در فایل .env قرار بده.")

    init_db()
    app = Application.builder().token(BOT_TOKEN).post_init(post_init).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("connect", connect_account))
    app.add_handler(CommandHandler("connection", connection_status))
    app.add_handler(CommandHandler("balance", balance_command))
    app.add_handler(CommandHandler("stop", stop_command))
    # Callback queries are handled independently from text messages.
    app.add_handler(CallbackQueryHandler(callbacks, pattern=r"^(activate|activate_subscription)$"), group=0)
    app.add_handler(MessageHandler(filters.CONTACT, contact_handler), group=0)
    app.add_handler(MessageHandler(filters.Regex(r"^اتصال امن حساب تلگرام$"), connect_account))
    app.add_handler(MessageHandler(filters.Regex(r"^وضعیت اتصال$"), connection_status))
    app.add_handler(MessageHandler(
        filters.TEXT & filters.Regex(r"^(فعال‌سازی سلف|فعال سازی سلف|فعال‌سازی اشتراک(?: \(۵۰ ?الماس\))?)$"),
        activation_entry,
    ), group=0)
    app.add_handler(MessageHandler(filters.Regex(r"^حساب کاربری$"), account_section))
    app.add_handler(MessageHandler(filters.Regex(r"^بازگشت به منوی اصلی$"), back_to_menu))
    app.add_handler(MessageHandler(
        filters.TEXT & ~filters.COMMAND,
        coming_soon,
    ), group=1)
    log.info("Spider Self management bot is starting")
    app.run_polling()

if __name__ == "__main__":
    main()
