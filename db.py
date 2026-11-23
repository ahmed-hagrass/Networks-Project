import sqlite3

def init_db(path="chat.db"):
    conn = sqlite3.connect(path, check_same_thread=False)
    conn.execute("""CREATE TABLE IF NOT EXISTS messages (
        id TEXT PRIMARY KEY,
        sender TEXT NOT NULL,
        recipient TEXT NOT NULL,
        text TEXT NOT NULL,
        ts REAL NOT NULL,
        delivered INTEGER DEFAULT 0)""")
    conn.commit()
    return conn
import time

def save_message(conn, msg_id, sender, recipient, text):
    """Store a message. Returns False if this ID already exists (duplicate)."""
    try:
        conn.execute(
            "INSERT INTO messages (id, sender, recipient, text, ts) VALUES (?, ?, ?, ?, ?)",
            (msg_id, sender, recipient, text, time.time()))
        conn.commit()
        return True
    except sqlite3.IntegrityError:
        return False

def get_undelivered(conn, user):
    """Messages waiting for this user, oldest first."""
    cur = conn.execute(
        "SELECT id, sender, text, ts FROM messages "
        "WHERE recipient = ? AND delivered = 0 ORDER BY ts", (user,))
    return cur.fetchall()

def mark_delivered(conn, msg_id):
    conn.execute("UPDATE messages SET delivered = 1 WHERE id = ?", (msg_id,))
    conn.commit()