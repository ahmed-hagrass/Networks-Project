import asyncio
import json
from websockets.asyncio.server import serve

clients = set()

usernames = set()

async def handler(ws):
    try:
        joined = json.loads(await ws.recv())
        username = joined["username"]
        clients.add(ws)
        usernames[ws] = username
        
        print(f"{username} connected")
        print(f"{len(clients)} online")
        
        async for data in ws:
            data = json.loads(data)
            message = data["message"]
            response = {
                "username": username,
                "message": message
            }
            response = json.dumps(response)
            
    except Exception as e:
        print(f"Connection error")
        
    finally:
        username = usernames.get(ws, "Unknown")
        print(f"{username} disconnected")
        clients.remove(ws)
        usernames.pop(ws, None)
        print(f"{len(clients)} online")

     
async def main():
    async with serve(handler, "localhost", 8765):
        print("Server running on port 8765")
        await asyncio.Future()
        
asyncio.run(main())
    