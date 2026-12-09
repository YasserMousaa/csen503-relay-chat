"""The heart of the server: who is online, and where each message must go.

The hub
  * keeps a registry of open connections, grouped by username (one user may
    be connected from several devices at the same time),
  * handles every decoded client message (auth, send, sync, ping),
  * stores chat messages and forwards them to every connection of every
    member of the conversation,
  * makes sure one broken socket never disturbs the others.

The hub only ever sees decoded Python dicts. It does not know or care
whether a client speaks the JSON or the binary protocol: each
ClientConnection encodes outgoing messages with its own protocol.

Reliability in one paragraph (no loss, no duplicates):
  1. The client gives each message a random id (cid) and keeps it in an
     "outbox" until the server acknowledges it.
  2. The server stores it (the database ignores a repeated cid), replies
     with an ack containing the message's global sequence number (seq), and
     forwards it to everyone in the conversation.
  3. A client that was offline reconnects and sends sync(last_seq); the
     server replays every message after that seq, then sync_done.
  4. Clients drop any msg whose seq they already have.
"""

import asyncio
import logging
import time
from collections import defaultdict

from .protocols import MAX_TEXT_LENGTH

log = logging.getLogger("chat.hub")


def error_message(code, text):
    return {"type": "error", "code": code, "text": text}


def msg_from_row(row):
    """Build the 'msg' message the clients receive from a database row."""
    message = {"type": "msg"}
    for key in ("seq", "cid", "conv", "sender", "text", "ts", "sent_at"):
        if row.get(key) is not None:
            message[key] = row[key]
    return message


class ClientConnection:
    """One open WebSocket, i.e. one browser tab on one phone."""

    def __init__(self, ws, protocol, remote, metrics):
        self.ws = ws
        self.protocol = protocol          # json_protocol or binary_protocol module
        self.remote = remote              # client IP address
        self.metrics = metrics
        self.username = None              # set after a successful 'auth'
        self.connected_at = time.time()
        self.rtt_ms = None                # latest round-trip time the client reported
        self.messages_sent = 0

    @property
    def label(self):
        return f"{self.username or '?'}@{self.remote}"

    async def send(self, message):
        """Encode `message` with this client's protocol and send it.

        Returns False instead of raising if the socket is already broken, so a
        dead phone can never crash a loop that is sending to many clients.
        """
        if self.ws.closed:
            return False
        data = self.protocol.encode(message)
        size = len(data) if isinstance(data, bytes) else len(data.encode("utf-8"))
        try:
            if self.protocol.IS_BINARY:
                await self.ws.send_bytes(data)
            else:
                await self.ws.send_str(data)
        except Exception as exc:  # reset by peer, closing transport, ...
            log.info("could not send to %s: %s", self.label, exc)
            return False
        self.metrics.frame_out(self.protocol.NAME, size)
        return True

    def info(self):
        """Row for the dashboard's 'connected clients' table."""
        return {
            "username": self.username,
            "protocol": self.protocol.NAME,
            "address": self.remote,
            "connected_s": round(time.time() - self.connected_at),
            "rtt_ms": None if self.rtt_ms is None else round(self.rtt_ms, 1),
            "messages_sent": self.messages_sent,
        }


class ChatHub:
    def __init__(self, db, metrics):
        self.db = db
        self.metrics = metrics
        self.connections = set()             # every open socket
        self.by_user = defaultdict(set)      # username -> set of authenticated sockets
        # Only one "store + forward" or "sync replay" runs at a time. This
        # guarantees every socket receives messages in increasing seq order,
        # which the client's last_seq bookkeeping relies on.
        self.delivery_lock = asyncio.Lock()

    # ------------------------------------------------------- connections

    def open(self, conn):
        self.connections.add(conn)
        self.metrics.connection_opened(conn.protocol.NAME)

    async def close(self, conn):
        """Forget a socket that has closed (cleanly or not)."""
        if conn not in self.connections:
            return
        self.connections.discard(conn)
        self.metrics.connection_closed(conn.protocol.NAME)
        if conn.username is None:
            return
        sockets = self.by_user.get(conn.username)
        went_offline = False
        if sockets is not None:
            sockets.discard(conn)
            if not sockets:
                del self.by_user[conn.username]
                went_offline = True
        log.info("[-] %s disconnected (%d connections left)", conn.label, len(self.connections))
        if went_offline:
            await self.broadcast_presence()

    def online_users(self):
        return sorted(self.by_user)

    def clients_info(self):
        return [conn.info() for conn in self.connections if conn.username]

    # ------------------------------------------------------- permissions

    def members_of(self, conv):
        """Usernames allowed in a conversation, or None if it does not exist."""
        if conv.startswith("dm:"):
            parts = conv.split(":")
            if len(parts) != 3:
                return None
            first, second = parts[1], parts[2]
            if not first < second:  # ids are always written with names sorted
                return None
            if not (self.db.user_exists(first) and self.db.user_exists(second)):
                return None
            return [first, second]
        if conv.startswith("g:"):
            try:
                group_id = int(conv[2:])
            except ValueError:
                return None
            return self.db.group_members(group_id) or None
        return None

    # ------------------------------------------------------- dispatching

    async def handle(self, conn, message):
        """Route one decoded and validated client message."""
        kind = message["type"]
        if kind == "auth":
            await self.on_auth(conn, message)
            return
        if conn.username is None:
            await conn.send(error_message("not_authenticated", "Send an auth message first"))
            return
        handler = {"send": self.on_send, "sync": self.on_sync, "ping": self.on_ping}.get(kind)
        if handler is None:
            await conn.send(error_message("bad_type", f"Clients cannot send '{kind}' messages"))
            return
        await handler(conn, message)

    async def on_auth(self, conn, message):
        if conn.username is not None:
            await conn.send(error_message("already_authenticated", "This socket is already logged in"))
            return
        username = self.db.user_for_token(message["token"])
        if username is None:
            await conn.send(error_message("bad_token", "Your session expired, please log in again"))
            await conn.ws.close()
            return
        conn.username = username
        first_device = not self.by_user.get(username)
        self.by_user[username].add(conn)
        log.info("[+] %s connected using %s (%d connections)",
                 conn.label, conn.protocol.NAME, len(self.connections))
        await conn.send({"type": "auth_ok", "username": username, "protocol": conn.protocol.NAME})
        if first_device:
            await self.broadcast_presence()   # tell everyone, including this socket
        else:
            await conn.send({"type": "presence", "online": self.online_users()})

    async def on_send(self, conn, message):
        text = message["text"].strip()
        if not text or len(text) > MAX_TEXT_LENGTH:
            await conn.send(error_message("bad_text", f"Messages must be 1-{MAX_TEXT_LENGTH} characters"))
            return
        members = self.members_of(message["conv"])
        if members is None or conn.username not in members:
            await conn.send(error_message("forbidden", "You are not part of that conversation"))
            return

        started = time.perf_counter()
        async with self.delivery_lock:
            row, is_new = self.db.insert_message(
                cid=message["cid"], conv=message["conv"], sender=conn.username,
                text=text, ts=time.time() * 1000, sent_at=message.get("sent_at"),
            )
            # Always ack, even a duplicate: the client may have missed the first ack.
            await conn.send({"type": "ack", "cid": row["cid"], "seq": row["seq"], "ts": row["ts"]})
            if not is_new:
                self.metrics.duplicate_dropped()
                log.info("dropped duplicate %s from %s", row["cid"][:8], conn.label)
                return
            # Forward to every device of every member (the sender's other
            # devices too, so all of them show the same history).
            await self.deliver(members, msg_from_row(row))
        conn.messages_sent += 1
        self.metrics.chat_message(conn.protocol.NAME, (time.perf_counter() - started) * 1000)

    async def on_sync(self, conn, message):
        """Replay every message after last_seq that this user may see."""
        last_seq = message["last_seq"]
        async with self.delivery_lock:
            rows = self.db.messages_after(last_seq)
            top = self.db.max_seq()
            allowed = {}   # conv -> bool, so each conversation is checked once
            sent = 0
            for row in rows:
                conv = row["conv"]
                if conv not in allowed:
                    members = self.members_of(conv)
                    allowed[conv] = bool(members) and conn.username in members
                if not allowed[conv]:
                    continue
                if not await conn.send(msg_from_row(row)):
                    return  # socket died mid-sync; the client will sync again
                sent += 1
            await conn.send({"type": "sync_done", "last_seq": top, "count": sent})
        if sent:
            log.info("synced %d missed message(s) to %s", sent, conn.label)

    async def on_ping(self, conn, message):
        rtt = message.get("rtt")
        if rtt:
            conn.rtt_ms = float(rtt)
        await conn.send({"type": "pong", "t": message["t"]})

    # ------------------------------------------------------- fan-out

    async def deliver(self, usernames, message):
        """Send one message to every open socket of the given users."""
        targets = [conn for name in usernames for conn in self.by_user.get(name, ())]
        if targets:
            # Send to everyone concurrently. ClientConnection.send never
            # raises, so one broken phone cannot stop the others.
            await asyncio.gather(*(conn.send(message) for conn in targets))

    async def broadcast_presence(self):
        everyone = [name for name in self.by_user]
        await self.deliver(everyone, {"type": "presence", "online": self.online_users()})

    async def notify_group_added(self, group):
        await self.deliver(group["members"], {"type": "group_added", **group})
