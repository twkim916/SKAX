#!/usr/bin/env python3
"""Send a text report to Telegram via the Bot API (stdlib only).

Usage:
    py -3 send_telegram.py <report_file>        # send file contents
    py -3 send_telegram.py --test               # send a short test message
    py -3 send_telegram.py --get-chat-id        # print chat ids from recent messages to the bot

Credentials are read from environment variables TELEGRAM_BOT_TOKEN and
TELEGRAM_CHAT_ID, or from a `.env` file next to this skill (skill root).
Messages longer than Telegram's 4096-char limit are split on line boundaries.
"""
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

LIMIT = 4000  # Telegram max is 4096; keep a margin
SKILL_ROOT = Path(__file__).resolve().parent.parent


def load_env():
    env_file = SKILL_ROOT / ".env"
    if env_file.exists():
        for line in env_file.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, val = line.split("=", 1)
            os.environ.setdefault(key.strip(), val.strip().strip('"').strip("'"))


def api(token, method, params=None):
    url = f"https://api.telegram.org/bot{token}/{method}"
    data = urllib.parse.urlencode(params).encode() if params else None
    try:
        with urllib.request.urlopen(url, data=data, timeout=30) as r:
            return json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        body = e.read().decode(errors="replace")
        sys.exit(f"Telegram API error {e.code} on {method}: {body}")


def split_message(text):
    chunks, cur = [], ""
    for line in text.splitlines(keepends=True):
        while len(line) > LIMIT:  # pathological long line
            if cur:
                chunks.append(cur)
                cur = ""
            chunks.append(line[:LIMIT])
            line = line[LIMIT:]
        if len(cur) + len(line) > LIMIT:
            chunks.append(cur)
            cur = ""
        cur += line
    if cur.strip():
        chunks.append(cur)
    return chunks


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    load_env()
    token = os.environ.get("TELEGRAM_BOT_TOKEN")
    if not token:
        sys.exit("TELEGRAM_BOT_TOKEN is not set (env var or .env in skill folder). "
                 "See references/telegram-setup.md")

    args = sys.argv[1:]
    if args == ["--get-chat-id"]:
        res = api(token, "getUpdates")
        seen = {}
        for upd in res.get("result", []):
            msg = upd.get("message") or upd.get("channel_post") or {}
            chat = msg.get("chat")
            if chat:
                seen[chat["id"]] = chat.get("username") or chat.get("title") or chat.get("first_name")
        if not seen:
            print("No messages found. Send any message to your bot in Telegram, then retry.")
        for cid, name in seen.items():
            print(f"chat_id={cid}  ({name})")
        return

    chat_id = os.environ.get("TELEGRAM_CHAT_ID")
    if not chat_id:
        sys.exit("TELEGRAM_CHAT_ID is not set. Run with --get-chat-id to find it.")

    if args == ["--test"]:
        text = "✅ IT 뉴스 봇 연결 테스트 성공!"
    elif len(args) == 1:
        text = Path(args[0]).read_text(encoding="utf-8")
    else:
        sys.exit(__doc__)

    chunks = split_message(text)
    for i, chunk in enumerate(chunks, 1):
        if len(chunks) > 1:
            chunk = f"({i}/{len(chunks)})\n" + chunk
        api(token, "sendMessage", {
            "chat_id": chat_id,
            "text": chunk,
            "disable_web_page_preview": "true",
        })
    print(f"Sent {len(chunks)} message(s) to chat {chat_id}.")


if __name__ == "__main__":
    main()
