"""testclient.py - end-to-end checks against a running server.

Start the server first (python server.py), then run: python testclient.py
Each check prints PASS or FAIL, and the last line gives the total.
"""
import asyncio
import json
import sys
import time

from websockets.asyncio.client import connect

URL = sys.argv[1] if len(sys.argv) > 1 else "ws://localhost:8765"
RUN = str(int(time.time()))          # makes usernames and cids unique per run
PASSWORD = "pw12345"
CHAT = "#general"
results = []                          # (name, passed)


def check(name, passed, detail=""):
    """Record and print one PASS/FAIL line."""
    results.append((name, passed))
    print(("PASS  " if passed else "FAIL  ") + name + (f"  ({detail})" if detail and not passed else ""))


class Client:
    """One WebSocket connection. A background task stores every message
    the server sends, so tests can look at them in any order."""

    def __init__(self):
        self.ws = None
        self.inbox = []               # every message received, in order
        self._reader = None

    async def open(self):
        self.ws = await connect(URL)
        self._reader = asyncio.create_task(self._read())

    async def _read(self):
        try:
            async for raw in self.ws:
                try:
                    self.inbox.append(json.loads(raw))
                except json.JSONDecodeError:
                    pass
        except Exception:
            pass                      # connection closed

    async def send(self, payload):
        await self.ws.send(json.dumps(payload))

    async def wait_for(self, predicate, timeout=3.0, start=0):
        """Return the first message (from inbox[start:]) matching predicate,
        or None if none arrives within `timeout` seconds."""
        end = time.time() + timeout
        while time.time() < end:
            for m in self.inbox[start:]:
                if predicate(m):
                    return m
            await asyncio.sleep(0.02)
        return None

    async def quiet(self, seconds=0.7):
        """Wait until nothing new has arrived for `seconds`."""
        n = -1
        while n != len(self.inbox):
            n = len(self.inbox)
            await asyncio.sleep(seconds)

    def last_seq(self):
        seqs = [m["seq"] for m in self.inbox if m.get("type") == "msg" and "seq" in m]
        return max(seqs, default=0)

    async def close(self):
        if self.ws is not None:
            await self.ws.close()
        if self._reader is not None:
            self._reader.cancel()


async def register(user):
    """Register on a throwaway connection. Returns the first reply (or None)."""
    c = Client()
    await c.open()
    await c.send({"type": "register", "user": user, "password": PASSWORD})
    reply = await c.wait_for(lambda m: True, timeout=3)
    await c.close()
    return reply


async def login(user, password=PASSWORD, last_seq=0):
    """Open a connection and log in. Returns (client, first login reply)."""
    c = Client()
    await c.open()
    await c.send({"type": "login", "user": user, "password": password, "last_seq": last_seq})
    reply = await c.wait_for(lambda m: m.get("type") in ("login_ok", "error"), timeout=3)
    return c, reply


async def main():
    t1, t2 = f"t1_{RUN}", f"t2_{RUN}"

    # ---- 1. register and log in ------------------------------------
    r1, r2 = await register(t1), await register(t2)
    reg_ok = all(r is not None and r.get("type") != "error" for r in (r1, r2))
    c1, rep = await login(t1)
    good_login = rep is not None and rep.get("type") == "login_ok"
    bad, bad_rep = await login(t1, password="wrong_password")
    bad_login = bad_rep is not None and bad_rep.get("type") == "error"
    await bad.close()
    check("1. register and log in (wrong password gives error)",
          reg_ok and good_login and bad_login,
          f"register={r1}/{r2} login={rep} wrong_pw={bad_rep}")
    if not good_login:
        print("Cannot continue without a working login.")
        return

    # Ignore old history from earlier runs: remember where we are now.
    await c1.quiet()
    base = c1.last_seq()
    c2, rep2 = await login(t2, last_seq=base)
    await c2.quiet()

    # ---- 2. send and ack -------------------------------------------
    cid = f"c1_{RUN}"
    await c1.send({"type": "send", "cid": cid, "chat": CHAT, "text": "hello"})
    ack = await c1.wait_for(lambda m: m.get("type") == "ack" and m.get("cid") == cid)
    check("2. send gets an ack with the same cid and a seq",
          ack is not None and "seq" in ack, f"ack={ack}")

    # ---- 3. delivery to the second user ----------------------------
    got = await c2.wait_for(lambda m: m.get("type") == "msg" and m.get("text") == "hello"
                            and m.get("cid") == cid)
    check("3. second user receives the message", got is not None)

    # ---- 4. no duplicates ------------------------------------------
    before = len([m for m in c2.inbox if m.get("type") == "msg" and m.get("cid") == cid])
    await c1.send({"type": "send", "cid": cid, "chat": CHAT, "text": "hello"})
    ack2 = await c1.wait_for(lambda m: m.get("type") == "ack" and m.get("cid") == cid
                             and m is not ack, start=c1.inbox.index(ack) + 1 if ack in c1.inbox else 0)
    await asyncio.sleep(1.0)          # give a wrongly re-sent copy time to arrive
    after = len([m for m in c2.inbox if m.get("type") == "msg" and m.get("cid") == cid])
    check("4. duplicate cid: same seq acked, no second delivery",
          ack is not None and ack2 is not None and ack2.get("seq") == ack.get("seq")
          and after == before,
          f"ack={ack} ack2={ack2} copies before/after={before}/{after}")

    # ---- 5. offline sync -------------------------------------------
    seen = c2.last_seq()              # last seq t2 saw before going offline
    await c2.close()
    sent = []
    for i in range(1, 4):
        cid_i = f"off{i}_{RUN}"
        await c1.send({"type": "send", "cid": cid_i, "chat": CHAT, "text": f"offline {i}"})
        a = await c1.wait_for(lambda m, c=cid_i: m.get("type") == "ack" and m.get("cid") == c)
        sent.append(a)
    c2b, _ = await login(t2, last_seq=seen)
    await c2b.quiet()
    missed = [m for m in c2b.inbox if m.get("type") == "msg"]
    expected = [a["seq"] for a in sent if a]
    check("5. offline sync: exactly the 3 missed messages, in order",
          len(expected) == 3 and [m.get("seq") for m in missed] == expected
          and [m.get("text") for m in missed] == ["offline 1", "offline 2", "offline 3"],
          f"expected seqs {expected}, got {[(m.get('seq'), m.get('text')) for m in missed]}")

    # ---- 6. encapsulation: tricky text arrives exactly as sent -------
    tricky = 'مرحبا "quotes" {braces} [x] a|b back\\slash\nsecond line\ttab'
    cid6 = f"enc_{RUN}"
    await c1.send({"type": "send", "cid": cid6, "chat": CHAT, "text": tricky})
    got6 = await c2b.wait_for(lambda m: m.get("type") == "msg" and m.get("cid") == cid6)
    check("6. encapsulation: Arabic, quotes, braces, newline, tab arrive exactly",
          got6 is not None and got6.get("text") == tricky, f"got={got6}")

    # ---- 7. group: members receive, a non-member does not -----------
    t3 = f"t3_{RUN}"
    await register(t3)
    c3, _ = await login(t3, last_seq=c1.last_seq())
    await c3.quiet()
    group = f"#g{RUN}"
    for c in (c1, c2b):
        await c.send({"type": "join", "chat": group})
        await c.wait_for(lambda m: m.get("type") == "joined")
    cid7 = f"grp_{RUN}"
    await c1.send({"type": "send", "cid": cid7, "chat": group, "text": "group only"})
    got7 = await c2b.wait_for(lambda m: m.get("type") == "msg" and m.get("cid") == cid7)
    await asyncio.sleep(1.0)          # give a wrong copy time to reach t3
    leak7 = [m for m in c3.inbox if m.get("cid") == cid7]
    check("7. group: member receives, non-member does not",
          got7 is not None and not leak7, f"member got={got7} non-member got={leak7}")

    # ---- 8. DM: only the receiver gets it ---------------------------
    cid8 = f"dm_{RUN}"
    await c1.send({"type": "send", "cid": cid8, "chat": f"@{t2}", "text": "just for t2"})
    got8 = await c2b.wait_for(lambda m: m.get("type") == "msg" and m.get("cid") == cid8)
    await asyncio.sleep(1.0)
    leak8 = [m for m in c3.inbox if m.get("cid") == cid8]
    check("8. DM: receiver gets it, a third user does not",
          got8 is not None and str(got8.get("chat", "")).startswith("dm:") and not leak8,
          f"receiver got={got8} third user got={leak8}")

    for c in (c1, c2b, c3):
        await c.close()


try:
    asyncio.run(main())
except OSError as e:
    print(f"Could not connect to {URL}: {e}\nStart the server first.")
    sys.exit(2)

passed = sum(1 for _, ok in results if ok)
print(f"\n{passed}/{len(results)} checks passed")   # counts every check, so new ones are included
sys.exit(0 if passed == 5 else 1)