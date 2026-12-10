# Study guide for the oral defense

The TA can ask **any member** about **any part**, and you get about **1 minute** per answer. A member who cannot explain the project can lose up to 100% of their grade. Every member should read this whole guide, then go deeper on their own area (see `TEAM_PLAN.md`).

How to use it:
1. Read Part 1 together as a team (about 20 minutes).
2. Each member opens the files for their area and reads the comments at the top of each file.
3. Quiz each other with Part 3. Answer out loud in under a minute.

---

## Part 1 — The whole system in plain words

**What it is.** A chat app. The laptop is the *server*: the central computer every message passes through. Each phone opens a web page served by the laptop; that page is the *client*.

**The journey of one message (learn this by heart):**
1. Alice types "hi" and presses Send. Her phone gives the message a random id called **cid** (client id) and puts it in her **outbox**, a list of messages not yet confirmed.
2. The phone encodes the message with the protocol Alice chose (JSON or binary) and sends it over its **WebSocket**, an always-open two-way connection to the laptop.
3. The server decodes it, checks it (is Alice logged in? is she a member of this chat?), and saves it in the **SQLite database**. The database gives it the next **seq** (sequence number), for example 57.
4. The server replies to Alice with **ack** (acknowledgement): "cid X is stored as seq 57". Alice's phone removes it from the outbox and shows a ✓.
5. The server sends **msg** (seq 57) to every open connection of every member of the chat, each encoded in that phone's own protocol. Bob's phone shows it.

**If Bob was offline:** he gets nothing at step 5. When his phone reconnects, it sends **sync(last_seq)**, meaning "the last seq I safely have is 50". The server sends every message after 50 that Bob is allowed to see, then **sync_done**.

**If Alice's Wi-Fi drops before the ack:** the message stays in her outbox (saved in the phone's browser storage). On reconnect the phone sends it again. If the server had already stored it, the database refuses a second copy because `cid` is UNIQUE. The server simply acks again. **This is why there is no loss and no duplication.**

---

## Part 2 — Layer by layer

### Network / link layer
- All devices are on the **same local network**. The Wi-Fi access point (router or hotspot) gives each device an IP address using **DHCP**.
- Inside the LAN, data travels phone → access point → laptop as **802.11 (Wi-Fi) frames**. **ARP** finds which MAC address owns an IP.
- The server listens on **0.0.0.0** ("all network cards of this laptop") on **port 8080**.
- **Finding the server:** at start-up the server works out its LAN IP. It creates a UDP socket and "connects" it to a private address. No packet is actually sent: the OS just picks the outgoing interface, and we read its address. Then it prints the address and a **QR code**.
- **Why we use a hotspot:** campus Wi-Fi usually has *client isolation*, which blocks devices from talking to each other. A phone hotspot does not.
- **Windows Firewall** has to allow Python on *Private* networks, or phones cannot connect.

### Transport layer
- We use **TCP**, through **WebSocket**. A WebSocket starts as a normal HTTP request with the header `Upgrade: websocket`. After the server answers `101 Switching Protocols`, the same TCP connection carries two-way **frames**.
- **Why TCP and not UDP:** we need every message, in order. TCP retransmits lost packets and keeps them in order. Browsers also cannot open raw TCP/UDP sockets; WebSocket is what they allow.
- **Why WebSocket instead of normal HTTP:** with plain HTTP the phone would have to keep asking "anything new?" (polling). With WebSocket the server **pushes** messages the instant they arrive.
- **Many clients at once:** Python's **asyncio** runs one *coroutine* per connection on one thread. A coroutine is a function that can pause while waiting for the network, letting others run. So 64 phones need no 64 threads. (`server/ws_handler.py`)
- **Why we add our own reliability on top of TCP:** TCP only protects data while *that one connection* is alive. When a phone loses Wi-Fi, the connection dies and anything in flight is gone. cid, outbox, ack, seq and sync fix that.
- **Message order:** `ChatHub.delivery_lock` makes "store + forward" and "sync replay" happen one at a time, so every phone receives seq numbers in increasing order. The phone only raises `last_seq` after `sync_done`, so it can never skip a gap.
- **Detecting dead phones:** The server uses a 5-second WebSocket heartbeat and allows about 2.5 seconds for a pong before closing a silent socket. The phone pings the server every 5 s. If no pong comes for 12 s, it reconnects. It retries after 0.5 s, 1 s, 2 s, 4 s, then every 5 s, and immediately when the phone regains network.
- **Closed sockets don't hurt others:** when a socket ends for any reason, the `finally:` block in `ws_handler.py` removes it and tells everyone who is still online. `ClientConnection.send` catches errors and returns `False` instead of crashing. Sending to many phones uses `asyncio.gather`, so one dead phone can't stop the rest.

### Application layer — our two protocols
- **A protocol here = the rules and format of the messages.** Both of ours carry the same 12 message types: auth, auth_ok, send, ack, msg, sync, sync_done, ping, pong, presence, group_added, error.
- **How a phone picks one:** during the WebSocket handshake the browser sends `Sec-WebSocket-Protocol: chat.json.v1` (or `chat.bin.v1`). The server agrees to one for that connection.
- **Protocol A — JSON:** one *text* frame = one JSON object, e.g. `{"type":"ack","cid":"…","seq":57}`. Easy to read and debug, but field names are repeated every time and numbers are sent as text.
- **Protocol B — our binary format:** one *binary* frame:
  - byte 0 = version (1)
  - byte 1 = message type number (1–12)
  - bytes 2–5 = length of the rest (32-bit number, big-endian, i.e. "network byte order")
  - then fields, each = **field id (1 byte) + length (2 bytes) + value**. This is called **TLV** (type-length-value).
  - Values can be text (UTF-8), 4-byte whole numbers, 8-byte decimal numbers, a 16-byte id, or a list of strings.
  - **Unknown field ids are skipped**, so a newer sender won't break an older receiver.
- **Why binary is smaller:** field names become 1-byte ids; numbers are fixed-size binary instead of digits; the 32-character cid becomes 16 raw bytes. Result: 30–51% smaller frames.
- **Encapsulation checks:** the binary decoder checks the version, that the length in the header equals the real frame size, and that no field runs past the end. `validate()` then checks required fields and their types. A bad frame gets an `error` reply and is counted on the dashboard, but **the connection stays open**.
- **JSON and binary phones can talk to each other:** the server decodes every frame into the same Python dictionary, and re-encodes it separately for each receiver.
- **Other protocols we use:** plain **HTTP/REST** with JSON bodies for register, login, users, groups and metrics.

### Extra feature 1 — accounts and database
- **SQLite** = a database stored in one file (`data/chat.db`). Tables: users, sessions, chat_groups, group_members, messages.
- **Passwords are never stored.** We store a **salted hash** made with **PBKDF2-SHA256**, 120,000 rounds.
  - A *hash* is a one-way fingerprint.
  - The *salt* is random bytes per user, so equal passwords get different hashes.
  - The many rounds make guessing slow.
- Logging in gives the phone a random **token**; the phone stores it and sends it in `auth`. That's how it stays logged in.
- **Full history on any device:** a new phone syncs from `last_seq = 0` and receives everything it is allowed to see.

### Extra feature 2 — group chat
- Create a group → `POST /api/groups` → the server saves it and pushes `group_added` to members' phones instantly.
- Chat ids: direct chats are `dm:alice:bob` (names sorted, so both sides compute the same id); groups are `g:7`.
- On every send and every sync, the server checks that you are a member, then sends to **every device of every member**.

### Server statistics (dashboard)
- `/dashboard` refreshes every second from `/api/metrics`. It shows:
  - active connections, users online, messages per second, bytes per second in and out
  - stored messages, server processing time per message, duplicates dropped, bad frames
  - a 60-second chart, a JSON vs binary table, and every client's IP and round-trip time
- `metrics.tick()` runs once per second and turns running totals into per-second rates.

### Performance results (on one laptop, `python -m bench.benchmark`)
- Mean direct-message latency: **9.38 ms JSON and 5.31 ms binary** in the submitted loopback run. Timing can vary with machine load.
- Frames: binary **30–51% smaller**.
- Codec CPU cost: encode timing was nearly equal at about **21 µs**. Decode took about **11 µs for JSON** and **18 µs for binary** in this run.
- Group of 64: **23.49 ms mean** until the last recipient received it. The report uses a separate matched two-member comparison for group versus direct chat.
- A new device replayed 1,000 stored messages in **172–191 ms**. Both protocols recovered all 100 missed messages in about **22 ms** of reconnect and replay time.
- 1000-message burst plus 50 deliberate resends: **0 lost, 0 duplicated**, about 140 messages/s for JSON and 133 messages/s for binary.
- These numbers were measured on loopback. Measure Wi-Fi separately with `python -m bench.benchmark --url http://<laptop-ip>:8080` from a second laptop.

---

## Part 3 — Likely questions with short answers

**Network / link**
1. *How do the phones find the server?* — Same LAN. The server prints its LAN IP and a QR code; phones open `http://IP:8080`.
2. *What does 0.0.0.0 mean?* — Listen on every network interface of the laptop.
3. *Why did you use a hotspot?* — Campus Wi-Fi isolates clients from each other; a hotspot lets them reach the laptop.
4. *What gives the phones their IP addresses?* — DHCP on the access point/hotspot.
5. *How does a packet reach the laptop inside the LAN?* — As 802.11 frames via the access point; ARP maps the laptop's IP to its MAC address.

**Transport**

6. *TCP or UDP? Why?* — TCP (under WebSocket). We need reliable, in-order delivery, and browsers only allow TCP-based WebSocket.
7. *What happens in the WebSocket handshake?* — An HTTP GET with `Upgrade: websocket` and `Sec-WebSocket-Key` (plus our sub-protocol). The server answers `101 Switching Protocols`. After that, frames flow both ways on the same TCP connection.
8. *How do you handle many clients at once?* — asyncio: one coroutine per socket on an event loop, non-blocking I/O.
9. *TCP is reliable, so why do you need acks?* — TCP is reliable only within one connection. If Wi-Fi drops, unacknowledged data is lost. Our ack + outbox + resend covers reconnections.
10. *How do you avoid duplicates?* — Each message has a client-chosen `cid` that is UNIQUE in the database, so a resend is not stored again. Phones also ignore a `seq` they already have.
11. *How does an offline phone catch up?* — On reconnect it sends `sync(last_seq)`; the server replays all newer messages it may see, then `sync_done`.
12. *How do you keep order?* — Global `seq` from the database. One lock makes store-and-forward and sync replay happen one at a time, so each socket gets increasing seq. Phones sort by seq.
13. *What if a phone disappears without closing?* — The server uses a 5-second WebSocket heartbeat and allows about 2.5 seconds for a pong. The `finally` block cleans it up and updates who is online.
14. *Does one dead phone affect others?* — No. `send()` catches errors and returns False, and fan-out uses `asyncio.gather`.

**Application**

15. *What are your two protocols?* — JSON text frames (`chat.json.v1`) and our binary TLV frames (`chat.bin.v1`).
16. *Draw the binary frame.* — `[version 1B][type 1B][length 4B] + repeated [field id 1B][length 2B][value]`.
17. *Why big-endian?* — It is the standard "network byte order", and JavaScript's DataView uses it by default.
18. *How is the protocol chosen?* — The `Sec-WebSocket-Protocol` header in the handshake. The user can switch protocol from the menu, which reconnects.
19. *Can a JSON user chat with a binary user?* — Yes. The server decodes to one internal form and encodes separately per receiver.
20. *What happens with a corrupted frame?* — The decoder raises ProtocolError. The server replies with `error`, counts it as a bad frame, and keeps the connection open.
21. *Which protocol is better?* — Binary used 30–51% fewer application payload bytes on the measured frames. JSON is easier to inspect and decoded faster in the submitted benchmark. The tradeoff depends on what is measured.
22. *What is TLV and why use it?* — Type-Length-Value. The length lets the receiver skip fields it doesn't know, so the format can grow without breaking old clients.

**Features, data, UI**

23. *How are passwords stored?* — As a PBKDF2-SHA256 hash with a random 16-byte salt and 120,000 iterations, compared in constant time.
24. *How does a new phone get old messages?* — It syncs from seq 0 and receives everything it is a member of.
25. *How does group delivery work?* — Membership is checked, the message is stored once, then sent to every device of every member.
26. *What does the dashboard show and where does it come from?* — Live counters in `metrics.py`, served by `/api/metrics`, polled every second by `dashboard.js`.
27. *How do you measure latency?* — The phone sends `ping` with a timestamp, the server echoes it in `pong`, and the difference is the round-trip time. In the benchmark, sender and receiver are in one process with one clock.
28. *Where are messages stored on the phone?* — In memory while the page is open. Only the outbox and "last read" markers are saved in browser storage. The server's database is the source of truth.
29. *How did you test it?* — 22 automatic tests (`python -m unittest -v`), plus the benchmark, plus manual testing with several browsers.
30. *How did you use AI tools?* — Answer honestly as a team. The course allows AI help as long as you lead the design, check the output and understand every part. Agree on this answer before the defense.

---

## Part 4 — Files and the one thing each does

| File | One-sentence job |
|---|---|
| `server/main.py` | Starts the server, finds the LAN IP, prints the QR code, connects all the parts |
| `server/ws_handler.py` | Accepts each WebSocket, picks the protocol, decodes frames, passes them to the hub |
| `server/chat_hub.py` | Knows who is online and delivers, acks and syncs messages |
| `server/http_api.py` | Register, login, user list, groups, metrics over plain HTTP |
| `server/database.py` | All SQLite tables and queries |
| `server/auth.py` | Username rules, password hashing, tokens |
| `server/metrics.py` | Counts frames, bytes and messages; computes per-second rates |
| `server/protocols/message_types.py` | The 12 message types and input validation |
| `server/protocols/json_protocol.py` | Protocol A encoder/decoder |
| `server/protocols/binary_protocol.py` | Protocol B encoder/decoder |
| `client/js/connection.js` | Phone side: WebSocket, outbox, ack, sync, reconnect, ping |
| `client/js/app.js` | Everything you see and tap on the phone |
| `client/js/protocols/*.js` | The same two protocols in JavaScript |
| `client/js/dashboard.js` | Draws the statistics page |
| `bench/benchmark.py` | Runs the performance measurements |
| `tests/*.py` | Automatic checks |
