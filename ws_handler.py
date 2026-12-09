"""The WebSocket endpoint (/ws): one coroutine per connected phone.

Layers, from bottom to top, for every phone:
  1. TCP connection (opened by the browser; the OS and aiohttp handle it).
  2. HTTP request with "Upgrade: websocket", turning the TCP connection into
     a WebSocket. In that same handshake the browser lists the sub-protocol
     it wants (Sec-WebSocket-Protocol: chat.json.v1 or chat.bin.v1) and the
     server agrees to one. That choice is how a client picks protocol A or B.
  3. Frames: each frame is decoded with the chosen protocol, validated, and
     handed to the ChatHub.

aiohttp runs each connection as its own coroutine on one asyncio event loop,
so many phones are served at the same time without threads.
"""

import logging

from aiohttp import WSMsgType, web

from .chat_hub import ClientConnection, error_message
from .context import HUB, METRICS
from .protocols import DEFAULT_PROTOCOL, PROTOCOLS, ProtocolError, validate

log = logging.getLogger("chat.ws")

HEARTBEAT_SECONDS = 15        # server pings each socket; no answer -> it is closed
MAX_FRAME_BYTES = 64 * 1024


async def websocket_handler(request):
    hub = request.app[HUB]
    metrics = request.app[METRICS]

    ws = web.WebSocketResponse(
        protocols=tuple(PROTOCOLS),        # sub-protocols we are willing to speak
        heartbeat=HEARTBEAT_SECONDS,       # detects phones that vanished without closing
        max_msg_size=MAX_FRAME_BYTES,
    )
    await ws.prepare(request)              # completes the HTTP -> WebSocket upgrade

    protocol = PROTOCOLS.get(ws.ws_protocol, DEFAULT_PROTOCOL)
    conn = ClientConnection(ws, protocol, request.remote or "?", metrics)
    hub.open(conn)
    log.info("socket opened from %s (%s)", conn.remote, protocol.NAME)

    try:
        async for frame in ws:
            if frame.type == WSMsgType.TEXT:
                size = len(frame.data.encode("utf-8"))
            elif frame.type == WSMsgType.BINARY:
                size = len(frame.data)
            else:
                continue  # ERROR frames: the loop ends on its own right after
            metrics.frame_in(protocol.NAME, size)

            # Decode + validate. A bad frame gets an error reply but does NOT
            # close the connection.
            try:
                message = validate(protocol.decode(frame.data))
            except ProtocolError as exc:
                metrics.decode_error()
                await conn.send(error_message("bad_frame", str(exc)))
                continue

            try:
                await hub.handle(conn, message)
            except Exception:
                log.exception("error while handling %s from %s", message.get("type"), conn.label)
                await conn.send(error_message("server_error", "The server could not handle that message"))
    finally:
        # Runs however the socket ended: clean close, phone lost Wi-Fi,
        # heartbeat timeout... Other connections are unaffected.
        await hub.close(conn)
    return ws
