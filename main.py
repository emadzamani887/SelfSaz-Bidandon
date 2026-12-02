import asyncio
import logging
import os
import sqlite3
import time
from pathlib import Path

from dotenv import load_dotenv
from telethon import TelegramClient, events

load_dotenv()

API_ID = int(os.getenv("API_ID", "0"))
API_HASH = os.getenv("API_HASH", "")
PHONE = os.getenv("PHONE", "")
SESSION_NAME = os.getenv("SESSION_NAME", "selfsaz_session")
DB_PATH = os.getenv("DB_PATH", "selfsaz.sqlite3")

INITIAL_DIAMONDS = 600
ACTIVATION_COST = 50
HOURLY_COST = 50
BILLING_INTERVAL = 60 * 60

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s",
)
log = logging.getLogger("selfsaz")

client = TelegramClient(SESSION_NAME, API_ID, API_HASH)


def connect_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    with connect_db() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS users (
                user_id INTEGER PRIMARY KEY,
                diamonds INTEGER NOT NULL DEFAULT 600,
                active INTEGER NOT NULL DEFAULT 0,
                next_charge_at INTEGER,
                created_at INTEGER NOT NULL
            )
        """)
        conn.commit()


def ensure_user(user_id: int):
    with connect_db() as conn:
        conn.execute(
            "INSERT OR IGNORE INTO users(user_id, diamonds, active, created_at) VALUES (?, ?, 0, ?)",
            (user_id, INITIAL_DIAMONDS, int(time.time())),
        )
        conn.commit()


def get_user(user_id: int):
    ensure_user(user_id)
    with connect_db() as conn:
        return conn.execute(
            "SELECT * FROM users WHERE user_id = ?", (user_id,)
        ).fetchone()


def activate_user(user_id: int):
    ensure_user(user_id)
    now = int(time.time())
    with connect_db() as conn:
        row = conn.execute(
            "SELECT diamonds, active FROM users WHERE user_id = ?", (user_id,)
        ).fetchone()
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


def stop_user(user_id: int):
    with connect_db() as conn:
        conn.execute(
            "UPDATE users SET active = 0, next_charge_at = NULL WHERE user_id = ?",
            (user_id,),
        )
        conn.commit()


async def billing_loop():
    while True:
        now = int(time.time())
        with connect_db() as conn:
            due = conn.execute(
                "SELECT user_id, diamonds FROM users "
                "WHERE active = 1 AND next_charge_at IS NOT NULL AND next_charge_at <= ?",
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
                    notice = "الماسهات کافی نیست؛ فعالیت سلف‌بات متوقف شد."
                else:
                    new_balance = balance - HOURLY_COST
                    conn.execute(
                        "UPDATE users SET diamonds = ?, next_charge_at = ? WHERE user_id = ?",
                        (new_balance, now + BILLING_INTERVAL, user_id),
                    )
                    notice = f"هزینه یک ساعت فعالیت کسر شد: ۵۰ الماس\nموجودی: {new_balance} الماس"
                    if new_balance == 0:
                        conn.execute(
                            "UPDATE users SET active = 0, next_charge_at = NULL WHERE user_id = ?",
                            (user_id,),
                        )
                        notice += "\nموجودی تمام شد؛ سلف‌بات متوقف شد."

                try:
                    await client.send_message(user_id, notice)
                except Exception:
                    log.exception("Could not notify user %s", user_id)

            conn.commit()
        await asyncio.sleep(15)


@client.on(events.NewMessage(incoming=True, func=lambda e: e.is_private))
async def private_message_handler(event):
    sender = await event.get_sender()
    if not sender or getattr(sender, "bot", False):
        return

    user_id = event.sender_id
    ensure_user(user_id)
    command = (event.raw_text or "").strip().lower()

    if command in {"/start", "شروع"}:
        row = get_user(user_id)
        await event.reply(
            "به SelfSaz-Bidandon خوش آمدی.\n"
            f"اعتبار اولیه: {INITIAL_DIAMONDS} الماس\n"
            f"موجودی فعلی: {row['diamonds']} الماس\n\n"
            "دستورها:\n"
            "/activate - فعال‌سازی با هزینه ۵۰ الماس\n"
            "/balance - مشاهده موجودی\n"
            "/stop - توقف فعالیت"
        )
    elif command in {"/activate", "فعال‌سازی"}:
        status, balance = activate_user(user_id)
        if status == "activated":
            await event.reply(
                "سلف‌بات فعال شد. ۵۰ الماس بابت فعال‌سازی کسر شد.\n"
                f"موجودی: {balance} الماس\n"
                "از یک ساعت دیگر، هر ساعت ۵۰ الماس کسر می‌شود."
            )
        elif status == "already_active":
            await event.reply(f"سلف‌بات از قبل فعاله. موجودی: {balance} الماس")
        else:
            await event.reply(f"الماس کافی نداری. موجودی: {balance} الماس")
    elif command in {"/balance", "موجودی"}:
        row = get_user(user_id)
        state = "فعال" if row["active"] else "غیرفعال"
        await event.reply(
            f"موجودی: {row['diamonds']} الماس\nوضعیت: {state}"
        )
    elif command in {"/stop", "توقف"}:
        stop_user(user_id)
        await event.reply("فعالیت متوقف شد. هزینه ساعتی دیگری کسر نمی‌شود.")


async def main():
    if not API_ID or not API_HASH:
        raise RuntimeError("API_ID و API_HASH را در فایل .env تنظیم کن.")

    init_db()
    await client.start(phone=PHONE or None)
    log.info("SelfSaz-Bidandon connected to the Telegram account.")
    billing_task = asyncio.create_task(billing_loop())
    try:
        await client.run_until_disconnected()
    finally:
        billing_task.cancel()
        await client.disconnect()


if __name__ == "__main__":
    asyncio.run(main())
