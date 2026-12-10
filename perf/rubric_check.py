"""Rubric check: replays the TA's steps from the V1 grading rubric against a
real server and prints PASS/FAIL for every technical and feature item.

It starts its own server (python server.py) on a throw-away database, so your
chat.db is never touched. Phones are simulated by clients that follow the same
rules as the web client (outbox + resend, last_seq on login, seq dedupe).

Airplane mode is simulated with a small TCP proxy between a client and the
server: "airplane on" keeps both sockets open but silently drops every byte
(exactly what a phone that loses Wi-Fi looks like to the server); "airplane
off" then resets the client's side, like a phone's OS does on a network change,
and the client reconnects by itself.

usage:  python perf/rubric_check.py          (from the repository root)
"""
import asyncio
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import time

from websockets.asyncio.client import connect as ws_connect

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HOST = "127.0.0.1"
WS_PORT, TCP_PORT = 8765, 9000
WS_PROXY, TCP_PROXY = 18765, 19000
RUN = str(int(time.time()) % 100000)
DB = os.path.join(tempfile.gettempdir(), f"rubric_check_{RUN}.db")

results = []


def check(item, ok, detail=""):
    results.append((item, ok))
    print(f"  {'PASS' if ok else 'FAIL'}  {item}" + (f"  ({detail})" if detail else ""))


def uname(tag):
    return f"{tag}{RUN}"


# --------------------------------------------------------------------------
# Server process
# --------------------------------------------------------------------------
class Server:
    def __init__(self):
        self.proc = None

    async def start(self):
        env = dict(os.environ, CHAT_DB=DB, PYTHONUNBUFFERED="1")
        self.proc = subprocess.Popen([sys.executable, "server.py"], cwd=ROOT, env=env,
                                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(50):                      # wait until the WebSocket port answers
            try:
                ws = await ws_connect(f"ws://{HOST}:{WS_PORT}")
                await ws.close()
                return
            except OSError:
                await asyncio.sleep(0.1)
        raise RuntimeError("server did not start")

    def stop(self):
        if self.proc:
            self.proc.kill()
            self.proc.wait()
            self.proc = None


async def stats():
    ws = await ws_connect(f"ws://{HOST}:{WS_PORT}")
    await ws.send(json.dumps({"type": "stats"}))
    s = json.loads(await ws.recv())
    await ws.close()
    return s


# --------------------------------------------------------------------------
# Airplane-mode proxy
# --------------------------------------------------------------------------
class Proxy:
    def __init__(self, listen_port, target_port):
        self.listen_port, self.target_port = listen_port, target_port
        self.blackhole = False
        self.pairs = []          # (client_writer, server_writer)

    async def start(self):
        self.server = await asyncio.start_server(self._handle, HOST, self.listen_port)

    async def _pipe(self, reader, writer):
        try:
            while data := await reader.read(65536):
                if not self.blackhole:
                    writer.write(data)
                    await writer.drain()
        except Exception:
            pass
        finally:
            writer.close()

    async def _handle(self, c_reader, c_writer):
        s_reader, s_writer = await asyncio.open_connection(HOST, self.target_port)
        self.pairs.append((c_writer, s_writer))
        await asyncio.gather(self._pipe(c_reader, s_writer), self._pipe(s_reader, c_writer))

    def airplane_on(self):
        self.blackhole = True

    def airplane_off(self):
        """Network back: the phone's OS resets its old sockets; the server side
        stays half-open (the server must notice by itself)."""
        self.blackhole = False
        for c_writer, _ in self.pairs:
            c_writer.transport.abort()
        self.pairs.clear()

    async def close(self):
        self.server.close()


# --------------------------------------------------------------------------
# Simulated phone: same reliability rules as client/index.html
# --------------------------------------------------------------------------
class Phone:
    def __init__(self, name, proto="ws", port=None, password="pw_test1"):
        self.name, self.proto, self.password = name, proto, password
        self.port = port or (WS_PORT if proto == "ws" else TCP_PORT)
        self.last_seq = 0
        self.seen = set()
        self.msgs = []           # every msg shown, in arrival order
        self.outbox = {}         # cid -> send payload, until acked
        self.errors = []
        self.online = asyncio.Event()
        self.want = False
        self._task = None
        self._conn = None

    # transport helpers
    async def _open(self):
        if self.proto == "ws":
            ws = await ws_connect(f"ws://{HOST}:{self.port}", max_size=None)
            return ("ws", ws)
        r, w = await asyncio.open_connection(HOST, self.port)
        return ("tcp", (r, w))

    async def _send(self, obj):
        kind, c = self._conn
        raw = json.dumps(obj)
        if kind == "ws":
            await c.send(raw)
        else:
            c[1].write((raw + "\n").encode())
            await c[1].drain()

    async def _recv(self):
        kind, c = self._conn
        if kind == "ws":
            return json.loads(await c.recv())
        line = await c[0].readline()
        if not line:
            raise ConnectionError("closed")
        return json.loads(line)

    async def register(self):
        self._conn = await self._open()
        await self._send({"type": "register", "user": self.name, "password": self.password})
        r = await self._recv()
        await self._close_conn()
        return r

    async def _close_conn(self):
        if not self._conn:
            return
        kind, c = self._conn
        try:
            if kind == "ws":
                await c.close()
            else:
                c[1].close()
        except Exception:
            pass
        self._conn = None

    def start(self):
        self.want = True
        self._task = asyncio.create_task(self._run())

    async def _run(self):
        delay = 0.2
        while self.want:
            try:
                self._conn = await self._open()
                await self._send({"type": "login", "user": self.name,
                                  "password": self.password, "last_seq": self.last_seq})
                while True:
                    m = await self._recv()
                    t = m.get("type")
                    if t == "login_ok":
                        self.online.set()
                        delay = 0.2
                        for p in list(self.outbox.values()):
                            await self._send(p)
                    elif t == "msg":
                        if m["seq"] not in self.seen:
                            self.seen.add(m["seq"])
                            self.msgs.append(m)
                            self.last_seq = max(self.last_seq, m["seq"])
                        self.outbox.pop(m.get("cid"), None) if m.get("sender") == self.name else None
                    elif t == "ack":
                        self.outbox.pop(m.get("cid"), None)
                    elif t == "error":
                        self.errors.append(m.get("text"))
            except Exception:
                pass
            self.online.clear()
            self._conn = None
            if self.want:
                await asyncio.sleep(delay)
                delay = min(delay * 2, 2)

    async def send(self, chat, text, cid=None):
        cid = cid or os.urandom(6).hex()
        p = {"type": "send", "cid": cid, "chat": chat, "text": text}
        self.outbox[cid] = p
        if self.online.is_set():
            try:
                await self._send(p)
            except Exception:
                pass
        return cid

    async def raw(self, obj):
        await self._send(obj)

    async def stop(self, abrupt=False):
        self.want = False
        if abrupt and self._conn:
            kind, c = self._conn
            (c.transport if kind == "ws" else c[1].transport).abort()
        else:
            await self._close_conn()
        if self._task:
            self._task.cancel()

    def texts(self, chat=None, prefix=""):
        return [m["text"] for m in self.msgs
                if (chat is None or m["chat"] == chat) and m["text"].startswith(prefix)]


async def until(cond, timeout=3.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if cond():
            return True
        await asyncio.sleep(0.02)
    return cond()


def dm(a, b):
    return "dm:" + "|".join(sorted([a, b]))


# --------------------------------------------------------------------------
# The rubric, in order
# --------------------------------------------------------------------------
async def main():
    server = Server()
    await server.start()
    wsp, tcpp = Proxy(WS_PROXY, WS_PORT), Proxy(TCP_PROXY, TCP_PORT)
    await wsp.start()
    await tcpp.start()

    names = {k: uname(k) for k in "abcde"}
    A = Phone(names["a"]); B = Phone(names["b"], port=WS_PROXY)
    C = Phone(names["c"]); D = Phone(names["d"])
    T = Phone(uname("t"), proto="tcp")                  # TCP terminal client
    phones = [A, B, C, D, T]
    for p in phones:
        await p.register()
    base = (await stats())["active_connections"]
    for p in phones:
        p.start()
    await until(lambda: all(p.online.is_set() for p in phones))

    print("\n[1] All clients successfully connect (1 pt)")
    s = await stats()
    check("all 5 clients appear in the active-connection count",
          s["active_connections"] - base == 5, f"active={s['active_connections']}, by protocol {s['active_by_protocol']}")
    await D.stop()
    await until(lambda: False, 0.5)
    after_close = (await stats())["active_connections"] - base
    D.start()
    await until(lambda: D.online.is_set())
    after_rejoin = (await stats())["active_connections"] - base
    check("one phone closes the app and joins again", after_close == 4 and after_rejoin == 5,
          f"count {after_close} after close, {after_rejoin} after rejoin")

    print("\n[2] Instant sync after offline (1 pt)")
    wsp.airplane_on()
    await asyncio.sleep(0.3)
    for i in range(1, 4):
        await A.send("@" + B.name, f"sync{i}")
    await until(lambda: False, 0.5)
    wsp.airplane_off()
    t0 = time.monotonic()
    got = await until(lambda: B.texts(prefix="sync") == ["sync1", "sync2", "sync3"], 8)
    check("missed messages appear on B by themselves", got,
          f"{time.monotonic()-t0:.2f}s after network back, B has {B.texts(prefix='sync')}")

    print("\n[3] Live server metrics (1 pt)")
    s1 = await stats()
    keys = [k for k in ("active_connections", "rate", "messages_in", "bytes_in", "uptime_s") if k in s1]
    extra = Phone(uname("e"))
    await extra.register()
    extra.start()
    await until(lambda: extra.online.is_set())
    s2 = await stats()
    for i in range(5):
        await extra.send("#general", f"burst{i}")
    await until(lambda: False, 0.5)
    s3 = await stats()
    await extra.stop()
    await until(lambda: False, 0.5)
    s4 = await stats()
    check("at least 2 metrics", len(keys) >= 2, ", ".join(keys))
    check("connection count reacts to a connect and a close",
          s2["active_connections"] == s1["active_connections"] + 1 and s4["active_connections"] == s1["active_connections"],
          f"{s1['active_connections']} -> {s2['active_connections']} -> {s4['active_connections']}")
    check("msgs/s and bytes/s react to a quick burst",
          s3["rate"]["msgs_in_per_s"] > s2["rate"]["msgs_in_per_s"] and s3["rate"]["bytes_in_per_s"] > s2["rate"]["bytes_in_per_s"],
          f"msgs_in/s {s2['rate']['msgs_in_per_s']} -> {s3['rate']['msgs_in_per_s']}")

    print("\n[4] Correct message encapsulation (1 pt)")
    tricky = 'مرحبا "quoted" \'single\' {braces} [x] a|b back\\slash literal \\n \\t <b>tag</b> 😀\nsecond line\n\tthird, tabbed'
    await A.send("#general", tricky)
    ok1 = await until(lambda: tricky in T.texts("#general"))
    await T.send("#general", tricky.replace("second", "2nd"))
    ok2 = await until(lambda: tricky.replace("second", "2nd") in A.texts("#general"))
    check("TA's special-character message arrives exactly as typed, WebSocket -> TCP", ok1)
    check("... and TCP -> WebSocket", ok2)
    for i in range(10):
        await A.send("#general", f"rapid{i}")
    ok = await until(lambda: C.texts("#general", "rapid") == [f"rapid{i}" for i in range(10)])
    check("10 quick sends arrive separately (none merged or split), in order", ok,
          f"C got {len(C.texts('#general', 'rapid'))}")

    print("\n[5] No message loss (1 pt)   [6] No message duplication (1 pt)")
    for i in range(1, 21):
        await A.send("#general", f"numA-{i}")
        await asyncio.sleep(0.02)
    await until(lambda: len(B.texts("#general", "numA-")) >= 20 and len(T.texts("#general", "numA-")) >= 20)
    wantA = [f"numA-{i}" for i in range(1, 21)]
    scenA_loss = all(set(wantA) <= set(p.texts("#general", "numA-")) for p in (B, C, D, T))
    scenA_dup = all(len(p.texts("#general", "numA-")) == len(set(p.texts("#general", "numA-"))) for p in (B, C, D, T))
    wsp.airplane_on()
    await asyncio.sleep(0.3)
    for i in range(1, 11):
        await A.send("@" + B.name, f"numB-{i}")
    await B.send("@" + A.name, "sent-while-offline")
    await until(lambda: False, 1.0)
    wsp.airplane_off()
    await until(lambda: len(B.texts(prefix="numB-")) >= 10 and "sent-while-offline" in A.texts(), 8)
    await until(lambda: False, 1.0)
    wantB = [f"numB-{i}" for i in range(1, 11)]
    scenB_loss = B.texts(prefix="numB-") == wantB and "sent-while-offline" in A.texts()
    scenB_dup = len(B.texts(prefix="numB-")) == 10 and A.texts().count("sent-while-offline") == 1
    check("loss, scenario A: all online, numbered 1..20, no gaps on any phone", scenA_loss)
    check("loss, scenario B: recipient offline, numbered 1..10, no gaps", scenB_loss, f"B has {B.texts(prefix='numB-')}")
    check("duplication, scenario A: no repeated number", scenA_dup)
    check("duplication, scenario B: no repeated number (outbox resend included)", scenB_dup)
    cid = await A.send("#general", "dup-test")
    await until(lambda: "dup-test" in C.texts())
    await A.raw({"type": "send", "cid": cid, "chat": "#general", "text": "dup-test"})
    await until(lambda: False, 0.5)
    check("re-sending the same cid stores and delivers it once", C.texts().count("dup-test") == 1)

    print("\n[7] Simultaneous multiple client connections (1 pt)")
    t0 = time.perf_counter()
    await B.send("@" + C.name, "B-to-C while A is silent")
    ok = await until(lambda: "B-to-C while A is silent" in C.texts(), 1.0)
    check("A silent: B -> C still arrives within 1 s", ok, f"{(time.perf_counter()-t0)*1000:.0f} ms")
    newdev = Phone(A.name)                               # A logs in on a laptop browser
    t0 = time.perf_counter()
    newdev.start()
    await B.send("@" + C.name, "during-join")
    joined = await until(lambda: newdev.online.is_set(), 2)
    join_ms = (time.perf_counter() - t0) * 1000
    ok = await until(lambda: "during-join" in C.texts(), 1.0)
    check("a new device joins right away while B and C keep chatting", joined and ok, f"joined in {join_ms:.0f} ms")
    full = await until(lambda: set(wantA) <= set(newdev.texts("#general")), 3)
    check("... and the new device gets the full history", full, f"{len(newdev.msgs)} messages replayed")
    await asyncio.gather(B.send("#general", "same-moment-B"), C.send("#general", "same-moment-C"))
    ok = await until(lambda: {"same-moment-B", "same-moment-C"} <= set(D.texts("#general")), 1.0)
    check("two phones send at the same moment: both arrive", ok)
    await newdev.stop()

    print("\n[8] Bi-directional exchange between all clients (1 pt)")
    ring = [A, B, C, D, T]
    t0 = time.perf_counter()
    for i, p in enumerate(ring):
        await p.send("@" + ring[(i + 1) % len(ring)].name, f"ring-{i}")
    ok_all = await until(lambda: all(f"ring-{i}" in ring[(i + 1) % len(ring)].texts() for i in range(len(ring))), 1.0)
    leaks = [(p.name, m) for p in ring for m in p.texts(prefix="ring-")
             if not (m == f"ring-{ring.index(p) - 1 if ring.index(p) else len(ring) - 1}"
                     or m == f"ring-{ring.index(p)}")]
    check("circle A->B->C->D->T->A: everyone sends once and receives once within 1 s", ok_all,
          f"{(time.perf_counter()-t0)*1000:.0f} ms")
    check("each message appears only on the phone it was sent to", not leaks, str(leaks[:3]))
    for i, (x, y) in enumerate([(A, B), (B, A), (A, B)]):
        await x.send("@" + y.name, f"convo-{i}")
    got_by = lambda p, other: [m["text"] for m in p.msgs if m["sender"] == other.name and m["text"].startswith("convo-")]
    ok = await until(lambda: got_by(B, A) == ["convo-0", "convo-2"] and got_by(A, B) == ["convo-1"], 1.0)
    check("back-and-forth A<->B works both ways", ok)
    check("... and none of it appears on C", not C.texts(prefix="convo-"))

    print("\n[10] Two application-layer protocols (3 pts)")
    t1, t2 = Phone(uname("tx"), "tcp"), Phone(uname("ty"), "tcp")
    for p in (t1, t2):
        await p.register(); p.start()
    await until(lambda: t1.online.is_set() and t2.online.is_set())
    await t1.send("@" + t2.name, "tcp-only hello")
    await t2.send("@" + t1.name, "tcp-only reply")
    ok = await until(lambda: "tcp-only hello" in t2.texts() and "tcp-only reply" in t1.texts())
    check("TCP alone runs the whole chat (send + receive both ways)", ok)
    tp = Phone(uname("tz"), "tcp", port=TCP_PROXY)
    await tp.register(); tp.start()
    await until(lambda: tp.online.is_set())
    tcpp.airplane_on()
    await asyncio.sleep(0.3)
    await t1.send("@" + tp.name, "tcp-while-away")
    await until(lambda: False, 0.5)
    tcpp.airplane_off()
    ok = await until(lambda: "tcp-while-away" in tp.texts(), 8)
    check("TCP client: short airplane-mode reconnect, missed message arrives", ok)
    check("WebSocket client: short airplane-mode reconnect (see [2] and [5B])", scenB_loss)

    print("\n[11] Graceful handling of a closed socket (1 pt)")
    before = (await stats())["active_connections"]
    await C.stop(abrupt=True)                           # tab killed: no close frame
    await A.send("@" + B.name, "still-working")
    ok = await until(lambda: "still-working" in B.texts(), 1.0)
    await until(lambda: False, 0.5)
    after = (await stats())["active_connections"]
    check("a hard-killed client: server keeps running, others keep chatting", ok and server.proc.poll() is None)
    check("count drops by 1 at once on a closed tab", after == before - 1, f"{before} -> {after}")
    solo = Proxy(WS_PROXY + 1, WS_PORT)                 # its own "Wi-Fi", so only this phone goes offline
    await solo.start()
    gone = Phone(uname("g"), port=WS_PROXY + 1)
    await gone.register(); gone.start()
    await until(lambda: gone.online.is_set())
    before = (await stats())["active_connections"]
    solo.airplane_on()
    gone.want = False                                  # keep it from reconnecting
    t0 = time.monotonic()
    dropped = False
    while time.monotonic() - t0 < 15:
        if (await stats())["active_connections"] == before - 1:
            dropped = True
            break
        await asyncio.sleep(0.5)
    took = time.monotonic() - t0
    solo.airplane_off()
    await solo.close()
    check("airplane mode: count drops by 1 within about 10 s", dropped and took <= 11, f"{took:.1f} s")

    print("\n[Feature 4.1] Registration and persistent storage (3 pts)")
    newu = Phone(uname("n"))
    r = await newu.register()
    bad = Phone(newu.name, password="wrong_pw")
    bad.start()
    await until(lambda: bad.errors, 2)
    await bad.stop()
    newu.start()
    ok_login = await until(lambda: newu.online.is_set())
    row = sqlite3.connect(DB).execute("SELECT salt, pw_hash FROM users WHERE name=?", (newu.name,)).fetchone()
    plain = row is None or newu.password.encode() in bytes(row[1]) or newu.password.encode() in bytes(row[0])
    check("1. register + log in; wrong password rejected; no plain-text password",
          r.get("type") == "registered" and ok_login and "Wrong username or password" in bad.errors and not plain,
          f"stored hash is {len(bytes(row[1]))} bytes + {len(bytes(row[0]))}-byte salt")
    second = Phone(A.name)
    second.start()
    ok = await until(lambda: set(wantA) <= set(second.texts("#general")) and "ring-4" in second.texts(), 3)
    check("2. second device gets the full history (public + DMs)", ok, f"{len(second.msgs)} messages")
    await second.stop()
    for p in phones + [newu, t1, t2, tp]:
        p.want = True if p is not C else False
    server.stop()
    await asyncio.sleep(0.5)
    await A.send("#general", "sent-while-server-down")
    await server.start()
    ok = await until(lambda: A.online.is_set() and B.online.is_set(), 8)
    ok_hist = await until(lambda: "sent-while-server-down" in B.texts(), 5)
    fresh = Phone(D.name)
    fresh.start()
    ok_all = await until(lambda: set(wantA) <= set(fresh.texts("#general")) and "sent-while-server-down" in fresh.texts(), 4)
    check("3. restart the server: clients reconnect, no accepted message lost", ok and ok_hist and ok_all)
    await fresh.stop()

    print("\n[Feature 4.2] Group chat (3 pts)")
    g = "#study" + RUN
    for p in (A, B, D):
        await p.raw({"type": "join", "chat": g})
    await until(lambda: False, 0.5)
    await A.send(g, "group-1")
    ok = await until(lambda: all("group-1" in p.texts(g) for p in (A, B, D)))
    check("1. group with 3 members: every member gets the message", ok)
    check("   ... and a non-member sees nothing", "group-1" not in T.texts())
    wsp.airplane_on()
    await asyncio.sleep(0.3)
    for i in range(1, 4):
        await D.send(g, f"group-missed-{i}")
    await until(lambda: False, 0.5)
    wsp.airplane_off()
    ok = await until(lambda: B.texts(g, "group-missed-") == [f"group-missed-{i}" for i in range(1, 4)], 8)
    await until(lambda: False, 0.8)
    check("2. offline member gets all missed group messages, each exactly once", ok and len(B.texts(g, "group-missed-")) == 3)
    leak = [m for p in (A, B, D) for m in p.msgs if m["chat"].startswith("dm:") and m["text"].startswith("group-")]
    check("3. group messages never appear in one-to-one chats", not leak)

    for p in phones + [newu, t1, t2, tp, gone]:
        await p.stop()
    await wsp.close(); await tcpp.close()
    server.stop()

    passed = sum(ok for _, ok in results)
    print(f"\n{passed}/{len(results)} checks passed")
    for f in (DB, DB + "-wal", DB + "-shm"):
        try:
            os.remove(f)
        except OSError:
            pass
    return passed == len(results)


if __name__ == "__main__":
    sys.exit(0 if asyncio.run(main()) else 1)
