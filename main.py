import logging
import os

from dotenv import load_dotenv
from telegram import Update
from telegram.ext import Application, CommandHandler, ContextTypes

load_dotenv()
TOKEN = os.getenv("BOT_TOKEN")

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO,
)
logger = logging.getLogger(__name__)


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    await update.message.reply_text(
        f"سلام {user.first_name} 👋\nربات با موفقیت فعال شد."
    )


async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.message.reply_text(
        "دستورهای فعلی:\n"
        "/start - شروع ربات\n"
        "/help - راهنما\n"
        "/id - نمایش شناسه عددی شما"
    )


async def id_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.message.reply_text(
        f"شناسه عددی شما: {update.effective_user.id}"
    )


def main() -> None:
    if not TOKEN:
        raise RuntimeError(
            "BOT_TOKEN تنظیم نشده است. آن را در متغیر محیطی یا فایل .env قرار دهید."
        )

    app = Application.builder().token(TOKEN).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("help", help_command))
    app.add_handler(CommandHandler("id", id_command))

    logger.info("Bot is starting...")
    app.run_polling()


if __name__ == "__main__":
    main()
