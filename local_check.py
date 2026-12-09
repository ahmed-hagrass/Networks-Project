"""Automated checks for core.py (no server needed). Prints ALL PASSED at the end."""
import asyncio
import time

import core

RUN = str(int(time.time()) % 1000000)  # unique per run, so old rows in chat.db can't interfere
SESSIONS = []


class Fake(core.Session):
    def __init__(self, name):
        super().__init__()
        self.name = name
        self.got = []          # every payload the server sent to this fake client
        SESSIONS.append(self)

    async def send(self, payload):
        self.got.append(payload)


async def act(session, msg):
    """Clear all inboxes, then let `session` send `msg` to core."""
    for s in SESSIONS:
        s.got.clear()
    await core.process(session, msg)


def of_type(s, t):
    return [m for m in s.got if m.get("type") == t]


def texts(s):
    return [m["text"] for m in of_type(s, "msg")]


async def main():
    A, B, C, D = (f"{n}{RUN}" for n in ("alice", "bob", "carol", "dave"))
    alice, bob, carol, dave = Fake(A), Fake(B), Fake(C), Fake(D)

    # 1) register + login
    for s, n in ((alice, A), (bob, B), (carol, C)):
        await act(s, {"type": "register", "user": n, "password": "pw1"})
        assert of_type(s, "registered"), s.got
        await act(s, {"type": "login", "user": n, "password": "pw1"})
        assert of_type(s, "login_ok") and of_type(s, "login_ok")[0]["user"] == n, s.got
    await act(dave, {"type": "register", "user": D, "password": "pw1"})  # dave stays offline
    assert of_type(dave, "registered"), dave.got
    print("ok 1) register and login")

    # 2) wrong password
    x = Fake("x")
    await act(x, {"type": "login", "user": A, "password": "nope"})
    assert of_type(x, "error"), x.got
    print("ok 2) wrong password -> error")

    # 3) DM: only the two users get it
    await act(alice, {"type": "send", "chat": f"@{B}", "cid": f"{RUN}-d1", "text": "secret"})
    ack = of_type(alice, "ack")
    assert len(ack) == 1 and ack[0]["cid"] == f"{RUN}-d1", alice.got
    seq_d1 = ack[0]["seq"]
    assert texts(bob) == ["secret"], bob.got
    assert carol.got == [], carol.got
    dm_chat = of_type(bob, "msg")[0]["chat"]
    print("ok 3) DM reaches bob only; carol gets nothing")

    # 4) group: members receive, non-member does not
    for s in (alice, bob):
        await act(s, {"type": "join_group", "chat": "#gym"})
        assert not of_type(s, "error"), s.got
    await act(alice, {"type": "send", "chat": "#gym", "cid": f"{RUN}-g1", "text": "workout"})
    assert of_type(alice, "ack"), alice.got
    assert texts(bob) == ["workout"], bob.got
    assert carol.got == [], carol.got
    print("ok 4) group member receives, non-member gets nothing")

    # 5) non-member cannot post
    await act(carol, {"type": "send", "chat": "#gym", "cid": f"{RUN}-g2", "text": "hi"})
    err = of_type(carol, "error")
    assert err and err[0]["text"] == "Join #gym first", carol.got
    assert bob.got == [], bob.got
    print("ok 5) non-member cannot post in #gym")

    # 6) duplicate cid: acked with the same seq, not delivered twice
    await act(alice, {"type": "send", "chat": f"@{B}", "cid": f"{RUN}-d1", "text": "secret"})
    ack = of_type(alice, "ack")
    assert len(ack) == 1 and ack[0]["seq"] == seq_d1, alice.got
    assert bob.got == [], bob.got
    print("ok 6) duplicate is acked, not delivered again")

    # Task A: text arrives exactly as sent; blank text is rejected
    await act(alice, {"type": "send", "chat": f"@{B}", "cid": f"{RUN}-a1", "text": "  spaced  "})
    assert texts(bob) == ["  spaced  "], bob.got
    await act(alice, {"type": "send", "chat": f"@{B}", "cid": f"{RUN}-a2", "text": "   "})
    assert of_type(alice, "error") and bob.got == [], alice.got
    print("ok A) text kept exactly as sent; blank text rejected")

    # Task B: length limit
    await act(alice, {"type": "send", "chat": f"@{B}", "cid": f"{RUN}-b1", "text": "x" * 4001})
    err = of_type(alice, "error")
    assert err and err[0]["text"] == "Message too long", alice.got
    assert bob.got == [], "too-long message must not be delivered"
    await act(alice, {"type": "send", "chat": f"@{B}", "cid": f"{RUN}-b2", "text": "x" * 4000})
    assert of_type(alice, "ack") and texts(bob) == ["x" * 4000], alice.got
    print("ok B) 4001 chars rejected, 4000 accepted")

    # Task C: replying to the dm: chat name works for its two members only
    await act(bob, {"type": "send", "chat": dm_chat, "cid": f"{RUN}-c1", "text": "reply via dm name"})
    assert of_type(bob, "ack"), bob.got
    assert "reply via dm name" in texts(alice), alice.got
    await act(carol, {"type": "send", "chat": dm_chat, "cid": f"{RUN}-c2", "text": "intruder"})
    assert of_type(carol, "error"), carol.got
    assert alice.got == [] and bob.got == [], "outsider message must not be delivered"
    print("ok C) dm: reply works for members, rejected for outsiders")

    # Offline sync: dave is offline while alice sends 3 DMs, then logs in with last_seq
    seqs = []
    for i in (1, 2, 3):
        await act(alice, {"type": "send", "chat": f"@{D}", "cid": f"{RUN}-s{i}", "text": f"m{i}"})
        seqs.append(of_type(alice, "ack")[0]["seq"])
    await act(dave, {"type": "login", "user": D, "password": "pw1", "last_seq": seqs[0]})
    assert of_type(dave, "login_ok"), dave.got
    assert texts(dave) == ["m2", "m3"], dave.got
    got_seqs = [m["seq"] for m in of_type(dave, "msg")]
    assert got_seqs == sorted(got_seqs), got_seqs
    print("ok sync) offline user gets exactly the missed messages, in order")

    print("\nALL PASSED")


asyncio.run(main())