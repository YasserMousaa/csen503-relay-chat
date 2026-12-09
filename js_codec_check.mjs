// Helper for tests/test_protocols.py: runs the BROWSER's binary codec in Node.js.
// Reads {"encode": [messages], "decode": [hex frames]} from stdin and prints
// {"encoded": [hex], "decoded": [messages]} so Python can compare byte-for-byte.
import { encode, decode } from "../client/js/protocols/binary.js";

const chunks = [];
for await (const chunk of process.stdin) chunks.push(chunk);
const request = JSON.parse(Buffer.concat(chunks).toString("utf8"));

const toHex = (bytes) => Buffer.from(bytes).toString("hex");
const fromHex = (hex) => new Uint8Array(Buffer.from(hex, "hex"));

process.stdout.write(JSON.stringify({
  encoded: request.encode.map((message) => toHex(encode(message))),
  decoded: request.decode.map((hex) => decode(fromHex(hex))),
}));
