import asyncio
import json
import os
from http.server import HTTPServer, BaseHTTPRequestHandler
from threading import Thread
from urllib.parse import urlsplit
from websockets.asyncio.server import serve

import db
import core
import metrics

clients = set()
usernames = {}
ws_sessions = {}


class WebSocketSession(core.Session):

    def __init__(self, ws):
        super().__init__()
        self.ws = ws

    async def send(self, payload):
        if payload.get("type") == "msg":
            payload = payload.copy()
            payload["ts"] = int(payload["ts"] * 1000)

        await send_json(self.ws, payload)


async def send_json(ws, data):
    raw = json.dumps(data)

    if data.get("type") == "error":
        metrics.error()

    await ws.send(raw)
    metrics.msg_out(len(raw), "ws")


async def handler(ws):
    username = None

    metrics.conn_opened("ws")

    session = WebSocketSession(ws)
    ws_sessions[ws] = session

    try:
        async for raw_data in ws:

            # Record every incoming WebSocket message.
            metrics.msg_in(len(raw_data), "ws")

            # Handle malformed JSON without closing the connection.
            try:
                data = json.loads(raw_data)
            except json.JSONDecodeError:
                await send_json(ws, {
                    "type": "error",
                    "text": "Invalid JSON"
                })
                continue

            if not isinstance(data, dict):
                await send_json(ws, {
                    "type": "error",
                    "text": "Message must be a JSON object"
                })
                continue

            msg_type = data.get("type")

            match msg_type:

                case "stats":
                    await send_json(ws, {
                        "type": "stats",
                        **metrics.snapshot(),
                        "users_online": sorted(set(usernames.values()))
                    })

                case "register":
                    await core.process(session, data)

                case "login":
                    user = data.get("user")
                    password = data.get("password")

                    if not user or not password or not db.check_login(user, password):
                        await send_json(ws, {
                            "type": "error",
                            "text": "Incorrect username or password"
                        })
                        continue

                    username = user
                    clients.add(ws)
                    usernames[ws] = username

                    await core.process(session, data)

                    print(f"{username} connected")
                    print(f"{len(clients)} online")

                case "join":
                    await core.process(session, {
                        "type": "join_group",
                        "chat": data.get("chat")
                    })

                case "send":
                    await core.process(session, data)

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

        metrics.conn_closed("ws")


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

    async with serve(handler, "0.0.0.0", 8765):
        print("Server running on port 8765")
        await asyncio.Future()


asyncio.run(main())