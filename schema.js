// The message vocabulary shared by both protocols.
// MUST match server/protocols/message_types.py and server/protocols/binary_protocol.py.

export const MESSAGE_TYPES = {
  auth: 1,
  auth_ok: 2,
  send: 3,
  ack: 4,
  msg: 5,
  sync: 6,
  sync_done: 7,
  ping: 8,
  pong: 9,
  presence: 10,
  group_added: 11,
  error: 12,
};

export const TYPE_NAMES = Object.fromEntries(
  Object.entries(MESSAGE_TYPES).map(([name, code]) => [code, name]),
);

// [field id, field name, kind] — used only by the binary protocol.
export const FIELDS = [
  [1, "token", "str"],
  [2, "username", "str"],
  [3, "cid", "hex16"],
  [4, "conv", "str"],
  [5, "text", "str"],
  [6, "sent_at", "f64"],
  [7, "seq", "u32"],
  [8, "ts", "f64"],
  [9, "sender", "str"],
  [10, "last_seq", "u32"],
  [11, "t", "f64"],
  [12, "rtt", "f64"],
  [13, "online", "strlist"],
  [14, "name", "str"],
  [15, "members", "strlist"],
  [16, "code", "str"],
  [17, "count", "u32"],
  [18, "protocol", "str"],
];
