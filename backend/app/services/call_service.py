"""Calls: a live call started from a room, with its own chat room, that agents can be invited into.

Starting a call makes a chat room just for that call (`call:<number>`). It holds the messages sent during the
call and stays afterwards as a record. Whoever starts the call is in it; the agents who were in the room are
invited, and more agents can be invited while it runs. The call ends when no person is left in it.

What is real: who is invited, who has joined and who has left, the call's chat room, and the log.
PLACEHOLDER: no sound, video or screen reaches an agent. An invited agent joins only when the intelligence layer
answers (`agent_state`); with no model connected it stays invited and the screen says so.
"""
import sqlite3

from app import intelligence
from app.core import policy
from app.core.errors import Conflict, Forbidden, Invalid, NotFound
from app.core.util import now, seconds_since
from app.services import activity_service, chat_service, org_service, employee_service

STALE_SECONDS = 30        # a person who has not checked in for this long has closed the page, so they are no longer in the call
STATES = ("invited", "joined", "left", "declined")


def _participants(con: sqlite3.Connection, call_id: int) -> list[dict]:
    rows = con.execute("""SELECT cp.*, p.kind FROM call_participants cp JOIN people p ON p.id=cp.person_id
                          WHERE cp.call_id=? ORDER BY cp.rowid""", (call_id,))
    return [{"person": r["person_id"], "kind": r["kind"], "state": r["state"], "invited_by": r["invited_by"],
             "joined_at": r["joined_at"], "left_at": r["left_at"], "muted": bool(r["muted"])} for r in rows]


def _call(con: sqlite3.Connection, row: sqlite3.Row) -> dict:
    meeting = con.execute("SELECT id FROM meetings WHERE call_id=?", (row["id"],)).fetchone()
    return {"meeting_id": meeting["id"] if meeting else None, "id": row["id"], "channel_id": row["channel_id"], "chat_id": row["chat_id"], "started_by": row["started_by"],
            "started_at": row["started_at"], "ended_at": row["ended_at"], "end_reason": row["end_reason"], "active": row["ended_at"] is None,
            "participants": _participants(con, row["id"])}


def _row(con: sqlite3.Connection, call_id: int) -> sqlite3.Row:
    row = con.execute("SELECT * FROM calls WHERE id=?", (call_id,)).fetchone()
    if row is None:
        raise NotFound("That call does not exist.")
    return row


def _minutes(seconds: float) -> str:
    seconds = int(seconds)
    return f"{seconds // 60} min {seconds % 60} s" if seconds >= 60 else f"{seconds} s"


def _end(con: sqlite3.Connection, row: sqlite3.Row, reason: str) -> None:
    from app.services import media_service
    media_service.revoke_call(con, row["id"], "the call ended")
    stamp = now()
    con.execute("UPDATE calls SET ended_at=?, end_reason=? WHERE id=? AND ended_at IS NULL", (stamp, reason, row["id"]))
    con.execute("UPDATE call_participants SET state='left', left_at=? WHERE call_id=? AND state='joined'", (stamp, row["id"]))
    activity_service.record(con, row["started_by"], "call_ended", "call", row["id"],
                            f"The call ended after {_minutes(seconds_since(row['started_at']))}. {reason}")
    from app.services import meeting_service         # the meeting's notes become a draft for a person to review
    meeting_service.finish(con, row["id"])


def _expire(con: sqlite3.Connection, row: sqlite3.Row) -> sqlite3.Row:
    """End a call that nobody is connected to any more, for example because the page was closed."""
    if row["ended_at"] is not None:
        return row
    people = con.execute("""SELECT cp.seen_at FROM call_participants cp JOIN people p ON p.id=cp.person_id
                            WHERE cp.call_id=? AND cp.state='joined' AND p.kind='human'""", (row["id"],)).fetchall()
    if not any(p["seen_at"] and seconds_since(p["seen_at"]) <= STALE_SECONDS for p in people):
        _end(con, row, "No one was connected any more." if people else "Everyone left.")
        return _row(con, row["id"])
    return row


def _access(con: sqlite3.Connection, row: sqlite3.Row, me: str) -> dict:
    """You may see a call if you are in it (agents are, once invited) or may open the room it started from."""
    if con.execute("SELECT 1 FROM call_participants WHERE call_id=? AND person_id=?", (row["id"], me)).fetchone():
        return chat_service.get_channel(con, row["channel_id"])
    return chat_service.get_channel(con, row["channel_id"], me)


def _label(con: sqlite3.Connection, ch: dict) -> str:
    if ch["kind"] == "group":
        return f"the group chat “{ch['name']}”"
    if ch["kind"] == "board":
        return "the Board Room"
    return "a direct message"


def get(con: sqlite3.Connection, call_id: int, me: str, heartbeat: bool = False) -> dict:
    """The call. `heartbeat` marks that this person's page is still open."""
    row = _row(con, call_id)
    _access(con, row, me)
    if heartbeat and row["ended_at"] is None:
        con.execute("UPDATE call_participants SET seen_at=? WHERE call_id=? AND person_id=? AND state='joined'", (now(), call_id, me))
    return _call(con, _expire(con, row))


def active_for(con: sqlite3.Connection, channel_id: str, me: str) -> dict | None:
    """The call now running from this room, if any."""
    chat_service.get_channel(con, channel_id, me)
    row = con.execute("SELECT * FROM calls WHERE channel_id=? AND ended_at IS NULL ORDER BY id DESC LIMIT 1", (channel_id,)).fetchone()
    if row is None:
        return None
    row = _expire(con, row)
    return _call(con, row) if row["ended_at"] is None else None


def _set_joined(con: sqlite3.Connection, call_id: int, person: str, invited_by: str = "") -> None:
    stamp = now()
    con.execute("""INSERT INTO call_participants(call_id,person_id,state,invited_by,joined_at,seen_at) VALUES(?,?,'joined',?,?,?)
                   ON CONFLICT(call_id,person_id) DO UPDATE SET state='joined', joined_at=excluded.joined_at, seen_at=excluded.seen_at, left_at=NULL""",
                (call_id, person, invited_by, stamp, stamp))


def start(con: sqlite3.Connection, channel_id: str, me: str) -> dict:
    """Start a call from a room, or rejoin the one already running there. The agents in the room are invited."""
    ch = chat_service.get_channel(con, channel_id, me)
    if me not in ch["members"]:
        raise Invalid("Only the people in a conversation can start a call from it.")
    if ch["kind"] == "call":
        raise Invalid("A call has its own chat room. Start the call from a Board Room, a direct message or a group chat.")
    if ch["archived"]:
        raise Invalid("This group chat is archived. Restore it before starting a call.")
    running = active_for(con, channel_id, me)
    if running:
        return join(con, running["id"], me)
    stamp = now()
    cur = con.execute("INSERT INTO calls(channel_id,started_by,started_at) VALUES(?,?,?)", (channel_id, me, stamp))
    call_id, chat_id = cur.lastrowid, f"call:{cur.lastrowid}"
    con.execute("INSERT INTO channels(id,kind,visibility,name,created_at) VALUES(?,?,?,?,?)", (chat_id, "call", "private", "", stamp))
    con.execute("UPDATE calls SET chat_id=? WHERE id=?", (chat_id, call_id))
    chat_service.join(con, chat_id, me)
    _set_joined(con, call_id, me)
    invited = [pid for pid in ch["members"] if pid != me and org_service.get_person(con, pid)["kind"] == "agent" and org_service.get_person(con, pid)["origin"] == "internal"]
    if len(invited) + 1 > policy.MAX_MEETING_PEOPLE:
        raise Invalid(f"A meeting can have at most {policy.MAX_MEETING_PEOPLE} people.")
    for pid in invited:
        con.execute("INSERT INTO call_participants(call_id,person_id,state,invited_by) VALUES(?,?, 'invited',?)", (call_id, pid, me))
        chat_service.join(con, chat_id, pid)
    names = [org_service.get_person(con, pid)["name"] for pid in invited]
    activity_service.record(con, me, "call_started", "call", call_id,
                            f"{org_service.get_person(con, me)['name']} started a call from {_label(con, ch)}" + (f" and invited {', '.join(names)}." if names else "."))
    call = _call(con, _row(con, call_id))
    from app.services import meeting_service
    meeting_service.begin(con, call)
    call = _call(con, _row(con, call_id))
    for pid in invited:
        intelligence.get_backend().on_call_invite(con, call, pid)
    return call


def join(con: sqlite3.Connection, call_id: int, me: str) -> dict:
    row = _row(con, call_id)
    ch = _access(con, row, me)
    if row["ended_at"] is not None:
        raise Conflict("That call has ended. Start a new one.")
    mine = con.execute("SELECT state FROM call_participants WHERE call_id=? AND person_id=?", (call_id, me)).fetchone()
    if mine and mine["state"] == "removed":
        raise Forbidden("You were removed from this call, so you cannot rejoin it.")
    if me not in ch["members"] and not mine:
        raise Invalid("Only the people in the room the call started from can join it.")
    _set_joined(con, call_id, me)
    chat_service.join(con, row["chat_id"], me)
    return _call(con, _row(con, call_id))


def leave(con: sqlite3.Connection, call_id: int, me: str) -> dict:
    """Leave the call. When no person is left in it, the call ends."""
    row = _expire(con, _row(con, call_id))
    _access(con, row, me)
    if row["ended_at"] is not None:
        return _call(con, row)
    con.execute("UPDATE call_participants SET state='left', left_at=? WHERE call_id=? AND person_id=? AND state='joined'", (now(), call_id, me))
    from app.services import media_service
    media_service.revoke(con, call_id, me, "left the call")
    left = con.execute("""SELECT 1 FROM call_participants cp JOIN people p ON p.id=cp.person_id
                          WHERE cp.call_id=? AND cp.state='joined' AND p.kind='human'""", (call_id,)).fetchone()
    if left is None:
        _end(con, row, "Everyone left.")
    return _call(con, _row(con, call_id))


def invite(con: sqlite3.Connection, call_id: int, me: str, person: str) -> dict:
    """Bring an agent into the call. Its chat room gains them too, so they can read and write in it."""
    row = _expire(con, _row(con, call_id))
    _access(con, row, me)
    if row["ended_at"] is not None:
        raise Conflict("That call has ended. Start a new one.")
    mine = con.execute("SELECT state FROM call_participants WHERE call_id=? AND person_id=?", (call_id, me)).fetchone()
    if mine is None or mine["state"] != "joined":
        raise Invalid("Join the call before inviting anyone to it.")
    who = org_service.get_person(con, person)
    if who["kind"] != "agent" or who["origin"] != "internal":
        raise Invalid("Only Echo's own AI agents can be invited to a call for now. A person without an account, or an external assistant, cannot join one.")
    employee_service.require_present(con, person)          # a draft, suspended or retired employee cannot be invited
    existing = con.execute("SELECT state FROM call_participants WHERE call_id=? AND person_id=?", (call_id, person)).fetchone()
    inside = con.execute("SELECT COUNT(*) FROM call_participants WHERE call_id=? AND state IN ('invited','joined')", (call_id,)).fetchone()[0]
    if inside >= policy.MAX_MEETING_PEOPLE and not (existing and existing["state"] in ("invited", "joined")):
        raise Invalid(f"A meeting can have at most {policy.MAX_MEETING_PEOPLE} people.")
    if existing and existing["state"] in ("invited", "joined"):
        raise Conflict(f"{who['name']} is already in this call or has been invited to it.")
    con.execute("""INSERT INTO call_participants(call_id,person_id,state,invited_by) VALUES(?,?, 'invited',?)
                   ON CONFLICT(call_id,person_id) DO UPDATE SET state='invited', invited_by=excluded.invited_by, left_at=NULL""", (call_id, person, me))
    chat_service.join(con, row["chat_id"], person)
    activity_service.record(con, me, "call_invited", "call", call_id, f"{org_service.get_person(con, me)['name']} invited {who['name']} to the call.")
    call = _call(con, _row(con, call_id))
    intelligence.get_backend().on_call_invite(con, call, person)
    return call


def agent_state(con: sqlite3.Connection, call_id: int, person: str, state: str) -> dict:
    """How an agent answers an invitation, or leaves. Called by the intelligence layer, never from a screen."""
    if state not in ("joined", "left", "declined"):
        raise Invalid("An agent can join, leave or decline a call.")
    row = _row(con, call_id)
    if row["ended_at"] is not None:
        raise Conflict("That call has ended.")
    mine = con.execute("SELECT state FROM call_participants WHERE call_id=? AND person_id=?", (call_id, person)).fetchone()
    if mine is None:
        raise Invalid("That agent was not invited to this call.")
    if state == "joined":
        employee_service.require_present(con, person)
    stamp = now()
    if state == "joined":
        con.execute("UPDATE call_participants SET state='joined', joined_at=?, left_at=NULL WHERE call_id=? AND person_id=?", (stamp, call_id, person))
    else:
        con.execute("UPDATE call_participants SET state=?, left_at=? WHERE call_id=? AND person_id=?", (state, stamp, call_id, person))
    name = org_service.get_person(con, person)["name"]
    activity_service.record(con, person, f"call_{state}", "call", call_id, f"{name} {'joined' if state == 'joined' else state} the call.")
    return _call(con, _row(con, call_id))


def _may_run(con: sqlite3.Connection, row: sqlite3.Row, by: str) -> None:
    """Whoever started the meeting, or an account that may run meetings, can remove people and end it for everyone."""
    role = con.execute("SELECT role FROM users WHERE person_id=?", (by,)).fetchone()
    if by != row["started_by"] and not (role and policy.can(role["role"], "meetings")):
        raise Forbidden("Only the person who started the meeting, or the administrator, can do that.")


def remove(con: sqlite3.Connection, call_id: int, by: str, person: str) -> dict:
    """Take someone out of the call. They are told it is not for them, and they can be invited again."""
    row = _expire(con, _row(con, call_id))
    _access(con, row, by)
    _may_run(con, row, by)
    if row["ended_at"] is not None:
        raise Conflict("That call has ended.")
    if person == row["started_by"]:
        raise Invalid("The person who started the meeting cannot be removed. End the meeting instead.")
    if not con.execute("SELECT 1 FROM call_participants WHERE call_id=? AND person_id=? AND state IN ('invited','joined')", (call_id, person)).fetchone():
        raise Invalid(f"{org_service.get_person(con, person)['name']} is not in this call.")
    con.execute("UPDATE call_participants SET state='removed', left_at=? WHERE call_id=? AND person_id=?", (now(), call_id, person))
    from app.services import media_service
    media_service.revoke(con, call_id, person, "removed from the call")
    activity_service.record(con, by, "call_removed", "call", call_id, f"{org_service.get_person(con, by)['name']} removed {org_service.get_person(con, person)['name']} from the call.")
    return _call(con, _row(con, call_id))


def end_for_all(con: sqlite3.Connection, call_id: int, by: str) -> dict:
    """End the meeting for everyone."""
    row = _expire(con, _row(con, call_id))
    _access(con, row, by)
    _may_run(con, row, by)
    if row["ended_at"] is None:
        _end(con, row, f"Ended by {org_service.get_person(con, by)['name']}.")
    return _call(con, _row(con, call_id))
