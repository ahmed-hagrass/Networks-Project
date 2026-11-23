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