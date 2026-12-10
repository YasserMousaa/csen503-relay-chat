"""Protocol B: our custom compact binary protocol  (sub-protocol "chat.bin.v1").

Every message is one WebSocket binary frame laid out like this
(all numbers are big-endian, i.e. "network byte order"):

    HEADER (6 bytes)
      byte 0      version          always 1
      byte 1      message type     code from message_types.MESSAGE_TYPES
      bytes 2-5   payload length   number of bytes that follow (uint32)

    PAYLOAD = zero or more fields, each laid out as  TLV (type-length-value):
      byte 0      field id         from FIELDS below
      bytes 1-2   value length     uint16
      bytes 3..   value            encoded according to the field's kind

Field kinds:
    str      UTF-8 text
    u32      4-byte unsigned integer
    f64      8-byte floating point number (IEEE 754)
    hex16    a 32-character hex id packed into 16 raw bytes
    strlist  uint16 count, then for each item: uint16 length + UTF-8 bytes

Design choices:
  * The length in the header lets the receiver check the frame is complete.
  * Fields are TLV, so a receiver can SKIP field ids it does not know. That
    keeps old clients working if we add fields later (forward compatibility).
  * Numbers travel as fixed-size binary values instead of decimal text, and
    field names become 1-byte ids, so frames are much smaller than JSON.

IMPORTANT: client/js/protocols/binary.js implements the same format for the
browser, and client/js/protocols/schema.js copies the FIELDS table.
"""

import struct

from .message_types import MESSAGE_TYPES, TYPE_NAMES, ProtocolError

NAME = "binary"
SUBPROTOCOL = "chat.bin.v1"
IS_BINARY = True

VERSION = 1

_HEADER = struct.Struct("!BBI")       # version, type, payload length  -> 6 bytes
_FIELD_HEADER = struct.Struct("!BH")  # field id, value length          -> 3 bytes
_U16 = struct.Struct("!H")
_U32 = struct.Struct("!I")
_F64 = struct.Struct("!d")

HEADER_SIZE = _HEADER.size

# (field id, field name, kind). Encoding always follows this order, so the
# same message always produces exactly the same bytes in Python and in JS.
FIELDS = (
    (1, "token", "str"),
    (2, "username", "str"),
    (3, "cid", "hex16"),
    (4, "conv", "str"),
    (5, "text", "str"),
    (6, "sent_at", "f64"),
    (7, "seq", "u32"),
    (8, "ts", "f64"),
    (9, "sender", "str"),
    (10, "last_seq", "u32"),
    (11, "t", "f64"),
    (12, "rtt", "f64"),
    (13, "online", "strlist"),
    (14, "name", "str"),
    (15, "members", "strlist"),
    (16, "code", "str"),
    (17, "count", "u32"),
    (18, "protocol", "str"),
)
_BY_NAME = {name: (field_id, kind) for field_id, name, kind in FIELDS}
_BY_ID = {field_id: (name, kind) for field_id, name, kind in FIELDS}


# ---------------------------------------------------------------- values

def _pack_value(kind, value):
    """Turn one Python value into bytes according to its kind."""
    try:
        if kind == "str":
            return str(value).encode("utf-8")
        if kind == "u32":
            return _U32.pack(int(value))
        if kind == "f64":
            return _F64.pack(float(value))
        if kind == "hex16":
            raw = bytes.fromhex(value)
            if len(raw) != 16:
                raise ValueError("id must be exactly 16 bytes")
            return raw
        if kind == "strlist":
            parts = [_U16.pack(len(value))]
            for item in value:
                item_bytes = str(item).encode("utf-8")
                parts.append(_U16.pack(len(item_bytes)))
                parts.append(item_bytes)
            return b"".join(parts)
    except (ValueError, TypeError, struct.error) as exc:
        raise ProtocolError(f"cannot encode {kind} value: {exc}") from exc
    raise ProtocolError(f"unknown field kind {kind!r}")


def _unpack_value(kind, raw):
    """Turn the bytes of one field back into a Python value."""
    try:
        if kind == "str":
            return raw.decode("utf-8")
        if kind == "u32":
            return _U32.unpack(raw)[0]
        if kind == "f64":
            return _F64.unpack(raw)[0]
        if kind == "hex16":
            if len(raw) != 16:
                raise ValueError("id must be exactly 16 bytes")
            return raw.hex()
        if kind == "strlist":
            (count,) = _U16.unpack_from(raw, 0)
            position, items = _U16.size, []
            for _ in range(count):
                (length,) = _U16.unpack_from(raw, position)
                position += _U16.size
                item = raw[position:position + length]
                if len(item) != length:
                    raise ValueError("list item is cut off")
                items.append(item.decode("utf-8"))
                position += length
            if position != len(raw):
                raise ValueError("extra bytes after list")
            return items
    except (ValueError, struct.error, UnicodeDecodeError) as exc:
        raise ProtocolError(f"bad {kind} field: {exc}") from exc
    raise ProtocolError(f"unknown field kind {kind!r}")


# ---------------------------------------------------------------- frames

def encode(message):
    """Turn a message dict into one binary frame (bytes)."""
    type_code = MESSAGE_TYPES.get(message.get("type"))
    if type_code is None:
        raise ProtocolError(f"unknown message type {message.get('type')!r}")
    unknown = set(message) - {"type"} - set(_BY_NAME)
    if unknown:
        raise ProtocolError(f"no binary field id for {sorted(unknown)}")

    payload = bytearray()
    for field_id, name, kind in FIELDS:
        value = message.get(name)
        if value is None:
            continue
        value_bytes = _pack_value(kind, value)
        if len(value_bytes) > 0xFFFF:
            raise ProtocolError(f"field '{name}' is too long")
        payload += _FIELD_HEADER.pack(field_id, len(value_bytes))
        payload += value_bytes
    return _HEADER.pack(VERSION, type_code, len(payload)) + bytes(payload)


def decode(data):
    """Turn one received binary frame back into a message dict."""
    if isinstance(data, str):
        raise ProtocolError("the binary protocol expects binary frames, got text")
    data = bytes(data)
    if len(data) < HEADER_SIZE:
        raise ProtocolError("frame is shorter than the 6-byte header")

    version, type_code, length = _HEADER.unpack_from(data, 0)
    if version != VERSION:
        raise ProtocolError(f"unsupported protocol version {version}")
    if type_code not in TYPE_NAMES:
        raise ProtocolError(f"unknown message type code {type_code}")
    if length != len(data) - HEADER_SIZE:
        raise ProtocolError("payload length in header does not match frame size")

    message = {"type": TYPE_NAMES[type_code]}
    position = HEADER_SIZE
    while position < len(data):
        if position + _FIELD_HEADER.size > len(data):
            raise ProtocolError("field header is cut off")
        field_id, value_length = _FIELD_HEADER.unpack_from(data, position)
        position += _FIELD_HEADER.size
        raw = data[position:position + value_length]
        if len(raw) != value_length:
            raise ProtocolError("field value is cut off")
        position += value_length
        if field_id not in _BY_ID:
            continue  # unknown field from a newer version: skip it
        name, kind = _BY_ID[field_id]
        message[name] = _unpack_value(kind, raw)
    return message
