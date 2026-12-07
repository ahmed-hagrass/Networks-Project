
import asyncio
import json
import os
import socket
from http.server import HTTPServer, BaseHTTPRequestHandler
from threading import Thread
from urllib.parse import urlsplit
from websockets.asyncio.server import serve

import core
import metrics

clients = set()
usernames = {}
ws_sessions = {}


def online_users():
    return sorted({
        session.user
        for session in core.sessions
        if session.user is not None
    })


async def send_json(ws, data, count_metrics=True):
    raw = json.dumps(data)

    if data.get("type") == "error":
        metrics.error()

    await ws.send(raw)

    if count_metrics:
        metrics.msg_out(len(raw), "ws")


class WebSocketSession(core.Session):

    def __init__(self, ws):
        super().__init__()
        self.ws = ws

    async def send(self, payload):
        if payload.get("type") == "msg":
            payload = payload.copy()
            payload["ts"] = int(payload["ts"] * 1000)

        await send_json(self.ws, payload)


async def handler(ws):
    username = None
    counted_connection = False

    session = WebSocketSession(ws)
    ws_sessions[ws] = session

    try:
        async for raw_data in ws:
            try:
                data = json.loads(raw_data)

            except json.JSONDecodeError:
                metrics.msg_in(len(raw_data), "ws")

                await send_json(ws, {
                    "type": "error",
                    "text": "Invalid JSON"
                })
                continue

            if not isinstance(data, dict):
                metrics.msg_in(len(raw_data), "ws")

                await send_json(ws, {
                    "type": "error",
                    "text": "Message must be a JSON object"
                })
                continue

            msg_type = data.get("type")

            if msg_type != "stats":
                metrics.msg_in(len(raw_data), "ws")

            match msg_type:

                case "stats":
                    await send_json(ws, {
                        "type": "stats",
                        **metrics.snapshot(),
                        "users_online": online_users()
                    }, count_metrics=False)

                case "join":
                    data = {
                        "type": "join_group",
                        "chat": data.get("chat")
                    }

                    was_logged_in = session.user is not None

                    await core.process(session, data)

                    if not was_logged_in and session.user is not None:
                        counted_connection = True
                        username = session.user
                        clients.add(ws)
                        usernames[ws] = username
                        metrics.conn_opened("ws")

                case "register" | "login" | "send" | "join_group":

                    was_logged_in = session.user is not None

                    await core.process(session, data)

                    if not was_logged_in and session.user is not None:
                        counted_connection = True
                        username = session.user
                        clients.add(ws)
                        usernames[ws] = username
                        metrics.conn_opened("ws")

                        print(f"{username} connected")
                        print(f"{len(clients)} online")

                case _:
                    await send_json(ws, {
                        "type": "error",
                        "text": "Unknown message type"
                    })

    except Exception as e:
        print(f"Connection error: {e}")

    finally:
        core.logout(session)
        ws_sessions.pop(ws, None)

        if username is not None and usernames.get(ws) == username:
            clients.discard(ws)
            usernames.pop(ws, None)

            print(f"{username} disconnected")
            print(f"{len(clients)} online")

        if counted_connection:
            metrics.conn_closed("ws")


class TCPSession(core.Session):

    def __init__(self, writer):
        super().__init__()
        self.writer = writer

    async def send(self, payload, count_metrics=True):

        if payload.get("type") == "msg":
            payload = payload.copy()
            payload["ts"] = int(payload["ts"] * 1000)

        if payload.get("type") == "error":
            metrics.error()

        raw = json.dumps(payload) + "\n"
        encoded = raw.encode("utf-8")

        self.writer.write(encoded)
        await self.writer.drain()

        if count_metrics:
            metrics.msg_out(len(encoded), "tcp")


async def tcp_handler(reader, writer):

    sock = writer.get_extra_info("socket")

    if sock is not None:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)

        for option, value in (
            ("TCP_KEEPIDLE", 5),
            ("TCP_KEEPINTVL", 2),
            ("TCP_KEEPCNT", 3)
        ):
            if hasattr(socket, option):
                try:
                    sock.setsockopt(
                        socket.IPPROTO_TCP,
                        getattr(socket, option),
                        value
                    )
                except OSError:
                    pass

    session = TCPSession(writer)
    counted_connection = False

    address = writer.get_extra_info("peername")
    print(f"TCP connection from {address}")

    try:
        while True:

            raw_data = await reader.readline()

            if not raw_data:
                break

            if not raw_data.strip():
                continue

            try:
                data = json.loads(raw_data)

            except (json.JSONDecodeError, UnicodeDecodeError):
                metrics.msg_in(len(raw_data), "tcp")

                await session.send({
                    "type": "error",
                    "text": "Invalid JSON"
                })
                continue

            if not isinstance(data, dict):
                metrics.msg_in(len(raw_data), "tcp")

                await session.send({
                    "type": "error",
                    "text": "Message must be a JSON object"
                })
                continue

            msg_type = data.get("type")

            if msg_type != "stats":
                metrics.msg_in(len(raw_data), "tcp")

            if msg_type == "stats":

                await session.send({
                    "type": "stats",
                    **metrics.snapshot(),
                    "users_online": online_users()
                }, count_metrics=False)

                continue

            if msg_type == "join":
                data = {
                    "type": "join_group",
                    "chat": data.get("chat")
                }

            was_logged_in = session.user is not None

            await core.process(session, data)

            if not was_logged_in and session.user is not None:
                counted_connection = True
                metrics.conn_opened("tcp")

                print(f"{session.user} connected through TCP")

    except Exception as e:
        print(f"TCP connection error: {e}")

    finally:
        core.logout(session)

        if counted_connection:
            metrics.conn_closed("tcp")

        writer.close()

        try:
            await writer.wait_closed()
        except Exception:
            pass

        print(f"TCP connection closed: {address}")


class HTMLHandler(BaseHTTPRequestHandler):

    def do_GET(self):
        request_path = urlsplit(self.path).path

        if request_path == "/" or request_path == "/index.html":
            filename = "index.html"

        elif request_path == "/stats" or request_path == "/stats.html":
            filename = "stats.html"

        else:
            self.send_error(404, "File not found")
            return

        path = os.path.join(
            os.path.dirname(os.path.abspath(__file__)),
            "client",
            filename
        )

        try:
            with open(path, "rb") as file:
                content = file.read()

        except FileNotFoundError:
            self.send_error(404, "HTML file not found")
            return

        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", len(content))
        self.end_headers()
        self.wfile.write(content)


def startHTTP():
    http = HTTPServer(("0.0.0.0", 8000), HTMLHandler)

    print("HTTP server running on port 8000")

    http.serve_forever()


async def main():

    Thread(target=startHTTP, daemon=True).start()

    tcp_server = await asyncio.start_server(
        tcp_handler,
        "0.0.0.0",
        9000
    )

    async with tcp_server:
        print("TCP server running on port 9000")

        async with serve(
            handler,
            "0.0.0.0",
            8765,
            ping_interval=5,
            ping_timeout=5,
            close_timeout=1
        ):
            print("WebSocket server running on port 8765")

            await asyncio.Future()


asyncio.run(main())
