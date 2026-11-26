import asyncio
import core


class Fake(core.Session):
    def __init__(self, name):
        super().__init__()
        self.name = name

    async def send(self, payload):
        print(f"   -> {self.name} gets: {payload}")


async def main():
    alice, bob, carol = Fake("alice"), Fake("bob"), Fake("carol")

    print("\n1) register and log in alice, bob, carol:")
    for s, n in ((alice, "alice"), (bob, "bob"), (carol, "carol")):
        await core.process(s, {"type": "register", "user": n, "password": "pw1"})
        await core.process(s, {"type": "login", "user": n, "password": "pw1"})

    print("\n2) wrong password:")
    await core.process(Fake("x"), {"type": "login", "user": "alice", "password": "nope"})

    print("\n3) alice DMs bob (carol must get NOTHING):")
    await core.process(alice, {"type": "send", "chat": "@bob", "cid": "d1", "text": "secret"})

    print("\n4) alice and bob join #gym, alice posts (carol must get NOTHING):")
    await core.process(alice, {"type": "join_group", "chat": "#gym"})
    await core.process(bob, {"type": "join_group", "chat": "#gym"})
    await core.process(alice, {"type": "send", "chat": "#gym", "cid": "g1", "text": "workout"})

    print("\n5) carol tries to post in #gym without joining:")
    await core.process(carol, {"type": "send", "chat": "#gym", "cid": "g2", "text": "hi"})

    print("\n6) duplicate: alice resends the same cid d1 (acked, NOT delivered again):")
    await core.process(alice, {"type": "send", "chat": "@bob", "cid": "d1", "text": "secret"})


asyncio.run(main())