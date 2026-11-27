"""Conversations: the Board Room, direct chats and group chats."""
import sqlite3
import uuid

from app.core import config
from app.core.errors import Invalid, NotFound
from app.core.util import now


def _message(row: sqlite3.Row) -> dict:
    return {"id": row["id"], "channel": row["channel_id"], "from": row["sender_id"], "text": row["text"], "at": row["at"]}


def _channel(con: sqlite3.Connection, row: sqlite3.Row) -> dict:
    members = [r["person_id"] for r in con.execute(
        "SELECT person_id FROM channel_members WHERE channel_id=? ORDER BY joined_at, person_id", (row["id"],))]
    last = con.execute("SELECT * FROM messages WHERE channel_id=? ORDER BY id DESC LIMIT 1", (row["id"],)).fetchone()
    return {"id": row["id"], "kind": row["kind"], "name": row["name"], "purpose": row["purpose"],
            "archived": bool(row["archived"]), "created_at": row["created_at"], "members": members,
            "last": _message(last) if last else None}


def list_channels(con: sqlite3.Connection) -> list[dict]:
    return [_channel(con, r) for r in con.execute("SELECT * FROM channels ORDER BY created_at, id")]


def get_channel(con: sqlite3.Connection, cid: str) -> dict:
    row = con.execute("SELECT * FROM channels WHERE id=?", (cid,)).fetchone()
    if row is None:
        raise NotFound("That conversation does not exist.")
    return _channel(con, row)


def members_detail(con: sqlite3.Connection, cid: str) -> list[dict]:
    get_channel(con, cid)
    rows = con.execute(
        "SELECT p.id, p.name, p.kind, p.title, m.joined_at FROM channel_members m JOIN people p ON p.id=m.person_id "
        "WHERE m.channel_id=? ORDER BY m.joined_at, p.name", (cid,))
    return [dict(r) for r in rows]


def messages(con: sqlite3.Connection, cid: str, after: int = 0, limit: int = 300) -> list[dict]:
    get_channel(con, cid)
    if after:
        rows = con.execute("SELECT * FROM messages WHERE channel_id=? AND id>? ORDER BY id LIMIT ?", (cid, after, limit)).fetchall()
    else:
        rows = con.execute("SELECT * FROM (SELECT * FROM messages WHERE channel_id=? ORDER BY id DESC LIMIT ?) ORDER BY id",
                           (cid, limit)).fetchall()
    return [_message(r) for r in rows]


def post(con: sqlite3.Connection, cid: str, sender: str, text: str) -> dict:
    ch = get_channel(con, cid)
    if ch["archived"]:
        raise Invalid("This group chat is archived. It is kept for the record.")
    if sender not in ch["members"]:
        raise Invalid("Only the people in this conversation can write in it.")
    cur = con.execute("INSERT INTO messages(channel_id,sender_id,text,at) VALUES(?,?,?,?)", (cid, sender, text, now()))
    return _message(con.execute("SELECT * FROM messages WHERE id=?", (cur.lastrowid,)).fetchone())


def _check_people(con: sqlite3.Connection, ids: list[str]) -> None:
    for pid in ids:
        if con.execute("SELECT 1 FROM people WHERE id=?", (pid,)).fetchone() is None:
            raise NotFound(f"There is no one called {pid}.")


def create_group(con: sqlite3.Connection, name: str, purpose: str, members: list[str]) -> dict:
    everyone = list(dict.fromkeys([config.ME, *members]))
    _check_people(con, everyone)
    if len(everyone) < 2:
        raise Invalid("A group needs at least one other person or agent.")
    if len(everyone) > config.MAX_GROUP:
        raise Invalid(f"A group has up to {config.MAX_GROUP} members, counting you.")
    cid = "grp:" + uuid.uuid4().hex[:8]
    t = now()
    con.execute("INSERT INTO channels(id,kind,name,purpose,created_at) VALUES(?,?,?,?,?)", (cid, "group", name, purpose, t))
    con.executemany("INSERT INTO channel_members(channel_id,person_id,joined_at) VALUES(?,?,?)", [(cid, m, t) for m in everyone])
    return get_channel(con, cid)


def _group(con: sqlite3.Connection, cid: str) -> dict:
    ch = get_channel(con, cid)
    if ch["kind"] != "group":
        raise Invalid("Only group chats can change who is in them.")
    if ch["archived"]:
        raise Invalid("This group chat is archived.")
    return ch


def change_members(con: sqlite3.Connection, cid: str, add: list[str], remove: list[str]) -> dict:
    ch = _group(con, cid)
    _check_people(con, add)
    if config.ME in remove:
        raise Invalid("You cannot remove yourself from your own group chat. Archive it instead.")
    final = [m for m in ch["members"] if m not in remove]
    final += [m for m in dict.fromkeys(add) if m not in final]
    if len(final) > config.MAX_GROUP:
        raise Invalid(f"A group has up to {config.MAX_GROUP} members, counting you.")
    if len(final) < 2:
        raise Invalid("A group needs at least two members.")
    t = now()
    for m in remove:
        con.execute("DELETE FROM channel_members WHERE channel_id=? AND person_id=?", (cid, m))
    for m in final:
        con.execute("INSERT OR IGNORE INTO channel_members(channel_id,person_id,joined_at) VALUES(?,?,?)", (cid, m, t))
    return get_channel(con, cid)


def archive(con: sqlite3.Connection, cid: str) -> dict:
    _group(con, cid)
    con.execute("UPDATE channels SET archived=1 WHERE id=?", (cid,))
    return get_channel(con, cid)
