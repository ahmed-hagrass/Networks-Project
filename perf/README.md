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
`scalability_test.py` (on her branch until the final merge) reuses it: it keeps
N idle clients connected and measures A→B latency between two more.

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

## Results still to fill in from the real Wi-Fi

Run on the laptop running the server and a second device on the same Wi-Fi.
Each script also writes these numbers to `perf/results/`.

**1. Latency** (`latency_test.py --host <laptop-ip> --count 300`)

| Protocol | Mean | Median | p95 | Lost |
|---|---:|---:|---:|---:|
| WebSocket | _ ms | _ ms | _ ms | _ |

**2. Protocol comparison** (`protocol_compare.py --host <laptop-ip>`; TCP needs the TCP server)

| Protocol | Msg size | Latency mean | Throughput | Lost | Duplicates | Bytes / msg |
|---|---:|---:|---:|---:|---:|---:|
| WebSocket | 32 B | _ ms | _ msg/s | _ | _ | _ |
| WebSocket | 1024 B | _ ms | _ msg/s | _ | _ | _ |
| TCP | 32 B | _ ms | _ msg/s | _ | _ | _ |
| TCP | 1024 B | _ ms | _ msg/s | _ | _ | _ |

**3. Network conditions** (`latency_test.py --label near-router` / `--label far-router`)

| Position | Mean | Median | p95 | Lost |
|---|---:|---:|---:|---:|
| Near router | _ ms | _ ms | _ ms | _ |
| Far from router | _ ms | _ ms | _ ms | _ |

Things to write next to the numbers:
- End-to-end latency is A → server → B, timed in one process with one clock (no clock sync needed); the ack round-trip separates server time from fan-out.
- The burst test checks two grading points directly: lost = 0 and duplicates = 0.
- WebSocket adds a 6–14 byte frame header to every client message; the TCP protocol only adds a newline.
