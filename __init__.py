"""Application-layer protocols.

We support two protocols that carry exactly the same messages but put them
on the wire differently:

    chat.json.v1  -> json_protocol.py    human-readable JSON text frames
    chat.bin.v1   -> binary_protocol.py  our own compact binary format

Every protocol module exposes the same small interface, so the rest of the
server can treat them interchangeably:

    NAME         short name used in logs and metrics ("json" / "binary")
    SUBPROTOCOL  the name the browser asks for in the WebSocket handshake
    IS_BINARY    True if frames are binary, False if they are text
    encode(dict) -> str | bytes
    decode(str | bytes) -> dict      (raises ProtocolError on bad input)
"""

from . import binary_protocol, json_protocol
from .message_types import MAX_TEXT_LENGTH, MESSAGE_TYPES, ProtocolError, validate

ALL = (json_protocol, binary_protocol)

# Looked up with the value of the "Sec-WebSocket-Protocol" handshake header.
PROTOCOLS = {module.SUBPROTOCOL: module for module in ALL}

# Looked up by short name (used by tests and the benchmark).
BY_NAME = {module.NAME: module for module in ALL}

# Used when a client does not ask for any sub-protocol.
DEFAULT_PROTOCOL = json_protocol

__all__ = [
    "ALL",
    "BY_NAME",
    "DEFAULT_PROTOCOL",
    "MAX_TEXT_LENGTH",
    "MESSAGE_TYPES",
    "PROTOCOLS",
    "ProtocolError",
    "validate",
]
