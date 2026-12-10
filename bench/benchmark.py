"""Performance measurements used in the report.

Run from the project folder:

    python -m bench.benchmark
        Starts its own server in a separate process with a temporary database,
        so your real chat history is never touched.

    python -m bench.benchmark --url http://192.168.1.9:8080
        Measures a server that is already running, e.g. from a second laptop
        over Wi-Fi (near vs. far from the router).

Results are written to docs/benchmark_results.md and docs/benchmark_results.json.

What is measured
  1. Latency        time from "send" at user A until user B receives the message
  2. Protocol       frame sizes and encode/decode cost, JSON vs binary
  3. Throughput     1000 messages fired back-to-back; also checks no loss / no duplicates
  4. Scalability    group fan-out latency with 2 ... 64 connected members
  5. History sync   time for a "new device" to download 1000 stored messages
  6. Catch-up       time for an offline user to receive 100 missed messages on reconnect

All clients run in this one process, so send and receive times come from
the same clock (time.perf_counter) and no clock synchronisation is needed.
"""

import argparse
import asyncio
import json
import os
import platform
import secrets
import socket
import statistics
import subprocess
import sys
import tempfile
import time
import timeit
from pathlib import Path

import aiohttp
from aiohttp import WSMsgType

from server.protocols import binary_protocol, json_protocol

ROOT = Path(__file__).resolve().parent.parent
PROTOCOLS = (json_protocol, binary_protocol)
LATENCY_TEXT = "See you at the lab at 3pm, ok?"
RUN_ID = secrets.token_hex(2)   # keeps usernames unique when measuring a shared server


def new_cid():
    return secrets.token_hex(16)


def summarize(samples_ms):
    ordered = sorted(samples_ms)
    return {
        "n": len(ordered),
        "avg": round(statistics.mean(ordered), 3),
        "p50": round(ordered[len(ordered) // 2], 3),
        "p95": round(ordered[int(len(ordered) * 0.95) - 1], 3),
        "max": round(ordered[-1], 3),
    }


# ------------------------------------------------------------------ client

class Peer:
    """One benchmark client: a WebSocket plus a background reader."""

    def __init__(self, session, base_url, username, protocol):
        self.session = session
        self.base_url = base_url
        self.username = username
        self.protocol = protocol
        self.token = None
        self.ws = None
        self.arrivals = {}      # cid -> time the msg arrived
        self.duplicates = 0     # msgs whose cid we had already received
        self.waiters = {}       # cid -> future resolved when that msg arrives
        self.inbox = asyncio.Queue()   # every other message type
        self.reader = None

    async def register(self):
        payload = {"username": self.username, "password": "bench1234"}
        async with self.session.post(f"{self.base_url}/api/register", json=payload) as response:
            if response.status == 409:
                async with self.session.post(f"{self.base_url}/api/login", json=payload) as login:
                    self.token = (await login.json())["token"]
            else:
                self.token = (await response.json())["token"]

    async def connect(self, sync_from=None):
        ws_url = self.base_url.replace("http", "ws", 1) + "/ws"
        self.ws = await self.session.ws_connect(ws_url, protocols=(self.protocol.SUBPROTOCOL,))
        self.reader = asyncio.create_task(self._read())
        await self.send({"type": "auth", "token": self.token})
        await self.expect("auth_ok")
        if sync_from is not None:
            await self.send({"type": "sync", "last_seq": sync_from})
            return await self.expect("sync_done")
        return None

    async def close(self):
        if self.ws is not None:
            await self.ws.close()
        if self.reader is not None:
            await asyncio.gather(self.reader, return_exceptions=True)

    async def send(self, message):
        data = self.protocol.encode(message)
        if self.protocol.IS_BINARY:
            await self.ws.send_bytes(data)
        else:
            await self.ws.send_str(data)

    async def _read(self):
        async for frame in self.ws:
            if frame.type not in (WSMsgType.TEXT, WSMsgType.BINARY):
                continue
            now = time.perf_counter()
            message = self.protocol.decode(frame.data)
            if message["type"] == "msg":
                cid = message["cid"]
                if cid in self.arrivals:
                    self.duplicates += 1
                    continue
                self.arrivals[cid] = now
                waiter = self.waiters.pop(cid, None)
                if waiter and not waiter.done():
                    waiter.set_result(now)
            else:
                await self.inbox.put(message)

    async def expect(self, kind, timeout=30):
        while True:
            message = await asyncio.wait_for(self.inbox.get(), timeout)
            if message["type"] == kind:
                return message

    def wait_for(self, cid):
        future = asyncio.get_running_loop().create_future()
        if cid in self.arrivals:
            future.set_result(self.arrivals[cid])
        else:
            self.waiters[cid] = future
        return future


class Bench:
    def __init__(self, base_url):
        self.base_url = base_url.rstrip("/")
        self.session = None
        self.counter = 0

    async def __aenter__(self):
        self.session = aiohttp.ClientSession()
        return self

    async def __aexit__(self, *exc):
        await self.session.close()

    async def peers(self, count, protocol=None, connect=True):
        """Create `count` users. protocol=None alternates JSON / binary."""
        made = []
        for _ in range(count):
            self.counter += 1
            chosen = protocol or PROTOCOLS[self.counter % 2]
            made.append(Peer(self.session, self.base_url, f"b{RUN_ID}_{self.counter}", chosen))
        await asyncio.gather(*(p.register() for p in made))
        if connect:
            await asyncio.gather(*(p.connect() for p in made))
        return made

    async def create_group(self, owner, members):
        async with self.session.post(
            f"{self.base_url}/api/groups",
            json={"name": f"bench {len(members) + 1}", "members": [m.username for m in members]},
            headers={"Authorization": f"Bearer {owner.token}"},
        ) as response:
            return (await response.json())["conv"]

    # ------------------------------------------------------------- tests

    async def latency(self, protocol, count=300, *, group=False):
        sender, receiver = await self.peers(2, protocol)
        conv = "dm:" + ":".join(sorted((sender.username, receiver.username)))
        if group:
            conv = await self.create_group(sender, [receiver])
            await asyncio.gather(sender.expect("group_added"), receiver.expect("group_added"))
        samples = []
        for _ in range(count):
            cid = new_cid()
            arrived = receiver.wait_for(cid)
            started = time.perf_counter()
            await sender.send({"type": "send", "cid": cid, "conv": conv, "text": LATENCY_TEXT})
            samples.append((await arrived - started) * 1000)
        await asyncio.gather(sender.close(), receiver.close())
        return summarize(samples[10:])   # first 10 are warm-up

    async def throughput(self, protocol, count=1000):
        sender, receiver = await self.peers(2, protocol)
        conv = "dm:" + ":".join(sorted((sender.username, receiver.username)))
        cids = [new_cid() for _ in range(count)]
        waits = [receiver.wait_for(cid) for cid in cids]
        started = time.perf_counter()
        for i, cid in enumerate(cids):
            await sender.send({"type": "send", "cid": cid, "conv": conv, "text": f"burst {i}"})
        # resend 50 messages to prove the server drops duplicates
        for cid in cids[:50]:
            await sender.send({"type": "send", "cid": cid, "conv": conv, "text": "resend"})
        await asyncio.gather(*waits)
        elapsed = time.perf_counter() - started
        await asyncio.sleep(0.3)   # give any (wrong) duplicate time to show up
        result = {
            "messages": count,
            "seconds": round(elapsed, 3),
            "messages_per_s": round(count / elapsed),
            "received": len(receiver.arrivals),
            "lost": count - len(receiver.arrivals),
            "duplicates_seen_by_receiver": receiver.duplicates,
            "deliberate_resends": 50,
        }
        await asyncio.gather(sender.close(), receiver.close())
        return result

    async def scalability(self, sizes=(2, 4, 8, 16, 32, 64), rounds=30):
        results = []
        for size in sizes:
            members = await self.peers(size)
            sender, others = members[0], members[1:]
            conv = await self.create_group(sender, others)
            for peer in members:
                await peer.expect("group_added")
            samples = []
            for _ in range(rounds):
                cid = new_cid()
                waits = [peer.wait_for(cid) for peer in others]
                started = time.perf_counter()
                await sender.send({"type": "send", "cid": cid, "conv": conv, "text": LATENCY_TEXT})
                arrivals = await asyncio.gather(*waits)
                samples.append((max(arrivals) - started) * 1000)   # until the LAST member has it
            results.append({"members": size, **summarize(samples[3:])})
            await asyncio.gather(*(p.close() for p in members))
        return results

    async def history_sync(self, protocol, count=1000):
        writer, reader = await self.peers(2, protocol)
        conv = "dm:" + ":".join(sorted((writer.username, reader.username)))
        cids = [new_cid() for _ in range(count)]
        waits = [reader.wait_for(cid) for cid in cids]
        for i, cid in enumerate(cids):
            await writer.send({"type": "send", "cid": cid, "conv": conv, "text": f"history message {i}"})
        await asyncio.gather(*waits)
        await reader.close()

        # A brand-new device for the reader: knows nothing (last_seq = 0).
        device = Peer(self.session, self.base_url, reader.username, protocol)
        device.token = reader.token
        started = time.perf_counter()
        done = await device.connect(sync_from=0)
        elapsed = (time.perf_counter() - started) * 1000
        result = {"messages": done["count"], "ms": round(elapsed, 1),
                  "complete": len(device.arrivals) >= count}
        await asyncio.gather(writer.close(), device.close())
        return result

    async def catch_up(self, protocol, missed=100):
        sender, receiver = await self.peers(2, protocol)
        conv = "dm:" + ":".join(sorted((sender.username, receiver.username)))
        cid = new_cid()
        await sender.send({"type": "send", "cid": cid, "conv": conv, "text": "before going offline"})
        await receiver.wait_for(cid)
        await receiver.close()

        # The receiver's phone remembers the last seq it saw, like the real client does.
        seen = Peer(self.session, self.base_url, receiver.username, protocol)
        seen.token = receiver.token
        last_seq = (await seen.connect(sync_from=0))["last_seq"]
        await seen.close()

        cids = [new_cid() for _ in range(missed)]
        for i, item in enumerate(cids):
            await sender.send({"type": "send", "cid": item, "conv": conv, "text": f"missed {i}"})
            await sender.expect("ack")

        back = Peer(self.session, self.base_url, receiver.username, protocol)
        back.token = receiver.token
        started = time.perf_counter()
        done = await back.connect(sync_from=last_seq)
        elapsed = (time.perf_counter() - started) * 1000
        result = {"missed": missed, "received": done["count"], "ms": round(elapsed, 1),
                  "all_present": set(cids) <= set(back.arrivals), "duplicates": back.duplicates}
        await asyncio.gather(sender.close(), back.close())
        return result


# ------------------------------------------------------------------ offline measurements

def frame_sizes():
    cid = "0123456789abcdef0123456789abcdef"
    samples = {
        "send (30-char text)": {"type": "send", "cid": cid, "conv": "dm:alice:bob",
                                "text": "See you at the lab at 3pm, ok?", "sent_at": 1764670000123},
        "msg (30-char text)": {"type": "msg", "seq": 1234, "cid": cid, "conv": "dm:alice:bob", "sender": "alice",
                               "text": "See you at the lab at 3pm, ok?", "ts": 1764670000150.5, "sent_at": 1764670000123},
        "ack": {"type": "ack", "cid": cid, "seq": 1234, "ts": 1764670000150.5},
        "ping": {"type": "ping", "t": 123456.789, "rtt": 4.2},
        "presence (4 users)": {"type": "presence", "online": ["alice", "bob", "carol", "dave"]},
    }
    rows = []
    for label, message in samples.items():
        json_bytes = len(json_protocol.encode(message).encode("utf-8"))
        binary_bytes = len(binary_protocol.encode(message))
        rows.append({"message": label, "json_bytes": json_bytes, "binary_bytes": binary_bytes,
                     "saving_percent": round(100 * (1 - binary_bytes / json_bytes))})

    message = samples["msg (30-char text)"]
    loops = 20000
    cpu = {}
    for protocol in PROTOCOLS:
        encoded = protocol.encode(message)
        encode_s = timeit.timeit(lambda: protocol.encode(message), number=loops)
        decode_s = timeit.timeit(lambda: protocol.decode(encoded), number=loops)
        cpu[protocol.NAME] = {"encode_us": round(encode_s / loops * 1e6, 2),
                              "decode_us": round(decode_s / loops * 1e6, 2)}
    return rows, cpu


# ------------------------------------------------------------------ server process

def free_port():
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


async def wait_until_up(url, seconds=20):
    deadline = time.time() + seconds
    async with aiohttp.ClientSession() as session:
        while time.time() < deadline:
            try:
                async with session.get(f"{url}/api/metrics") as response:
                    if response.status == 200:
                        return
            except aiohttp.ClientError:
                pass
            await asyncio.sleep(0.2)
    raise RuntimeError("server did not start")


# ------------------------------------------------------------------ report

def markdown(results):
    lines = ["# Benchmark results", "",
             f"- Measured: {results['when']}  ·  target: {results['target']}",
             f"- Machine: {results['machine']}", ""]

    lines += ["## 1. Latency (direct message, sender -> receiver, 290 messages)", "",
              "| Protocol | Average | Median | 95th percentile | Max |", "|---|---|---|---|---|"]
    for name, r in results["latency"].items():
        lines.append(f"| {name} | {r['avg']} ms | {r['p50']} ms | {r['p95']} ms | {r['max']} ms |")

    lines += ["", "## 2. Protocol comparison: frame size", "",
              "| Message | JSON bytes | Binary bytes | Binary saves |", "|---|---|---|---|"]
    for r in results["frame_sizes"]:
        lines.append(f"| {r['message']} | {r['json_bytes']} | {r['binary_bytes']} | {r['saving_percent']}% |")
    lines += ["", "Encode / decode cost of one `msg` (Python, average of 20,000 runs):", "",
              "| Protocol | Encode | Decode |", "|---|---|---|"]
    for name, r in results["cpu"].items():
        lines.append(f"| {name} | {r['encode_us']} µs | {r['decode_us']} µs |")

    lines += ["", "## Matched comparison: direct chat vs two-member group (290 samples each)",
              "", "| Protocol | Direct mean | Group mean |", "|---|---|---|"]
    for name, group in results["group_latency"].items():
        direct = results["latency"][name]
        lines.append(f"| {name} | {direct['avg']} ms | {group['avg']} ms |")

    lines += ["", "## 3. Throughput, loss and duplicates (1000 messages sent back-to-back + 50 deliberate resends)", "",
              "| Protocol | Time | Messages/s | Received | Lost | Duplicates shown |", "|---|---|---|---|---|---|"]
    for name, r in results["throughput"].items():
        lines.append(f"| {name} | {r['seconds']} s | {r['messages_per_s']} | {r['received']} | {r['lost']} | {r['duplicates_seen_by_receiver']} |")

    lines += ["", "## 4. Scalability: group fan-out latency (until the LAST member receives)", "",
              "| Group members | Average | Median | 95th percentile |", "|---|---|---|---|"]
    for r in results["scalability"]:
        lines.append(f"| {r['members']} | {r['avg']} ms | {r['p50']} ms | {r['p95']} ms |")

    lines += ["", "## 5. History download on a new device (1000 stored messages)", "",
              "| Protocol | Messages | Time | Complete |", "|---|---|---|---|"]
    for name, r in results["history_sync"].items():
        lines.append(f"| {name} | {r['messages']} | {r['ms']} ms | {'yes' if r['complete'] else 'NO'} |")

    lines += ["", "## 6. Offline catch-up (100 messages missed while offline)", "",
              "| Protocol | Missed | Received on reconnect | Time | All present | Duplicates |", "|---|---|---|---|---|---|"]
    for name, r in results["catch_up"].items():
        lines.append(f"| {name} | {r['missed']} | {r['received']} | {r['ms']} ms | {'yes' if r['all_present'] else 'NO'} | {r['duplicates']} |")
    return "\n".join(lines) + "\n"


async def run(url):
    results = {
        "when": time.strftime("%Y-%m-%d %H:%M"),
        "target": url,
        "machine": f"{platform.system()} {platform.release()}, {platform.processor() or platform.machine()}, "
                   f"Python {platform.python_version()}",
    }
    rows, cpu = frame_sizes()
    results["frame_sizes"], results["cpu"] = rows, cpu

    async with Bench(url) as bench:
        print("1/6 latency…")
        results["latency"] = {p.NAME: await bench.latency(p) for p in PROTOCOLS}
        results["group_latency"] = {p.NAME: await bench.latency(p, group=True) for p in PROTOCOLS}
        print("2/6 throughput…")
        results["throughput"] = {p.NAME: await bench.throughput(p) for p in PROTOCOLS}
        print("3/6 scalability…")
        results["scalability"] = await bench.scalability()
        print("4/6 history sync…")
        results["history_sync"] = {p.NAME: await bench.history_sync(p) for p in PROTOCOLS}
        print("5/6 offline catch-up…")
        results["catch_up"] = {p.NAME: await bench.catch_up(p) for p in PROTOCOLS}
    print("6/6 writing results")
    return results


def main():
    parser = argparse.ArgumentParser(description="Relay performance benchmark")
    parser.add_argument("--url", help="measure an already-running server, e.g. http://192.168.1.9:8080")
    parser.add_argument("--out", default=str(ROOT / "docs" / "benchmark_results"), help="output path without extension")
    args = parser.parse_args()

    server = None
    tmp = None
    url = args.url
    if url is None:
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        port = free_port()
        url = f"http://127.0.0.1:{port}"
        server = subprocess.Popen(
            [sys.executable, "-m", "server.main", "--host", "127.0.0.1", "--port", str(port),
             "--db", os.path.join(tmp.name, "bench.db"), "--quiet"],
            cwd=ROOT,
        )
    try:
        if server is not None:
            asyncio.run(wait_until_up(url))
        results = asyncio.run(run(url))
        if server is not None:
            results["target"] = "server on the same laptop (separate process, loopback network)"
    finally:
        if server is not None:
            server.terminate()
            server.wait(timeout=10)
        if tmp is not None:
            tmp.cleanup()

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.with_suffix(".json").write_text(json.dumps(results, indent=2), encoding="utf-8")
    out.with_suffix(".md").write_text(markdown(results), encoding="utf-8")
    print(markdown(results))
    print(f"Saved to {out.with_suffix('.md')}")


if __name__ == "__main__":
    main()
