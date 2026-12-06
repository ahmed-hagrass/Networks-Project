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
| `msg`      | `seq`, `cid`, `chat`, `sender`, `text`, `ts`  | A stored message. `seq` is a global, increasing number given by the server/database; `ts` is Unix time in seconds (the client also accepts milliseconds, see below). |
| `ack`      | `cid`, `seq`                                  | The server stored the message with this `cid`. |
| `error`    | `text`                                        | Something went wrong (shown to the user). |

## Step 4 additions: accounts and group chats (client side = task 4.3)

These are what the updated client sends/expects. `core.py` (4.2) and
`db.py` (4.1) need to implement the server side.

| direction | type          | fields                 | meaning |
|-----------|---------------|------------------------|---------|
| →         | `register`    | `user`, `password`     | Create an account. Server replies `register_ok` or `error` ("Username already taken"). |
| ←         | `register_ok` | `user`                 | Account created; the client then sends `login`. (The client also accepts `registered`, which `core.py` currently sends.) |
| →         | `login`       | + `password`           | Login now carries the password. Wrong password → `error`. |
| ←         | `login_ok`    | + `chats`              | List of chats the user belongs to, e.g. `["#general","#team"]`. The replay after it only includes messages from those chats. |
| →         | `join`        | `chat`                 | Create or join a group: `#` + 1–20 letters, digits or `_` (the client cleans what the user types to fit). |
| ←         | `joined`      | `chat`                 | Joined. Followed by that group's existing messages as `msg`s. |
| →         | `send`        | `chat`                 | Now any chat the user belongs to (not a member → `error`). |

Server rules: `#general` contains everyone; a `msg` is only sent to members
of its chat; passwords should be stored hashed (e.g. `hashlib.sha256` with a salt).
On `join`, replay a **snapshot** of the group's history (read it before
sending anything). Replaying a live list while new messages arrive sends
some of them twice, once as live broadcasts and once from the replay. The
perf burst test caught this. (The web client still dedupes by `seq`.)

Client behaviour: a chat list (drawer on phones, sidebar on wide screens) with
unread badges; "Create or join a group" box; sign-up / log-in toggle on the
login screen.

## Step 5: server stats (page = task 5.4, numbers = metrics.py 5.1 / core 5.2)

`client/stats.html` opens its own WebSocket and sends `{"type":"stats"}` every
second. **No login is needed** for this request, and the stats socket should
not be counted as a chat connection. The server answers with one snapshot:

```json
{
  "type": "stats",
  "uptime": 312.4,                       // seconds since server start
  "connections": {"ws": 4, "tcp": 1},    // logged-in clients per protocol
  "users_online": ["ahmed", "maya"],
  "messages_total": 229,                 // messages stored since start
  "msgs_per_sec": 11.2,                  // averaged over the last few seconds
  "bytes_in_per_sec": 2100.0,
  "bytes_out_per_sec": 14800.0,
  "bytes_in_total": 44700,
  "bytes_out_total": 299500
}
```

Every field is optional — the page shows 0 for anything missing, so it works
while `metrics.py` is still being built. The page keeps 2 minutes of history
and draws messages/s, bytes in/out per second and active connections, plus
headline tiles, the list of online users and a table view.

Open it on the laptop: `http://localhost:8001/stats.html`.

The page also understands the field names returned by `metrics.snapshot()`
(5.1): `uptime_s`, `active_by_protocol`, `messages_in`, `bytes_in`/`bytes_out`
and `rate.msgs_in_per_s` / `rate.bytes_in_per_s` / `rate.bytes_out_per_s`. So the
server can reply `{"type": "stats", **metrics.snapshot()}` without renaming
anything. Until the server handles `stats`, the page shows "No reply from server".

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
python -m http.server 8001 --directory client
```

then open `http://<laptop-ip>:8001/` on each phone (same Wi-Fi). Port 8001,
because `server.py` already uses 8000 for its own HTTP server. The page
connects to port 8765 on the same host. To use another server address, open
"Server address" on the login screen or add `?server=ws://host:port` to the URL.

## Timestamps

`ts` is defined as Unix time in **seconds** (what `db.py`/`core.py` store).
The WebSocket server currently converts it to milliseconds before sending.
The client accepts both: a value above 10^12 is treated as milliseconds,
anything else as seconds. So the server does not need a special case for the
web client, and TCP and WebSocket can send the same value.

## Direct messages (one-to-one)

- To message one user, the client sends `send` with `chat: "@bob"`. `core.py`
  checks that bob exists and stores the message under one shared name for the
  pair: `"dm:alice|bob"` (names sorted, so both directions use the same chat).
- Delivered `msg`s (and `login_ok.chats`) use that `"dm:alice|bob"` name, and
  only alice and bob receive them.
- The client shows the chat as `@<the other person>` and always sends replies
  to `"@<the other person>"`, so it never sends to a `dm:` name.
- Messaging a user who doesn't exist returns `error` "Cannot message @name";
  the client then drops that message from its outbox and shows "No user called name".
