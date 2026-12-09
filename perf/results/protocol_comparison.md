# WebSocket vs TCP - 2026-12-06 14:58

Server `localhost`, 200 latency samples and a 1000-message burst per row.

| Protocol | Msg size | Latency mean | Median | p95 | Throughput | Lost | Duplicates | Bytes sent / msg |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| WebSocket | 32 B | 2.04 ms | 1.77 ms | 2.30 ms | 2326 msg/s | 0 | 0 | 104.2 |
| TCP | 32 B | 1.56 ms | 1.49 ms | 2.02 ms | 2471 msg/s | 0 | 0 | 105.2 |
| WebSocket | 1024 B | 1.71 ms | 1.62 ms | 2.16 ms | 1807 msg/s | 0 | 0 | 1096.2 |
| TCP | 1024 B | 1.55 ms | 1.47 ms | 2.29 ms | 2420 msg/s | 0 | 0 | 1097.2 |

Bytes sent / msg counts only the JSON payload written by the client (+1 newline for TCP). On the wire WebSocket adds a 6-14 byte frame header (2-10 B header + 4 B mask) to every client message; TCP framing adds just the newline.
