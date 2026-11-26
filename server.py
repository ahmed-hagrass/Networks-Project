
import asyncio
import json
import os
from http.server import HTTPServer, BaseHTTPRequestHandler
from threading import Thread
from websockets.asyncio.server import serve

import db

clients = set()
usernames = {}


async def send_json(ws, data):
    await ws.send(json.dumps(data))


async def handler(ws):
    username = None
    try:
        async for raw_data in ws:
            data = json.loads(raw_data)
            msg_type = data.get("type")

            match msg_type:

                case "register":
                    user = data.get("user")
                    password = data.get("password")

                    if not user or not password:
                        await send_json(ws, {
                            "type": "error",
                            "text": "Username and password are required"
                        })

                    elif db.register_user(user, password):
                        await send_json(ws, {
                            "type": "register_ok"
                        })

                    else:
                        await send_json(ws, {
                            "type": "error",
                            "text": "Username already exists"
                        })

                case "login":
                    user = data.get("user")
                    password = data.get("password")

                    if not user or not password or not db.verify_user(user, password):
                        await send_json(ws, {
                            "type": "error",
                            "text": "Incorrect username or password"
                        })
                        continue

                    for old_ws, old_user in list(usernames.items()):
                        if old_user == user:
                            clients.discard(old_ws)
                            usernames.pop(old_ws, None)
                            await old_ws.close()

                    username = user
                    clients.add(ws)
                    usernames[ws] = username

                    user_chats = db.chats_of(username)

                    await send_json(ws, {
                        "type": "login_ok",
                        "user": username,
                        "chats": user_chats
                    })

                    last_seq = data.get("last_seq", 0)

                    for message in db.messages_after(last_seq, username):
                        message["type"] = "msg"
                        message["ts"] = int(message["ts"] * 1000)
                        await send_json(ws, message)

                    print(f"{username} connected")
                    print(f"{len(clients)} online")

                case "join":
                    if username is None:
                        continue

                    chat = data.get("chat")

                    if not chat:
                        continue

                    if not db.create_chat(chat, [username]):
                        db.add_member(chat, username)

                    await send_json(ws, {
                        "type": "joined",
                        "chat": chat
                    })

                case "send":
                    if username is None:
                        continue

                    cid = data.get("cid")
                    chat = data.get("chat")
                    message_text = data.get("text")

                    if not cid or not chat or message_text is None:
                        await send_json(ws, {
                            "type": "error",
                            "text": "Invalid message"
                        })
                        continue

                    if not db.is_member(chat, username):
                        await send_json(ws, {
                            "type": "error",
                            "text": "You have not joined this group"
                        })
                        continue

                    seq, ts, is_new = db.save_message(
                        cid, chat, username, message_text
                    )

                    new_message = {
                        "type": "msg",
                        "seq": seq,
                        "cid": cid,
                        "chat": chat,
                        "sender": username,
                        "text": message_text,
                        "ts": int(ts * 1000)
                    }

                    await send_json(ws, {
                        "type": "ack",
                        "cid": cid
                    })

                    if is_new:
                        print(f"{username} in {chat}: {message_text}")

                    for client in clients.copy():
                        client_username = usernames.get(client)

                        if db.is_member(chat, client_username):
                            try:
                                await send_json(client, new_message)
                            except Exception:
                                pass

    except Exception as e:
        print(f"Connection error: {e}")

    finally:
        if username is not None and usernames.get(ws) == username:
            clients.discard(ws)
            usernames.pop(ws, None)
            print(f"{username} disconnected")
            print(f"{len(clients)} online")


class HTMLHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/" or self.path == "/index.html":
            path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "index.html")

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
