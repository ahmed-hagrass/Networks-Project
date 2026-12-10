# Performance tests (task 6.1)

The report needs **three performance metrics**. Split between M2 (Ahmed) and M4 (Malak):

| # | Metric | Script | Owner |
|---|--------|--------|-------|
| 1 | **Latency** – avg time from sender to recipient | `latency_test.py` | Ahmed |
| 2 | **Protocol comparison** – WebSocket vs TCP (latency, throughput, overhead) | `protocol_compare.py` | Ahmed |
| 3 | **Network conditions** – near vs far from the Wi-Fi router (reuses `latency_test.py` with `--label`) | `latency_test.py` | Ahmed |
| 4 | **Scalability** – latency vs number of connected clients | `scalability_test.py` | Malak |

`chatclient.py` is a tiny client for WebSocket **and** TCP that all the scripts use,
so the two protocols are measured with exactly the same code. Malak's
`scalability_test.py` reuses it: it keeps N idle clients connected and
measures A→B latency between two more.

`rubric_check.py` is not a performance test: it replays the TA's steps from the
grading rubric (see below).

## Setup

```
pip install websockets
```

Start the server (WebSocket on 8765, TCP on 9000), then run from the repo root:

```
python perf/latency_test.py                    # WebSocket latency, localhost
python perf/latency_test.py --proto tcp        # TCP latency
python perf/protocol_compare.py                # full WS vs TCP table
```

Every script has `--help`. Results go to `perf/results/` (CSV + a Markdown
table you can paste into the report).

## How each metric is measured

- **Latency:** two test users A and B log in. A sends one message, we wait
  until B receives the broadcast, then send the next. Both users live in the
  same Python process, so the start and end times come from the same clock
  (`time.perf_counter`) and no clock sync is needed. We also record the
  **ack round-trip** (A → server → A) to separate server time from fan-out.
  Reported: mean, median, p95, min, max, lost.
- **Protocol comparison:** for each protocol and message size (32 B, 1 KB):
  the latency test above, plus a **burst** of 1000 messages sent back-to-back
  to measure throughput (msgs/s until B has all of them). The burst also
  counts **lost** and **duplicate** messages — both must be 0, which is a
  direct check of two grading points.
- **Network conditions:** run the latency test from a second laptop on the
  Wi-Fi, once next to the router and once far away:
  ```
  python perf/latency_test.py --host <server-ip> --count 300 --label near-router
  python perf/latency_test.py --host <server-ip> --count 300 --label far-router
  ```
  Both rows land in `perf/results/latency.csv` for comparison.

## Notes

- Tests log in as `perfA_…` / `perfB_…` users (usernames may only contain letters, digits and `_`) and send in the `#perf` group,
  so they don't spam `#general` (falls back to `#general` if the server has no
  groups yet). Don't run them during the demo.
- Tests send `last_seq` = 10¹² at login so old history isn't replayed into the timing.
- The burst test once caught a real bug in a test server: replaying a group's
  history on `join` while new messages arrive sent some messages twice. The
  server must replay a **snapshot** of history (or dedupe by `seq`) — keep this
  in mind for `join` in `core.py`.

## Results so far

**Baseline on one laptop (localhost)**, `protocol_compare.py`, 200 latency samples and a 1000-message burst per row
(full output in `results/protocol_comparison.md`):

| Protocol | Msg size | Latency mean | p95 | Throughput | Lost | Duplicates | Bytes / msg |
|---|---:|---:|---:|---:|---:|---:|---:|
| WebSocket | 32 B | 2.04 ms | 2.30 ms | 2326 msg/s | 0 | 0 | 104 + 6–14 header |
| TCP | 32 B | 1.56 ms | 2.02 ms | 2471 msg/s | 0 | 0 | 105 |
| WebSocket | 1024 B | 1.71 ms | 2.16 ms | 1807 msg/s | 0 | 0 | 1096 + 6–14 header |
| TCP | 1024 B | 1.55 ms | 2.29 ms | 2420 msg/s | 0 | 0 | 1097 |

**Scalability** (Malak, `scalability_test.py`, WebSocket, 50 samples per N, one laptop):

| Clients (N) | 1 | 10 | 25 | 50 | 100 |
|---|---:|---:|---:|---:|---:|
| Mean | 8.60 ms | 9.33 ms | 8.42 ms | 10.59 ms | 11.16 ms |
| p95 | 19.69 ms | 20.25 ms | 15.81 ms | 20.56 ms | 19.95 ms |
| Lost | 0 | 0 | 0 | 0 | 0 |

## Results over real Wi-Fi

Home Wi-Fi: server on laptop 1 (192.168.1.8), tests on laptop 2. 200–300
samples per row. No message was lost or duplicated in any run. These are the
numbers in the design document.

**1. Latency** (`latency_test.py --host <laptop-ip> --count 300`, WebSocket, 32 B)

| Path | Mean | Median | p95 | Max | Lost |
|---|---:|---:|---:|---:|---:|
| Wi-Fi, A→server→B | 35.8 ms | 25.3 ms | 98.0 ms | 301 ms | 0 |
| Localhost baseline | 2.0 ms | 1.8 ms | 2.3 ms | – | 0 |

**2. Protocol comparison** (`protocol_compare.py --host <laptop-ip>`)

| Protocol | Size | Mean local | Mean Wi-Fi | p95 Wi-Fi | Burst local | Burst Wi-Fi | Lost/Dup |
|---|---:|---:|---:|---:|---:|---:|---:|
| WebSocket | 32 B | 2.04 ms | 27.66 ms | 42.38 ms | 2326 msg/s | 246 msg/s | 0 / 0 |
| TCP | 32 B | 1.56 ms | 27.49 ms | 42.25 ms | 2471 msg/s | 250 msg/s | 0 / 0 |
| WebSocket | 1 KB | 1.71 ms | 27.63 ms | 42.03 ms | 1807 msg/s | 237 msg/s | 0 / 0 |
| TCP | 1 KB | 1.55 ms | 35.08 ms | 55.22 ms | 2420 msg/s | 127 msg/s | 0 / 0 |

**3. Network conditions** (`latency_test.py --label near-router` / `--label far-router`)

| Position | Mean | Median | p95 | Max | Lost |
|---|---:|---:|---:|---:|---:|
| Near: 1 m, same room | 70.5 ms* | 28.8 ms | 113.9 ms | 2838 ms | 0 |
| Far: 4 walls away | 46.5 ms | 33.5 ms | 104.4 ms | 549 ms | 0 |

\* One 2.8 s stall inflated the near mean, so compare medians: far is about 16% slower.

What the numbers show:
- End-to-end latency is A → server → B, timed in one process with one clock (no clock sync needed).
- The burst test checks two grading points directly: lost = 0 and duplicates = 0.
- On localhost TCP is slightly faster (only a newline per message; WebSocket adds a 6–14 byte frame header and a mask). Over Wi-Fi the radio dominates and the gap disappears.

## Rubric check (`rubric_check.py`)

```
python perf/rubric_check.py
```

Starts its own server on a throw-away database (your `chat.db` is never
touched; ports 8000, 8765 and 9000 must be free), then replays every technical
item and both graded features of the V1 rubric with simulated phones and prints
PASS/FAIL per check (35 checks). Airplane mode is simulated with a small proxy
that silently drops every byte and then resets the phone's side, the way a
phone's OS does when the network comes back. It covers: all clients connect,
instant sync, live metrics, encapsulation, no loss / no duplication (both
scenarios), simultaneous clients, bi-directional exchange, both protocols with
an airplane-mode reconnect, graceful close (count drops within ~10 s), accounts
and persistence (including a server restart) and group chat.
