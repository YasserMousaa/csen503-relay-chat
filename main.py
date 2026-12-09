"""Starts the chat server.

Run from the project folder:
    python -m server.main                 (port 8080, database data/chat.db)
    python -m server.main --port 9000 --db data/other.db

Network / link layer notes:
  * We listen on 0.0.0.0, meaning "every network interface of this laptop",
    so phones on the same Wi-Fi (or the laptop's hotspot) can reach us.
  * Phones find the server by its LAN IP address. We work it out at start-up
    and print it together with a QR code, so nobody has to type it.
"""

import argparse
import asyncio
import contextlib
import logging
import socket
import sys
from pathlib import Path

import segno
from aiohttp import WSCloseCode, web

from . import http_api
from .chat_hub import ChatHub
from .context import DB, HUB, METRICS, SERVER_URL
from .database import Database
from .metrics import Metrics
from .ws_handler import websocket_handler

ROOT = Path(__file__).resolve().parent.parent
CLIENT_DIR = ROOT / "client"
DEFAULT_DB = ROOT / "data" / "chat.db"

log = logging.getLogger("chat")


# ------------------------------------------------------------- network helpers

def primary_lan_ip():
    """The IP address of the network interface used to reach other devices.

    'Connecting' a UDP socket sends no packet; it only makes the operating
    system pick the outgoing interface, whose address we then read.
    """
    probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        probe.connect(("10.255.255.255", 1))
        return probe.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        probe.close()


def other_lan_ips(primary):
    """Every other IPv4 address of this laptop (e.g. Wi-Fi and hotspot)."""
    try:
        infos = socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET)
    except OSError:
        return []
    found = {info[4][0] for info in infos}
    return sorted(ip for ip in found if ip != primary and not ip.startswith("127."))


# ------------------------------------------------------------- app factory

@web.middleware
async def no_cache(request, handler):
    """Make phones always fetch the newest page and scripts."""
    response = await handler(request)
    response.headers["Cache-Control"] = "no-cache"
    return response


def _page(filename):
    async def handler(request):
        return web.FileResponse(CLIENT_DIR / filename)
    return handler


async def _metrics_loop(app):
    """Every second: update rates. Every 10 seconds: print a stats line."""
    metrics, hub = app[METRICS], app[HUB]
    seconds = 0
    while True:
        await asyncio.sleep(1)
        metrics.tick()
        seconds += 1
        if seconds % 10 == 0 and hub.connections:
            log.info(
                "[stats] %d sockets | %d users online | %.1f msg/s | in %.1f KB/s | out %.1f KB/s",
                len(hub.connections), len(hub.by_user), metrics.rate("chat_messages"),
                metrics.rate("bytes_in") / 1024, metrics.rate("bytes_out") / 1024,
            )


async def _background(app):
    task = asyncio.create_task(_metrics_loop(app))
    yield
    task.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await task
    app[DB].close()


async def _close_sockets(app):
    for conn in list(app[HUB].connections):
        await conn.ws.close(code=WSCloseCode.GOING_AWAY, message=b"Server shutting down")


def create_app(db_path=DEFAULT_DB, server_url="http://127.0.0.1:8080"):
    """Build the web application (also used by the tests and the benchmark)."""
    app = web.Application(middlewares=[no_cache])
    db = Database(str(db_path))
    metrics = Metrics()
    app[DB] = db
    app[METRICS] = metrics
    app[HUB] = ChatHub(db, metrics)
    app[SERVER_URL] = server_url

    app.router.add_get("/", _page("index.html"))
    app.router.add_get("/dashboard", _page("dashboard.html"))
    app.router.add_get("/ws", websocket_handler)
    http_api.setup_routes(app)
    app.router.add_static("/static/", CLIENT_DIR)

    app.cleanup_ctx.append(_background)
    app.on_shutdown.append(_close_sockets)
    return app


# ------------------------------------------------------------- entry point

def _print_banner(url, port, extra_ips):
    line = "=" * 60
    print(line)
    print("  Relay chat server is running")
    print(f"  Phones: open  {url}")
    for ip in extra_ips:
        print(f"          or    http://{ip}:{port}")
    print(f"  Stats:  open  {url}/dashboard")
    print("  Stop:   press Ctrl+C")
    print(line)
    with contextlib.suppress(Exception):
        segno.make(url, error="m").terminal(compact=True)


def main():
    parser = argparse.ArgumentParser(description="Relay chat server")
    parser.add_argument("--host", default="0.0.0.0", help="interface to listen on (default: all)")
    parser.add_argument("--port", type=int, default=8080)
    parser.add_argument("--db", default=str(DEFAULT_DB), help="SQLite database file")
    parser.add_argument("--quiet", action="store_true", help="only print warnings")
    args = parser.parse_args()

    with contextlib.suppress(Exception):
        sys.stdout.reconfigure(encoding="utf-8")  # lets Windows print the QR code
    logging.basicConfig(
        level=logging.WARNING if args.quiet else logging.INFO,
        format="%(asctime)s  %(message)s",
        datefmt="%H:%M:%S",
    )
    logging.getLogger("aiohttp.access").setLevel(logging.WARNING)

    ip = primary_lan_ip()
    url = f"http://{ip}:{args.port}"
    app = create_app(args.db, url)
    if not args.quiet:
        _print_banner(url, args.port, other_lan_ips(ip))
    web.run_app(app, host=args.host, port=args.port, print=None)


if __name__ == "__main__":
    main()
