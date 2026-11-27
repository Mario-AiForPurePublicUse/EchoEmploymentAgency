"""Thinking: a running trace of what an agent is doing about a conversation.

The intelligence layer writes a line here at each step (it received something, it is working on something, it is
waiting, it answered). The Thinking tab of a room reads them back. Only what really happened is written: with no
model connected, the trace says exactly that and nothing is made up. Whoever can open the room can read its trace.
"""
import sqlite3

from app.core import policy
from app.core.errors import Invalid
from app.core.util import now
from app.services import chat_service


def _line(row: sqlite3.Row) -> dict:
    return {"id": row["id"], "channel": row["channel_id"], "person": row["person_id"], "at": row["at"], "kind": row["kind"],
            "label": policy.THINKING_LABEL[row["kind"]], "text": row["text"]}


def add(con: sqlite3.Connection, channel_id: str, person_id: str, kind: str, text: str, at: str | None = None) -> dict:
    if kind not in policy.THINKING_LABEL:
        raise Invalid(f"“{kind}” is not a kind of thinking. The kinds are: {', '.join(policy.THINKING_LABEL)}.")
    cur = con.execute("INSERT INTO thinking(channel_id,person_id,at,kind,text) VALUES(?,?,?,?,?)", (channel_id, person_id, at or now(), kind, text))
    return _line(con.execute("SELECT * FROM thinking WHERE id=?", (cur.lastrowid,)).fetchone())


def _state(last: sqlite3.Row | None) -> str:
    if last is None or last["kind"] in ("answered", "call"):
        return "idle"
    return "waiting" if last["kind"] == "waiting" else "working"


def trace(con: sqlite3.Connection, cid: str, me: str, after: int = 0, limit: int = 60) -> dict:
    """The newest `limit` lines (oldest first), or the lines after `after`, plus what each agent in the room is doing now."""
    channel = chat_service.get_channel(con, cid, me)
    if after:
        rows = con.execute("SELECT * FROM thinking WHERE channel_id=? AND id>? ORDER BY id LIMIT ?", (cid, after, limit)).fetchall()
    else:
        rows = list(reversed(con.execute("SELECT * FROM thinking WHERE channel_id=? ORDER BY id DESC LIMIT ?", (cid, limit)).fetchall()))
    agents = []
    for pid in channel["members"]:
        who = con.execute("SELECT kind, origin FROM people WHERE id=?", (pid,)).fetchone()
        if who["kind"] != "agent" or who["origin"] != "internal":
            continue
        last = con.execute("SELECT * FROM thinking WHERE channel_id=? AND person_id=? ORDER BY id DESC LIMIT 1", (cid, pid)).fetchone()
        agents.append({"id": pid, "state": _state(last), "since": last["at"] if last else None})
    return {"items": [_line(r) for r in rows], "agents": agents}
