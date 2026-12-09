"""Persistent storage in SQLite (one file: data/chat.db).

Tables
  users          one row per registered account (password stored as a salted hash)
  sessions       login tokens; a phone keeps its token so it stays logged in
  chat_groups    group chats
  group_members  which user belongs to which group
  messages       every chat message ever sent

Two columns of `messages` make delivery reliable:
  seq  INTEGER PRIMARY KEY AUTOINCREMENT
       A global, ever-increasing number given by the server. Clients remember
       the highest seq they have seen; after being offline they ask for
       "everything after seq N" (see ChatHub.on_sync).
  cid  TEXT UNIQUE
       A random id chosen by the CLIENT before sending. If the client sends
       the same message twice (e.g. it never got the ack because Wi-Fi
       dropped), the UNIQUE constraint stops it being stored twice.
"""

import os
import sqlite3
import time

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    username    TEXT PRIMARY KEY,
    pw_hash     TEXT NOT NULL,
    salt        TEXT NOT NULL,
    created_at  REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS sessions (
    token       TEXT PRIMARY KEY,
    username    TEXT NOT NULL REFERENCES users(username),
    created_at  REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS chat_groups (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT NOT NULL,
    created_by  TEXT NOT NULL REFERENCES users(username),
    created_at  REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS group_members (
    group_id    INTEGER NOT NULL REFERENCES chat_groups(id),
    username    TEXT NOT NULL REFERENCES users(username),
    PRIMARY KEY (group_id, username)
);

CREATE TABLE IF NOT EXISTS messages (
    seq         INTEGER PRIMARY KEY AUTOINCREMENT,
    cid         TEXT NOT NULL UNIQUE,
    conv        TEXT NOT NULL,
    sender      TEXT NOT NULL,
    text        TEXT NOT NULL,
    ts          REAL NOT NULL,   -- server time when stored (ms since 1970)
    sent_at     REAL             -- client time when the user pressed Send
);

CREATE INDEX IF NOT EXISTS idx_messages_conv ON messages(conv, seq);
"""


def group_conv(group_id):
    """Conversation id used for a group, e.g. 'g:3'."""
    return f"g:{group_id}"


def dm_conv(user_a, user_b):
    """Conversation id for a direct message: names sorted, e.g. 'dm:alice:bob'."""
    first, second = sorted((user_a, user_b))
    return f"dm:{first}:{second}"


class Database:
    """Thin wrapper around one SQLite connection.

    The server runs on a single asyncio thread, so one connection is enough.
    Each query takes well under a millisecond for a class-sized chat.
    """

    def __init__(self, path):
        folder = os.path.dirname(os.path.abspath(path))
        os.makedirs(folder, exist_ok=True)
        self.conn = sqlite3.connect(path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL")  # faster, crash-safe writes
        self.conn.execute("PRAGMA foreign_keys=ON")
        self.conn.executescript(SCHEMA)
        self.conn.commit()

    def close(self):
        self.conn.close()

    # ------------------------------------------------------------ users

    def create_user(self, username, pw_hash, salt):
        """Returns False if the username is already taken."""
        try:
            with self.conn:
                self.conn.execute(
                    "INSERT INTO users (username, pw_hash, salt, created_at) VALUES (?, ?, ?, ?)",
                    (username, pw_hash, salt, time.time()),
                )
            return True
        except sqlite3.IntegrityError:
            return False

    def get_user(self, username):
        row = self.conn.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()
        return dict(row) if row else None

    def user_exists(self, username):
        row = self.conn.execute("SELECT 1 FROM users WHERE username = ?", (username,)).fetchone()
        return row is not None

    def list_usernames(self):
        rows = self.conn.execute("SELECT username FROM users ORDER BY username").fetchall()
        return [row["username"] for row in rows]

    # --------------------------------------------------------- sessions

    def create_session(self, token, username):
        with self.conn:
            self.conn.execute(
                "INSERT INTO sessions (token, username, created_at) VALUES (?, ?, ?)",
                (token, username, time.time()),
            )

    def user_for_token(self, token):
        row = self.conn.execute("SELECT username FROM sessions WHERE token = ?", (token,)).fetchone()
        return row["username"] if row else None

    def delete_session(self, token):
        with self.conn:
            self.conn.execute("DELETE FROM sessions WHERE token = ?", (token,))

    # ----------------------------------------------------------- groups

    def create_group(self, name, creator, members):
        """Create a group; `members` must already include the creator."""
        with self.conn:
            cursor = self.conn.execute(
                "INSERT INTO chat_groups (name, created_by, created_at) VALUES (?, ?, ?)",
                (name, creator, time.time()),
            )
            group_id = cursor.lastrowid
            self.conn.executemany(
                "INSERT INTO group_members (group_id, username) VALUES (?, ?)",
                [(group_id, member) for member in sorted(set(members))],
            )
        return {"conv": group_conv(group_id), "name": name, "members": sorted(set(members))}

    def group_members(self, group_id):
        rows = self.conn.execute(
            "SELECT username FROM group_members WHERE group_id = ? ORDER BY username", (group_id,)
        ).fetchall()
        return [row["username"] for row in rows]

    def groups_for_user(self, username):
        rows = self.conn.execute(
            """SELECT g.id, g.name FROM chat_groups g
               JOIN group_members m ON m.group_id = g.id
               WHERE m.username = ? ORDER BY g.id""",
            (username,),
        ).fetchall()
        return [
            {"conv": group_conv(row["id"]), "name": row["name"], "members": self.group_members(row["id"])}
            for row in rows
        ]

    # --------------------------------------------------------- messages

    def insert_message(self, cid, conv, sender, text, ts, sent_at):
        """Store a message. Returns (row, is_new).

        If a message with the same cid already exists we return the stored
        row and is_new=False. This is how duplicates are dropped.
        """
        try:
            with self.conn:
                cursor = self.conn.execute(
                    "INSERT INTO messages (cid, conv, sender, text, ts, sent_at) VALUES (?, ?, ?, ?, ?, ?)",
                    (cid, conv, sender, text, ts, sent_at),
                )
            seq = cursor.lastrowid
            row = {"seq": seq, "cid": cid, "conv": conv, "sender": sender,
                   "text": text, "ts": ts, "sent_at": sent_at}
            return row, True
        except sqlite3.IntegrityError:
            existing = self.conn.execute("SELECT * FROM messages WHERE cid = ?", (cid,)).fetchone()
            return dict(existing), False

    def messages_after(self, seq):
        """All messages with a seq bigger than `seq`, oldest first."""
        rows = self.conn.execute("SELECT * FROM messages WHERE seq > ? ORDER BY seq", (seq,)).fetchall()
        return [dict(row) for row in rows]

    def max_seq(self):
        row = self.conn.execute("SELECT COALESCE(MAX(seq), 0) AS top FROM messages").fetchone()
        return row["top"]

    def message_count(self):
        return self.conn.execute("SELECT COUNT(*) AS n FROM messages").fetchone()["n"]
