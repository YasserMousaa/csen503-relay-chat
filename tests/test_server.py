"""End-to-end tests: a real server, real WebSockets, both protocols.

These check the grading checklist items directly: multiple clients, two-way
messaging, offline sync, no loss, no duplicates, closed sockets handled,
group chat, accounts.

Run from the project folder:   python -m unittest -v
"""

import asyncio
import secrets
import tempfile
import unittest
from pathlib import Path

from aiohttp import WSMsgType
from aiohttp.test_utils import TestClient, TestServer

from server.main import create_app
from server.protocols import binary_protocol, json_protocol


def new_cid():
    return secrets.token_hex(16)


class Peer:
    """A test client: one WebSocket speaking one protocol."""

    def __init__(self, ws, protocol):
        self.ws = ws
        self.protocol = protocol
        self.buffer = []

    async def send(self, message):
        data = self.protocol.encode(message)
        if self.protocol.IS_BINARY:
            await self.ws.send_bytes(data)
        else:
            await self.ws.send_str(data)

    async def send_raw(self, data):
        if isinstance(data, bytes):
            await self.ws.send_bytes(data)
        else:
            await self.ws.send_str(data)

    async def _read_one(self, timeout):
        frame = await self.ws.receive(timeout=timeout)
        if frame.type not in (WSMsgType.TEXT, WSMsgType.BINARY):
            raise ConnectionError(f"socket closed ({frame.type})")
        return self.protocol.decode(frame.data)

    async def expect(self, kind, timeout=3.0):
        """Return the next message of type `kind`, keeping others for later."""
        for index, message in enumerate(self.buffer):
            if message["type"] == kind:
                return self.buffer.pop(index)
        loop = asyncio.get_running_loop()
        deadline = loop.time() + timeout
        while True:
            message = await self._read_one(max(0.01, deadline - loop.time()))
            if message["type"] == kind:
                return message
            self.buffer.append(message)

    async def nothing_more(self, kind, wait=0.3):
        """Assert no message of type `kind` arrives within `wait` seconds."""
        try:
            message = await self.expect(kind, timeout=wait)
        except asyncio.TimeoutError:
            return True
        raise AssertionError(f"unexpected {kind}: {message}")


class ServerTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.app = create_app(Path(self.tmp.name) / "test.db")
        self.client = TestClient(TestServer(self.app))
        await self.client.start_server()

    async def asyncTearDown(self):
        await self.client.close()
        self.tmp.cleanup()

    # -------------------------------------------------------- helpers

    async def register(self, username, password="pass1234"):
        response = await self.client.post("/api/register", json={"username": username, "password": password})
        self.assertEqual(response.status, 200, await response.text())
        return (await response.json())["token"]

    async def connect(self, token, protocol=json_protocol, sync_from=None):
        ws = await self.client.ws_connect("/ws", protocols=(protocol.SUBPROTOCOL,))
        self.assertEqual(ws.protocol, protocol.SUBPROTOCOL)
        peer = Peer(ws, protocol)
        await peer.send({"type": "auth", "token": token})
        await peer.expect("auth_ok")
        if sync_from is not None:
            await peer.send({"type": "sync", "last_seq": sync_from})
        return peer

    async def user(self, name, protocol=json_protocol):
        token = await self.register(name)
        return token, await self.connect(token, protocol, sync_from=0)

    async def metrics(self):
        return await (await self.client.get("/api/metrics")).json()

    # -------------------------------------------------------- accounts

    async def test_register_login_and_wrong_password(self):
        await self.register("alice", "secret1")
        bad = await self.client.post("/api/login", json={"username": "alice", "password": "nope"})
        self.assertEqual(bad.status, 401)
        good = await self.client.post("/api/login", json={"username": "ALICE ", "password": "secret1"})
        self.assertEqual(good.status, 200)
        taken = await self.client.post("/api/register", json={"username": "alice", "password": "xxxxx"})
        self.assertEqual(taken.status, 409)
        invalid = await self.client.post("/api/register", json={"username": "a!", "password": "xxxxx"})
        self.assertEqual(invalid.status, 400)

    async def test_bad_token_is_rejected(self):
        ws = await self.client.ws_connect("/ws", protocols=(json_protocol.SUBPROTOCOL,))
        peer = Peer(ws, json_protocol)
        await peer.send({"type": "auth", "token": "made-up"})
        self.assertEqual((await peer.expect("error"))["code"], "bad_token")

    async def test_must_authenticate_before_sending(self):
        ws = await self.client.ws_connect("/ws", protocols=(binary_protocol.SUBPROTOCOL,))
        peer = Peer(ws, binary_protocol)
        await peer.send({"type": "send", "cid": new_cid(), "conv": "dm:a:b", "text": "hi"})
        self.assertEqual((await peer.expect("error"))["code"], "not_authenticated")

    # -------------------------------------------------------- messaging

    async def test_two_way_messages_across_protocols(self):
        _, alice = await self.user("alice", json_protocol)
        _, bob = await self.user("bob", binary_protocol)
        await alice.expect("sync_done")
        await bob.expect("sync_done")

        cid = new_cid()
        await alice.send({"type": "send", "cid": cid, "conv": "dm:alice:bob", "text": "hi bob", "sent_at": 1.0})
        ack = await alice.expect("ack")
        received = await bob.expect("msg")
        self.assertEqual(ack["cid"], cid)
        self.assertEqual((received["sender"], received["text"], received["seq"]), ("alice", "hi bob", ack["seq"]))

        await bob.send({"type": "send", "cid": new_cid(), "conv": "dm:alice:bob", "text": "hi alice"})
        reply = None
        while reply is None or reply["sender"] != "bob":   # alice also gets a copy of her own message
            reply = await alice.expect("msg")
        self.assertEqual(reply["text"], "hi alice")

    async def test_exact_text_survives_delivery_and_replay(self):
        _, alice = await self.user("alice", json_protocol)
        bob_token, bob = await self.user("bob", binary_protocol)
        text = '  العربية "quotes" {braces}| \\ literal \\n and \\t\nsecond\tline  '
        conversation = "dm:alice:bob"

        for sender, receiver in ((alice, bob), (bob, alice)):
            cid = new_cid()
            await sender.send({"type": "send", "cid": cid, "conv": conversation, "text": text})
            await sender.expect("ack")
            received = await receiver.expect("msg")
            if received["cid"] != cid:  # skip the copy of their own previous send
                received = await receiver.expect("msg")
            self.assertEqual(received["cid"], cid)
            self.assertEqual(received["text"], text)

        await bob.ws.close()
        replay = await self.connect(bob_token, binary_protocol, sync_from=0)
        self.assertEqual([(await replay.expect("msg"))["text"] for _ in range(2)], [text, text])
        self.assertEqual((await replay.expect("sync_done"))["count"], 2)

    async def test_many_clients_at_once(self):
        peers = {}
        for i in range(8):
            protocol = json_protocol if i % 2 else binary_protocol
            _, peers[f"user{i}"] = await self.user(f"user{i}", protocol)
        self.assertEqual((await self.metrics())["active_connections"], 8)
        # everyone messages user0 at the same time
        await asyncio.gather(*(
            peer.send({"type": "send", "cid": new_cid(), "conv": f"dm:user0:{name}", "text": f"from {name}"})
            for name, peer in peers.items() if name != "user0"
        ))
        texts = {(await peers["user0"].expect("msg"))["text"] for _ in range(7)}
        self.assertEqual(texts, {f"from user{i}" for i in range(1, 8)})

    async def test_duplicate_send_is_stored_once(self):
        _, alice = await self.user("alice")
        _, bob = await self.user("bob", binary_protocol)
        message = {"type": "send", "cid": new_cid(), "conv": "dm:alice:bob", "text": "only once"}
        await alice.send(message)
        await alice.send(message)   # e.g. a resend after a lost ack
        first, second = await alice.expect("ack"), await alice.expect("ack")
        self.assertEqual(first["seq"], second["seq"])
        await bob.expect("msg")
        await bob.nothing_more("msg")
        stats = await self.metrics()
        self.assertEqual(stats["stored_messages"], 1)
        self.assertEqual(stats["totals"]["duplicates_dropped"], 1)

    async def test_offline_user_catches_up_on_reconnect(self):
        _, alice = await self.user("alice")
        bob_token = await self.register("bob")     # bob is offline
        for i in range(5):
            await alice.send({"type": "send", "cid": new_cid(), "conv": "dm:alice:bob", "text": f"m{i}"})
            await alice.expect("ack")

        bob = await self.connect(bob_token, binary_protocol, sync_from=0)
        texts = [(await bob.expect("msg"))["text"] for _ in range(5)]
        done = await bob.expect("sync_done")
        self.assertEqual(texts, [f"m{i}" for i in range(5)])   # all, in order
        self.assertEqual(done["count"], 5)

        # Reconnecting with the last seq seen returns nothing new: no duplicates.
        await bob.ws.close()
        bob = await self.connect(bob_token, json_protocol, sync_from=done["last_seq"])
        self.assertEqual((await bob.expect("sync_done"))["count"], 0)
        await bob.nothing_more("msg")

    async def test_closed_socket_does_not_disturb_others(self):
        _, alice = await self.user("alice")
        _, bob = await self.user("bob")
        _, carol = await self.user("carol", binary_protocol)
        carol.ws._response.connection.transport.abort()   # carol's phone "dies" with no goodbye
        await asyncio.sleep(0.2)

        await alice.send({"type": "send", "cid": new_cid(), "conv": "dm:alice:bob", "text": "still here?"})
        self.assertEqual((await bob.expect("msg"))["text"], "still here?")
        stats = await self.metrics()
        self.assertEqual(stats["active_connections"], 2)
        self.assertEqual(sorted(stats["online_users"]), ["alice", "bob"])

    async def test_silent_socket_is_removed_within_ten_seconds(self):
        _, alice = await self.user("alice")
        _, bob = await self.user("bob")
        token = await self.register("carol")
        ws = await self.client.ws_connect(
            "/ws", protocols=(json_protocol.SUBPROTOCOL,), autoping=False,
        )
        silent = Peer(ws, json_protocol)
        await silent.send({"type": "auth", "token": token})
        await silent.expect("auth_ok")
        self.assertEqual((await self.metrics())["active_connections"], 3)

        await alice.send({
            "type": "send", "cid": new_cid(), "conv": "dm:alice:bob", "text": "still online",
        })
        self.assertEqual((await bob.expect("msg"))["text"], "still online")

        async def wait_for_removal():
            while (await self.metrics())["active_connections"] != 2:
                for peer in (alice, bob):
                    await peer.send({"type": "ping", "t": 1.0})
                    await peer.expect("pong")
                await asyncio.sleep(0.25)

        await asyncio.wait_for(wait_for_removal(), timeout=10)
        self.assertEqual((await self.metrics())["online_users"], ["alice", "bob"])

    async def test_bad_frame_gets_error_but_connection_survives(self):
        _, alice = await self.user("alice", binary_protocol)
        _, bob = await self.user("bob")
        await alice.send_raw(b"\x09\x09garbage")
        self.assertEqual((await alice.expect("error"))["code"], "bad_frame")
        await alice.send({"type": "send", "cid": new_cid(), "conv": "dm:alice:bob", "text": "ok now"})
        self.assertEqual((await bob.expect("msg"))["text"], "ok now")

    async def test_cannot_post_into_someone_elses_chat(self):
        _, alice = await self.user("alice")
        await self.register("bob")
        await self.register("carol")
        await alice.send({"type": "send", "cid": new_cid(), "conv": "dm:bob:carol", "text": "sneaky"})
        self.assertEqual((await alice.expect("error"))["code"], "forbidden")

    # -------------------------------------------------------- groups

    async def test_group_chat(self):
        alice_token, alice = await self.user("alice")
        _, bob = await self.user("bob", binary_protocol)
        _, carol = await self.user("carol")
        _, dave = await self.user("dave")

        response = await self.client.post(
            "/api/groups", json={"name": "Team 7", "members": ["bob", "carol"]},
            headers={"Authorization": f"Bearer {alice_token}"},
        )
        group = await response.json()
        self.assertEqual(group["members"], ["alice", "bob", "carol"])
        for peer in (alice, bob, carol):
            self.assertEqual((await peer.expect("group_added"))["conv"], group["conv"])

        await bob.send({"type": "send", "cid": new_cid(), "conv": group["conv"], "text": "hello team"})
        for peer in (alice, bob, carol):
            self.assertEqual((await peer.expect("msg"))["text"], "hello team")
        await dave.nothing_more("msg")

        await dave.send({"type": "send", "cid": new_cid(), "conv": group["conv"], "text": "let me in"})
        self.assertEqual((await dave.expect("error"))["code"], "forbidden")


if __name__ == "__main__":
    unittest.main()
