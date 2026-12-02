import asyncio, json, logging, os
from collections import OrderedDict
from pathlib import Path
from dotenv import load_dotenv
from telethon import TelegramClient, events, Button
from telethon.errors import FloodWaitError

load_dotenv()
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("selfsaz-guard")
API_ID = int(os.environ["TELEGRAM_API_ID"])
API_HASH = os.environ["TELEGRAM_API_HASH"]
SESSION_NAME = os.getenv("SESSION_NAME", "sessions/selfsaz")
STATE_FILE = Path(os.getenv("GUARD_STATE_FILE", "data/guard_state.json"))
CACHE_LIMIT = int(os.getenv("MESSAGE_CACHE_LIMIT", "5000"))
client = TelegramClient(SESSION_NAME, API_ID, API_HASH)
selected_chats = set()
recent_messages = OrderedDict()

def save_state():
    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    STATE_FILE.write_text(json.dumps({"selected_chats": sorted(selected_chats)}), encoding="utf-8")

def load_state():
    global selected_chats
    if STATE_FILE.exists():
        try:
            selected_chats = {int(x) for x in json.loads(STATE_FILE.read_text(encoding="utf-8")).get("selected_chats", [])}
        except Exception:
            log.exception("Could not read guard state")
            selected_chats = set()

def remember(chat_id, message_id, item):
    key = (chat_id, message_id)
    recent_messages[key] = item
    recent_messages.move_to_end(key)
    while len(recent_messages) > CACHE_LIMIT:
        recent_messages.popitem(last=False)

def panel_buttons():
    return [[Button.inline("🛡 انتخاب چت‌ها", b"guard:list:0")],
            [Button.inline("📋 چت‌های محافظت‌شده", b"guard:active")],
            [Button.inline("ℹ️ قوانین و حریم خصوصی", b"guard:rules")]]

@client.on(events.NewMessage(outgoing=True, pattern=r"^\.پنل$"))
async def panel_command(event):
    await event.respond("🛡 پنل محافظ چت\n\nفقط چت‌های انتخاب‌شده بررسی می‌شوند. پیش از فعال‌سازی، اطلاعیه در همان چت ارسال می‌شود.\nمتن پیام‌ها فقط موقتاً در RAM نگه‌داری می‌شود و در فایل یا دیتابیس ذخیره نمی‌شود.", buttons=panel_buttons())

@client.on(events.CallbackQuery(pattern=b"guard:rules"))
async def rules_callback(event):
    await event.edit("📜 قوانین محافظ چت\n\n۱) فقط چت‌های انتخاب‌شده محافظت می‌شوند.\n۲) پیش از فعال‌سازی، اطلاعیه در همان چت ارسال می‌شود.\n۳) متن پیام‌ها فقط در RAM است و با خاموش‌شدن برنامه پاک می‌شود.\n۴) گزارش حذف فقط در صورت ارائه رویداد از سوی تلگرام ممکن است.\n۵) این نسخه سوپرگروه‌ها و کانال‌ها را پشتیبانی می‌کند؛ دریافت همه حذف‌ها تضمین‌شده نیست.\n۶) هر زمان خواستی محافظ را از پنل خاموش کن.", buttons=[[Button.inline("🔙 پنل", b"guard:home")]])

@client.on(events.CallbackQuery(pattern=b"guard:home"))
async def home_callback(event):
    await event.edit("🛡 پنل محافظ چت", buttons=panel_buttons())

@client.on(events.CallbackQuery(pattern=b"guard:list:"))
async def list_callback(event):
    try:
        page = int(event.data.decode().split(":")[-1])
        dialogs = []
        async for dialog in client.iter_dialogs():
            entity = dialog.entity
            if getattr(entity, "broadcast", False) or getattr(entity, "megagroup", False):
                dialogs.append(dialog)
        size = 8
        chunk = dialogs[page * size:(page + 1) * size]
        buttons = []
        for dialog in chunk:
            cid = int(dialog.id)
            mark = "✅" if cid in selected_chats else "➕"
            buttons.append([Button.inline(mark + " " + (dialog.name or str(cid))[:32], ("guard:toggle:" + str(cid)).encode())])
        nav = []
        if page > 0:
            nav.append(Button.inline("⬅️", ("guard:list:" + str(page - 1)).encode()))
        if (page + 1) * size < len(dialogs):
            nav.append(Button.inline("➡️", ("guard:list:" + str(page + 1)).encode()))
        if nav:
            buttons.append(nav)
        buttons.append([Button.inline("🔙 پنل", b"guard:home")])
        await event.edit("چت موردنظر را انتخاب کن. این نسخه سوپرگروه‌ها و کانال‌ها را پشتیبانی می‌کند.\n➕ افزودن / ✅ فعال", buttons=buttons)
    except Exception:
        log.exception("Could not list dialogs")
        await event.answer("دریافت فهرست چت‌ها ناموفق بود.", alert=True)

@client.on(events.CallbackQuery(pattern=b"guard:toggle:"))
async def toggle_callback(event):
    cid = int(event.data.decode().split(":")[-1])
    try:
        entity = await client.get_entity(cid)
        if cid in selected_chats:
            selected_chats.remove(cid)
            save_state()
            await event.answer("محافظ این چت خاموش شد.")
        else:
            await client.send_message(entity, "🛡 اطلاعیه: محافظ چت برای ثبت رویدادهای حذف پیام فعال می‌شود. پیام‌ها فقط موقتاً در حافظه برنامه نگه‌داری می‌شوند و گزارش حذف، در صورت پشتیبانی تلگرام، به Saved Messages صاحب حساب ارسال می‌شود.")
            selected_chats.add(cid)
            save_state()
            await event.answer("اطلاعیه ارسال شد؛ محافظ فعال شد.")
        await event.edit("تنظیم محافظ چت به‌روزرسانی شد.", buttons=[[Button.inline("🛡 انتخاب چت‌ها", b"guard:list:0")], [Button.inline("📋 چت‌های محافظت‌شده", b"guard:active")], [Button.inline("🔙 پنل", b"guard:home")]])
    except FloodWaitError as exc:
        await event.answer("محدودیت موقت تلگرام؛ " + str(exc.seconds) + " ثانیه صبر کن.", alert=True)
    except Exception:
        log.exception("Could not toggle chat guard")
        await event.answer("عملیات انجام نشد؛ دسترسی ارسال پیام را بررسی کن.", alert=True)

@client.on(events.CallbackQuery(pattern=b"guard:active"))
async def active_callback(event):
    if not selected_chats:
        text = "هنوز هیچ چتی انتخاب نشده."
    else:
        lines = []
        for cid in sorted(selected_chats):
            try:
                entity = await client.get_entity(cid)
                lines.append("• " + (getattr(entity, "title", None) or str(cid)) + " (" + str(cid) + ")")
            except Exception:
                lines.append("• چت " + str(cid))
        text = "🛡 چت‌های محافظت‌شده:\n" + "\n".join(lines)
    await event.edit(text, buttons=[[Button.inline("🔙 پنل", b"guard:home")]])

@client.on(events.NewMessage(incoming=True))
async def cache_selected_message(event):
    cid = event.chat_id
    if cid is None or cid not in selected_chats or not event.is_channel:
        return
    msg = event.message
    sender = await event.get_sender()
    name = "ناشناس"
    if sender:
        name = " ".join(filter(None, [getattr(sender, "first_name", None), getattr(sender, "last_name", None)]))
        name = name or (("@" + sender.username) if getattr(sender, "username", None) else str(sender.id))
    remember(int(cid), int(msg.id), {"text": msg.message or "[پیام رسانه‌ای؛ فایل دانلود یا ذخیره نمی‌شود]", "sender": name, "sender_id": getattr(sender, "id", None), "date": msg.date.isoformat() if msg.date else "نامشخص", "chat": getattr(event.chat, "title", str(cid))})

@client.on(events.MessageDeleted())
async def deleted_message_report(event):
    if event.chat_id is None or int(event.chat_id) not in selected_chats:
        return
    cid = int(event.chat_id)
    for mid in event.deleted_ids:
        item = recent_messages.pop((cid, int(mid)), None)
        if not item:
            continue
        report = "🗑 گزارش حذف پیام\n💬 چت: " + item["chat"] + "\n👤 فرستنده: " + item["sender"] + "\n🆔 شناسه فرستنده: " + str(item["sender_id"] or "در دسترس نیست") + "\n🕒 زمان پیام: " + item["date"] + "\n🔢 شناسه پیام: " + str(mid) + "\n\nمتن پیام (از حافظه موقت):\n" + item["text"]
        try:
            await client.send_message("me", report)
        except Exception:
            log.exception("Could not send deletion report to Saved Messages")

async def main():
    load_state()
    Path(SESSION_NAME).parent.mkdir(parents=True, exist_ok=True)
    print("ورود فقط در همین ترمینال انجام می‌شود؛ کد و رمز را به ربات نفرست.")
    await client.start()
    me = await client.get_me()
    print("Connected as " + str(me.id) + ". Send .پنل in Saved Messages.")
    await client.run_until_disconnected()

if __name__ == "__main__":
    asyncio.run(main())
