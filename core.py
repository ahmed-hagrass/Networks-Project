import db


class Session:
    """One connected client, whatever protocol it uses."""

    def __init__(self):
        self.user = None

    async def send(self, payload):
        raise NotImplementedError


sessions = set()


def logout(s):
    sessions.discard(s)


async def broadcast(payload):
    for s in list(sessions):
        try:
            await s.send(payload)
        except Exception:
            pass


async def login(s, msg):
    user = str(msg.get("user", "")).strip()
    if not user:
        await s.send({"type": "error", "text": "Username required"})
        return
    s.user = user
    await s.send({"type": "login_ok", "user": user})
    try:
        cursor = int(msg.get("last_seq", 0))
    except (TypeError, ValueError):
        cursor = 0
    while True:
        batch = db.messages_after(cursor)
        if not batch:
            sessions.add(s)
            break
        for m in batch:
            await s.send({"type": "msg", **m})
            cursor = m["seq"]


async def handle_send(s, msg):
    cid = str(msg.get("cid", ""))
    text = str(msg.get("text", "")).strip()
    if not cid or not text:
        await s.send({"type": "error", "text": "cid and text required"})
        return
    seq, ts, is_new = db.save_message(cid, "#general", s.user, text)
    await s.send({"type": "ack", "cid": cid, "seq": seq})
    if is_new:
        await broadcast({"type": "msg", "seq": seq, "cid": cid, "chat": "#general",
                         "sender": s.user, "text": text, "ts": ts})


async def process(s, msg):
    kind = msg.get("type")
    if kind == "login":
        await login(s, msg)
    elif s.user is None:
        await s.send({"type": "error", "text": "Login first"})
    elif kind == "send":
        await handle_send(s, msg)
    else:
        await s.send({"type": "error", "text": "Unknown type"})