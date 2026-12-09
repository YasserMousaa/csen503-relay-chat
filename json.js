// Protocol A: JSON text frames ("chat.json.v1").
// One WebSocket text frame = one JSON object with a "type" key.
// See server/protocols/json_protocol.py for the server side.
import { MESSAGE_TYPES } from "./schema.js";

export const NAME = "json";
export const SUBPROTOCOL = "chat.json.v1";
export const IS_BINARY = false;

export function encode(message) {
  if (!(message.type in MESSAGE_TYPES)) throw new Error(`unknown message type ${message.type}`);
  return JSON.stringify(message);
}

export function decode(data) {
  const text = typeof data === "string" ? data : new TextDecoder().decode(data);
  const message = JSON.parse(text);
  if (!message || typeof message !== "object" || !(message.type in MESSAGE_TYPES)) {
    throw new Error("not a valid chat message");
  }
  return message;
}
