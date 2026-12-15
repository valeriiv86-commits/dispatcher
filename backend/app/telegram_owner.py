"""Isolated owner-only Telegram prototype; does not execute or dispatch tasks."""
import json
import logging
import os
import re
import sqlite3
import time
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

log = logging.getLogger("telegram_owner")

SCHEMA = """
CREATE TABLE IF NOT EXISTS processed (
    update_id INTEGER PRIMARY KEY
);
CREATE TABLE IF NOT EXISTS tasks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    update_id INTEGER NOT NULL UNIQUE,
    text TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'queued_local'
        CHECK(status = 'queued_local'),
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
"""
HELP = ("Тестовая панель владельца.\n"
        "/status — состояние\n"
        "/task текст — сохранить поручение\n"
        "/tasks — последние поручения\n"
        "Поручения только сохраняются; ИИ пока не подключён.")


def open_db(path):
    db = sqlite3.connect(path, timeout=10)
    db.executescript(SCHEMA)
    return db


def offset(db):
    value = db.execute("SELECT MAX(update_id) FROM processed").fetchone()[0]
    return None if value is None else value + 1


def process_update(db, owner_id, update):
    """Atomically acknowledge one update and optionally queue an owner task.

    Returns (chat_id, reply) or None. Never executes supplied text.
    """
    uid = update.get("update_id")
    if type(uid) is not int or uid < 0:
        return None
    with db:
        inserted = db.execute(
            "INSERT OR IGNORE INTO processed(update_id) VALUES (?)", (uid,))
        if inserted.rowcount != 1:
            return None
        message = update.get("message") or {}
        chat = message.get("chat") or {}
        sender = message.get("from") or {}
        if (chat.get("type") != "private" or chat.get("id") != owner_id
                or sender.get("id") != owner_id or sender.get("is_bot")
                or message.get("forward_origin")):
            return None
        text = message.get("text")
        if not isinstance(text, str):
            return None
        parts = text.strip().split(maxsplit=1)
        if not parts:
            return None
        command = parts[0]
        if command in ("/start", "/help"):
            reply = HELP
        elif command == "/status":
            n = db.execute("SELECT COUNT(*) FROM tasks").fetchone()[0]
            reply = f"Сервер отвечает. Локальная очередь: {n}. ИИ не подключён."
        elif command == "/tasks":
            rows = db.execute(
                "SELECT id, status FROM tasks ORDER BY id DESC LIMIT 10"
            ).fetchall()
            reply = ("Последние поручения:\n" +
                     "\n".join(f"#{i}: сохранено локально" for i, _ in rows)
                     if rows else "Локальная очередь пуста.")
        elif command == "/task":
            body = parts[1].strip() if len(parts) == 2 else ""
            if not body or len(body) > 1000:
                reply = "Используйте /task текст (1–1000 символов)."
            else:
                cur = db.execute("INSERT INTO tasks(update_id,text) VALUES (?,?)",
                                 (uid, body))
                reply = (f"Поручение #{cur.lastrowid} сохранено локально. "
                         "Агенту не отправлено.")
        else:
            return None
        return owner_id, reply


class ApiFailure(Exception):
    def __init__(self, status):
        self.status = status
        super().__init__(f"Telegram API error ({status})")


class Telegram:
    def __init__(self, token):
        if not re.fullmatch(r"[0-9]+:[A-Za-z0-9_-]+", token):
            raise ValueError("Invalid bot credential format")
        self._token = token

    def call(self, method, data=None, timeout=15):
        req = Request(
            "https://api.telegram.org/bot" + self._token + "/" + method,
            data=json.dumps(data or {}).encode(),
            headers={"Content-Type": "application/json"},
        )
        try:
            with urlopen(req, timeout=timeout) as response:
                body = json.load(response)
        except HTTPError as exc:
            raise ApiFailure(exc.code) from None
        except (URLError, OSError, ValueError):
            raise ApiFailure(0) from None
        if not body.get("ok"):
            raise ApiFailure(body.get("error_code", 0))
        return body["result"]


def run(api, db, owner_id):
    # No webhook deletion and no competing poller by design.
    # An empty webhook does not prove that no other poller exists.
    if api.call("getWebhookInfo").get("url"):
        log.error("Webhook exists; not starting polling")
        return
    while True:
        params = {"timeout": 25, "allowed_updates": ["message"]}
        next_offset = offset(db)
        if next_offset is not None:
            params["offset"] = next_offset
        try:
            updates = api.call("getUpdates", params, timeout=35)
        except ApiFailure as exc:
            if exc.status in (401, 403, 409):
                log.error("Polling stopped: API status %s", exc.status)
                return
            log.warning("Polling temporarily unavailable (%s)", exc.status)
            time.sleep(10)
            continue
        for update in sorted(updates, key=lambda u: u.get("update_id", -1)):
            reply = process_update(db, owner_id, update)
            if reply:
                try:
                    api.call("sendMessage", {"chat_id": reply[0], "text": reply[1]})
                except ApiFailure as exc:
                    # Do not retry an ambiguous send; task remains visible via /tasks.
                    log.warning("Reply delivery uncertain (%s)", exc.status)


def main():
    os.umask(0o077)
    logging.basicConfig(level=logging.INFO)
    credentials = Path(os.environ["CREDENTIALS_DIRECTORY"])
    state = Path(os.environ["STATE_DIRECTORY"])
    token = (credentials / "bot_token").read_text().strip()
    owner = int((credentials / "owner_id").read_text().strip())
    if owner <= 0:
        raise ValueError("Invalid owner credential")
    api = Telegram(token)
    db = open_db(state / "owner_queue.db")
    try:
        run(api, db, owner)
    except ApiFailure as exc:
        log.error("Startup failed: API status %s", exc.status)
        return 1
    finally:
        db.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
