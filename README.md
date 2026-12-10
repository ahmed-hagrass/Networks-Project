# Networks-Project: real-time chat over WebSocket and TCP

CSEN 503 (GUC, Winter 2026) team project. Phones on the same Wi-Fi chat in
real time through a Python server running on a laptop. The system:

- Supports **two application-layer protocols**: JSON over **WebSocket**
  (phones, browser) and newline-delimited JSON over **raw TCP** (`client.py`).
  Both protocols share the same server logic, so a WebSocket user and a TCP
  user can chat with each other.
- Doesn't lose or duplicate messages, and syncs instantly. Each message has a
  client id (`cid`), the server deduplicates it and gives it a global sequence
  number (`seq`), and a reconnecting client asks for everything after the
  last `seq` it saw (`last_seq`).
- Extra features:
  - **Accounts and persistent storage:** SQLite, salted PBKDF2 password hashes
  - **Group chats**
  - **Direct messages**
  - **Live server stats page**

The full design is in [`docs/design-document.pdf`](docs/design-document.pdf)
(the source is in [`docs/design-document.md`](docs/design-document.md)).

## Repository layout

| Folder / file | What it is | Owner |
|---|---|---|
| `server.py` | Server: HTTP (8000), WebSocket (8765), TCP (9000) | Salma (M1) |
| `core.py` | Protocol logic shared by both transports: register, login, send, join, sync | Malak (M4) |
| `db.py` | SQLite storage: messages, users, chats, members | Maya (M3) |
| `metrics.py` | Live server metrics (connections, msgs/s, bytes/s) | Maya (M3) |
| `client.py` | Terminal client, `--protocol websocket` or `tcp` | Salma (M1) |
| `testclient.py` | Automated test client | Maya (M3) |
| `client/` | Web client for phones (`index.html`), stats page (`stats.html`), protocol spec | Ahmed (M2) |
| `perf/` | Performance tests: latency, WebSocket vs TCP, network conditions | Ahmed (M2), Malak (M4) |
| `docs/` | Design document (PDF + source) and demo checklist | Whole team |

The four server modules (`server.py`, `core.py`, `db.py`, `metrics.py`) sit at
the top level so that `python server.py` runs from a fresh clone with no extra
setup. The clients are `client/` (web) and `client.py` (terminal), the
performance tests are in `perf/`, and the documents are in `docs/`.

## How to run

You need Python 3.10+ (the server uses `match`).

```
pip install -r requirements.txt
```

(The only package needed is `websockets`; everything else is the Python standard library.)

1. **Start the server** on the laptop:
   ```
   python server.py
   ```
   It listens on HTTP 8000 (serves `client/`), WebSocket 8765 and TCP 9000,
   and stores data in `chat.db`.
2. **Find the laptop's IP**: `ipconfig` (Windows) or `ip addr` / `ifconfig`
   (macOS/Linux). Allow Python through the firewall on private networks.
3. **Phones** (same Wi-Fi): open `http://<laptop-ip>:8000/`, create an account,
   and chat.
4. **Stats page**: open `http://<laptop-ip>:8000/stats.html` on the laptop.
5. **Terminal client over TCP** (second protocol):
   ```
   python client.py <laptop-ip> --protocol tcp
   ```
6. **Performance tests**: see [`perf/README.md`](perf/README.md), for example:
   ```
   python perf/protocol_compare.py --host <laptop-ip>
   ```

If the server's built-in HTTP server isn't running, you can serve the web
client separately with `python -m http.server 8001 --directory client` and open
`http://<laptop-ip>:8001/` instead. The page always connects to port 8765 on
the same host.

## Demo

See [`docs/demo-checklist.md`](docs/demo-checklist.md) for the step-by-step
evaluation demo, in rubric order.
