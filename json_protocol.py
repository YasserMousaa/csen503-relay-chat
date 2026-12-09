"""Protocol A: JSON over WebSocket text frames  (sub-protocol "chat.json.v1").

Every message is one WebSocket text frame holding one JSON object. The
object's "type" key says what kind of message it is; the other keys are the
message's fields. Example of a chat message sent by a client:

    {"type":"send","cid":"9f2c...","conv":"dm:alice:bob","text":"hi","sent_at":1764670000000}

Pros: easy to read and debug, works with any language.
Cons: field names are repeated in every message, numbers are sent as text,
      so frames are bigger and slower to parse than the binary protocol.
"""

import json

from .message_types import MESSAGE_TYPES, ProtocolError

NAME = "json"
SUBPROTOCOL = "chat.json.v1"
IS_BINARY = False


def encode(message):
    """Turn a message dict into a compact JSON string."""
    if message.get("type") not in MESSAGE_TYPES:
        raise ProtocolError(f"unknown message type {message.get('type')!r}")
    fields = {key: value for key, value in message.items() if value is not None}
    # separators=(",", ":") removes the spaces Python would otherwise add.
    return json.dumps(fields, separators=(",", ":"), ensure_ascii=False)


def decode(data):
    """Turn a received text frame back into a message dict."""
    if isinstance(data, (bytes, bytearray)):
        try:
            data = data.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise ProtocolError("frame is not valid UTF-8") from exc
    try:
        message = json.loads(data)
    except json.JSONDecodeError as exc:
        raise ProtocolError(f"invalid JSON: {exc.msg}") from exc
    if not isinstance(message, dict):
        raise ProtocolError("a message must be a JSON object")
    if message.get("type") not in MESSAGE_TYPES:
        raise ProtocolError(f"unknown message type {message.get('type')!r}")
    return message
