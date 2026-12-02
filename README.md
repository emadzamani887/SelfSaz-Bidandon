# SelfSaz-Bidandon

A starter Telegram bot built with Python and `python-telegram-bot`.

## Requirements

- Python 3.10 or newer
- A Telegram bot token created with BotFather

## Setup

1. Install dependencies:

   `pip install -r requirements.txt`

2. Copy `.env.example` to `.env`.
3. Put your bot token in `.env` as `BOT_TOKEN=...`.
4. Start the bot:

   `python main.py`

## Current commands

- `/start` — start message
- `/help` — command list
- `/id` — show your Telegram numeric user ID

## Security

Never commit `.env` or paste your bot token into source code, issues, or chat. If a token has been exposed, revoke it with BotFather and create a new one.
