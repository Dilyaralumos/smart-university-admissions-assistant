"""Bounded, per-session chat history. No messages in Flask's signed cookie."""
import json
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path


class ConversationBusy(Exception):
    pass


class ChatState:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as conn:
            conn.execute("CREATE TABLE IF NOT EXISTS chats (id TEXT PRIMARY KEY, messages TEXT NOT NULL, updated REAL NOT NULL, busy_until REAL NOT NULL DEFAULT 0)")

    @contextmanager
    def connect(self):
        conn = sqlite3.connect(self.path, timeout=5)
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    def read(self, conversation_id):
        with self.connect() as conn:
            row = conn.execute("SELECT messages FROM chats WHERE id=? AND updated>?", (conversation_id, time.time() - 86400)).fetchone()
        return json.loads(row[0]) if row else []

    def acquire(self, conversation_id):
        now = time.time()
        with self.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute("DELETE FROM chats WHERE updated < ? AND busy_until < ?", (now - 86400, now))
            conn.execute("INSERT OR IGNORE INTO chats (id,messages,updated) VALUES (?, '[]', ?)", (conversation_id, now))
            row = conn.execute("SELECT messages,busy_until FROM chats WHERE id=?", (conversation_id,)).fetchone()
            if row[1] > now:
                raise ConversationBusy()
            conn.execute("UPDATE chats SET busy_until=? WHERE id=?", (now + 120, conversation_id))
        return json.loads(row[0])

    def release(self, conversation_id, messages=None):
        with self.connect() as conn:
            if messages is not None:
                conn.execute("UPDATE chats SET messages=?,updated=?,busy_until=0 WHERE id=?",
                             (json.dumps(messages[-12:], ensure_ascii=False), time.time(), conversation_id))
            else:
                conn.execute("UPDATE chats SET busy_until=0 WHERE id=?", (conversation_id,))
