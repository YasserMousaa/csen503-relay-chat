// Protocol B: our custom compact binary format ("chat.bin.v1").
// Byte-for-byte the same as server/protocols/binary_protocol.py — read that
// file's top comment for the full layout. Short version:
//
//   header : [version:1][type:1][payload length:4]
//   field  : [field id:1][value length:2][value bytes]   (repeated)
//
// All numbers are big-endian ("network byte order"), which is also what
// JavaScript's DataView uses by default.
import { MESSAGE_TYPES, TYPE_NAMES, FIELDS } from "./schema.js";

export const NAME = "binary";
export const SUBPROTOCOL = "chat.bin.v1";
export const IS_BINARY = true;

const VERSION = 1;
const HEADER_SIZE = 6;
const FIELD_HEADER_SIZE = 3;

const utf8Encoder = new TextEncoder();
const utf8Decoder = new TextDecoder("utf-8", { fatal: true });
const BY_NAME = new Map(FIELDS.map(([id, name, kind]) => [name, { id, kind }]));
const BY_ID = new Map(FIELDS.map(([id, name, kind]) => [id, { name, kind }]));

// ------------------------------------------------------------ values

function packValue(kind, value) {
  switch (kind) {
    case "str":
      return utf8Encoder.encode(String(value));
    case "u32": {
      const bytes = new Uint8Array(4);
      new DataView(bytes.buffer).setUint32(0, value);
      return bytes;
    }
    case "f64": {
      const bytes = new Uint8Array(8);
      new DataView(bytes.buffer).setFloat64(0, value);
      return bytes;
    }
    case "hex16": {
      if (!/^[0-9a-f]{32}$/.test(value)) throw new Error("id must be 32 hex characters");
      const bytes = new Uint8Array(16);
      for (let i = 0; i < 16; i++) bytes[i] = parseInt(value.slice(i * 2, i * 2 + 2), 16);
      return bytes;
    }
    case "strlist": {
      const items = value.map((item) => utf8Encoder.encode(String(item)));
      const bytes = new Uint8Array(2 + items.reduce((sum, item) => sum + 2 + item.length, 0));
      const view = new DataView(bytes.buffer);
      view.setUint16(0, items.length);
      let position = 2;
      for (const item of items) {
        view.setUint16(position, item.length);
        bytes.set(item, position + 2);
        position += 2 + item.length;
      }
      return bytes;
    }
    default:
      throw new Error(`unknown field kind ${kind}`);
  }
}

function unpackValue(kind, bytes) {
  const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
  switch (kind) {
    case "str":
      return utf8Decoder.decode(bytes);
    case "u32":
      if (bytes.length !== 4) throw new Error("u32 must be 4 bytes");
      return view.getUint32(0);
    case "f64":
      if (bytes.length !== 8) throw new Error("f64 must be 8 bytes");
      return view.getFloat64(0);
    case "hex16":
      if (bytes.length !== 16) throw new Error("id must be 16 bytes");
      return Array.from(bytes, (b) => b.toString(16).padStart(2, "0")).join("");
    case "strlist": {
      const count = view.getUint16(0);
      const items = [];
      let position = 2;
      for (let i = 0; i < count; i++) {
        const length = view.getUint16(position);
        position += 2;
        if (position + length > bytes.length) throw new Error("list item is cut off");
        items.push(utf8Decoder.decode(bytes.subarray(position, position + length)));
        position += length;
      }
      if (position !== bytes.length) throw new Error("extra bytes after list");
      return items;
    }
    default:
      throw new Error(`unknown field kind ${kind}`);
  }
}

// ------------------------------------------------------------ frames

export function encode(message) {
  const typeCode = MESSAGE_TYPES[message.type];
  if (typeCode === undefined) throw new Error(`unknown message type ${message.type}`);
  for (const key of Object.keys(message)) {
    if (key !== "type" && !BY_NAME.has(key)) throw new Error(`no binary field id for ${key}`);
  }

  const fields = [];
  let payloadSize = 0;
  for (const [id, name, kind] of FIELDS) {
    const value = message[name];
    if (value === undefined || value === null) continue;
    const bytes = packValue(kind, value);
    if (bytes.length > 0xffff) throw new Error(`field ${name} is too long`);
    fields.push([id, bytes]);
    payloadSize += FIELD_HEADER_SIZE + bytes.length;
  }

  const frame = new Uint8Array(HEADER_SIZE + payloadSize);
  const view = new DataView(frame.buffer);
  view.setUint8(0, VERSION);
  view.setUint8(1, typeCode);
  view.setUint32(2, payloadSize);
  let position = HEADER_SIZE;
  for (const [id, bytes] of fields) {
    view.setUint8(position, id);
    view.setUint16(position + 1, bytes.length);
    frame.set(bytes, position + FIELD_HEADER_SIZE);
    position += FIELD_HEADER_SIZE + bytes.length;
  }
  return frame;
}

export function decode(data) {
  if (typeof data === "string") throw new Error("binary protocol expects binary frames");
  const bytes = data instanceof Uint8Array ? data : new Uint8Array(data);
  if (bytes.length < HEADER_SIZE) throw new Error("frame shorter than header");
  const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);

  const version = view.getUint8(0);
  const typeCode = view.getUint8(1);
  const payloadSize = view.getUint32(2);
  if (version !== VERSION) throw new Error(`unsupported version ${version}`);
  if (!(typeCode in TYPE_NAMES)) throw new Error(`unknown type code ${typeCode}`);
  if (payloadSize !== bytes.length - HEADER_SIZE) throw new Error("length mismatch");

  const message = { type: TYPE_NAMES[typeCode] };
  let position = HEADER_SIZE;
  while (position < bytes.length) {
    if (position + FIELD_HEADER_SIZE > bytes.length) throw new Error("field header cut off");
    const id = view.getUint8(position);
    const length = view.getUint16(position + 1);
    position += FIELD_HEADER_SIZE;
    if (position + length > bytes.length) throw new Error("field value cut off");
    const field = BY_ID.get(id);
    if (field) message[field.name] = unpackValue(field.kind, bytes.subarray(position, position + length));
    position += length; // unknown field ids are skipped
  }
  return message;
}
