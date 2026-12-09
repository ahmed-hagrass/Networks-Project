import re
import db

NAME = re.compile(r"[A-Za-z0-9_]{2,20}")
GROUP = re.compile(r"#[A-Za-z0-9_]{1,20}")
GENERAL = "#general"


class Session:
    """One connected client, whatever protocol it uses."""

    def __init__(self):
        self.user = None

    async def send(self, payload):
        raise NotImplementedError


sessions = set()


def logout(s):
    sessions.discard(s)


async def error(s, text):
    await s.send({"type": "error", "text": text})


async def deliver(chat, payload):
    """Send payload to every logged-in session allowed to read chat."""
    if chat == GENERAL:                       # public chat: everyone online
        targets = list(sessions)
    else:                                     # group / DM: members only
        members = set(db.members_of(chat))
        targets = [s for s in sessions if s.user in members]
    for s in targets:
        try:
            await s.send(payload)
        except Exception:
            pass  # dead socket: its own handler cleans up


async def register(s, msg):
    user = str(msg.get("user", "")).strip()
    password = str(msg.get("password", ""))
    if not NAME.fullmatch(user) or len(password) < 3:
        await error(s, "Username: 2-20 letters/digits/_ . Password: 3+ characters")
    elif db.register_user(user, password):
        await s.send({"type": "registered", "text": "Account created. Now log in."})
    else:
        await error(s, "Username already taken")


async def login(s, msg):
    user = str(msg.get("user", "")).strip()
    if not db.check_login(user, str(msg.get("password", ""))):
        await error(s, "Wrong username or password")
        return
    s.user = user
    await s.send({"type": "login_ok", "user": user, "chats": db.chats_of(user)})
    try:
        cursor = int(msg.get("last_seq", 0))
    except (TypeError, ValueError):
        cursor = 0
    # Offline sync: keep sending until nothing is left, THEN go live.
    # No await between the empty check and sessions.add -> no message can slip through.
    while True:
        batch = db.messages_after(cursor, user)
        if not batch:
            sessions.add(s)
            break
        for m in batch:
            await s.send({"type": "msg", **m})
            cursor = m["seq"]


async def join_group(s, msg):
    chat = str(msg.get("chat", "")).strip()
    if not GROUP.fullmatch(chat):
        await error(s, "Group names look like #name")
        return
    if not db.create_chat(chat, [s.user]):    # new group: creator is first member
        db.add_member(chat, s.user)           # group already exists: just join it
    await s.send({"type": "joined", "chat": chat, "text": f"Joined {chat}"})
    for m in db.chat_history(chat):
        await s.send({"type": "msg", **m})


async def handle_send(s, msg):
    chat = str(msg.get("chat", ""))
    cid = str(msg.get("cid", ""))
    text = str(msg.get("text", ""))
    if not cid or not text.strip():
        await error(s, "cid and text required")
        return
    if len(text) > 4000:
        await error(s, "Message too long")
        return
    if chat.startswith("dm:"):  # reply to a DM chat name like dm:alice|bob
        members = chat[3:].split("|")
        if len(members) == 2 and s.user in members:
            chat = "@" + (members[1] if members[0] == s.user else members[0])
    if chat.startswith("@"):  # direct message
        other = chat[1:]
        if other == s.user or not db.user_exists(other):
            await error(s, f"Cannot message {chat}")
            return
        key = db.dm_chat(s.user, other)
        db.create_chat(key, [s.user, other], kind="dm")   # no-op if it already exists
    elif GROUP.fullmatch(chat):  # group message
        key = chat
        if not db.is_member(key, s.user):
            await error(s, f"Join {chat} first")
            return
    else:
        await error(s, "chat must be @user or #group")
        return
    seq, ts, is_new = db.save_message(cid, key, s.user, text)
    await s.send({"type": "ack", "cid": cid, "seq": seq})
    if is_new:  # a resent duplicate is acked but never delivered twice
        await deliver(key, {"type": "msg", "seq": seq, "cid": cid, "chat": key,
                            "sender": s.user, "text": text, "ts": ts})

async def process(s, msg):
    if not isinstance(msg, dict):
        await error(s, "Invalid message")
        return
    kind = msg.get("type")
    if kind == "register":
        await register(s, msg)
    elif kind == "login":
        await login(s, msg)
    elif s.user is None:
        await error(s, "Login first")
    elif kind == "send":
        await handle_send(s, msg)
    elif kind == "join_group":
        await join_group(s, msg)
    else:
        await error(s, "Unknown type")
