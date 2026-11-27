"""Conversations. Each is private (only the people in it can open it) or shared (anyone signed in can).

The Board Room is private: just Krish and Claude Krish. Every message is kept, so the conversation persists
from one visit to the next.
"""
import sqlite3

from app.core.errors import Forbidden, Invalid, NotFound
from app.core.util import now


def _message(row: sqlite3.Row) -> dict:
    return {"id": row["id"], "channel": row["channel_id"], "from": row["sender_id"], "text": row["text"], "at": row["at"]}


def _channel(con: sqlite3.Connection, row: sqlite3.Row) -> dict:
    members = [r["person_id"] for r in con.execute("SELECT person_id FROM channel_members WHERE channel_id=? ORDER BY joined_at, person_id", (row["id"],))]
    last = con.execute("SELECT * FROM messages WHERE channel_id=? ORDER BY id DESC LIMIT 1", (row["id"],)).fetchone()
    return {"id": row["id"], "kind": row["kind"], "visibility": row["visibility"], "name": row["name"], "created_at": row["created_at"],
            "members": members, "last": _message(last) if last else None}


def _readable(ch: dict, me: str) -> bool:
    return ch["visibility"] == "shared" or me in ch["members"]


def list_channels(con: sqlite3.Connection, me: str) -> list[dict]:
    channels = [_channel(con, r) for r in con.execute("SELECT * FROM channels ORDER BY created_at, id")]
    return [c for c in channels if _readable(c, me)]


def get_channel(con: sqlite3.Connection, cid: str, me: str | None = None) -> dict:
    """The conversation. When `me` is given, it must be one that person may open."""
    row = con.execute("SELECT * FROM channels WHERE id=?", (cid,)).fetchone()
    if row is None:
        raise NotFound("That conversation does not exist.")
    ch = _channel(con, row)
    if me is not None and not _readable(ch, me):
        raise Forbidden("That conversation is private. Only the people in it can open it.")
    return ch


def messages(con: sqlite3.Connection, cid: str, me: str, after: int = 0, before: int = 0, limit: int = 100) -> dict:
    """The newest `limit` messages, or the ones after `after` (new arrivals), or the ones before `before` (earlier history)."""
    get_channel(con, cid, me)
    if after:
        rows = con.execute("SELECT * FROM messages WHERE channel_id=? AND id>? ORDER BY id LIMIT ?", (cid, after, limit)).fetchall()
        return {"items": [_message(r) for r in rows], "has_more": False}
    rows = con.execute("SELECT * FROM messages WHERE channel_id=? AND (?=0 OR id<?) ORDER BY id DESC LIMIT ?", (cid, before, before, limit + 1)).fetchall()
    more = len(rows) > limit
    return {"items": [_message(r) for r in reversed(rows[:limit])], "has_more": more}


def post(con: sqlite3.Connection, cid: str, sender: str, text: str) -> dict:
    ch = get_channel(con, cid)
    if sender not in ch["members"]:
        raise Invalid("Only the people in this conversation can write in it.")
    cur = con.execute("INSERT INTO messages(channel_id,sender_id,text,at) VALUES(?,?,?,?)", (cid, sender, text, now()))
    return _message(con.execute("SELECT * FROM messages WHERE id=?", (cur.lastrowid,)).fetchone())
