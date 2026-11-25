import sqlite3
import threading
import time

# One shared connection for the whole server (created on first use).
_conn = None
# RLock because _get_conn() calls init_db() while already holding the lock.
_lock = threading.RLock()


def init_db(path="chat.db"):
    """Open the database file and create the messages table if needed.
    Tests can call init_db("other.db") to use a different file."""
    global _conn
    with _lock:
        if _conn is not None:
            _conn.close()
        _conn = sqlite3.connect(path, check_same_thread=False)

        # seq = global order number, clients use it to sync
        # cid = client's message id, UNIQUE blocks duplicates
        # chat = chat name, e.g. "#general"
        _conn.execute("""CREATE TABLE IF NOT EXISTS messages (
            seq INTEGER PRIMARY KEY AUTOINCREMENT,
            cid TEXT UNIQUE NOT NULL,
            chat TEXT NOT NULL,
            sender TEXT NOT NULL,
            text TEXT NOT NULL,
            ts REAL NOT NULL)""")
        _conn.commit()
        return _conn


def _get_conn():
    """Return the shared connection, creating it on first use."""
    with _lock:
        if _conn is None:
            init_db()
        return _conn


def save_message(cid, chat, sender, text):
    """Store a message. Returns (seq, ts, is_new).
    If the cid already exists it is a duplicate: nothing is inserted and
    the existing row's (seq, ts) is returned with is_new = False."""
    conn = _get_conn()
    with _lock:
        ts = time.time()
        try:
            cur = conn.execute(
                "INSERT INTO messages (cid, chat, sender, text, ts) "
                "VALUES (?, ?, ?, ?, ?)", (cid, chat, sender, text, ts))
            conn.commit()
            return (cur.lastrowid, ts, True)
        except sqlite3.IntegrityError:
            # cid already exists, so look up the original message
            row = conn.execute(
                "SELECT seq, ts FROM messages WHERE cid = ?", (cid,)).fetchone()
            if row is None:
                raise  # a different constraint failed (e.g. a NULL value)
            return (row[0], row[1], False)


def messages_after(after_seq, limit=100):
    """Return up to `limit` messages with seq > after_seq, oldest first,
    as a list of dicts. Empty list if nothing is newer."""
    conn = _get_conn()
    with _lock:
        rows = conn.execute(
            "SELECT seq, cid, chat, sender, text, ts FROM messages "
            "WHERE seq > ? ORDER BY seq LIMIT ?", (after_seq, limit)).fetchall()
    keys = ("seq", "cid", "chat", "sender", "text", "ts")
    return [dict(zip(keys, row)) for row in rows]