
import asyncio
import json
import os
from http.server import HTTPServer, BaseHTTPRequestHandler
from threading import Thread
from websockets.asyncio.server import serve

import db
import core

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
    await ws.send(json.dumps(data))


async def handler(ws):
    username = None

    session = WebSocketSession(ws)
    ws_sessions[ws] = session

    try:
        async for raw_data in ws:
            data = json.loads(raw_data)
            msg_type = data.get("type")

            match msg_type:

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

                    for old_ws, old_user in list(usernames.items()):
                        if old_user == user:
                            old_session = ws_sessions.get(old_ws)

                            if old_session:
                                core.logout(old_session)

                            clients.discard(old_ws)
                            usernames.pop(old_ws, None)
                            ws_sessions.pop(old_ws, None)

                            await old_ws.close()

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


class HTMLHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/" or self.path == "/index.html":
            path = os.path.join(
                os.path.dirname(os.path.abspath(__file__)),
                "index.html"
            )

            with open(path, "rb") as file:
                content = file.read()

            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", len(content))
            self.end_headers()
            self.wfile.write(content)

        else:
            self.send_error(404, "File not found")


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
