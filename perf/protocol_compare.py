"""Performance metric 2: WebSocket vs raw TCP (task 6.1, owner: Ahmed / M2).

The chat server speaks the same JSON messages over two application-layer
protocols (see client/PROTOCOL.md):
  - WebSocket (HTTP upgrade, then framed + masked messages)  -> used by phones
  - raw TCP with newline-delimited JSON                      -> tcp_client.py

For each protocol and each message size this script measures:
  - latency  : one message at a time, A -> server -> B   (mean / median / p95)
  - throughput: COUNT messages sent back-to-back; msgs/s until B has them all
  - loss and duplicates during the burst (should both be 0)

Usage (start the server first; a protocol with no listener is skipped):
  python perf/protocol_compare.py
  python perf/protocol_compare.py --protos ws
  python perf/protocol_compare.py --host 192.168.1.20 --sizes 32 1024 --count 300

Writes a Markdown table to perf/results/protocol_comparison.md (paste it into
the report) and the raw numbers to perf/results/protocol_comparison.csv.
"""
import argparse
import asyncio
import os
from datetime import datetime

from latency_test import RESULTS_DIR, measure_latency, measure_throughput, save_rows, summarize


async def reachable(host, port):
    """True if something is listening on host:port (checked before each protocol)."""
    try:
        _, w = await asyncio.wait_for(asyncio.open_connection(host, port), 3)
        w.close()
        return True
    except (OSError, asyncio.TimeoutError):
        return False


async def run(args):
    rows = []
    protos = []
    for proto in args.protos:
        port = args.ws_port if proto == "ws" else args.tcp_port
        if await reachable(args.host, port):
            protos.append(proto)
        else:
            print(f"[{proto.upper():3}] nothing listening on {args.host}:{port} - skipped")
    for size in args.sizes:
        for proto in protos:
            print(f"[{proto.upper():3}] size {size:5} B: latency...", end="", flush=True)
            lat = await measure_latency(proto, args.host, args.count, args.interval, size,
                                        args.chat, args.ws_port, args.tcp_port)
            s = summarize(lat["e2e_ms"])
            print(" throughput...", end="", flush=True)
            thr = await measure_throughput(proto, args.host, args.burst, size,
                                           args.chat, args.ws_port, args.tcp_port)
            print(" done")
            rows.append({
                "proto": proto, "size": size,
                "lat_mean_ms": round(s.get("mean", 0), 3), "lat_median_ms": round(s.get("median", 0), 3),
                "lat_p95_ms": round(s.get("p95", 0), 3), "lat_lost": lat["lost"],
                "burst": thr["sent"], "thr_msgs_per_sec": round(thr["msgs_per_sec"], 1),
                "burst_lost": thr["lost"], "burst_duplicates": thr["duplicates"],
                "client_bytes_per_msg": round(thr["bytes_sent"] / thr["sent"], 1),
            })
    return rows


def to_markdown(rows, args):
    out = [f"# WebSocket vs TCP - {datetime.now():%Y-%m-%d %H:%M}",
           "",
           f"Server `{args.host}`, {args.count} latency samples and a {args.burst}-message burst per row.",
           "",
           "| Protocol | Msg size | Latency mean | Median | p95 | Throughput | Lost | Duplicates | Bytes sent / msg |",
           "|---|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for r in rows:
        out.append(f"| {'WebSocket' if r['proto'] == 'ws' else 'TCP'} | {r['size']} B | "
                   f"{r['lat_mean_ms']:.2f} ms | {r['lat_median_ms']:.2f} ms | {r['lat_p95_ms']:.2f} ms | "
                   f"{r['thr_msgs_per_sec']:.0f} msg/s | {r['lat_lost'] + r['burst_lost']} | "
                   f"{r['burst_duplicates']} | {r['client_bytes_per_msg']} |")
    out += ["",
            "Bytes sent / msg counts only the JSON payload written by the client "
            "(+1 newline for TCP). On the wire WebSocket adds a 6-14 byte frame header "
            "(2-10 B header + 4 B mask) to every client message; TCP framing adds just the newline.",
            ""]
    return "\n".join(out)


def main():
    ap = argparse.ArgumentParser(description="Compare WebSocket and TCP performance.")
    ap.add_argument("--host", default="localhost")
    ap.add_argument("--ws-port", type=int, default=8765)
    ap.add_argument("--tcp-port", type=int, default=9000)
    ap.add_argument("--count", type=int, default=200, help="latency samples per protocol/size")
    ap.add_argument("--interval", type=float, default=0.01)
    ap.add_argument("--burst", type=int, default=1000, help="messages in the throughput burst")
    ap.add_argument("--sizes", type=int, nargs="+", default=[32, 1024], help="message sizes in chars")
    ap.add_argument("--chat", default="#perf")
    ap.add_argument("--protos", nargs="+", choices=["ws", "tcp"], default=["ws", "tcp"],
                    help="protocols to test (one whose server isn't running is skipped)")
    args = ap.parse_args()

    rows = asyncio.run(run(args))
    if not rows:
        raise SystemExit("No server reachable - start the chat server first.")
    md = to_markdown(rows, args)
    print()
    print(md)
    os.makedirs(RESULTS_DIR, exist_ok=True)
    with open(os.path.join(RESULTS_DIR, "protocol_comparison.md"), "w", encoding="utf-8") as f:
        f.write(md)
    save_rows("protocol_comparison.csv", [{"time": datetime.now().isoformat(timespec="seconds"),
                                           "host": args.host, **r} for r in rows])
    print(f"Saved to {RESULTS_DIR}")


if __name__ == "__main__":
    main()
