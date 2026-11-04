import asyncio
from websockets.asyncio.server import serve

clients = set()

async def handler(ws):
    clients.add(ws)
    print(f"Client connected. Online: {len(clients)}")
    try:
        async for message in ws:
            for client in list(clients):
                await ws.send(message)
    finally:
        clients.remove(ws)
        print(f"Client disconnected. Online: {len(clients)}")
        
async def main():
    async with serve(handler,"localhost", 8765):
        print("Server running on port 8765")
        await asyncio.Future()
        
asyncio.run(main())
