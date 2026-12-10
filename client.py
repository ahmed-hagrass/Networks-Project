
import asyncio
import json
import uuid
import argparse
from datetime import datetime
from websockets.asyncio.client import connect

current_chat = {"name": "#general"}
last_seq = {"value": 0}
seen_seq = set()
pending_messages = {}

active_transport = None
send_lock = asyncio.Lock()
stop_event = asyncio.Event()


class WebSocketTransport:

    def __init__(self, ws):
        self.ws = ws

    async def send(self, data):
        await self.ws.send(json.dumps(data))

    async def receive(self):
        return await self.ws.recv()

    async def close(self):
        await self.ws.close()


class TCPTransport:

    def __init__(self, reader, writer):
        self.reader = reader
        self.writer = writer

    async def send(self, data):
        raw = json.dumps(data) + "\n"
        self.writer.write(raw.encode("utf-8"))
        await self.writer.drain()

    async def receive(self):
        raw = await self.reader.readline()

        if not raw:
            return None

        return raw.decode("utf-8").strip()

    async def close(self):
        self.writer.close()

        try:
            await self.writer.wait_closed()
        except Exception:
            pass


async def receive(transport):

    while True:
        raw_data = await transport.receive()

        if raw_data is None:
            raise ConnectionError("Server disconnected")

        data = json.loads(raw_data)

        match data.get("type"):

            case "msg":
                username = data["sender"]
                message = data["text"]
                seq = data["seq"]

                last_seq["value"] = max(last_seq["value"], seq)

                if seq in seen_seq:
                    continue

                seen_seq.add(seq)

                timestamp = datetime.fromtimestamp(
                    data["ts"] / 1000
                ).strftime("%H:%M")
                
                chat = data.get("chat", "")
                if chat.startswith("dm:"):
                    chat = "DM"
                print(f"\n[{timestamp}] [{chat}] {username}: {message}")

                print(f"\n[{timestamp}] {username}: {message}")

            case "ack":
                cid = data.get("cid")

                if cid is not None:
                    pending_messages.pop(cid, None)

            case "joined":
                current_chat["name"] = data["chat"]
                print(f"\nJoined {data['chat']}")

            case "error":
                print(f"\nError: {data['text']}")


async def send_pending(transport):

    async with send_lock:
        for cid, message in list(pending_messages.items()):
            await transport.send(message)


async def send_message(message):

    async with send_lock:
        transport = active_transport

        if transport is not None:
            try:
                await transport.send(message)
            except Exception:
                print("\nMessage queued. Waiting for reconnection.")


async def send_loop():

    while not stop_event.is_set():

        message = await asyncio.to_thread(input, "> ")

        if message == "/":
            stop_event.set()

            if active_transport is not None:
                try:
                    await active_transport.close()
                except Exception:
                    pass

            break

        if message.startswith("/join "):
            chat = message[6:].strip()

            if chat:
                if not chat.startswith("#"):
                    chat = "#" + chat

                if active_transport is not None:
                    try:
                        await active_transport.send({
                            "type": "join",
                            "chat": chat
                        })
                    except Exception:
                        print("\nCould not send join request.")
                else:
                    print("\nNot connected. Join request was not sent.")

            continue
        
        if message.startswith("/dm "):
            user = message[4:].strip().lstrip("@")

            if user:
                current_chat["name"] = "@" + user
                print(f"\nNow messaging @{user} (direct message)")

            continue

        if not message.strip():
            continue

        cid = uuid.uuid4().hex

        payload = {
            "type": "send",
            "cid": cid,
            "chat": current_chat["name"],
            "text": message
        }

        pending_messages[cid] = payload

        await send_message(payload)


async def open_transport(server, protocol, port):

    if protocol == "websocket":
        uri = f"ws://{server}:{port}"
        ws = await connect(uri)
        return WebSocketTransport(ws)

    reader, writer = await asyncio.open_connection(server, port)

    return TCPTransport(reader, writer)


async def read_response(transport):
    raw = await transport.receive()

    if raw is None:
        raise ConnectionError("Server disconnected")

    return json.loads(raw)


async def authenticate(transport, username, password, register):

    if register:
        await transport.send({
            "type": "register",
            "user": username,
            "password": password
        })

        response = await read_response(transport)

        if response.get("type") == "error":
            raise PermissionError(response.get("text", "Registration failed"))

        if response.get("type") != "registered":
            raise ConnectionError("Unexpected registration response")

        print("Account created!")

    await transport.send({
        "type": "login",
        "user": username,
        "password": password,
        "last_seq": last_seq["value"]
    })

    response = await read_response(transport)

    if response.get("type") == "error":
        raise PermissionError(response.get("text", "Login failed"))

    if response.get("type") != "login_ok":
        raise ConnectionError("Unexpected login response")


async def connection_loop(server, protocol, port, username, password, register):

    global active_transport

    delay = 0.5
    first_connection = True

    while not stop_event.is_set():

        transport = None

        try:
            transport = await open_transport(server, protocol, port)

            await authenticate(
                transport,
                username,
                password,
                register and first_connection
            )

            first_connection = False
            active_transport = transport

            print(f"\nConnected as {username}")
            print(f"Current chat: {current_chat['name']}")

            if delay != 0.5:
                print("Connection restored.")

            delay = 0.5

            await send_pending(transport)

            await receive(transport)

        except PermissionError as e:
            print(f"\nAuthentication error: {e}")
            stop_event.set()
            return

        except asyncio.CancelledError:
            raise

        except Exception as e:
            if not stop_event.is_set():
                print(f"\nConnection lost: {e}")

        finally:
            if active_transport is transport:
                active_transport = None

            if transport is not None:
                try:
                    await transport.close()
                except Exception:
                    pass

        if stop_event.is_set():
            break

        print(f"Reconnecting in {delay:.1f} seconds...")

        try:
            await asyncio.wait_for(stop_event.wait(), timeout=delay)
        except asyncio.TimeoutError:
            pass

        delay = min(delay * 2, 5)


async def main(server, protocol, port):

    mode = await asyncio.to_thread(
        input,
        "1. Log in\n2. Create account\nChoose: "
    )

    if mode not in ("1", "2"):
        print("Invalid choice")
        return

    username = await asyncio.to_thread(input, "Username: ")
    password = await asyncio.to_thread(input, "Password: ")

    print("Type / to disconnect")
    print("Type /join #group-name to join a group")
    print("Type /dm username to send direct messages")

    connection_task = asyncio.create_task(
        connection_loop(
            server,
            protocol,
            port,
            username,
            password,
            mode == "2"
        )
    )

    input_task = asyncio.create_task(send_loop())

    await input_task

    stop_event.set()

    if active_transport is not None:
        try:
            await active_transport.close()
        except Exception:
            pass

    connection_task.cancel()

    await asyncio.gather(
        connection_task,
        return_exceptions=True
    )


if __name__ == "__main__":

    parser = argparse.ArgumentParser(
        description="Chat client supporting WebSocket and TCP"
    )

    parser.add_argument(
        "server",
        nargs="?",
        default="localhost",
        help="Server IP address or hostname"
    )

    parser.add_argument(
        "--protocol",
        choices=["websocket", "tcp"],
        default="websocket",
        help="Connection protocol"
    )

    parser.add_argument(
        "--port",
        type=int,
        default=None,
        help="Connection port"
    )

    args = parser.parse_args()

    if args.port is None:
        if args.protocol == "websocket":
            args.port = 8765
        else:
            args.port = 9000

    asyncio.run(main(args.server, args.protocol, args.port))
