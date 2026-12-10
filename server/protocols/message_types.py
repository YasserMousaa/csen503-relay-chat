"""The message vocabulary shared by BOTH application-layer protocols.

The two protocols (JSON and binary) carry exactly the same logical messages;
they only differ in how a message is turned into bytes. Keeping the
vocabulary here means the chat logic never needs to know which protocol a
client picked.

IMPORTANT: client/js/protocols/schema.js holds a copy of these numbers for the
browser. If you change something here, change it there too.
"""

import re

# Message type name -> numeric code (the binary protocol sends the code,
# the JSON protocol sends the name).
MESSAGE_TYPES = {
    "auth": 1,          # client -> server  log this socket in with a session token
    "auth_ok": 2,       # server -> client  login accepted
    "send": 3,          # client -> server  a new chat message
    "ack": 4,           # server -> client  "your message is safely stored" (+ its seq)
    "msg": 5,           # server -> client  a chat message to display
    "sync": 6,          # client -> server  "send me every message after seq N"
    "sync_done": 7,     # server -> client  catch-up finished
    "ping": 8,          # client -> server  latency probe
    "pong": 9,          # server -> client  answer to a ping
    "presence": 10,     # server -> client  list of users online right now
    "group_added": 11,  # server -> client  you were added to a new group
    "error": 12,        # server -> client  something was wrong with your request
}
TYPE_NAMES = {code: name for name, code in MESSAGE_TYPES.items()}

# Fields a client MUST include, per message type (checked after decoding).
REQUIRED_FIELDS = {
    "auth": ("token",),
    "send": ("cid", "conv", "text"),
    "sync": ("last_seq",),
    "ping": ("t",),
}

MAX_TEXT_LENGTH = 2000  # characters per chat message

_CID_PATTERN = re.compile(r"^[0-9a-f]{32}$")


class ProtocolError(ValueError):
    """Raised when bytes on the wire do not form a valid message."""


def _is_number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _is_count(value):
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


# Type checks for fields a client may send. A JSON client could send
# {"text": 5}; these checks reject that before the chat logic sees it.
_FIELD_CHECKS = {
    "token": lambda v: isinstance(v, str) and 0 < len(v) <= 200,
    "cid": lambda v: isinstance(v, str) and bool(_CID_PATTERN.match(v)),
    "conv": lambda v: isinstance(v, str) and 0 < len(v) <= 100,
    "text": lambda v: isinstance(v, str),
    "sent_at": _is_number,
    "last_seq": _is_count,
    "t": _is_number,
    "rtt": _is_number,
}


def validate(message):
    """Check required fields and field types. Raises ProtocolError."""
    kind = message.get("type")
    for field in REQUIRED_FIELDS.get(kind, ()):
        if field not in message:
            raise ProtocolError(f"'{kind}' message is missing field '{field}'")
    for field, check in _FIELD_CHECKS.items():
        value = message.get(field)
        if value is not None and not check(value):
            raise ProtocolError(f"field '{field}' has an invalid value")
    return message
