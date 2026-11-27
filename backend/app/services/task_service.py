"""Tickets, their sub tasks and history, and what is on the table for Krish."""
import sqlite3
from typing import Optional

from app.core import config
from app.core.errors import Invalid, NotFound
from app.core.util import now
from app.schemas.task import TicketIn, TicketPatch
from app.services import chat_service

LABEL = {"todo": "To Do", "working": "Working", "blocked": "Blocked", "review": "In Review",
         "waiting": "Waiting for Krish", "done": "Done", "cancelled": "Cancelled"}
PRIORITY_LABEL = {"low": "Low", "normal": "Normal", "high": "High", "critical": "Critical"}
RANK = {"critical": 0, "high": 1, "normal": 2, "low": 3}
EDITABLE = ("title", "description", "status", "priority", "owner_id", "reviewer_id", "blocker", "ask", "ask_kind")


def _ticket(row: sqlite3.Row) -> dict:
    d = dict(row)
    d["key"] = f"{config.TICKET_PREFIX}-{d['id']:03d}"
    return d


def _name(con: sqlite3.Connection, pid: Optional[str]) -> str:
    if not pid:
        return "nobody"
    row = con.execute("SELECT name FROM people WHERE id=?", (pid,)).fetchone()
    return row["name"] if row else pid


def _event(con: sqlite3.Connection, tid: int, actor: str, kind: str, text: str) -> None:
    con.execute("INSERT INTO ticket_events(ticket_id,at,actor_id,kind,text) VALUES(?,?,?,?,?)", (tid, now(), actor, kind, text))


def _raw(con: sqlite3.Connection, tid: int) -> sqlite3.Row:
    row = con.execute("SELECT * FROM tickets WHERE id=?", (tid,)).fetchone()
    if row is None:
        raise NotFound("That ticket does not exist.")
    return row


def _agent_or_none(con: sqlite3.Connection, pid: Optional[str], what: str) -> None:
    if pid is None:
        return
    row = con.execute("SELECT kind FROM people WHERE id=?", (pid,)).fetchone()
    if row is None:
        raise NotFound(f"There is no one called {pid}.")
    if row["kind"] != "agent":
        raise Invalid(f"The {what} must be one of the agents.")


def list_tickets(con: sqlite3.Connection) -> list[dict]:
    return [_ticket(r) for r in con.execute("SELECT * FROM tickets ORDER BY id")]


def get_ticket(con: sqlite3.Connection, tid: int) -> dict:
    t = _ticket(_raw(con, tid))
    t["events"] = [dict(r) for r in con.execute("SELECT * FROM ticket_events WHERE ticket_id=? ORDER BY id", (tid,))]
    t["children"] = [_ticket(r) for r in con.execute("SELECT * FROM tickets WHERE parent_id=? ORDER BY id", (tid,))]
    t["parent"] = _ticket(_raw(con, t["parent_id"])) if t["parent_id"] else None
    return t


def create_ticket(con: sqlite3.Connection, body: TicketIn, actor: str) -> dict:
    _agent_or_none(con, body.owner_id, "owner")
    _agent_or_none(con, body.reviewer_id, "reviewer")
    if body.owner_id and body.owner_id == body.reviewer_id:
        raise Invalid("The reviewer cannot be the owner. Someone else checks the work.")
    if body.parent_id is not None:
        _raw(con, body.parent_id)
    t = now()
    cur = con.execute(
        "INSERT INTO tickets(title,description,status,priority,owner_id,reviewer_id,parent_id,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?)",
        (body.title, body.description, "todo", body.priority, body.owner_id, body.reviewer_id, body.parent_id, t, t))
    tid = cur.lastrowid
    _event(con, tid, actor, "created", "Created the ticket.")
    return get_ticket(con, tid)


def update_ticket(con: sqlite3.Connection, tid: int, patch: TicketPatch, actor: str) -> dict:
    cur = _raw(con, tid)
    fields = patch.model_dump(exclude_unset=True)
    if "owner_id" in fields:
        _agent_or_none(con, fields["owner_id"], "owner")
    if "reviewer_id" in fields:
        _agent_or_none(con, fields["reviewer_id"], "reviewer")
    owner = fields.get("owner_id", cur["owner_id"]) if "owner_id" in fields else cur["owner_id"]
    reviewer = fields.get("reviewer_id", cur["reviewer_id"]) if "reviewer_id" in fields else cur["reviewer_id"]
    if owner and owner == reviewer:
        raise Invalid("The reviewer cannot be the owner. Someone else checks the work.")

    status = fields.get("status", cur["status"])
    if status != cur["status"]:
        # what belongs to the old state goes away with it
        if status != "blocked" and "blocker" not in fields:
            fields["blocker"] = ""
        if status != "waiting" and "ask" not in fields:
            fields["ask"], fields["ask_kind"] = "", ""
    if status == "blocked" and not (fields.get("blocker", cur["blocker"]) or "").strip():
        raise Invalid("Say what is blocking it.")
    if status == "waiting":
        if not (fields.get("ask", cur["ask"]) or "").strip():
            fields["ask"] = "Waiting for your OK."
        if not (fields.get("ask_kind", cur["ask_kind"]) or ""):
            fields["ask_kind"] = "decide"

    changed = {k: v for k, v in fields.items() if k in EDITABLE and v != cur[k]}
    if not changed:
        return get_ticket(con, tid)
    sets = ", ".join(f"{k}=?" for k in changed)
    con.execute(f"UPDATE tickets SET {sets}, updated_at=? WHERE id=?", (*changed.values(), now(), tid))

    if "status" in changed:
        _event(con, tid, actor, "status", f"Status: {LABEL[cur['status']]} → {LABEL[changed['status']]}")
    if "owner_id" in changed:
        _event(con, tid, actor, "owner", f"Owner: {_name(con, cur['owner_id'])} → {_name(con, changed['owner_id'])}")
    if "reviewer_id" in changed:
        _event(con, tid, actor, "owner", f"Reviewer: {_name(con, cur['reviewer_id'])} → {_name(con, changed['reviewer_id'])}")
    if "priority" in changed:
        _event(con, tid, actor, "edit", f"Priority: {PRIORITY_LABEL[cur['priority']]} → {PRIORITY_LABEL[changed['priority']]}")
    if "title" in changed or "description" in changed:
        _event(con, tid, actor, "edit", "Edited the details.")
    return get_ticket(con, tid)


def comment(con: sqlite3.Connection, tid: int, actor: str, text: str) -> dict:
    _raw(con, tid)
    _event(con, tid, actor, "comment", text)
    con.execute("UPDATE tickets SET updated_at=? WHERE id=?", (now(), tid))
    return get_ticket(con, tid)


def decide(con: sqlite3.Connection, tid: int, decision: str, note: str, actor: str) -> dict:
    """Krish answers a ticket that is waiting for him. The answer also goes to Claude Krish in the Board Room."""
    cur = _raw(con, tid)
    if cur["status"] != "waiting":
        raise Invalid("This ticket is not waiting for you.")
    key = _ticket(cur)["key"]
    if decision == "approve":
        if cur["ask_kind"] == "decide" and not note:
            raise Invalid("Type your answer first.")
        new = "done" if cur["ask_kind"] == "accept" else "working"
        text = f"Krish accepted the work." if cur["ask_kind"] == "accept" else f"Krish decided: {note}"
        board_text = f"{key}: {note}" if note else None
    else:
        new = "working"
        text = f"Krish asked for changes: {note}" if note else "Krish asked for changes."
        board_text = f"{key}: please change this. {note}".strip() if note else f"{key}: please change this."
    con.execute("UPDATE tickets SET status=?, ask='', ask_kind='', updated_at=? WHERE id=?", (new, now(), tid))
    _event(con, tid, actor, "decision", text)
    _event(con, tid, actor, "status", f"Status: {LABEL['waiting']} → {LABEL[new]}")
    if board_text:
        chat_service.post(con, config.BOARD, actor, board_text)
    return get_ticket(con, tid)


def table(con: sqlite3.Connection) -> dict:
    """The right-hand pane of the Board Room: what needs Krish, what is stuck, what is working and what is next."""
    tickets = list_tickets(con)
    by = lambda s: [t for t in tickets if t["status"] == s]
    nxt = sorted(by("todo"), key=lambda t: (RANK[t["priority"]], t["id"]))[:5]
    return {"decisions": sorted(by("waiting"), key=lambda t: t["updated_at"]), "blocked": by("blocked"),
            "working": by("working"), "next_up": nxt}
