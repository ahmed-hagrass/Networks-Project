import asyncio
import sys
from websockets.asyncio.client import connect

async def receive(ws):
    async for message in ws:
        print(message)

async def main():
    async with connect("ws://localhost:8765") as ws:
        task = asyncio.create_task(receive(ws))
        loop = asyncio.get_running_loop()
        while True:
            line = await loop.run_in_executor(None, sys.stdin.readline)
            if not line:
                break
            await ws.send(line.strip())
        task.cancel()

try:
    asyncio.run(main())
except KeyboardInterrupt:
    pass