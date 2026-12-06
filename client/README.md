# Web client and stats page (M2: Ahmed, tasks 2.1, 4.3, 5.4)

Report-ready bullet points for the design document. The message format is in
[`PROTOCOL.md`](PROTOCOL.md).

## Files

- `index.html`: the chat app for phones (HTML + CSS + JavaScript in one file, no libraries)
- `stats.html`: live server metrics page for the laptop (task 5.4)
- `PROTOCOL.md`: every JSON message the client sends and receives

## Running it

- Start the server (`server.py`: WebSocket on port 8765).
- Serve this folder: `python -m http.server 8001 --directory client`
- Phones on the same Wi-Fi open `http://<laptop-ip>:8001/`; stats at `http://<laptop-ip>:8001/stats.html`
- Another server address: the "Server address" box on the login screen, or `?server=ws://host:port`

## Network and transport layer (client side)

- Phones find the server by its LAN IP. The page connects to port 8765 on the same host it was loaded from, so nothing is hard-coded.
- Transport: one **WebSocket** (over TCP) per phone, kept open for push delivery. No polling.
- **Automatic reconnect**: back-off from 0.5 s up to 5 s, plus an immediate retry when the phone comes back online or the tab is reopened.

## Application layer: message format

- One JSON object per WebSocket frame, always with a `type` field (`login`, `send`, `msg`, `ack`, `join`, ...).
- Each message the client sends carries a **`cid`** (client id), which it makes up itself (it doesn't use `crypto.randomUUID`, because that only works on HTTPS).
- Each stored message comes back with a **`seq`**: a global, increasing number from the database.

## No loss, no duplicates, instant sync

- **Outbox (no loss):** a message is saved to `localStorage` *before* it is sent. It stays there until the server's `ack`, and anything still un-acked is re-sent after every reconnect. It survives a dropped connection, a server restart and closing the browser.
- **`cid` dedupe on the server (no duplicates):** a re-sent message with a `cid` the server already has isn't stored again. The server only acks it with the original `seq`.
- **`seq` dedupe on the client (no duplicates):** any `msg` whose `seq` has already been shown is ignored.
- **`last_seq` sync (instant sync):** at login the client sends the highest `seq` it has seen, and the server replays everything after it. With auto-reconnect, a phone that was offline catches up without a manual refresh.

## User interface (4.3)

- Mobile-first layout, safe-area aware (notches), light and dark mode, Enter to send.
- **Accounts:** one form with "Log in" / "Create account" modes.
- **Distinct chat logs:** a chat list (a drawer on phones, a sidebar on wide screens) with unread badges. Each chat shows only its own messages.
- **Direct messages:** a "Message a user" box opens a one-to-one chat shown as `@name`. Only the two people in it receive its messages. The other person gets the chat in their list automatically, with an unread badge.
- **Groups:** a "Create or join a group" box. Input is cleaned to the server rule (`#` + 1–20 letters, digits or `_`), so "Study Group" becomes `#study_group`.
- Own messages show as "sending" and then ✓ once delivered. The status line shows "Online / Connecting / Offline · N waiting to send".
- Each sender gets a stable colour, and messages are grouped by day ("Today", "Yesterday").

## Stats page (5.4)

- Opens its own WebSocket and sends `{"type":"stats"}` every second. No login is needed, and it isn't counted as a chat user.
- Shows active connections (per protocol), messages per second, bytes in and out per second, totals, uptime and users online.
- Charts keep the last 2 minutes, with a table view of the same data.
- Accepts both the `PROTOCOL.md` field names and those of `metrics.snapshot()` (5.1).
- Every field is optional, so the page keeps working while the server's metrics are still incomplete.

## Design decisions and trade-offs

- **One file, no framework:** nothing to install or build, it loads fast on phones, and every line is easy to explain.
- **Rendering:** redraws at most once per 30 ms and shows only the newest 500 messages of a chat, so replaying hundreds of messages after a reconnect stays smooth.
- **Security:** message text is inserted with `textContent`, never as HTML, so one user can't inject a script into another user's page.
- **Password in `localStorage`:** this lets the page log back in on its own after a drop. It's acceptable for a LAN class demo; a real app would use a session token instead.
- **Accepts two formats:** timestamps in seconds or milliseconds, and `register_ok` or `registered`, so the client works with the server as it currently is.

## Testing

Tested against the team's `server.py`/`core.py`/`db.py`, using two emulated phones (iPhone 13 and Pixel 7) in a headless browser:

- Live delivery in both directions
- Phone offline and then back online: missed messages appear without a refresh
- Server killed while sending: the message waits in the outbox and is delivered after the restart
- 0 duplicates after all of the above
- A group member's message isn't visible to non-members
- Direct messages, with 4 phones (the rubric's bi-directional test): a message around the circle A→B→C→D→A arrived in about 20 ms each, and each phone saw only its own 2 messages. A back-and-forth A↔B conversation worked without reloading, and the other two phones received none of it.
