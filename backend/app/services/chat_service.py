"""Conversations. Each is private (only the people in it can open it) or shared (anyone signed in can).

There are four kinds, and every one keeps all of its messages from one visit to the next:
- board:  Krish's Board Room with the project manager.
- direct: two people. The Board Room is the direct conversation between Krish and Claude Krish.
- group:  a group chat someone starts, with a name, 2 to 10 people, and an archive that makes it read-only.
- call:   the chat room made for one call. It stays after the call ends.
"""
import sqlite3
import uuid

from app.core.errors import Conflict, Forbidden, Invalid, NotFound
from app.core.util import join_names, now
from app.services import activity_service, employee_service, notification_service, org_service

MAX_GROUP = 10


def _message(row: sqlite3.Row) -> dict:
    return {"id": row["id"], "channel": row["channel_id"], "from": row["sender_id"], "text": row["text"], "at": row["at"]}


def _channel(con: sqlite3.Connection, row: sqlite3.Row) -> dict:
    members = [r["person_id"] for r in con.execute("SELECT person_id FROM channel_members WHERE channel_id=? ORDER BY joined_at, person_id", (row["id"],))]
    last = con.execute("SELECT * FROM messages WHERE channel_id=? ORDER BY id DESC LIMIT 1", (row["id"],)).fetchone()
    return {"id": row["id"], "kind": row["kind"], "visibility": row["visibility"], "name": row["name"], "created_at": row["created_at"],
            "archived": row["archived_at"] is not None, "members": members, "last": _message(last) if last else None}


def _readable(ch: dict, me: str) -> bool:
    return ch["visibility"] == "shared" or me in ch["members"]


def list_channels(con: sqlite3.Connection, me: str) -> list[dict]:
    """Everything this person may open, the most recently active first."""
    channels = [_channel(con, r) for r in con.execute("SELECT * FROM channels")]
    mine = [c for c in channels if _readable(c, me)]
    return sorted(mine, key=lambda c: c["last"]["at"] if c["last"] else c["created_at"], reverse=True)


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
    if ch["archived"]:
        raise Invalid("This group chat is archived, so nobody can write in it. Restore it to carry on.")
    employee_service.require_present(con, sender)       # the text channel is closed to a draft, suspended or retired employee
    cur = con.execute("INSERT INTO messages(channel_id,sender_id,text,at) VALUES(?,?,?,?)", (cid, sender, text, now()))
    humans = [m for m in ch["members"] if m != sender and org_service.get_person(con, m)["kind"] == "human"]
    if humans:                                           # one unread notification per conversation, refreshed by each new message
        notification_service.notify(con, humans, "message", f"New message from {org_service.get_person(con, sender)['name']}", text[:120], subject=("channel", cid), dedupe=f"msg:{cid}", coalesce=True)
    return _message(con.execute("SELECT * FROM messages WHERE id=?", (cur.lastrowid,)).fetchone())


def join(con: sqlite3.Connection, cid: str, person_id: str) -> None:
    """Put someone in a conversation. Who may do this is decided by the caller."""
    con.execute("INSERT OR IGNORE INTO channel_members(channel_id,person_id,joined_at) VALUES(?,?,?)", (cid, person_id, now()))


def _name(con: sqlite3.Connection, pid: str) -> str:
    person = org_service.get_person(con, pid)
    if person["origin"] == "external":
        raise Invalid(f"{person['name']} is an external assistant. It reaches Echo through the support channel, not through chat rooms.")
    employee_service.require_present(con, pid)          # a draft, suspended or retired employee cannot be added to a conversation
    return person["name"]


# --- direct messages -------------------------------------------------------------------------------------

def direct(con: sqlite3.Connection, me: str, other: str) -> dict:
    """The direct conversation between two people, started the first time it is asked for.
    If the two already share a Board Room, that is their direct conversation."""
    if other == me:
        raise Invalid("Choose someone else to message.")
    _name(con, other)
    found = con.execute("""SELECT c.id FROM channels c WHERE c.kind IN ('board','direct')
        AND (SELECT COUNT(*) FROM channel_members m WHERE m.channel_id=c.id) = 2
        AND EXISTS(SELECT 1 FROM channel_members m WHERE m.channel_id=c.id AND m.person_id=?)
        AND EXISTS(SELECT 1 FROM channel_members m WHERE m.channel_id=c.id AND m.person_id=?)""", (me, other)).fetchone()
    if found:
        return get_channel(con, found["id"], me)
    cid = "direct:" + ":".join(sorted((me, other)))
    con.execute("INSERT OR IGNORE INTO channels(id,kind,visibility,name,created_at) VALUES(?,?,?,?,?)", (cid, "direct", "private", "", now()))
    join(con, cid, me)
    join(con, cid, other)
    return get_channel(con, cid, me)


# --- group chats -----------------------------------------------------------------------------------------

def _group(con: sqlite3.Connection, cid: str, me: str) -> dict:
    ch = get_channel(con, cid, me)
    if ch["kind"] != "group":
        raise Invalid("That is not a group chat, so it cannot be changed this way.")
    return ch


def create_group(con: sqlite3.Connection, me: str, name: str, members: list[str]) -> dict:
    name = name.strip()
    if not name:
        raise Invalid("Give the group chat a name.")
    others = list(dict.fromkeys(m for m in members if m != me))
    if not others:
        raise Invalid("Choose at least one other person for the group chat.")
    if len(others) + 1 > MAX_GROUP:
        raise Invalid(f"A group chat can have at most {MAX_GROUP} people, counting you.")
    names = [_name(con, m) for m in others]
    cid = f"group:{uuid.uuid4().hex[:12]}"
    con.execute("INSERT INTO channels(id,kind,visibility,name,created_at) VALUES(?,?,?,?,?)", (cid, "group", "private", name, now()))
    for pid in (me, *others):
        join(con, cid, pid)
    activity_service.record(con, me, "group_created", "channel", cid, f"{_name(con, me)} started the group chat “{name}” with {join_names(names)}.")
    return get_channel(con, cid, me)


def add_member(con: sqlite3.Connection, cid: str, me: str, person: str) -> dict:
    ch = _group(con, cid, me)
    if ch["archived"]:
        raise Invalid("This group chat is archived. Restore it before adding people.")
    who = _name(con, person)
    if person in ch["members"]:
        raise Conflict(f"{who} is already in this group chat.")
    if len(ch["members"]) >= MAX_GROUP:
        raise Invalid(f"A group chat can have at most {MAX_GROUP} people, counting you.")
    join(con, cid, person)
    activity_service.record(con, me, "group_member_added", "channel", cid, f"{_name(con, me)} added {who} to the group chat “{ch['name']}”.")
    return get_channel(con, cid, me)


def set_archived(con: sqlite3.Connection, cid: str, me: str, archived: bool) -> dict:
    """An archived group chat can still be read, but nobody can write in it. It can be restored."""
    ch = _group(con, cid, me)
    if ch["archived"] == archived:
        return ch
    con.execute("UPDATE channels SET archived_at=? WHERE id=?", (now() if archived else None, cid))
    activity_service.record(con, me, "group_archived" if archived else "group_restored", "channel", cid,
                            f"{_name(con, me)} {'archived' if archived else 'restored'} the group chat “{ch['name']}”.")
    return get_channel(con, cid, me)
