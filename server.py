import asyncio
from websockets.asyncio.server import serve

clients = set()

async def handler(ws):
    clients.add(ws)
    print(f"Client connected to localhost: {ws.remote_address}")
    try:
        async for message in ws:
            print(f"Received a message from {ws.remote_address}")
            for client in clients:
                await client.send(message)
    except Exception as e:
        print(f"Message not received")
    finally:
        clients.remove(ws)
        print("Client disconnected")
        
async def main():
    async with serve(handler, "localhost", 8765):
        print("Server running on port 8765")
        await asyncio.Future()
        
asyncio.run(main())
    