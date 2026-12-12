# Chat protocol

This describes the protocol exactly as the team's server implements it
(`server.py` for the transports, `core.py` for the rules, `db.py` for storage).
The web client (`client/index.html`) and the terminal client (`client.py`)
both use it.

## Two transports, one message format

Every message is **one JSON object with a `"type"` field**. Only the framing
(how the end of a message is marked) differs between the two protocols.

| | WebSocket | Custom TCP |
|---|---|---|
| Port | 8765 | 9000 |
| Framing | One JSON object per WebSocket text frame | One JSON object per line, ended by `\n` |
| Used by | Phones and browsers (`index.html`, `stats.html`), `client.py --protocol websocket` | `client.py --protocol tcp`, `perf/` tests |
| Overhead per client message | 2–10 B header + 4 B mask | 1 B (the newline) |
| Dead-connection detection | Ping every 5 s, 5 s timeout | TCP keepalive: probes after 5 s idle, every 2 s, 3 tries |

A newline inside the message text is safe over TCP: `json.dumps` writes it
as the two characters `\n`, so a real newline byte only ever ends a message.

Both transports hand the decoded object to `core.process()`, so a WebSocket
user and a TCP user can chat with each other. The HTTP server on port 8000
serves `index.html` and `stats.html`.

## Client → server

| `type` | Fields | Notes |
|---|---|---|
| `register` | `user`, `password` | Username: 2–20 letters, digits or `_`. Password: 3+ characters. |
| `login` | `user`, `password`, `last_seq` | `last_seq` is the highest `seq` this device has already shown (0 on a new device). |
| `send` | `cid`, `chat`, `text` | `chat` is `#group`, `@user` (direct message), or a `dm:a\|b` name the sender belongs to. `cid` is a unique id made by the client. Text: up to 4000 characters, sent and stored exactly as typed. |
| `join` | `chat` | Create or join `#group` (`#` + 1–20 letters, digits or `_`). The server also accepts `join_group`. |
| `stats` | — | No login needed. The stats socket isn't counted as a chat user. |

Everything except `register`, `login` and `stats` needs a login first.

## Server → client

| `type` | Fields | Sent when |
|---|---|---|
| `registered` | `text` | The account was created. The client then sends `login`. |
| `login_ok` | `user`, `chats` | Login accepted. `chats` lists the user's groups and DMs. Followed by every missed `msg` with `seq > last_seq`, in order. |
| `ack` | `cid`, `seq` | The message with this `cid` is stored. A re-sent `cid` gets the same `seq` again and isn't delivered twice. |
| `msg` | `seq`, `cid`, `chat`, `sender`, `text`, `ts` | A stored message, pushed only to members of `chat` (`#general`: everyone online). `ts` is Unix time in milliseconds. |
| `joined` | `chat`, `text` | Joined a group. Followed by its last 50 messages. |
| `stats` | metrics snapshot + `users_online` | Reply to `stats` (see below). |
| `error` | `text` | See the error list below. |

### Errors

| `text` | Cause |
|---|---|
| `Invalid JSON` / `Message must be a JSON object` | The frame or line couldn't be parsed. The connection stays open. |
| `Unknown message type` | `type` isn't one of the above. |
| `Login first` | Anything other than `register`/`login`/`stats` before logging in. |
| `Username already taken` | `register` with an existing name. |
| `Username: 2-20 letters/digits/_ . Password: 3+ characters` | `register` with an invalid name or password. |
| `Wrong username or password` | `login` failed. |
| `cid and text required` | `send` without a `cid` or with empty/blank text. |
| `Message too long` | `send` with more than 4000 characters. |
| `Join #name first` | `send` to a group the user isn't in. |
| `Cannot message @name` | DM to yourself or to a user that doesn't exist. |
| `chat must be @user or #group` | `send` with any other `chat`. |
| `Group names look like #name` | `join` with an invalid name. |

## Direct messages

- The client sends `chat: "@bob"`. The server stores the message under one
  shared name for the pair, `dm:alice|bob` (names sorted, so both directions
  match), and only alice and bob receive it.
- Delivered `msg`s and `login_ok.chats` use the `dm:alice|bob` name. The web
  client shows it as `@<the other person>` and replies to `@<the other person>`.
  Replying to `dm:alice|bob` directly also works, for its two members only.
- On `Cannot message @name`, the web client drops that message from its
  outbox and shows "No user called name".

## No loss, no duplicates, instant sync

1. **Outbox (client):** a message is saved (phone `localStorage`, or memory in
   `client.py`) *before* it is sent, and kept until its `ack`. Everything
   un-acked is re-sent after each `login_ok`.
2. **`cid` dedupe (server):** `UNIQUE(sender, cid)` in SQLite. A re-sent
   message is acked with its original `seq`, not stored or delivered again.
3. **`seq` dedupe (client):** a `msg` whose `seq` was already shown is ignored.
4. **`last_seq` sync:** both clients reconnect automatically (back-off
   0.5 s → 5 s) and log in with the highest `seq` they've seen. The server
   replays everything after it, then goes live, so nothing slips through.
5. **Half-open check (web client):** when the phone comes back online or the
   tab is shown again, the page sends `{"type":"stats"}`. Any reply means the
   socket is alive; no reply within 3 s means the server already dropped it, so
   the page closes it and reconnects (step 4).
6. **Server reset (web client):** a `msg` with a `seq` the page already has but
   a *different* `cid` means `chat.db` was deleted and `seq` restarted at 1. The
   page clears its stored history and logs in again with `last_seq = 0`.
   Creating an account also starts with empty local history.

## Stats

`{"type":"stats"}` returns `metrics.snapshot()` plus `users_online`:
`uptime_s`, `active_connections`, `active_by_protocol` (`ws`, `tcp`),
`messages_in`/`messages_out`, `bytes_in`/`bytes_out`,
`rate.msgs_in_per_s`, `rate.bytes_in_per_s`, `rate.bytes_out_per_s`
(10 s sliding window), `latency_ms`, `errors` and `per_protocol`.
`client/stats.html` asks every second and also accepts older field names
(`connections`, `msgs_per_sec`, ...), treating every field as optional.

## Example (WebSocket)

```
→ {"type":"login","user":"ahmed","password":"••••","last_seq":4}
← {"type":"login_ok","user":"ahmed","chats":["#general","#team","dm:ahmed|maya"]}
← {"type":"msg","seq":5,"cid":"m3k1ab","chat":"#general","sender":"malak","text":"hi","ts":1764062100500}
→ {"type":"send","cid":"m3k29f","chat":"@maya","text":"hello!"}
← {"type":"ack","cid":"m3k29f","seq":6}
← {"type":"msg","seq":6,"cid":"m3k29f","chat":"dm:ahmed|maya","sender":"ahmed","text":"hello!","ts":1764062104100}
```

Over TCP the same objects are sent, one per line.

## Running

- Start the server: `python server.py`.
- Phones (same Wi-Fi): `http://<laptop-ip>:8000/`. Stats: `http://<laptop-ip>:8000/stats.html`.
- The page connects to `ws://<same host>:8765`. To use another server, open
  "Server address" on the login screen or add `?server=ws://host:port` to the URL.
- Without the server's HTTP part, the folder can also be served with
  `python -m http.server 8001 --directory client`.
