import asyncio
from websockets.asyncio.client import connect

async def receive(ws):
    async for message in ws:
        print(f"{message}")
        
async def send(ws):
    while True:
        message = await asyncio.to_thread(input, "> ")
        if message == "/":
            await ws.close()
            break
        await ws.send(message)
        
async def main():
    async with connect("ws://localhost:8765") as ws:
        print("Connected to the server")
        print("Type / to disconnect")
        
        await asyncio.gather(
            receive(ws),
            send(ws)
        )
        
asyncio.run(main())