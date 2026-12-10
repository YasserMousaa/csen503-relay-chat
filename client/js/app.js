// User interface: login screen, conversation list, chat view, new-group dialog.
// Network work lives in connection.js (real-time) and api.js (HTTP).
import { api, ApiError } from "./api.js";
import { ChatConnection } from "./connection.js";

const $ = (id) => document.getElementById(id);
const SESSION_KEY = "relay.session";
const PROTOCOL_KEY = "relay.protocol";

// ------------------------------------------------------------ storage helpers

function load(key, fallback) {
  try {
    const raw = localStorage.getItem(key);
    return raw === null ? fallback : JSON.parse(raw);
  } catch {
    return fallback;
  }
}
function save(key, value) {
  try {
    if (value === null) localStorage.removeItem(key);
    else localStorage.setItem(key, JSON.stringify(value));
  } catch { /* storage unavailable: nothing to do */ }
}

// ------------------------------------------------------------ state

const state = {
  me: null,
  token: null,
  protocol: load(PROTOCOL_KEY, "json"),
  users: [],               // other usernames
  online: new Set(),
  groups: new Map(),       // conv -> {conv, name, members}
  messages: new Map(),     // conv -> Map(seq -> msg)   (seq makes duplicates impossible)
  lastRead: {},            // conv -> highest seq the user has seen (saved per user)
  active: null,            // conv currently open
  connection: null,
  status: "offline",
};

const dmConv = (a, b) => `dm:${[a, b].sort().join(":")}`;
const otherUser = (conv) => conv.split(":").slice(1).find((name) => name !== state.me);
const formatTime = (ms) => new Date(ms).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });

function convTitle(conv) {
  if (conv.startsWith("g:")) return state.groups.get(conv)?.name ?? "Group";
  return otherUser(conv);
}

function lastMessage(conv) {
  const stored = state.messages.get(conv);
  let last = null;
  if (stored) for (const message of stored.values()) if (!last || message.seq > last.seq) last = message;
  return last;
}

// Unread = messages from other people newer than the last one this user saw.
function unreadCount(conv) {
  const seen = state.lastRead[conv] ?? 0;
  let count = 0;
  for (const message of state.messages.get(conv)?.values() ?? []) {
    if (message.seq > seen && message.sender !== state.me) count++;
  }
  return count;
}

function markRead(conv) {
  const last = lastMessage(conv);
  if (!last || (state.lastRead[conv] ?? 0) >= last.seq) return;
  state.lastRead[conv] = last.seq;
  save(`relay.read.${state.me}`, state.lastRead);
}

// ------------------------------------------------------------ rendering

let renderQueued = false;
function scheduleRender() {
  // A sync can deliver hundreds of messages at once; draw once per frame.
  if (renderQueued) return;
  renderQueued = true;
  requestAnimationFrame(() => {
    renderQueued = false;
    renderLists();
    renderChat();
  });
}

function renderStatus() {
  const element = $("status");
  const rtt = state.connection?.rttMs;
  const labels = {
    connecting: "Connecting…",
    syncing: "Syncing…",
    offline: "Offline · retrying…",
    online: `Online · ${state.protocol === "binary" ? "Binary" : "JSON"}${rtt != null ? ` · ${Math.round(rtt)} ms` : ""}`,
  };
  element.className = `status ${state.status}`;
  $("status-text").textContent = labels[state.status] ?? state.status;
}

function renderProtocolPickers() {
  document.querySelectorAll("[data-protocol-picker] button").forEach((button) => {
    button.classList.toggle("active", button.dataset.protocol === state.protocol);
  });
}

function convButton(conv, { title, preview, initials, online }) {
  const li = document.createElement("li");
  const button = document.createElement("button");
  button.type = "button";
  button.classList.toggle("active", conv === state.active);
  button.addEventListener("click", () => openConversation(conv));

  const avatar = document.createElement("span");
  avatar.className = "avatar";
  avatar.textContent = initials;
  if (online) {
    const dot = document.createElement("i");
    dot.className = "presence";
    avatar.append(dot);
  }

  const text = document.createElement("span");
  text.className = "conv-text";
  const strong = document.createElement("strong");
  strong.textContent = title;
  const small = document.createElement("span");
  small.textContent = preview;
  text.append(strong, small);

  button.append(avatar, text);
  const unread = conv === state.active ? 0 : unreadCount(conv);
  if (unread) {
    const badge = document.createElement("span");
    badge.className = "badge";
    badge.textContent = unread > 99 ? "99+" : String(unread);
    button.append(badge);
  }
  li.append(button);
  return li;
}

function previewOf(conv, fallback) {
  const last = lastMessage(conv);
  if (!last) return fallback;
  const who = last.sender === state.me ? "You: " : conv.startsWith("g:") ? `${last.sender}: ` : "";
  return who + last.text;
}

function byRecent(a, b) {
  const ta = lastMessage(a.conv)?.seq ?? 0;
  const tb = lastMessage(b.conv)?.seq ?? 0;
  return tb - ta || a.title.localeCompare(b.title);
}

function renderLists() {
  const groups = [...state.groups.values()].map((g) => ({ ...g, title: g.name })).sort(byRecent);
  $("group-list").replaceChildren(...groups.map((g) => convButton(g.conv, {
    title: g.title,
    preview: previewOf(g.conv, `${g.members.length} members`),
    initials: g.name.slice(0, 1),
  })));
  $("no-groups").classList.toggle("hidden", groups.length > 0);

  const people = state.users.map((name) => ({ conv: dmConv(state.me, name), title: name })).sort(byRecent);
  $("people-list").replaceChildren(...people.map((p) => convButton(p.conv, {
    title: p.title,
    preview: previewOf(p.conv, state.online.has(p.title) ? "Online" : "Offline"),
    initials: p.title.slice(0, 1),
    online: state.online.has(p.title),
  })));
  $("no-people").classList.toggle("hidden", people.length > 0);
}

function bubble({ text, sender, time, mine, pending, showSender }) {
  const row = document.createElement("div");
  row.className = `bubble-row${mine ? " mine" : ""}${pending ? " pending" : ""}`;
  if (showSender) {
    const name = document.createElement("div");
    name.className = "sender";
    name.textContent = sender;
    row.append(name);
  }
  const body = document.createElement("div");
  body.className = "bubble";
  body.textContent = text;
  const meta = document.createElement("div");
  meta.className = "meta";
  meta.textContent = pending ? "Sending…" : mine ? `${time} ✓` : time;
  row.append(body, meta);
  return row;
}

function renderChat() {
  const conv = state.active;
  document.body.classList.toggle("in-chat", Boolean(conv));
  for (const id of ["chat-header", "messages", "composer"]) $(id).classList.toggle("hidden", !conv);
  $("chat-empty").classList.toggle("hidden", Boolean(conv));
  if (!conv) return;
  if (document.visibilityState === "visible") markRead(conv);

  const isGroup = conv.startsWith("g:");
  $("chat-title").textContent = convTitle(conv);
  if (isGroup) {
    $("chat-sub").textContent = (state.groups.get(conv)?.members ?? []).join(", ");
  } else {
    $("chat-sub").textContent = state.online.has(otherUser(conv)) ? "Online" : "Offline";
  }

  const container = $("messages");
  const nearBottom = container.scrollHeight - container.scrollTop - container.clientHeight < 80;

  const stored = [...(state.messages.get(conv)?.values() ?? [])].sort((a, b) => a.seq - b.seq);
  const pending = (state.connection?.pending(conv) ?? []).sort((a, b) => a.sent_at - b.sent_at);
  const rows = [];
  let previousSender = null;
  for (const message of stored) {
    const mine = message.sender === state.me;
    rows.push(bubble({
      text: message.text,
      sender: message.sender,
      time: formatTime(message.ts),
      mine,
      showSender: isGroup && !mine && message.sender !== previousSender,
    }));
    previousSender = message.sender;
  }
  for (const item of pending) {
    rows.push(bubble({ text: item.text, sender: state.me, mine: true, pending: true }));
  }
  container.replaceChildren(...rows);
  if (nearBottom || container.dataset.conv !== conv) container.scrollTop = container.scrollHeight;
  container.dataset.conv = conv;
}

// ------------------------------------------------------------ actions

function openConversation(conv) {
  state.active = conv;
  $("menu").classList.add("hidden");
  scheduleRender();
  if (window.matchMedia("(min-width: 760px)").matches) $("message-input").focus();
}

function addMessage(message) {
  let conversation = state.messages.get(message.conv);
  if (!conversation) {
    conversation = new Map();
    state.messages.set(message.conv, conversation);
  }
  if (conversation.has(message.seq)) return; // already have it: never show twice
  conversation.set(message.seq, message);
  if (message.conv.startsWith("dm:") && !state.users.includes(otherUser(message.conv))) refreshDirectory();
  scheduleRender();
}

// Reload the people and group lists. If a reload is already running, just
// remember to run once more afterwards (a sync can trigger this many times).
let directoryBusy = false;
let directoryAgain = false;
async function refreshDirectory() {
  if (!state.token) return;
  if (directoryBusy) {
    directoryAgain = true;
    return;
  }
  directoryBusy = true;
  try {
    const [{ users }, { groups }] = await Promise.all([api.users(state.token), api.groups(state.token)]);
    state.users = users.map((u) => u.username).filter((name) => name !== state.me);
    for (const user of users) if (user.online) state.online.add(user.username);
    for (const group of groups) state.groups.set(group.conv, group);
    scheduleRender();
  } catch (error) {
    if (error instanceof ApiError && error.status === 401) logout("Please log in again.");
  } finally {
    directoryBusy = false;
    if (directoryAgain) {
      directoryAgain = false;
      refreshDirectory();
    }
  }
}

function showAuth(message = "") {
  $("app-screen").classList.add("hidden");
  $("auth-screen").classList.remove("hidden");
  $("auth-error").textContent = message;
  document.body.classList.remove("in-chat");
}

function startApp(session) {
  state.me = session.username;
  state.token = session.token;
  state.lastRead = load(`relay.read.${state.me}`, {});
  save(SESSION_KEY, session);

  $("auth-screen").classList.add("hidden");
  $("app-screen").classList.remove("hidden");
  $("me-name").textContent = state.me;

  state.connection = new ChatConnection({
    token: state.token,
    username: state.me,
    protocol: state.protocol,
    handlers: {
      onStatus: (status) => {
        const cameOnline = status === "online" && state.status !== "online";
        state.status = status;
        renderStatus();
        if (cameOnline) refreshDirectory(); // pick up new users/groups made while we were away
      },
      onMessage: addMessage,
      onOutboxChange: scheduleRender,
      onPresence: (online) => {
        state.online = new Set(online);
        if (online.some((name) => name !== state.me && !state.users.includes(name))) refreshDirectory();
        scheduleRender();
      },
      onGroupAdded: (group) => {
        state.groups.set(group.conv, { conv: group.conv, name: group.name, members: group.members });
        scheduleRender();
      },
      onAuthFailed: () => logout("Your session expired. Please log in again."),
    },
  });
  state.connection.connect();
  refreshDirectory();
  renderProtocolPickers();
  scheduleRender();
}

async function logout(message = "") {
  const token = state.token;
  state.connection?.stop();
  Object.assign(state, {
    me: null, token: null, connection: null, active: null, status: "offline",
    users: [], online: new Set(), groups: new Map(), messages: new Map(), lastRead: {},
  });
  save(SESSION_KEY, null);
  showAuth(message);
  if (token) api.logout(token).catch(() => {});
}

function setProtocol(name) {
  if (name === state.protocol) return;
  state.protocol = name;
  save(PROTOCOL_KEY, name);
  renderProtocolPickers();
  state.connection?.switchProtocol(name);
}

// ------------------------------------------------------------ events

async function submitAuth(kind) {
  const username = $("username").value.trim();
  const password = $("password").value;
  if (!username || !password) {
    $("auth-error").textContent = "Enter a username and a password.";
    return;
  }
  const buttons = [$("login-btn"), $("register-btn")];
  buttons.forEach((b) => { b.disabled = true; });
  $("auth-error").textContent = "";
  try {
    const session = kind === "register" ? await api.register(username, password) : await api.login(username, password);
    $("password").value = "";
    startApp(session);
  } catch (error) {
    $("auth-error").textContent = error.message;
  } finally {
    buttons.forEach((b) => { b.disabled = false; });
  }
}

$("auth-form").addEventListener("submit", (event) => {
  event.preventDefault();
  submitAuth("login");
});
$("register-btn").addEventListener("click", () => submitAuth("register"));

document.querySelectorAll("[data-protocol-picker] button").forEach((button) => {
  button.addEventListener("click", () => setProtocol(button.dataset.protocol));
});

$("composer").addEventListener("submit", (event) => {
  event.preventDefault();
  const input = $("message-input");
  const text = input.value;
  if (!text.trim() || !state.active || !state.connection) return;
  state.connection.send(state.active, text);
  input.value = "";
  $("messages").dataset.conv = ""; // force scroll to the newest message
  scheduleRender();
});

$("back-btn").addEventListener("click", () => {
  state.active = null;
  scheduleRender();
});

$("menu-btn").addEventListener("click", () => {
  const menu = $("menu");
  menu.classList.toggle("hidden");
  $("menu-btn").setAttribute("aria-expanded", String(!menu.classList.contains("hidden")));
});
$("logout-btn").addEventListener("click", () => logout());

document.addEventListener("visibilitychange", () => {
  if (document.visibilityState === "visible" && state.active) scheduleRender();
});

// New group dialog
$("new-group-btn").addEventListener("click", () => {
  $("group-name").value = "";
  $("group-error").textContent = "";
  $("group-members").replaceChildren(...state.users.map((name) => {
    const label = document.createElement("label");
    const box = document.createElement("input");
    box.type = "checkbox";
    box.value = name;
    label.append(box, document.createTextNode(name));
    return label;
  }));
  if (!state.users.length) $("group-error").textContent = "Nobody else has an account yet.";
  $("group-dialog").showModal();
});
$("group-cancel").addEventListener("click", () => $("group-dialog").close());
$("group-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const name = $("group-name").value.trim();
  const members = [...$("group-members").querySelectorAll("input:checked")].map((box) => box.value);
  if (!name) { $("group-error").textContent = "Give the group a name."; return; }
  if (!members.length) { $("group-error").textContent = "Pick at least one member."; return; }
  try {
    const group = await api.createGroup(state.token, name, members);
    state.groups.set(group.conv, group);
    $("group-dialog").close();
    openConversation(group.conv);
  } catch (error) {
    $("group-error").textContent = error.message;
  }
});

// ------------------------------------------------------------ start

async function boot() {
  renderProtocolPickers();
  const session = load(SESSION_KEY, null);
  if (!session?.token) {
    showAuth();
    return;
  }
  try {
    await api.me(session.token);
  } catch (error) {
    // 401 = token no longer valid. Any other error (server unreachable) -> start
    // anyway; the connection keeps retrying and syncs when the server is back.
    if (error instanceof ApiError && error.status === 401) {
      save(SESSION_KEY, null);
      showAuth("Please log in again.");
      return;
    }
  }
  startApp(session);
}

boot();
