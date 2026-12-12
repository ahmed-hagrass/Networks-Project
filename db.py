"""db.py - everything the server stores, in one SQLite file (chat.db).

Tables:
  messages  every accepted message; seq is its global number, and
            UNIQUE(sender, cid) makes a re-sent message impossible to store twice
  users     accounts: a random salt and a PBKDF2 hash, never the password
  chats     #general (public), groups, and DMs (named dm:alice|bob)
  members   who is in which group or DM

Because history is on disk, it survives a server restart and is sent to
any device the user logs in on. One lock keeps the threads from writing
at the same time; WAL mode lets reads continue during a write.
"""
import hashlib
import hmac
import os
import sqlite3
import threading
import time

DB_PATH = os.environ.get("CHAT_DB", "chat.db")
DEFAULT_CHAT = "#general"

_lock = threading.Lock()
_conn = None


def _db():
    """Lazy singleton connection (WAL mode = safe, fast concurrent reads)."""
    global _conn
    if _conn is None:
        _conn = sqlite3.connect(DB_PATH, check_same_thread=False)
        _conn.row_factory = sqlite3.Row
        _conn.execute("PRAGMA journal_mode=WAL")
        _conn.execute("PRAGMA foreign_keys=ON")
        _init_schema(_conn)
    return _conn


def _init_schema(c):
    c.executescript("""
    CREATE TABLE IF NOT EXISTS messages (
        seq    INTEGER PRIMARY KEY AUTOINCREMENT,  -- global order number, never reused
        cid    TEXT NOT NULL,                      -- id the client chose (for dedupe)
        chat   TEXT NOT NULL,                      -- #general, #group or dm:a|b
        sender TEXT NOT NULL,
        text   TEXT NOT NULL,                      -- stored exactly as typed
        ts     REAL NOT NULL,                      -- server time, seconds
        UNIQUE (sender, cid)                       -- same message twice = stored once
    );
    CREATE INDEX IF NOT EXISTS idx_messages_chat ON messages(chat, seq);

    CREATE TABLE IF NOT EXISTS users (
        name    TEXT PRIMARY KEY,
        salt    BLOB NOT NULL,
        pw_hash BLOB NOT NULL,
        created REAL NOT NULL
    );

    CREATE TABLE IF NOT EXISTS chats (
        name TEXT PRIMARY KEY,
        kind TEXT NOT NULL CHECK (kind IN ('public', 'group', 'dm'))
    );

    CREATE TABLE IF NOT EXISTS members (
        chat TEXT NOT NULL REFERENCES chats(name),
        user TEXT NOT NULL,
        PRIMARY KEY (chat, user)
    );

    INSERT OR IGNORE INTO chats(name, kind) VALUES ('#general', 'public');
    """)
    c.commit()

# Messages
def save_message(cid, chat, sender, text):
    """Store a message. Returns (seq, ts, is_new).

    If (sender, cid) already exists, nothing is inserted and the original
    (seq, ts) is returned with is_new=False -> core acks but doesn't rebroadcast.
    """
    ts = time.time()
    with _lock:
        c = _db()
        cur = c.execute(
            "INSERT OR IGNORE INTO messages(cid, chat, sender, text, ts) "
            "VALUES (?, ?, ?, ?, ?)", (cid, chat, sender, text, ts))
        c.commit()
        if cur.rowcount == 1:
            return cur.lastrowid, ts, True
        row = c.execute("SELECT seq, ts FROM messages WHERE sender=? AND cid=?",
                        (sender, cid)).fetchone()
        return row["seq"], row["ts"], False


def messages_after(cursor, user=None, limit=500):
    """Messages with seq > cursor, oldest first, as a list of dicts.

    If `user` is given, only returns messages that user may see: public chats
    plus groups/DMs they're a member of. With user=None everything is returned
    (current core.py behaviour, since everything is #general).
    """
    with _lock:
        if user is None:
            rows = _db().execute(
                "SELECT seq, cid, chat, sender, text, ts FROM messages "
                "WHERE seq > ? ORDER BY seq LIMIT ?", (cursor, limit)).fetchall()
        else:
            rows = _db().execute(
                "SELECT m.seq, m.cid, m.chat, m.sender, m.text, m.ts "
                "FROM messages m JOIN chats c ON c.name = m.chat "
                "WHERE m.seq > ? AND (c.kind = 'public' OR EXISTS "
                "  (SELECT 1 FROM members b WHERE b.chat = m.chat AND b.user = ?)) "
                "ORDER BY m.seq LIMIT ?", (cursor, user, limit)).fetchall()
    return [dict(r) for r in rows]


def chat_history(chat, before_seq=None, limit=50):
    """Last `limit` messages of one chat (for paging old history), oldest first."""
    with _lock:
        if before_seq is None:
            rows = _db().execute(
                "SELECT seq, cid, chat, sender, text, ts FROM messages "
                "WHERE chat=? ORDER BY seq DESC LIMIT ?", (chat, limit)).fetchall()
        else:
            rows = _db().execute(
                "SELECT seq, cid, chat, sender, text, ts FROM messages "
                "WHERE chat=? AND seq < ? ORDER BY seq DESC LIMIT ?",
                (chat, before_seq, limit)).fetchall()
    return [dict(r) for r in reversed(rows)]


def max_seq():
    """Highest seq stored so far (0 for an empty database)."""
    with _lock:
        return _db().execute("SELECT COALESCE(MAX(seq), 0) FROM messages").fetchone()[0]


# Users (registration + login)
def _hash(password, salt):
    """PBKDF2-SHA256, 100k rounds: slow on purpose, so guessing is expensive."""
    return hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 100_000)


def register_user(name, password):
    """Create a user. Returns False if the name is taken."""
    salt = os.urandom(16)
    with _lock:
        c = _db()
        cur = c.execute(
            "INSERT OR IGNORE INTO users(name, salt, pw_hash, created) VALUES (?,?,?,?)",
            (name, salt, _hash(password, salt), time.time()))
        c.commit()
        return cur.rowcount == 1


def check_login(name, password):
    """True if the user exists and the password matches."""
    with _lock:
        row = _db().execute("SELECT salt, pw_hash FROM users WHERE name=?",
                            (name,)).fetchone()
    if row is None:
        return False
    return hmac.compare_digest(_hash(password, row["salt"]), row["pw_hash"])


def user_exists(name):
    """True if an account with this name exists (used before sending a DM)."""
    with _lock:
        return _db().execute("SELECT 1 FROM users WHERE name=?", (name,)).fetchone() is not None


def list_users():
    """All usernames, sorted."""
    with _lock:
        return [r["name"] for r in _db().execute("SELECT name FROM users ORDER BY name")]


# Group chats / DMs
def dm_chat(a, b):
    """Canonical DM chat name, same for (a,b) and (b,a)."""
    return "dm:" + "|".join(sorted([a, b]))


def create_chat(name, members, kind="group"):
    """Create a group (or dm) with initial members. False if the name exists."""
    with _lock:
        c = _db()
        cur = c.execute("INSERT OR IGNORE INTO chats(name, kind) VALUES (?, ?)", (name, kind))
        if cur.rowcount == 0:
            return False
        c.executemany("INSERT OR IGNORE INTO members(chat, user) VALUES (?, ?)",
                      [(name, u) for u in members])
        c.commit()
        return True


def add_member(chat, user):
    """Add a user to an existing group (does nothing if already a member)."""
    with _lock:
        c = _db()
        c.execute("INSERT OR IGNORE INTO members(chat, user) VALUES (?, ?)", (chat, user))
        c.commit()


def is_member(chat, user):
    """True if user may read/write this chat (public chats are open to all)."""
    with _lock:
        row = _db().execute(
            "SELECT 1 FROM chats c WHERE c.name=? AND (c.kind='public' OR EXISTS "
            "(SELECT 1 FROM members m WHERE m.chat=c.name AND m.user=?))",
            (chat, user)).fetchone()
    return row is not None


def chats_of(user):
    """Names of all chats this user can see."""
    with _lock:
        rows = _db().execute(
            "SELECT c.name FROM chats c WHERE c.kind='public' OR EXISTS "
            "(SELECT 1 FROM members m WHERE m.chat=c.name AND m.user=?) ORDER BY c.name",
            (user,)).fetchall()
    return [r["name"] for r in rows]


def members_of(chat):
    """Usernames in a group or DM (core.deliver sends only to these)."""
    with _lock:
        return [r["user"] for r in _db().execute(
            "SELECT user FROM members WHERE chat=?", (chat,))]

