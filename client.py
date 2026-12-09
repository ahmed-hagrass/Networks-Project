import asyncio
import json
from websockets.asyncio.client import connect

async def receive(ws):
    async for data in ws:
        data = json.loads(data)
        username = data["username"]
        message = data["message"]
        print(f"\n{username}: {message}")
    
 
        
async def send(ws):
    while True:
        message = await asyncio.to_thread(input, "> ")
        if message == "/":
            await ws.close()
            break
        data = {
            "message": message
        }
        
        data = json.dumps(data)
        
        await ws.send(data)
        
async def main():
    username = await asyncio.to_thread(input, "Enter username: ")
    
    async with connect("ws://localhost:8765") as ws:
        join_data = {
            "username" : username
        }
        await ws.send(json.dumps(join_data))
        print(f"Connected to the server as {username}")
        print("Type / to disconnect")
        
        await asyncio.gather(
            receive(ws),
            send(ws)
        )
        
asyncio.run(main())