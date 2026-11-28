
import asyncio
import json
import uuid
from datetime import datetime
from websockets.asyncio.client import connect

current_chat = {"name": "#general"}
last_seq = {"value": 0}


async def receive(ws):
    async for raw_data in ws:
        data = json.loads(raw_data)

        match data.get("type"):

            case "msg":
                username = data["sender"]
                message = data["text"]
                seq = data["seq"]

                if seq <= last_seq["value"]:
                    continue

                last_seq["value"] = seq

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


async def send(ws):
    while True:
        message = await asyncio.to_thread(input, "> ")

        if message == "/":
            await ws.close()
            break

        if message.startswith("/join "):
            chat = message[6:].strip()

            if chat:
                if not chat.startswith("#"):
                    chat = "#" + chat

                await ws.send(json.dumps({
                    "type": "join",
                    "chat": chat
                }))

            continue

        if not message.strip():
            continue

        await ws.send(json.dumps({
            "type": "send",
            "cid": uuid.uuid4().hex,
            "chat": current_chat["name"],
            "text": message
        }))


async def main():
    mode = await asyncio.to_thread(
        input,
        "1. Log in\n2. Create account\nChoose: "
    )

    username = await asyncio.to_thread(input, "Username: ")
    password = await asyncio.to_thread(input, "Password: ")

    async with connect("ws://localhost:8765") as ws:

        if mode == "2":
            await ws.send(json.dumps({
                "type": "register",
                "user": username,
                "password": password
            }))

            response = json.loads(await ws.recv())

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

        await ws.send(json.dumps({
            "type": "login",
            "user": username,
            "password": password,
            "last_seq": last_seq["value"]
        }))

        response = json.loads(await ws.recv())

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

        receive_task = asyncio.create_task(receive(ws))
        send_task = asyncio.create_task(send(ws))

        done, pending = await asyncio.wait(
            [receive_task, send_task],
            return_when=asyncio.FIRST_COMPLETED
        )

        for task in pending:
            task.cancel()


asyncio.run(main())
