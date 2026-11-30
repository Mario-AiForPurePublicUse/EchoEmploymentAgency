"""Approvals: before an agent does anything sensitive, Krish decides.

Flow: the project manager asks with `request` (an agent calls this from the intelligence layer; no screen or
route lets anyone fake one). Krish approves or declines. When the approved action is carried out, `consume`
marks it used, and it works exactly once, so an approval can never be replayed.
"""
import json
import sqlite3

from app.core import policy
from app.core.errors import Conflict, Forbidden, Invalid, NotFound
from app.core.util import approval_key, now
from app.services import activity_service, notification_service


def _approval(con: sqlite3.Connection, row: sqlite3.Row) -> dict:
    d = dict(row)
    d["key"] = approval_key(d["id"])
    d["action_label"] = policy.APPROVAL_ACTIONS.get(d["action"], d["action"])
    d["class_label"] = policy.APPROVAL_CLASSES.get(d["approval_class"], d["approval_class"])
    return d


def _raw(con: sqlite3.Connection, aid: int) -> sqlite3.Row:
    row = con.execute("SELECT * FROM approvals WHERE id=?", (aid,)).fetchone()
    if row is None:
        raise NotFound("That approval request does not exist.")
    return row


def _phrase(label: str) -> str:
    """'Send a message outside Echo' as it reads in the middle of a sentence: only the first letter changes."""
    return label[:1].lower() + label[1:]


def _name(con: sqlite3.Connection, pid: str) -> str:
    row = con.execute("SELECT name FROM people WHERE id=?", (pid,)).fetchone()
    return row["name"] if row else pid


def _canonical(binding: dict | None) -> str:
    return json.dumps(binding, sort_keys=True, separators=(",", ":"), default=str) if binding else ""


def request(con: sqlite3.Connection, action: str, summary: str, details: str, requested_by: str, task_id: int | None = None,
            at: str | None = None, ticket_id: int | None = None, binding: dict | None = None, expires_minutes: float | None = None, notify: bool = True) -> dict:
    """Ask for an approval. `binding` is the exact target, parameters and limits it is for: it can then be used only for those, and `expires_minutes` ends it."""
    if action not in policy.APPROVAL_ACTIONS:
        raise Invalid(f"“{action}” is not a sensitive action. The ones that need approval are: {', '.join(policy.APPROVAL_ACTIONS)}.")
    cur = con.execute("INSERT INTO approvals(action,summary,details,requested_by,task_id,requested_at,approval_class,ticket_id,binding,expires_at) VALUES(?,?,?,?,?,?,?,?,?,?)",
                      (action, summary, details, requested_by, task_id, at or now(), policy.approval_class(action), ticket_id, _canonical(binding), now(expires_minutes) if expires_minutes else None))
    approval = _approval(con, _raw(con, cur.lastrowid))
    activity_service.record(con, requested_by, "approval_requested", "approval", approval["id"],
                            f"{_name(con, requested_by)} asked to {_phrase(policy.APPROVAL_ACTIONS[action])}: {summary}", at=at)
    if notify:
        notification_service.notify(con, notification_service.admins(con), "approval", f"Approval needed: {summary[:90]}", subject=("approval", approval["id"]),
                                    urgency="high" if approval["approval_class"] != "operational" else "normal")
    return approval


def list_approvals(con: sqlite3.Connection, status: str | None = None, viewer: str | None = None) -> list[dict]:
    """Approvals, newest first. With a `viewer`, those about a product that person may not open are left out."""
    rows = con.execute("SELECT * FROM approvals WHERE (? IS NULL OR status=?) ORDER BY id DESC", (status, status))
    items = [_approval(con, r) for r in rows]
    if viewer:
        from app.services import product_service
        hidden = product_service.hidden_subjects(con, viewer)["approval"]
        items = [a for a in items if str(a["id"]) not in hidden]
    return items


def get_approval(con: sqlite3.Connection, aid: int) -> dict:
    return _approval(con, _raw(con, aid))


def decide(con: sqlite3.Connection, aid: int, decision: str, note: str, decided_by: str) -> dict:
    """Approve or decline. It can only be decided once."""
    if decision not in ("approve", "decline"):
        raise Invalid("Choose Approve or Decline.")
    asked = _raw(con, aid)
    kind = con.execute("SELECT kind FROM people WHERE id=?", (decided_by,)).fetchone()
    if kind is None or kind["kind"] != "human":
        raise Forbidden("Only a person can decide an approval. An AI employee cannot approve a request, its own or anyone else's.")

    status = "approved" if decision == "approve" else "declined"
    done = con.execute("UPDATE approvals SET status=?, decided_at=?, decided_by=?, note=? WHERE id=? AND status='pending'",
                       (status, now(), decided_by, note, aid)).rowcount
    if not done:
        raise Conflict("This request was already decided. Nothing was changed.")
    approval = get_approval(con, aid)
    activity_service.record_decision(con, decided_by, "approval", "approval", aid, status, note)
    activity_service.record(con, decided_by, "approval_decided", "approval", aid,
                            f"{_name(con, decided_by)} {status} the request to {_phrase(approval['action_label'])}: {approval['summary']}")
    if approval["ticket_id"]:
        from app.services import ticket_service         # a decision on a feature's gate moves that feature on
        ticket_service.on_approval_decided(con, approval)
    return approval


def consume(con: sqlite3.Connection, aid: int, action: str, binding: dict | None = None) -> dict:
    """Carry out an approved action: allowed once, only for the action that was approved, and, when the approval names a target, parameters and limits,
    only for exactly those, before it expires."""
    approval = _approval(con, _raw(con, aid))
    if approval["binding"] and _canonical(binding) != approval["binding"]:
        raise Invalid("This approval is for a specific target and parameters, and what is being done now is not exactly that. Ask again for what is actually needed.")
    if approval["expires_at"] and approval["expires_at"] < now():
        raise Invalid("This approval has expired. Ask again.")
    if approval["action"] != action:
        raise Invalid(f"That approval is for “{approval['action_label']}”, not for this.")
    if approval["status"] != "approved":
        raise Invalid("This has not been approved, so it cannot go ahead.")
    done = con.execute("UPDATE approvals SET consumed_at=? WHERE id=? AND status='approved' AND consumed_at IS NULL", (now(), aid)).rowcount
    if not done:
        raise Conflict("This approval was already used. Ask again if it needs to happen again.")
    activity_service.record(con, approval["requested_by"], "approval_used", "approval", aid, f"The approved request was carried out: {approval['summary']}")
    return get_approval(con, aid)
