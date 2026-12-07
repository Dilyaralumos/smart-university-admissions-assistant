"""Show chat persistence and expiry locally, without OpenAI or production writes.

python -m scripts.demo_chat_storage           # isolated example with simulated time
python -m scripts.demo_chat_storage --inspect # read-only summary of the real SQLite
"""
import argparse
import json
import sqlite3
import time
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from zoneinfo import ZoneInfo

from services.chat_state import ChatState


def inspect():
    path = Path(__file__).resolve().parents[1] / "instance" / "chat.sqlite3"
    if not path.exists():
        print("История ещё не создана:", path)
        return
    with sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True) as conn:
        print("Реальная база (только чтение):", path)
        print("Поля chats:", ", ".join(row[1] for row in conn.execute("PRAGMA table_info(chats)")))
        rows = conn.execute("SELECT messages, updated FROM chats ORDER BY updated DESC").fetchall()
    now = time.time()
    print("Записей диалогов:", len(rows))
    for index, (messages, updated) in enumerate(rows, 1):
        stamp = datetime.fromtimestamp(updated, ZoneInfo("Asia/Almaty")).strftime("%d.%m.%Y %H:%M")
        status = "в пределах 24 часов" if updated > now - 86400 else "просрочен; ожидает очистки"
        print(f"  Диалог {index}: {len(json.loads(messages))} сообщений; {stamp}; {status}")
    print("Тексты сообщений и идентификаторы сессий не выводятся. Поля user_id здесь нет.")


def demo():
    print("ДЕМОНСТРАЦИЯ: временная SQLite, вымышленные сообщения, моделируемое время.")
    print("Рабочая история не меняется. OpenAI не вызывается.\n")
    with TemporaryDirectory(prefix="sdu-chat-demo-") as directory:
        store = ChatState(Path(directory) / "demo.sqlite3")
        start = time.time()
        pair = [
            {"role": "user", "content": "Демонстрационный вопрос о поступлении"},
            {"role": "assistant", "content": "Демонстрационный ответ"},
        ]
        with patch("services.chat_state.time.time", return_value=start) as clock:
            store.acquire("demo-browser")
            store.release("demo-browser", pair)
            with store.connect() as conn:
                row = conn.execute("SELECT messages FROM chats WHERE id=?", ("demo-browser",)).fetchone()
            print("1. Вопрос и ответ действительно записаны в SQL-таблицу chats:")
            print(json.dumps(json.loads(row[0]), ensure_ascii=False, indent=2))
            print("   Чужая сессия получает:", store.read("another-browser"))

            clock.return_value = start + 23 * 3600
            history = store.acquire("demo-browser")
            store.release("demo-browser", history + pair)
            print("\n2. Через 23 часа сохранён ещё один ответ. Отсчёт 24 часов начинается снова.")

            clock.return_value = start + 25 * 3600
            print("3. Через 25 часов от начала в истории:", len(store.read("demo-browser")), "сообщения.")
            print("   После последнего ответа прошло только 2 часа, поэтому история доступна.")

            clock.return_value = start + 47 * 3600 + 1
            print("4. Прошло больше 24 часов после последнего ответа. Чтение возвращает:", store.read("demo-browser"))
            with store.connect() as conn:
                count = conn.execute("SELECT COUNT(*) FROM chats WHERE id='demo-browser'").fetchone()[0]
            print("   До нового запроса запись физически ещё находится в таблице:", count)

            store.acquire("another-browser")
            store.release("another-browser")
            with store.connect() as conn:
                count = conn.execute("SELECT COUNT(*) FROM chats WHERE id='demo-browser'").fetchone()[0]
            print("5. Новый запрос запустил очистку. Старых записей в таблице:", count)
    print("\nВременная демонстрационная база удалена.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inspect", action="store_true", help="Показать только метаданные рабочей базы, без изменений")
    args = parser.parse_args()
    inspect() if args.inspect else demo()
