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
    if d["revoked_at"]:
        d["status"] = "revoked"
    elif d["status"] == "approved" and d["expires_at"] and d["expires_at"] < now():
        d["status"] = "expired"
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
    from app.services import employee_service
    cur = con.execute("INSERT INTO approvals(action,summary,details,requested_by,task_id,requested_at,approval_class,ticket_id,binding,expires_at,permission_version) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                      (action, summary, details, requested_by, task_id, at or now(), policy.approval_class(action), ticket_id, _canonical(binding), now(expires_minutes) if expires_minutes else None,
                       employee_service.permission_version(con, requested_by)))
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


def revoke(con: sqlite3.Connection, aid: int, by: str, note: str = "") -> dict:
    """A person withdraws an approval that has not been used. From then on nothing can be done with it."""
    asked = _raw(con, aid)
    if org_kind(con, by) != "human":
        raise Forbidden("Only a person can revoke an approval.")
    if asked["status"] != "approved" or asked["consumed_at"] or asked["revoked_at"]:
        raise Conflict("Only an approval that is still waiting to be used can be revoked.")
    con.execute("UPDATE approvals SET revoked_at=?, revoked_by=?, note=CASE WHEN ?<>'' THEN ? ELSE note END WHERE id=?", (now(), by, note, note, aid))
    activity_service.record_decision(con, by, "approval_revoked", "approval", aid, "revoked", note)
    activity_service.record(con, by, "approval_revoked", "approval", aid, f"{_name(con, by)} revoked the approval: {asked['summary']}")
    return get_approval(con, aid)


def org_kind(con: sqlite3.Connection, pid: str) -> str | None:
    row = con.execute("SELECT kind FROM people WHERE id=?", (pid,)).fetchone()
    return row["kind"] if row else None


def check_usable(con: sqlite3.Connection, approval: dict, by: str | None = None) -> None:
    """Everything an approval is bound to, other than the action and the parameters: it was given to one requester, for the permissions they had then, and it is neither revoked, expired,
    declined nor used. Raises with the reason."""
    if approval["revoked_at"]:
        raise Invalid("This approval was revoked, so it cannot be used.")
    if approval["expires_at"] and approval["expires_at"] < now():
        raise Invalid("This approval has expired. Ask again.")
    if approval["status"] != "approved":
        raise Invalid("This has not been approved, so it cannot go ahead.")
    if approval["consumed_at"]:
        raise Conflict("This approval was already used. Ask again if it needs to happen again.")
    if by is not None and by != approval["requested_by"]:
        raise Forbidden(f"This approval was given to {_name(con, approval['requested_by'])}. Nobody else can use it.")
    if approval["permission_version"] is not None:
        from app.services import employee_service
        if employee_service.permission_version(con, approval["requested_by"]) != approval["permission_version"]:
            raise Invalid("The requester's permissions changed after this was approved, so it no longer applies. Ask again.")


def consume(con: sqlite3.Connection, aid: int, action: str, binding: dict | None = None, by: str | None = None) -> dict:
    """Carry out an approved action: allowed once, only for the action that was approved, and, when the approval names a target, parameters and limits,
    only for exactly those, before it expires, and not after it was revoked. `by` is who is carrying it out: it must be who asked, and their permissions must be the ones they had
    when it was approved."""
    approval = _approval(con, _raw(con, aid))
    if approval["binding"] and _canonical(binding) != approval["binding"]:
        raise Invalid("This approval is for a specific target and parameters, and what is being done now is not exactly that. Ask again for what is actually needed.")
    if approval["action"] != action:
        raise Invalid(f"That approval is for “{approval['action_label']}”, not for this.")
    check_usable(con, approval, by)
    done = con.execute("UPDATE approvals SET consumed_at=? WHERE id=? AND status='approved' AND consumed_at IS NULL AND revoked_at IS NULL", (now(), aid)).rowcount
    if not done:
        raise Conflict("This approval was already used. Ask again if it needs to happen again.")
    activity_service.record(con, approval["requested_by"], "approval_used", "approval", aid, f"The approved request was carried out: {approval['summary']}")
    return get_approval(con, aid)
