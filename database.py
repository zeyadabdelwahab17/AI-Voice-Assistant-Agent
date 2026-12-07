"""SQLite conversation log + memory. Local mode only (Streamlit Cloud disks are not persistent)."""
import sqlite3

DB_PATH = "conversations.db"
_conn = None


def _db():
    global _conn
    if _conn is None:
        _conn = sqlite3.connect(DB_PATH, check_same_thread=False)
        _conn.execute("""
        CREATE TABLE IF NOT EXISTS conversations (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            question TEXT NOT NULL,
            response TEXT,
            status TEXT NOT NULL,         -- 'success', 'error', 'timeout'
            response_time_ms INTEGER,
            timestamp DATETIME DEFAULT CURRENT_TIMESTAMP
        )""")
        _conn.commit()
    return _conn


def save_conversation(question, response, status, response_time_ms):
    try:
        conn = _db()
        conn.execute(
            "INSERT INTO conversations (question, response, status, response_time_ms) VALUES (?, ?, ?, ?)",
            (question, response, status, response_time_ms),
        )
        conn.commit()
        return True
    except sqlite3.Error:
        return False


def get_recent_conversation(limit=5):
    """Last `limit` successful (question, response) pairs, oldest first."""
    rows = _db().execute(
        "SELECT question, response FROM conversations WHERE status = 'success' ORDER BY id DESC LIMIT ?",
        (limit,),
    ).fetchall()
    rows.reverse()
    return rows
