# Business outcome — push negative reviews to the owner on Telegram (Phase 13)
import html
import os
from datetime import datetime

import requests

import src.utils.config  # noqa: F401  (loads .env)

API = "https://api.telegram.org/bot{token}/{method}"
TIMEOUT = 10


def _token() -> str:
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    if not token:
        raise RuntimeError("TELEGRAM_BOT_TOKEN is not set (add it to .env)")
    return token


def _chat_id() -> str:
    chat_id = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    if not chat_id:
        raise RuntimeError(
            "TELEGRAM_CHAT_ID is not set. Send any message to your bot, then "
            "click 'Connect Telegram' in the dashboard (or POST /api/telegram/connect)."
        )
    return chat_id


def is_configured() -> dict:
    return {
        "token": bool(os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()),
        "chat_id": bool(os.environ.get("TELEGRAM_CHAT_ID", "").strip()),
    }


def send_message(text: str) -> dict:
    resp = requests.post(
        API.format(token=_token(), method="sendMessage"),
        json={
            "chat_id": _chat_id(),
            "text": text,
            "parse_mode": "HTML",
            "disable_web_page_preview": True,
        },
        timeout=TIMEOUT,
    )
    data = resp.json() if resp.content else {}
    if not resp.ok or not data.get("ok"):
        raise RuntimeError(f"Telegram error {resp.status_code}: {data.get('description', resp.text)}")
    return data


def send_negative_alert(review_text: str, *, customer: str = "", product: str = "",
                        rating: int | None = None, confidence: float | None = None,
                        review_id: int | None = None) -> dict:
    """Message the business owner about a review the model classified negative."""
    e = html.escape
    text = review_text.strip()
    if len(text) > 3000:  # Telegram limit is 4096 chars per message
        text = text[:3000] + "…"

    lines = ["🚨 <b>Negative customer review</b>"]
    if review_id is not None:
        lines[0] += f"  #{review_id}"
    if customer:
        lines.append(f"👤 <b>Customer:</b> {e(customer)}")
    if product:
        lines.append(f"📦 <b>Product:</b> {e(product)}")
    if rating:
        lines.append(f"⭐ <b>Rating:</b> {'★' * rating}{'☆' * (5 - rating)}")
    if confidence is not None:
        lines.append(f"🤖 <b>Model confidence:</b> {confidence:.0%}")
    lines.append(f"🕒 {datetime.now().strftime('%d %b %Y, %I:%M %p')}")
    lines.append("")
    lines.append(f"<i>“{e(text)}”</i>")
    return send_message("\n".join(lines))


def discover_chat_id() -> dict | None:
    """Read the most recent chat that messaged the bot (getUpdates)."""
    resp = requests.get(API.format(token=_token(), method="getUpdates"), timeout=TIMEOUT)
    data = resp.json()
    if not data.get("ok"):
        raise RuntimeError(f"Telegram error: {data.get('description')}")
    for update in reversed(data.get("result", [])):
        msg = update.get("message") or update.get("edited_message") or update.get("channel_post")
        if msg and "chat" in msg:
            chat = msg["chat"]
            name = chat.get("title") or " ".join(
                x for x in [chat.get("first_name"), chat.get("last_name")] if x
            ) or chat.get("username", "")
            return {"chat_id": str(chat["id"]), "name": name}
    return None


if __name__ == "__main__":
    # Quick manual test:  python -m src.alerts.telegram_alert
    found = None
    if not os.environ.get("TELEGRAM_CHAT_ID"):
        found = discover_chat_id()
        print("Discovered chat:", found)
        if found:
            os.environ["TELEGRAM_CHAT_ID"] = found["chat_id"]
    send_negative_alert("This is a test alert from the Customer Feedback Analyzer.",
                        customer="Test", product="Test product", rating=1, confidence=0.93)
    print("Test alert sent.")
