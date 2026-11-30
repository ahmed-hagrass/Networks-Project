"""Performance metric 1: message latency (task 6.1, owner: Ahmed / M2).

Two test users, A (sender) and B (receiver), connect to the server. A sends
COUNT messages, one at a time; for each one we record:

  - end-to-end latency : A sends  -> B receives the "msg" broadcast   (what a user feels)
  - ack round-trip     : A sends  -> A receives the server's "ack"    (client <-> server only)

Both users run in this one process, so both timestamps come from the same
clock (time.perf_counter) — no clock synchronisation is needed.

Usage (server must be running):
  python perf/latency_test.py                         # WebSocket, localhost
  python perf/latency_test.py --proto tcp             # raw TCP
  python perf/latency_test.py --host 192.168.1.20 --count 500 --label far-from-router

Run it from a second laptop on the Wi-Fi to include real network delay
(e.g. once near the router and once far away, for the "network conditions" metric).
Results are appended to perf/results/latency.csv.
"""
import argparse
import asyncio
import csv
import os
import statistics
import time
from datetime import datetime

from chatclient import ChatClient, new_cid

RESULTS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "results")


def summarize(values_ms):
    """mean / median / p95 / min / max of a list of milliseconds."""
    v = sorted(values_ms)
    if not v:
        return {"n": 0}
    p95 = v[min(len(v) - 1, int(round(0.95 * (len(v) - 1))))]
    return {"n": len(v), "mean": statistics.fmean(v), "median": statistics.median(v),
            "p95": p95, "min": v[0], "max": v[-1],
            "stdev": statistics.stdev(v) if len(v) > 1 else 0.0}


async def make_pair(proto, host, chat, ws_port, tcp_port):
    """Connect and log in sender A and receiver B; both join the test chat."""
    tag = os.urandom(3).hex()
    a = ChatClient(proto, host, ws_port, tcp_port)
    b = ChatClient(proto, host, ws_port, tcp_port)
    await a.open()
    await b.open()
    # Server usernames: 2-20 letters, digits or "_" (core.py), e.g. "perfA_ws_1a2b3c".
    await a.login(f"perfA_{proto}_{tag}")
    await b.login(f"perfB_{proto}_{tag}")
    chat_a = await a.join(chat)
    await b.join(chat_a)
    return a, b, chat_a


async def measure_latency(proto="ws", host="localhost", count=200, interval=0.02,
                          size=32, chat="#perf", ws_port=8765, tcp_port=9000):
    """Send `count` messages one by one. Returns lists of latencies in ms."""
    a, b, chat = await make_pair(proto, host, chat, ws_port, tcp_port)
    text = "x" * size
    e2e, ack = [], []
    lost = 0
    try:
        for _ in range(count):
            cid = new_cid()
            t0 = time.perf_counter()
            await a.send_text(chat, text, cid)
            try:
                t_ack, _ = await a.wait_for(lambda m: m.get("type") == "ack" and m.get("cid") == cid)
                t_recv, _ = await b.wait_for(lambda m: m.get("type") == "msg" and m.get("cid") == cid)
            except TimeoutError:
                lost += 1
                continue
            ack.append((t_ack - t0) * 1000)
            e2e.append((t_recv - t0) * 1000)
            await asyncio.sleep(interval)
    finally:
        await a.close()
        await b.close()
    return {"e2e_ms": e2e, "ack_ms": ack, "lost": lost, "chat": chat}


async def measure_throughput(proto="ws", host="localhost", count=1000, size=32,
                             chat="#perf", ws_port=8765, tcp_port=9000):
    """A fires `count` messages back-to-back without waiting. We time how long
    until B has received all of them, and check for loss and duplicates."""
    a, b, chat = await make_pair(proto, host, chat, ws_port, tcp_port)
    text = "x" * size
    cids = [new_cid() for _ in range(count)]
    wanted = set(cids)
    got, dups = set(), 0
    try:
        t0 = time.perf_counter()
        for cid in cids:
            await a.send_text(chat, text, cid)
        t_last = t0
        deadline = t0 + max(10, count / 50)
        while len(got) < count and time.perf_counter() < deadline:
            try:
                t, m = await b.wait_for(lambda m: m.get("type") == "msg", timeout=deadline - time.perf_counter())
            except (TimeoutError, asyncio.TimeoutError):
                break
            cid = m.get("cid")
            if cid in got:
                dups += 1
            elif cid in wanted:
                got.add(cid)
                t_last = t
        elapsed = t_last - t0
        bytes_out = a.bytes_sent
    finally:
        await a.close()
        await b.close()
    return {"sent": count, "received": len(got), "lost": count - len(got), "duplicates": dups,
            "seconds": elapsed, "msgs_per_sec": len(got) / elapsed if elapsed > 0 else 0.0,
            "bytes_sent": bytes_out}


def save_rows(filename, rows):
    os.makedirs(RESULTS_DIR, exist_ok=True)
    path = os.path.join(RESULTS_DIR, filename)
    new = not os.path.exists(path)
    with open(path, "a", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        if new:
            w.writeheader()
        w.writerows(rows)
    return path


def fmt(s):
    if not s.get("n"):
        return "no samples"
    return (f"mean {s['mean']:.2f} ms | median {s['median']:.2f} | p95 {s['p95']:.2f} | "
            f"min {s['min']:.2f} | max {s['max']:.2f}  (n={s['n']})")


def main():
    ap = argparse.ArgumentParser(description="Measure message latency through the chat server.")
    ap.add_argument("--proto", choices=["ws", "tcp"], default="ws")
    ap.add_argument("--host", default="localhost")
    ap.add_argument("--ws-port", type=int, default=8765)
    ap.add_argument("--tcp-port", type=int, default=9000)
    ap.add_argument("--count", type=int, default=200, help="messages to send")
    ap.add_argument("--interval", type=float, default=0.02, help="pause between messages (s)")
    ap.add_argument("--size", type=int, default=32, help="message text length (chars)")
    ap.add_argument("--chat", default="#perf", help="chat to send in (keeps tests out of #general)")
    ap.add_argument("--label", default="", help="free text saved with the result, e.g. near-router")
    args = ap.parse_args()

    r = asyncio.run(measure_latency(args.proto, args.host, args.count, args.interval,
                                    args.size, args.chat, args.ws_port, args.tcp_port))
    e2e, ack = summarize(r["e2e_ms"]), summarize(r["ack_ms"])
    print(f"Protocol {args.proto.upper()} -> {args.host}  chat {r['chat']}  label '{args.label}'")
    print(f"  end-to-end (A -> server -> B): {fmt(e2e)}")
    print(f"  ack round-trip (A <-> server): {fmt(ack)}")
    print(f"  lost: {r['lost']}")
    if e2e.get("n"):
        path = save_rows("latency.csv", [{
            "time": datetime.now().isoformat(timespec="seconds"), "label": args.label,
            "proto": args.proto, "host": args.host, "count": args.count, "size": args.size,
            "e2e_mean_ms": round(e2e["mean"], 3), "e2e_median_ms": round(e2e["median"], 3),
            "e2e_p95_ms": round(e2e["p95"], 3), "e2e_max_ms": round(e2e["max"], 3),
            "ack_mean_ms": round(ack["mean"], 3), "lost": r["lost"],
        }])
        print(f"  saved to {path}")


if __name__ == "__main__":
    main()
