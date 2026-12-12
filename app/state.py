import sqlite3

DB_PATH = "tasks.db"


def init_db():
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS tasks (
                chat_id INTEGER,
                message_id INTEGER,
                status TEXT NOT NULL,
                PRIMARY KEY (chat_id, message_id)
            )
        """)


def claim_task(chat_id, message_id):
    with sqlite3.connect(DB_PATH) as conn:
        cursor = conn.execute("""
            INSERT OR IGNORE INTO tasks
            (chat_id, message_id, status)
            VALUES (?, ?, 'received')
        """, (chat_id, message_id))

        return cursor.rowcount == 1


def update_status(chat_id, message_id, status):
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute("""
            UPDATE tasks
            SET status = ?
            WHERE chat_id = ? AND message_id = ?
        """, (status, chat_id, message_id))


def get_status(chat_id, message_id):
    with sqlite3.connect(DB_PATH) as conn:
        result = conn.execute("""
            SELECT status FROM tasks
            WHERE chat_id = ? AND message_id = ?
        """, (chat_id, message_id)).fetchone()

        return result[0] if result else None


init_db()