# Relay — Real-Time Client-Server Messaging System

CSEN 503 (Computer Networks) course project, Winter 2026.

A laptop runs the **server**. Each team member's **phone** opens a mobile web page and chats in real time over the same local Wi-Fi network. Phones can pick one of **two application-layer protocols** (JSON or a custom binary format) and still talk to each other.

The 3-page design document is in [`docs/Design_Document.pdf`](docs/Design_Document.pdf).

---

## Features

| Requirement | Where it is handled |
|---|---|
| All phones connect to the laptop over the LAN | `server/main.py` listens on every network interface and prints the LAN address + QR code |
| Many clients at the same time | `server/ws_handler.py`: one asyncio coroutine per WebSocket |
| Two-way messaging between all clients | `server/chat_hub.py` → `on_send` + `deliver` |
| Instant sync after being offline | `client/js/connection.js` sends `sync(last_seq)` on every reconnect; `ChatHub.on_sync` replays missed messages |
| No message loss | client outbox + server `ack` + resend on reconnect |
| No duplication | client-chosen `cid` is `UNIQUE` in the database; clients ignore a `seq` they already have |
| Correct message encapsulation | `server/protocols/` + `client/js/protocols/` (same bytes, checked by tests) |
| Clean UI with separate chat logs per user | `client/index.html`, `client/js/app.js` |
| Real-time server metrics | `/dashboard` page fed by `server/metrics.py` |
| Closed sockets handled gracefully | `finally:` block in `ws_handler.py`, `ClientConnection.send` never raises |
| Two application-layer protocols | `chat.json.v1` (JSON) and `chat.bin.v1` (custom binary TLV) |
| Extra feature 1 | **User accounts + persistent SQLite storage**, full history on any device |
| Extra feature 2 | **Group chats** |

---

## Running it

You need **Python 3.10 or newer**.

1. Put the laptop and all phones on the **same network**.
   *Tip:* university Wi-Fi often blocks devices from talking to each other ("client isolation"). Turning on a **phone hotspot** (or the laptop's Mobile Hotspot) and connecting everything to it avoids this.
2. Start the server — either double-click **`start.bat`**, or run:
   ```
   python -m pip install -r requirements.txt
   python -m server.main
   ```
   Install dependencies before the rehearsal so the launcher can start without internet once it is on the demo hotspot.
3. The window prints an address such as `http://192.168.1.9:8080` and a QR code. On each phone, scan the QR code or type the address into the browser.
4. If Windows asks whether Python may use the network, tick **Private networks** and press **Allow**.
5. Open `http://<address>/dashboard` on the laptop to see live statistics.
6. In the chat, use Enter for a new line and the Send button to submit. Rehearse with `docs/DEMO_CHECKLIST.md`.

Options: `--port 9000` to change the port, `--db data/other.db` to use another database file.

---

## Project structure

```
server/                     Python server (aiohttp + SQLite)
  main.py                   start-up, finds the LAN IP, serves pages, background stats task
  ws_handler.py             WebSocket endpoint: protocol negotiation, decode, hand to hub
  chat_hub.py               who is online, routing, store-and-forward, offline sync
  http_api.py               REST endpoints: register, login, users, groups, metrics
  database.py               SQLite tables and queries
  auth.py                   password hashing (PBKDF2) and session tokens
  metrics.py                counters and per-second rates for the dashboard
  context.py                typed keys for shared objects
  protocols/
    message_types.py        the 12 message types shared by both protocols + validation
    json_protocol.py        Protocol A: JSON text frames
    binary_protocol.py      Protocol B: custom binary TLV frames
client/                     Mobile web app (plain HTML/CSS/JavaScript, no framework)
  index.html, css/style.css
  js/app.js                 user interface
  js/connection.js          WebSocket, outbox, ack, sync, reconnect, ping
  js/api.js                 calls to the REST endpoints
  js/protocols/             browser versions of both protocols
  dashboard.html, js/dashboard.js, css/dashboard.css   live server statistics
tests/                      automatic tests (python -m unittest -v)
bench/benchmark.py          performance measurements for the report
docs/                       design document, results, study guide, demo checklist
```

---

## How a message travels

```
Phone A                         Laptop (server)                          Phone B
  | send{cid, conv, text}  -->    store in SQLite (cid UNIQUE) -> seq
  |                     <--  ack{cid, seq}
  |                              msg{seq, cid, sender, text}   ------>   shows it
```
If Phone B is offline it receives nothing; when it reconnects it sends `sync{last_seq}` and the server replays every message with a larger `seq`.

---

## The two application-layer protocols

The browser chooses one in the WebSocket handshake header `Sec-WebSocket-Protocol`. Both carry the same 12 message types (`server/protocols/message_types.py`). The server decodes each frame into the same Python dictionary, so a JSON phone and a binary phone can chat with each other.

**Protocol A — `chat.json.v1`:** one text frame = one JSON object, e.g.
`{"type":"send","cid":"9f2c…","conv":"dm:alice:bob","text":"hi","sent_at":1764670000000}`

**Protocol B — `chat.bin.v1`:** one binary frame:

| Bytes | Meaning |
|---|---|
| 0 | version (1) |
| 1 | message type code (1–12) |
| 2–5 | payload length (uint32, big-endian) |
| then, repeated | field id (1 byte) · value length (2 bytes) · value |

Field values are UTF-8 text, 4-byte integers, 8-byte floats, a 16-byte id, or a list of strings. Unknown field ids are skipped, so newer senders do not break older receivers.

---

## Tests and measurements

```
python -m unittest -v          # 22 automatic tests (protocols, reliability, groups, errors)
python -m bench.benchmark      # writes docs/benchmark_results.md
python -m bench.benchmark --url http://192.168.1.9:8080   # measure over real Wi-Fi from another laptop
```

---

## Team

| Member | Main area |
|---|---|
| Yasser Moussa (64-9353) | Network & transport: `server/main.py`, `server/ws_handler.py`, `server/chat_hub.py` |
| Omar Ibrahim (64-13112) | Application-layer protocols: `server/protocols/`, `client/js/protocols/`, `tests/test_protocols.py` |
| Ahmed Atef (64-5728) | Accounts, database, groups: `server/database.py`, `server/auth.py`, `server/http_api.py`, `tests/test_server.py` |
| Omar Kamal (64-21142) | Client UI, metrics & performance: `client/`, `server/metrics.py`, `bench/` |
