# Chat protocol used by the web client

The web client (`client/index.html`) talks to the server over a **WebSocket**
(default `ws://<laptop-ip>:8765`). Every frame is one **JSON object** with a
`"type"` field. This is the same format `core.py` handles, so any transport
(WebSocket, TCP) can reuse `core.process()`.

## Client → server

| type    | fields                          | meaning |
|---------|---------------------------------|---------|
| `login` | `user`, `last_seq`              | Log in. `last_seq` = highest `seq` this device has already shown (0 on a new device). |
| `send`  | `cid`, `chat`, `text`           | Send a message. `cid` is a unique id made by the client; `chat` is `"#general"` for now. |

## Server → client

| type       | fields                                        | meaning |
|------------|-----------------------------------------------|---------|
| `login_ok` | `user`                                        | Login accepted. Followed by every missed `msg` (seq > `last_seq`). |
| `msg`      | `seq`, `cid`, `chat`, `sender`, `text`, `ts`  | A stored message. `seq` is a global, increasing number given by the server/database; `ts` is Unix time in seconds. |
| `ack`      | `cid`, `seq`                                  | The server stored the message with this `cid`. |
| `error`    | `text`                                        | Something went wrong (shown to the user). |

## Why it guarantees no loss, no duplicates, instant sync

1. **Outbox.** When the user presses Send, the message is saved on the phone
   (localStorage) *before* it is sent. It stays in the outbox until the
   server's `ack`. If the connection drops, everything un-acked is re-sent
   right after the next `login_ok`.
2. **`cid` deduplication (server side).** Re-sending can deliver the same
   message twice. The database keeps `cid` UNIQUE, so the second copy is not
   stored again — the server just `ack`s it with the original `seq`.
3. **`seq` deduplication (client side).** The client ignores any `msg` whose
   `seq` it has already displayed.
4. **`last_seq` sync.** The client sends the highest `seq` it has seen when it
   logs in; the server replays everything after it. Combined with automatic
   reconnect (0.5 s → 5 s back-off, plus an immediate retry when the phone
   comes back online or the tab is reopened), a reconnecting phone catches up
   without a manual refresh.

## Example

```
→ {"type":"login","user":"ahmed","last_seq":4}
← {"type":"login_ok","user":"ahmed"}
← {"type":"msg","seq":5,"cid":"m3k1-ab..","chat":"#general","sender":"malak","text":"hi","ts":1764062100.5}
→ {"type":"send","cid":"m3k2-9f..","chat":"#general","text":"hello!"}
← {"type":"ack","cid":"m3k2-9f..","seq":6}
← {"type":"msg","seq":6,"cid":"m3k2-9f..","chat":"#general","sender":"ahmed","text":"hello!","ts":1764062104.1}
```

## Running the client

Serve the `client/` folder from the laptop, e.g.

```
python -m http.server 8000 --directory client
```

then open `http://<laptop-ip>:8000/` on each phone (same Wi-Fi). The page
connects to port 8765 on the same host. To use another server address, open
"Server address" on the login screen or add `?server=ws://host:port` to the URL.
