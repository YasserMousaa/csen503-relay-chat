// The phone's real-time link to the server: one WebSocket plus everything
// needed to make it reliable on a shaky Wi-Fi connection.
//
//  * Protocol choice: the browser asks for "chat.json.v1" or "chat.bin.v1"
//    in the WebSocket handshake; all encoding goes through that module.
//  * Outbox: every message gets a random id (cid) and stays in the outbox
//    (saved in localStorage) until the server's "ack" arrives. On every
//    reconnect the whole outbox is sent again. The server ignores a cid it
//    already has, so resending can never create a duplicate.
//  * lastSeq: the highest server sequence number we have safely received.
//    After (re)connecting we send sync(lastSeq) and the server replays
//    everything we missed. No manual refresh needed.
//  * Auto-reconnect with back-off, plus an immediate retry when the phone
//    comes back online or the tab becomes visible again.
//  * Ping every few seconds to measure latency (round-trip time) and to
//    notice a dead connection that the phone has not reported yet.
import * as jsonProtocol from "./protocols/json.js";
import * as binaryProtocol from "./protocols/binary.js";

export const PROTOCOLS = { json: jsonProtocol, binary: binaryProtocol };

const PING_EVERY_MS = 5000;
const DEAD_AFTER_MS = 12000;      // no pong for this long -> reconnect
const MAX_RETRY_DELAY_MS = 5000;

function newClientId() {
  // crypto.randomUUID() only works on https pages; getRandomValues works on http too.
  const bytes = new Uint8Array(16);
  crypto.getRandomValues(bytes);
  return Array.from(bytes, (b) => b.toString(16).padStart(2, "0")).join("");
}

function readOutbox(key) {
  try {
    return new Map(JSON.parse(localStorage.getItem(key) || "[]").map((item) => [item.cid, item]));
  } catch {
    return new Map();
  }
}

export class ChatConnection {
  constructor({ token, username, protocol, handlers }) {
    this.token = token;
    this.protocol = PROTOCOLS[protocol] || jsonProtocol;
    this.handlers = handlers;
    this.ws = null;
    this.ready = false;       // authenticated
    this.synced = false;      // finished catching up after the last connect
    this.stopped = false;
    this.lastSeq = 0;
    this.rttMs = null;
    this.retryDelay = 500;
    this.outboxKey = `relay.outbox.${username}`;
    this.outbox = readOutbox(this.outboxKey);

    this.onWake = () => { if (!this.stopped) this.forceReconnect(); };
    this.onVisible = () => { if (document.visibilityState === "visible") this.checkNow(); };
    window.addEventListener("online", this.onWake);
    document.addEventListener("visibilitychange", this.onVisible);
  }

  // ---------------------------------------------------------- lifecycle

  connect() {
    if (this.stopped) return;
    clearTimeout(this.retryTimer);
    const scheme = location.protocol === "https:" ? "wss" : "ws";
    const ws = new WebSocket(`${scheme}://${location.host}/ws`, [this.protocol.SUBPROTOCOL]);
    ws.binaryType = "arraybuffer";
    this.ws = ws;
    this.ready = false;
    this.synced = false;
    this.setStatus("connecting");

    ws.onopen = () => {
      if (this.ws === ws) this.sendFrame({ type: "auth", token: this.token });
    };
    ws.onmessage = (event) => {
      if (this.ws === ws) this.onFrame(event.data);
    };
    ws.onclose = () => {
      if (this.ws !== ws) return; // an old socket we already replaced
      this.dropSocket();
      this.scheduleReconnect();
    };
  }

  dropSocket() {
    clearInterval(this.pingTimer);
    this.ready = false;
    this.synced = false;
    this.ws = null;
    this.setStatus("offline");
  }

  scheduleReconnect() {
    if (this.stopped) return;
    clearTimeout(this.retryTimer);
    this.retryTimer = setTimeout(() => this.connect(), this.retryDelay);
    this.retryDelay = Math.min(this.retryDelay * 2, MAX_RETRY_DELAY_MS);
  }

  // Called when the phone wakes up or gets its network back.
  checkNow() {
    if (this.stopped) return;
    if (!this.ws) {
      this.retryDelay = 500;
      this.connect();
    } else if (this.ready) {
      this.ping(); // if the socket silently died, the missing pong triggers a reconnect
    }
  }

  forceReconnect() {
    const old = this.ws;
    this.dropSocket();
    if (old) { old.onclose = null; old.close(); }
    this.retryDelay = 500;
    this.connect();
  }

  switchProtocol(name) {
    this.protocol = PROTOCOLS[name] || jsonProtocol;
    this.forceReconnect();
  }

  stop() {
    this.stopped = true;
    clearTimeout(this.retryTimer);
    clearInterval(this.pingTimer);
    window.removeEventListener("online", this.onWake);
    document.removeEventListener("visibilitychange", this.onVisible);
    if (this.ws) { this.ws.onclose = null; this.ws.close(); }
    this.ws = null;
  }

  setStatus(status) {
    this.status = status;
    this.handlers.onStatus?.(status);
  }

  // ---------------------------------------------------------- sending

  sendFrame(message) {
    if (!this.ws || this.ws.readyState !== WebSocket.OPEN) return false;
    this.ws.send(this.protocol.encode(message));
    return true;
  }

  send(conv, text) {
    const item = { cid: newClientId(), conv, text, sent_at: Date.now() };
    this.outbox.set(item.cid, item);
    this.saveOutbox();
    if (this.ready) this.sendFrame({ type: "send", ...item });
    return item;
  }

  flushOutbox() {
    for (const item of this.outbox.values()) this.sendFrame({ type: "send", ...item });
  }

  pending(conv) {
    return [...this.outbox.values()].filter((item) => item.conv === conv);
  }

  saveOutbox() {
    try {
      localStorage.setItem(this.outboxKey, JSON.stringify([...this.outbox.values()]));
    } catch { /* private mode: outbox lives in memory only */ }
  }

  removeFromOutbox(cid) {
    if (this.outbox.delete(cid)) {
      this.saveOutbox();
      this.handlers.onOutboxChange?.();
    }
  }

  ping() {
    this.sendFrame({ type: "ping", t: performance.now(), rtt: this.rttMs ?? undefined });
  }

  startPinging() {
    clearInterval(this.pingTimer);
    this.lastPongAt = Date.now();
    this.ping();
    this.pingTimer = setInterval(() => {
      if (Date.now() - this.lastPongAt > DEAD_AFTER_MS) {
        this.forceReconnect();
        return;
      }
      this.ping();
    }, PING_EVERY_MS);
  }

  // ---------------------------------------------------------- receiving

  onFrame(data) {
    let message;
    try {
      message = this.protocol.decode(data);
    } catch (error) {
      console.warn("Could not decode frame", error);
      return;
    }

    switch (message.type) {
      case "auth_ok":
        this.ready = true;
        this.retryDelay = 500;
        this.setStatus("syncing");
        this.sendFrame({ type: "sync", last_seq: this.lastSeq }); // 1) catch up
        this.flushOutbox();                                       // 2) resend anything unacked
        this.startPinging();
        break;

      case "sync_done":
        this.lastSeq = Math.max(this.lastSeq, message.last_seq);
        this.synced = true;
        this.setStatus("online");
        break;

      case "msg":
        // Only advance lastSeq once the catch-up is complete, so a gap can
        // never be skipped if we disconnect in the middle of a sync.
        if (this.synced) this.lastSeq = Math.max(this.lastSeq, message.seq);
        this.removeFromOutbox(message.cid);
        this.handlers.onMessage?.(message);
        break;

      case "ack":
        this.removeFromOutbox(message.cid);
        break;

      case "pong":
        this.lastPongAt = Date.now();
        this.rttMs = performance.now() - message.t;
        this.handlers.onStatus?.(this.status);
        break;

      case "presence":
        this.handlers.onPresence?.(message.online);
        break;

      case "group_added":
        this.handlers.onGroupAdded?.(message);
        break;

      case "error":
        if (message.code === "bad_token") {
          this.stop();
          this.handlers.onAuthFailed?.();
        } else {
          console.warn("Server error:", message.code, message.text);
          this.handlers.onServerError?.(message);
        }
        break;

      default:
        break;
    }
  }
}
