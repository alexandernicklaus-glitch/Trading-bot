"""Phone alerts via Telegram (optional). Without a token, messages are just printed.

Setup: in Telegram talk to @BotFather -> /newbot -> copy the token into TELEGRAM_BOT_TOKEN.
Send your new bot a message, then open https://api.telegram.org/bot<TOKEN>/getUpdates
and copy "chat":{"id": ...} into TELEGRAM_CHAT_ID.
"""
from __future__ import annotations

import requests

from .config import env


def alert(text: str) -> None:
    """Print a message and send it to Telegram if a token is set."""
    token, chat = env("TELEGRAM_BOT_TOKEN"), env("TELEGRAM_CHAT_ID")
    print("[alert]", text)
    if not token or not chat:
        return
    try:
        requests.post(f"https://api.telegram.org/bot{token}/sendMessage",
                      json={"chat_id": chat, "text": text[:4000]}, timeout=15)
    except Exception as e:  # noqa: BLE001  (an alert failure must never stop the bot)
        print("[alert failed]", e)
