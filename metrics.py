"""metrics.py - live server statistics for the stats page.

server.py calls the small functions below on every event (a connection
opens or closes, a message comes in or goes out). snapshot() turns the
counters into one dict; the server sends it as {"type": "stats"} and
client/stats.html redraws it every second, without a page reload.
Counters are kept per protocol ("ws" or "tcp") so both can be compared.
"""
import time
from collections import deque, defaultdict

WINDOW = 10.0            # seconds used for "per second" rates
MAX_LATENCY_SAMPLES = 1000   # keep only the newest samples (bounded memory)

_start = time.time()                # when the server started (for uptime)
_active = defaultdict(int)          # currently open connections, per protocol
_total_conns = 0                    # every login since the server started
_peak_conns = 0                     # highest number open at the same time
_msgs_in = 0                        # messages received from clients
_msgs_out = 0                       # messages sent to clients
_bytes_in = 0
_bytes_out = 0
_errors = 0                         # error replies sent (bad JSON, wrong password, ...)
_per_proto = defaultdict(lambda: {"msgs_in": 0, "msgs_out": 0,
                                  "bytes_in": 0, "bytes_out": 0})
_events_in = deque()                # (timestamp, nbytes) inside the window
_events_out = deque()
_latencies = deque(maxlen=MAX_LATENCY_SAMPLES)


def _trim(events, now):
    """Drop events older than WINDOW seconds (keeps memory bounded)."""
    cutoff = now - WINDOW
    while events and events[0][0] < cutoff:
        events.popleft()


def conn_opened(proto="ws"):
    """A client logged in: one more active connection."""
    global _total_conns, _peak_conns
    _active[proto] += 1
    _total_conns += 1
    _peak_conns = max(_peak_conns, sum(_active.values()))


def conn_closed(proto="ws"):
    """A client disconnected (closed, crashed or timed out by keepalive)."""
    if _active[proto] > 0:
        _active[proto] -= 1


def msg_in(nbytes, proto="ws"):
    """Count one message of nbytes received from a client."""
    global _msgs_in, _bytes_in
    now = time.time()
    _msgs_in += 1
    _bytes_in += nbytes
    _per_proto[proto]["msgs_in"] += 1
    _per_proto[proto]["bytes_in"] += nbytes
    _events_in.append((now, nbytes))
    _trim(_events_in, now)          # trim on write, not only when stats is read


def msg_out(nbytes, proto="ws"):
    """Count one message of nbytes sent to a client."""
    global _msgs_out, _bytes_out
    now = time.time()
    _msgs_out += 1
    _bytes_out += nbytes
    _per_proto[proto]["msgs_out"] += 1
    _per_proto[proto]["bytes_out"] += nbytes
    _events_out.append((now, nbytes))
    _trim(_events_out, now)


def error():
    """Count one error reply."""
    global _errors
    _errors += 1


def record_latency(ms):
    """Store one latency sample in milliseconds (oldest dropped after 1000)."""
    _latencies.append(ms)


def _rate(events):
    """(msgs/s, bytes/s) over the last WINDOW seconds."""
    now = time.time()
    _trim(events, now)
    span = min(WINDOW, max(now - _start, 1e-6))
    return len(events) / span, sum(n for _, n in events) / span


def _percentile(sorted_vals, p):
    """Value below which p% of the sorted samples fall (p=50 is the median)."""
    if not sorted_vals:
        return 0.0
    i = min(len(sorted_vals) - 1, int(round(p / 100 * (len(sorted_vals) - 1))))
    return sorted_vals[i]


def snapshot():
    """JSON-serialisable view of all metrics."""
    in_mps, in_bps = _rate(_events_in)
    out_mps, out_bps = _rate(_events_out)
    lat = sorted(_latencies)
    return {
        "uptime_s": round(time.time() - _start, 1),
        "active_connections": sum(_active.values()),
        "active_by_protocol": dict(_active),
        "peak_connections": _peak_conns,
        "total_connections": _total_conns,
        "messages_in": _msgs_in,
        "messages_out": _msgs_out,
        "bytes_in": _bytes_in,
        "bytes_out": _bytes_out,
        "rate": {
            "window_s": WINDOW,
            "msgs_in_per_s": round(in_mps, 2),
            "msgs_out_per_s": round(out_mps, 2),
            "bytes_in_per_s": round(in_bps, 1),
            "bytes_out_per_s": round(out_bps, 1),
        },
        "latency_ms": {
            "samples": len(lat),
            "avg": round(sum(lat) / len(lat), 3) if lat else 0.0,
            "p50": round(_percentile(lat, 50), 3),
            "p95": round(_percentile(lat, 95), 3),
            "max": round(lat[-1], 3) if lat else 0.0,
        },
        "errors": _errors,
        "per_protocol": {k: dict(v) for k, v in _per_proto.items()},
    }