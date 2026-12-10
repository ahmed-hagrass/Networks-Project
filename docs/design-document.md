---
title: "Real-Time Chat over WebSocket and TCP: Design Document"
subtitle: "CSEN 503, Winter 2026. Salma (M1): server, client.py. Ahmed (M2): web client, stats page, perf tests. Maya (M3): db.py, metrics.py, testclient.py. Malak (M4): core.py, scalability."
---

# 1. System overview

- **Architecture:** client-server. A Python `asyncio` server on a laptop; phones and laptops on the same Wi-Fi connect by the laptop's LAN IP.
- **Server parts:** `server.py` (transports: HTTP 8000, WebSocket 8765, TCP 9000), `core.py` (protocol logic shared by both transports), `db.py` (SQLite storage), `metrics.py` (live statistics).
- **Clients:** `client/index.html` (web app for phones, WebSocket), `client.py` (terminal client, WebSocket or TCP), `client/stats.html` (metrics dashboard).
- **Network / link layer:** all devices join one Wi-Fi network or hotspot (one IP subnet). The server binds `0.0.0.0`, so it answers on the laptop's LAN IP, and phones find it by typing `http://<laptop-ip>:8000` (no discovery protocol). This needs an access point without client isolation and a firewall that allows ports 8000, 8765 and 9000.
- **Transport layer:** both protocols run over **TCP**, which gives reliable, in-order bytes on one connection. Our application layer adds message identity, deduplication and resynchronisation across *reconnects*, which TCP alone can't provide.

# 2. Application-layer protocols

Both protocols carry the **same JSON messages**. Every message is one JSON object with a `type` field. Only the *framing* (how message boundaries are marked) differs. `core.process()` handles a decoded message the same way whichever transport it came from, so a WebSocket user and a TCP user can chat with each other.

| Direction | `type` | Fields | Meaning |
|----|------|--------|--------------------|
| C→S | `register` | `user`, `password` | Create an account. Reply: `registered` or `error`. |
| C→S | `login` | `user`, `password`, `last_seq` | Log in. `last_seq` is the highest `seq` this device has shown (0 on a new device). |
| S→C | `login_ok` | `user`, `chats` | Accepted. Followed by every missed `msg` with `seq > last_seq` in the user's chats. |
| C→S | `send` | `cid`, `chat`, `text` | Send to `#group` or `@user`. `cid` is a unique id made by the client. |
| S→C | `ack` | `cid`, `seq` | Stored. Also sent again, with the original `seq`, for a re-sent `cid`. |
| S→C | `msg` | `seq`, `cid`, `chat`, `sender`, `text`, `ts` | A stored message, pushed only to members of `chat`. |
| C→S / S→C | `join` / `joined` | `chat` | Create or join a group, then replay its history. |
| C→S / S→C | `stats` | metrics snapshot | Live metrics. No login needed, and not counted as a user. |
| S→C | `error` | `text` | Bad JSON, unknown type, wrong password, not a member, etc. |

**Rules:**

- Usernames: 2–20 characters `[A-Za-z0-9_]`. Groups: `#` + 1–20 of the same characters. `#general` contains everyone.
- `send` is only accepted from a logged-in member of the chat.
- `seq` is a global, increasing number from the database (SQLite `AUTOINCREMENT`).
- Malformed input gets an `error` reply and the connection stays open.

**Protocol 1: WebSocket (port 8765).**

- One JSON object per WebSocket text frame. The WebSocket layer marks the message boundaries, so text may contain anything (newlines, quotes, braces, Arabic, emoji).
- Browsers can only open WebSocket connections, not raw TCP, so this is the protocol the phones use.
- It starts with an HTTP Upgrade handshake, and every client frame carries a 2–10 B header plus a 4 B mask.

**Protocol 2: custom TCP (port 9000).**

- One JSON object per line, ended by `\n`.
- `json.dumps` escapes any newline inside the text as `\n`, so a raw newline byte can only mean "end of message". That makes the framing safe for any content.
- There's no handshake and no per-message header: the only overhead is 1 byte per message. Used by `client.py --protocol tcp`.

**Difference:**

- WebSocket gives browser support and built-in framing and ping/pong, at the cost of a handshake and a 6–14 B overhead per client message.
- Our TCP protocol is simpler and leaner (1 B per message), but it needs its own framing rule and its own keepalive, and phones' browsers can't use it.

**Encapsulation test:** a message containing Arabic text, `"quotes"`, `{braces}`, `|`, a backslash, the literal characters `\n` and `\t`, real line breaks, emoji and `<b>` was sent WebSocket→TCP and TCP→WebSocket, and arrived byte-for-byte identical both ways.

# 3. No loss, no duplicates, instant sync

- **Outbox (no loss):** the client saves each message (phone `localStorage`) *before* sending it, and keeps it until the `ack`. Everything un-acked is re-sent after each `login_ok`. This survives a dropped connection, a server restart and a closed tab.
- **Server dedupe:** `UNIQUE(sender, cid)` in SQLite. A re-sent message is acked with its original `seq` and isn't stored or broadcast again.
- **Client dedupe:** a `msg` whose `seq` has already been shown is ignored.
- **Instant sync:** the web client reconnects automatically (back-off 0.5 s → 5 s, plus the browser's `online` and `visibilitychange` events). Its `login` carries `last_seq`, and the server replays everything after it, so no refresh is needed.
- **Dead connections:** a client that disappears without closing (airplane mode) is detected by keepalives: WebSocket ping/pong every 5 s (5 s timeout), and TCP keepalive on the TCP socket (probes after 5 s idle, every 2 s, 3 tries). It then leaves the online count within about 10 s (measured with packets dropped: 9 s WebSocket, 10 s TCP).

# 4. Additional features

Our two graded features are **4.1** and **4.2**. 4.3 and 4.4 are extras.

**4.1 Accounts and persistent storage.**

- *What:* register and log in. A wrong password is rejected. Messages, users and group memberships survive a server restart, and a new device gets the full history.
- *How:*
  - SQLite in WAL mode, with tables `users`, `messages`, `chats` and `members`.
  - Passwords are stored as salted **PBKDF2-SHA256** hashes (100 000 iterations) and compared with `hmac.compare_digest`.
  - History comes from `last_seq = 0`.
- *Design decision:* SQLite needs no separate server, and its `UNIQUE` constraint gives deduplication for free.
- *Limits:* a single file, so one server only. The web client keeps the password in `localStorage` so it can log back in by itself (a real app would use a session token). There's no TLS, which is acceptable on a closed LAN.

**4.2 Group chats.**

- *What:* any user can create or join `#name`, and only members receive its messages. A member who was offline gets the missed group messages exactly once when they come back.
- *How:*
  - The `members` table, plus a membership check on every `send` and in `deliver()`.
  - `join` replays a snapshot of the group's history.
  - The client shows each chat separately, with unread badges.
- *Design decision:* each group message is stored **once** with one `seq`, not one copy per member. `deliver()` sends it to the online members, and offline members fetch it with `last_seq` when they return.
- *Limits:* no leaving groups or roles, and anyone who knows a group's name can join it.

**4.3 Direct (one-to-one) messages.**

- *What:* send to `@bob`. Only the two users receive the messages, and the other user gets the chat in their list automatically.
- *How:* the server stores the pair under one name, `dm:alice|bob` (names sorted, so both directions match). The client shows it as `@<other user>`.
- *Limits:* no block list. Sending to an unknown user returns an error, which the client turns into "No user called name".

**4.4 Live statistics page.**

- *What:* `stats.html` shows active connections per protocol, msgs/s, bytes in and out per second, totals, uptime and online users. It updates every second, with 2 minutes of history.
- *How:* the page sends `{"type":"stats"}` every second, and the server replies with `metrics.snapshot()` (a 10 s sliding window).
- *Limits:* in memory only, so they reset when the server restarts.

# 5. Performance evaluation

**Setup:**

- Test clients: `perf/chatclient.py` speaks both protocols with the same code.
- Sender A and receiver B run in **one process**, so a single clock (`time.perf_counter`) times A→server→B, and no clock sync is needed.
- Wi-Fi runs: home Wi-Fi, server on laptop 1 (fixed), tests on laptop 2. 200–300 samples per row (≥ 10 required), in their own `#perf` group.

**Metric 1: end-to-end latency over Wi-Fi** (WebSocket, 32 B, 2 clients A and B, 300 messages, laptop 2 at a normal spot).

| Path | Mean | Median | p95 | Max | Lost |
|---|---:|---:|---:|---:|---:|
| Wi-Fi, A→server→B | 35.8 ms | 25.3 ms | 98.0 ms | 301 ms | 0 |
| Localhost baseline | 2.0 ms | 1.8 ms | 2.3 ms | – | 0 |

**Metric 2: WebSocket vs TCP** (2 clients A and B; latency, then a 1000-message burst for throughput, loss and duplicates), on localhost and over Wi-Fi.

| Protocol | Size | Mean local | Mean Wi-Fi | p95 Wi-Fi | Burst local (msg/s) | Burst Wi-Fi (msg/s) | Lost/Dup |
|---|---:|---:|---:|---:|---:|---:|---:|
| WebSocket | 32 B | 2.04 ms | 27.66 ms | 42.38 ms | 2326 | 246 | 0 / 0 |
| TCP | 32 B | 1.56 ms | 27.49 ms | 42.25 ms | 2471 | 250 | 0 / 0 |
| WebSocket | 1 KB | 1.71 ms | 27.63 ms | 42.03 ms | 1807 | 237 | 0 / 0 |
| TCP | 1 KB | 1.55 ms | 35.08 ms | 55.22 ms | 2420 | 127 | 0 / 0 |

**Metric 3: network conditions** (laptop 2 moved; WebSocket, 32 B, 2 clients A and B, 300 messages each).

| Position | Mean | Median | p95 | Max | Lost |
|---|---:|---:|---:|---:|---:|
| Near: 1 m, same room | 70.5 ms\* | 28.8 ms | 113.9 ms | 2838 ms | 0 |
| Far: 4 walls away | 46.5 ms | 33.5 ms | 104.4 ms | 549 ms | 0 |

**Metric 4: scalability** (Malak: `perf/scalability_test.py`). N idle clients stay connected while A→B latency is measured; WebSocket, 50 samples per N, on one laptop.

| Clients (N) | 1 | 10 | 25 | 50 | 100 |
|---|---:|---:|---:|---:|---:|
| Mean | 8.60 ms | 9.33 ms | 8.42 ms | 10.59 ms | 11.16 ms |
| p95 | 19.69 ms | 20.25 ms | 15.81 ms | 20.56 ms | 19.95 ms |
| Lost | 0 | 0 | 0 | 0 | 0 |

**Explanation:**

- No run lost or duplicated a message, even in 1000-message bursts, which confirms the no-loss and no-duplicate design.
- Localhost: TCP is slightly faster because it adds only a newline, while every client→server WebSocket frame has a 2–10 B header and a 4 B XOR mask that the server must undo.
- Wi-Fi: latency is ~15× the localhost value (radio access and retransmissions), so the protocol gap disappears (27.7 vs 27.5 ms at 32 B). The slower TCP 1 KB row comes from Wi-Fi interference during that single run, not from TCP: on localhost TCP 1 KB is the fastest.
- Distance: the far position raised the median by 16% (28.8 → 33.5 ms). \*The near mean is inflated by one 2.8 s stall, so the median is the fair comparison. Lost packets on a weaker link are retransmitted by TCP, so distance costs time, not messages.
- Going from 1 to 100 connected clients raised mean latency by only about 30% (8.6 → 11.2 ms) with 0 lost: idle connections cost the `asyncio` server almost nothing, and a message is only sent to members of its chat.
