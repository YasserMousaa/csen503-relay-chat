"""Real-time server statistics, shown on the /dashboard page.

We count every WebSocket frame and byte going in and out, split by protocol,
plus chat messages, duplicates dropped, decoding errors and how long the
server takes to store + forward each message.

Once per second `tick()` turns the running totals into "per second" values
and keeps the last 60 seconds, so the dashboard can show live rates and a
small chart.
"""

import time
from collections import deque

PROTOCOL_NAMES = ("json", "binary")
_PER_PROTOCOL_KEYS = ("frames_in", "frames_out", "bytes_in", "bytes_out", "chat_messages", "connections")
_TOTAL_KEYS = (
    "frames_in", "frames_out", "bytes_in", "bytes_out", "chat_messages",
    "duplicates_dropped", "decode_errors", "connections_opened", "connections_closed",
)


class Metrics:
    def __init__(self):
        self.started_at = time.time()
        self.totals = dict.fromkeys(_TOTAL_KEYS, 0)
        self.per_protocol = {name: dict.fromkeys(_PER_PROTOCOL_KEYS, 0) for name in PROTOCOL_NAMES}
        self.processing_ms = deque(maxlen=500)  # store + forward time of recent messages
        self.history = deque(maxlen=60)          # one entry per second
        self._previous = self._rate_counters()

    # ---------------------------------------------------- recording events

    def frame_in(self, protocol, size):
        self.totals["frames_in"] += 1
        self.totals["bytes_in"] += size
        self.per_protocol[protocol]["frames_in"] += 1
        self.per_protocol[protocol]["bytes_in"] += size

    def frame_out(self, protocol, size):
        self.totals["frames_out"] += 1
        self.totals["bytes_out"] += size
        self.per_protocol[protocol]["frames_out"] += 1
        self.per_protocol[protocol]["bytes_out"] += size

    def chat_message(self, protocol, processing_ms):
        self.totals["chat_messages"] += 1
        self.per_protocol[protocol]["chat_messages"] += 1
        self.processing_ms.append(processing_ms)

    def duplicate_dropped(self):
        self.totals["duplicates_dropped"] += 1

    def decode_error(self):
        self.totals["decode_errors"] += 1

    def connection_opened(self, protocol):
        self.totals["connections_opened"] += 1
        self.per_protocol[protocol]["connections"] += 1

    def connection_closed(self, protocol):
        self.totals["connections_closed"] += 1
        self.per_protocol[protocol]["connections"] -= 1

    # ------------------------------------------------------- rates

    def _rate_counters(self):
        return {key: self.totals[key] for key in ("chat_messages", "frames_in", "frames_out", "bytes_in", "bytes_out")}

    def tick(self):
        """Called once per second by the server's background task."""
        now = self._rate_counters()
        delta = {key: now[key] - self._previous[key] for key in now}
        delta["t"] = time.time()
        self.history.append(delta)
        self._previous = now

    def rate(self, key, seconds=5):
        """Average per-second value of `key` over the last `seconds` seconds."""
        recent = list(self.history)[-seconds:]
        if not recent:
            return 0.0
        return sum(entry[key] for entry in recent) / len(recent)

    # ------------------------------------------------------- snapshot

    def snapshot(self, clients, online_users, stored_messages):
        """Everything the dashboard shows, as one JSON-friendly dict."""
        recent = list(self.processing_ms)
        return {
            "uptime_s": round(time.time() - self.started_at),
            "active_connections": len(clients),
            "online_users": online_users,
            "stored_messages": stored_messages,
            "rates": {
                "messages_per_s": round(self.rate("chat_messages"), 2),
                "frames_in_per_s": round(self.rate("frames_in"), 2),
                "frames_out_per_s": round(self.rate("frames_out"), 2),
                "bytes_in_per_s": round(self.rate("bytes_in"), 1),
                "bytes_out_per_s": round(self.rate("bytes_out"), 1),
            },
            "totals": dict(self.totals),
            "per_protocol": {name: dict(values) for name, values in self.per_protocol.items()},
            "processing_ms": {
                "avg": round(sum(recent) / len(recent), 3) if recent else None,
                "max": round(max(recent), 3) if recent else None,
            },
            "history": [
                {"messages": h["chat_messages"], "bytes_in": h["bytes_in"], "bytes_out": h["bytes_out"]}
                for h in self.history
            ],
            "clients": clients,
        }
