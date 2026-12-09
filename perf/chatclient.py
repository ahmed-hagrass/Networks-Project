"""Minimal test client used by the performance tests (task 6.1).

Speaks the same JSON protocol as the web client (see client/PROTOCOL.md) over
either transport, so both protocols are measured with identical code:

  - "ws"  : WebSocket, one JSON object per WebSocket frame      (port 8765)
  - "tcp" : raw TCP,   one JSON object per line ("\n"-framed)   (port 9000)

Every received message is timestamped with time.perf_counter() the moment it
is read from the socket, so measurements don't include our own processing.
"""
import asyncio
import json
import os
import time

from websockets.asyncio.client import connect as ws_connect


def new_cid():
    """Unique client message id (same idea as the web client's cid)."""
    return os.urandom(8).hex()


class ChatClient:
    def __init__(self, proto, host, ws_port=8765, tcp_port=9000):
        if proto not in ("ws", "tcp"):
            raise ValueError("proto must be 'ws' or 'tcp'")
        self.proto, self.host = proto, host
        self.ws_port, self.tcp_port = ws_port, tcp_port
        self.inbox = asyncio.Queue()      # (recv_time, message dict)
        self.bytes_sent = 0
        self.bytes_received = 0
        self._ws = self._reader = self._writer = None
        self._task = None

    # ---------- connection ----------
    async def open(self):
        if self.proto == "ws":
            self._ws = await ws_connect(f"ws://{self.host}:{self.ws_port}", max_size=None)
        else:
            self._reader, self._writer = await asyncio.open_connection(self.host, self.tcp_port)
        self._task = asyncio.create_task(self._read_loop())

    async def close(self):
        if self._task:
            self._task.cancel()
        if self._ws:
            await self._ws.close()
        if self._writer:
            self._writer.close()

    async def _read_loop(self):
        try:
            if self.proto == "ws":
                async for raw in self._ws:
                    t = time.perf_counter()
                    self.bytes_received += len(raw)
                    await self.inbox.put((t, json.loads(raw)))
            else:
                while line := await self._reader.readline():
                    t = time.perf_counter()
                    self.bytes_received += len(line)
                    await self.inbox.put((t, json.loads(line)))
        except (asyncio.CancelledError, ConnectionError):
            pass

    async def send_json(self, obj):
        data = json.dumps(obj)
        if self.proto == "ws":
            await self._ws.send(data)
            self.bytes_sent += len(data)
        else:
            raw = data.encode() + b"\n"
            self._writer.write(raw)
            await self._writer.drain()
            self.bytes_sent += len(raw)

    async def wait_for(self, pred, timeout=5.0):
        """Return (time, msg) of the first incoming message where pred(msg) is true."""
        deadline = time.perf_counter() + timeout
        while True:
            left = deadline - time.perf_counter()
            if left <= 0:
                raise TimeoutError("no matching message from server")
            t, m = await asyncio.wait_for(self.inbox.get(), left)
            if pred(m):
                return t, m

    # ---------- protocol helpers ----------
    async def login(self, user, password="perf-test"):
        """Register (ignored if the server has no accounts or the name exists), then log in.
        last_seq is huge so the server doesn't replay old history into the test."""
        await self.send_json({"type": "register", "user": user, "password": password})
        await self.send_json({"type": "login", "user": user, "password": password, "last_seq": 10**12})
        # The register reply ("register_ok"/"registered" or "Username already taken")
        # comes first and is skipped. A login error is the last error before login_ok.
        while True:
            _, m = await self.wait_for(lambda m: m.get("type") in ("login_ok", "error"))
            if m["type"] == "login_ok":
                return
            if "taken" not in m.get("text", ""):
                raise RuntimeError(f"login as {user!r} failed: {m.get('text')}")

    async def join(self, chat):
        """Join a group; returns the chat to use (falls back to #general if the
        server doesn't support groups yet)."""
        if chat == "#general":
            return chat
        await self.send_json({"type": "join", "chat": chat})
        try:
            _, m = await self.wait_for(lambda m: m.get("type") in ("joined", "error"), timeout=2)
            return chat if m["type"] == "joined" else "#general"
        except TimeoutError:
            return "#general"

    async def send_text(self, chat, text, cid=None):
        cid = cid or new_cid()
        await self.send_json({"type": "send", "cid": cid, "chat": chat, "text": text})
        return cid
