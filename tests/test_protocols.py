"""Tests for the two application-layer protocols (encoding / decoding).

Run all tests from the project folder with:   python -m unittest -v
"""

import json
import shutil
import subprocess
import unittest
from pathlib import Path

from server.protocols import MESSAGE_TYPES, ProtocolError, binary_protocol, json_protocol, validate

ROOT = Path(__file__).resolve().parent.parent
CID = "0123456789abcdef0123456789abcdef"

# One realistic example of every message type.
SAMPLES = [
    {"type": "auth", "token": "tok_abc123"},
    {"type": "auth_ok", "username": "alice", "protocol": "binary"},
    {"type": "send", "cid": CID, "conv": "dm:alice:bob", "text": "Hello Bob! مرحبا 👋", "sent_at": 1764670000123.0},
    {"type": "ack", "cid": CID, "seq": 42, "ts": 1764670000150.5},
    {"type": "msg", "seq": 42, "cid": CID, "conv": "g:3", "sender": "alice", "text": "hi all",
     "ts": 1764670000150.5, "sent_at": 1764670000123.0},
    {"type": "sync", "last_seq": 41},
    {"type": "sync_done", "last_seq": 99, "count": 7},
    {"type": "ping", "t": 12345.678, "rtt": 8.25},
    {"type": "pong", "t": 12345.678},
    {"type": "presence", "online": ["alice", "bob", "carol"]},
    {"type": "presence", "online": []},
    {"type": "group_added", "conv": "g:3", "name": "Team 7", "members": ["alice", "bob"]},
    {"type": "error", "code": "forbidden", "text": "nope"},
]


class RoundTripTests(unittest.TestCase):
    def test_every_sample_survives_both_protocols(self):
        for protocol in (json_protocol, binary_protocol):
            for sample in SAMPLES:
                with self.subTest(protocol=protocol.NAME, type=sample["type"]):
                    self.assertEqual(protocol.decode(protocol.encode(sample)), sample)

    def test_every_message_type_has_a_sample(self):
        self.assertEqual({s["type"] for s in SAMPLES}, set(MESSAGE_TYPES))

    def test_binary_frames_are_smaller_than_json(self):
        for sample in SAMPLES:
            with self.subTest(type=sample["type"]):
                binary_size = len(binary_protocol.encode(sample))
                json_size = len(json_protocol.encode(sample).encode("utf-8"))
                self.assertLess(binary_size, json_size)

    def test_binary_header_layout(self):
        frame = binary_protocol.encode({"type": "sync", "last_seq": 5})
        # version 1, type 6 (sync), payload length 7 (3-byte field header + 4-byte u32)
        self.assertEqual(frame, bytes([1, 6, 0, 0, 0, 7, 10, 0, 4, 0, 0, 0, 5]))


class MalformedInputTests(unittest.TestCase):
    def test_json_rejects_garbage(self):
        for bad in ["not json", "[1,2]", '{"type":"nope"}', '{"text":"no type"}', b"\xff\xfe"]:
            with self.subTest(bad=bad), self.assertRaises(ProtocolError):
                json_protocol.decode(bad)

    def test_binary_rejects_garbage(self):
        good = binary_protocol.encode({"type": "sync", "last_seq": 5})
        bad_frames = {
            "too short": b"\x01\x06",
            "wrong version": b"\x02" + good[1:],
            "unknown type": good[:1] + b"\x63" + good[2:],
            "length mismatch": good + b"\x00",
            "cut-off field": good[:-2],
            "wrong u32 size": bytes([1, 6, 0, 0, 0, 5, 10, 0, 2, 0, 5]),
            "text frame": "hello",
        }
        for label, frame in bad_frames.items():
            with self.subTest(label), self.assertRaises(ProtocolError):
                binary_protocol.decode(frame)

    def test_binary_skips_unknown_fields(self):
        frame = bytearray(binary_protocol.encode({"type": "sync", "last_seq": 5}))
        extra = bytes([200, 0, 2, 0xAB, 0xCD])           # field id 200 does not exist (yet)
        frame += extra
        frame[2:6] = (len(frame) - 6).to_bytes(4, "big")  # fix the length in the header
        self.assertEqual(binary_protocol.decode(bytes(frame)), {"type": "sync", "last_seq": 5})

    def test_validate_catches_missing_and_wrong_fields(self):
        for bad in [
            {"type": "send", "conv": "dm:a:b", "text": "x"},              # no cid
            {"type": "send", "cid": "xyz", "conv": "dm:a:b", "text": "x"},  # bad cid
            {"type": "send", "cid": CID, "conv": "dm:a:b", "text": 5},     # text not a string
            {"type": "sync", "last_seq": -1},
            {"type": "ping"},
        ]:
            with self.subTest(bad=bad), self.assertRaises(ProtocolError):
                validate(bad)


@unittest.skipIf(shutil.which("node") is None, "Node.js not installed")
class BrowserCodecMatchesServerTests(unittest.TestCase):
    """The browser's binary.js must produce exactly the same bytes as Python."""

    def test_same_bytes_in_both_directions(self):
        request = {
            "encode": SAMPLES,
            "decode": [binary_protocol.encode(s).hex() for s in SAMPLES],
        }
        result = subprocess.run(
            ["node", str(ROOT / "tests" / "js_codec_check.mjs")],
            input=json.dumps(request), capture_output=True, text=True, encoding="utf-8", check=True,
        )
        output = json.loads(result.stdout)
        for sample, js_hex, js_decoded in zip(SAMPLES, output["encoded"], output["decoded"]):
            with self.subTest(type=sample["type"]):
                self.assertEqual(js_hex, binary_protocol.encode(sample).hex())
                self.assertEqual(js_decoded, sample)


if __name__ == "__main__":
    unittest.main()
