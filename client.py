import asyncio
import json
import uuid
import argparse
from datetime import datetime
from websockets.asyncio.client import connect

current_chat = {"name": "#general"}
last_seq = {"value": 0}
seen_seq = set()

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
        await self.writer.wait_closed()

async def receive(transport):

    while True:

        raw_data = await transport.receive()

        if raw_data is None:
            break

        data = json.loads(raw_data)

        match data.get("type"):

            case "msg":
                username = data["sender"]
                message = data["text"]
                seq = data["seq"]

                # Ignore messages already received.
                if seq in seen_seq:
                    continue

                seen_seq.add(seq)

                # Keep track of the highest sequence number.
                last_seq["value"] = max(last_seq["value"], seq)

                timestamp = datetime.fromtimestamp(
                    data["ts"] / 1000
                ).strftime("%H:%M")

                print(f"\n[{timestamp}] {username}: {message}")

            case "ack":
                pass

            case "joined":
                current_chat["name"] = data["chat"]
                print(f"\nJoined {data['chat']}")

            case "error":
                print(f"\nError: {data['text']}")

async def send(transport):

    while True:

        message = await asyncio.to_thread(input, "> ")

        if message == "/":
            await transport.close()
            break

        if message.startswith("/join "):

            chat = message[6:].strip()

            if chat:

                if not chat.startswith("#"):
                    chat = "#" + chat

                await transport.send({
                    "type": "join",
                    "chat": chat
                })

            continue

        if not message.strip():
            continue

        await transport.send({
            "type": "send",
            "cid": uuid.uuid4().hex,
            "chat": current_chat["name"],
            "text": message
        })

async def run_client(transport):

    mode = await asyncio.to_thread(
        input,
        "1. Log in\n2. Create account\nChoose: "
    )

    username = await asyncio.to_thread(input, "Username: ")
    password = await asyncio.to_thread(input, "Password: ")

    if mode == "2":

        await transport.send({
            "type": "register",
            "user": username,
            "password": password
        })

        response = json.loads(await transport.receive())

        if response["type"] == "error":
            print(response["text"])
            return

        if response["type"] != "registered":
            print("Unexpected server response")
            return

        print("Account created!")

    elif mode != "1":
        print("Invalid choice")
        return

    await transport.send({
        "type": "login",
        "user": username,
        "password": password,
        "last_seq": last_seq["value"]
    })

    response = json.loads(await transport.receive())

    if response["type"] == "error":
        print(response["text"])
        return

    if response["type"] != "login_ok":
        print("Unexpected server response")
        return

    print(f"Connected as {username}")
    print(f"Current chat: {current_chat['name']}")
    print("Type / to disconnect")
    print("Type /join #group-name to join a group")

    receive_task = asyncio.create_task(receive(transport))
    send_task = asyncio.create_task(send(transport))

    done, pending = await asyncio.wait(
        [receive_task, send_task],
        return_when=asyncio.FIRST_COMPLETED
    )

    for task in pending:
        task.cancel()

    await asyncio.gather(*pending, return_exceptions=True)
    
async def main(server, protocol, port):

    if protocol == "websocket":

        uri = f"ws://{server}:{port}"

        async with connect(uri) as ws:
            transport = WebSocketTransport(ws)
            await run_client(transport)

    elif protocol == "tcp":

        reader, writer = await asyncio.open_connection(
            server,
            port
        )

        transport = TCPTransport(reader, writer)

        try:
            await run_client(transport)

        finally:
            await transport.close()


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
        help="Server port"
    )

    args = parser.parse_args()

    if args.port is None:
        if args.protocol == "websocket":
            args.port = 8765
        else:
            args.port = 9000

    asyncio.run(main(args.server, args.protocol, args.port))
