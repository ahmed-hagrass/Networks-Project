"""Scalability test (task 6.1): how does latency change as more clients are connected?

For each N: connect N idle clients, then measure the delay between client A
sending a message and client B receiving it (all in #general, so the server
also sends every message to the N idle clients).
"""
import argparse
import asyncio
import math
import statistics
import time

from chatclient import ChatClient

CHAT = "#general"

async def join_general(c):
    """The server requires an explicit join before using #general."""
    await c.send_json({"type": "join", "chat": CHAT})
    _, m = await c.wait_for(lambda m: m.get("type") in ("joined", "error"), timeout=5)
    if m["type"] == "error":
        raise RuntimeError(f"join failed: {m.get('text')}")


async def connect_many(proto, host, names, batch=10):
    """Connect, log in and join #general, a few clients at a time."""
    clients = []
    for i in range(0, len(names), batch):
        group = [ChatClient(proto, host) for _ in names[i:i + batch]]
        await asyncio.gather(*(c.open() for c in group))
        await asyncio.gather(*(c.login(n) for c, n in zip(group, names[i:i + batch])))
        await asyncio.gather(*(join_general(c) for c in group))
        clients.extend(group)
    return clients


def p95(values):
    s = sorted(values)
    return s[max(0, math.ceil(0.95 * len(s)) - 1)]


async def run_one(proto, host, n, samples, run_id):
    idle_names = [f"idle{run_id}_{n}_{i}" for i in range(n)]
    idle = await connect_many(proto, host, idle_names)
    a, b = await connect_many(proto, host, [f"a{run_id}_{n}", f"b{run_id}_{n}"])
    latencies, lost = [], 0
    try:
        for k in range(samples):
            text = f"probe-{run_id}-{n}-{k}"
            t0 = time.perf_counter()
            await a.send_text(CHAT, text)
            try:
                t1, _ = await b.wait_for(
                    lambda m: m.get("type") == "msg" and m.get("text") == text, timeout=5)
                latencies.append((t1 - t0) * 1000)   # milliseconds
            except TimeoutError:
                lost += 1
            await asyncio.sleep(0.05)
    finally:
        for c in idle + [a, b]:
            await c.close()
    return latencies, lost


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("host", nargs="?", default="localhost")
    ap.add_argument("--protocol", choices=["ws", "tcp"], default="ws")
    ap.add_argument("--samples", type=int, default=50)
    ap.add_argument("--sizes", type=int, nargs="+", default=[1, 10, 25, 50, 100])
    args = ap.parse_args()

    run_id = int(time.time()) % 1000000
    print(f"Protocol: {args.protocol}, samples per N: {args.samples}\n")
    print("| N | mean (ms) | median (ms) | p95 (ms) | lost |")
    print("|---|-----------|-------------|----------|------|")
    for n in args.sizes:
        lat, lost = await run_one(args.protocol, args.host, n, args.samples, run_id)
        if lat:
            print(f"| {n} | {statistics.mean(lat):.2f} | {statistics.median(lat):.2f} "
                  f"| {p95(lat):.2f} | {lost} |", flush=True)
        else:
            print(f"| {n} | - | - | - | {lost} |", flush=True)


asyncio.run(main())