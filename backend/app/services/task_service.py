"""Tasks: structured work with a unique identifier (TSK-0001), a status, a priority, an owner and a reviewer.

The path is Requested, Active, In Review, Completed, with Blocked and Cancelled on the side. A task is only
completed once it has been reviewed, and the person who reviews it is never the person who did it.
Everything that happens to a task is written to the activity log, which is also the task's history.
"""
import sqlite3
from typing import Optional

from app.core import policy
from app.core.errors import Invalid, NotFound
from app.core.util import now, task_key
from app.schemas.task import TaskIn, TaskPatch
from app.services import activity_service

RANK = {"critical": 0, "high": 1, "normal": 2, "low": 3}
EDITABLE = ("title", "description", "status", "priority", "owner_id", "reviewer_id", "blocker")
NEEDS_ATTENTION = ("blocked", "in_review")


def _task(row: sqlite3.Row) -> dict:
    d = dict(row)
    d["key"] = task_key(d["id"])
    return d


def _name(con: sqlite3.Connection, pid: Optional[str]) -> str:
    if not pid:
        return "nobody"
    row = con.execute("SELECT name FROM people WHERE id=?", (pid,)).fetchone()
    return row["name"] if row else pid


def _raw(con: sqlite3.Connection, tid: int) -> sqlite3.Row:
    row = con.execute("SELECT * FROM tasks WHERE id=?", (tid,)).fetchone()
    if row is None:
        raise NotFound("That task does not exist.")
    return row


def _person_or_none(con: sqlite3.Connection, pid: Optional[str]) -> None:
    if pid is not None and con.execute("SELECT 1 FROM people WHERE id=?", (pid,)).fetchone() is None:
        raise NotFound(f"There is no one called {pid}.")


def list_tasks(con: sqlite3.Connection) -> list[dict]:
    return [_task(r) for r in con.execute("SELECT * FROM tasks ORDER BY id")]


def get_task(con: sqlite3.Connection, tid: int) -> dict:
    t = _task(_raw(con, tid))
    t["events"] = activity_service.for_subject(con, "task", tid)
    t["children"] = [_task(r) for r in con.execute("SELECT * FROM tasks WHERE parent_id=? ORDER BY id", (tid,))]
    t["parent"] = _task(_raw(con, t["parent_id"])) if t["parent_id"] else None
    return t


def create_task(con: sqlite3.Connection, body: TaskIn, actor: str) -> dict:
    _person_or_none(con, body.owner_id)
    _person_or_none(con, body.reviewer_id)
    if body.owner_id and body.owner_id == body.reviewer_id:
        raise Invalid("The reviewer cannot be the owner. Someone else checks the work.")
    if body.parent_id is not None:
        _raw(con, body.parent_id)
    t = now()
    cur = con.execute("INSERT INTO tasks(title,description,status,priority,owner_id,reviewer_id,parent_id,created_by,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?)",
                      (body.title, body.description, "requested", body.priority, body.owner_id, body.reviewer_id, body.parent_id, actor, t, t))
    tid = cur.lastrowid
    activity_service.record(con, actor, "task_created", "task", tid, f"{_name(con, actor)} requested “{body.title}”.")
    return get_task(con, tid)


def update_task(con: sqlite3.Connection, tid: int, patch: TaskPatch, actor: str) -> dict:
    cur = _raw(con, tid)
    fields = patch.model_dump(exclude_unset=True)
    for key in ("owner_id", "reviewer_id"):
        if key in fields:
            _person_or_none(con, fields[key])
    owner = fields["owner_id"] if "owner_id" in fields else cur["owner_id"]
    reviewer = fields["reviewer_id"] if "reviewer_id" in fields else cur["reviewer_id"]
    status = fields.get("status", cur["status"])

    if status != cur["status"]:
        if status == "completed" and cur["status"] != "in_review":
            raise Invalid("A task has to be reviewed before it is completed. Move it to In Review first.")
        if status != "blocked" and "blocker" not in fields:
            fields["blocker"] = ""
        if status == "in_review" and not reviewer:
            manager = con.execute("SELECT reports_to FROM people WHERE id=?", (owner,)).fetchone() if owner else None
            reviewer = manager["reports_to"] if manager else None
            if not reviewer:
                raise Invalid("Choose who reviews it first.")
            fields["reviewer_id"] = reviewer
    if status == "blocked" and not (fields.get("blocker", cur["blocker"]) or "").strip():
        raise Invalid("Say what is blocking it.")
    if owner and owner == reviewer:
        raise Invalid("The reviewer cannot be the owner. Someone else checks the work.")

    changed = {k: v for k, v in fields.items() if k in EDITABLE and v != cur[k]}
    if not changed:
        return get_task(con, tid)
    sets = ", ".join(f"{k}=?" for k in changed)
    con.execute(f"UPDATE tasks SET {sets}, updated_at=? WHERE id=?", (*changed.values(), now(), tid))

    who = _name(con, actor)
    if "status" in changed:
        activity_service.record(con, actor, "task_status", "task", tid,
                                f"{who} moved it from {policy.TASK_LABEL[cur['status']]} to {policy.TASK_LABEL[changed['status']]}.")
        if changed["status"] == "completed":
            activity_service.record_decision(con, actor, "task_review", "task", tid, "completed", f"Completed after review by {_name(con, reviewer)}.")
        if cur["status"] == "in_review" and changed["status"] == "active":
            activity_service.record_decision(con, actor, "task_review", "task", tid, "sent back", "Sent back for more work.")
    if "owner_id" in changed:
        activity_service.record(con, actor, "task_owner", "task", tid, f"{who} changed the owner from {_name(con, cur['owner_id'])} to {_name(con, changed['owner_id'])}.")
    if "reviewer_id" in changed:
        activity_service.record(con, actor, "task_owner", "task", tid, f"{who} changed the reviewer from {_name(con, cur['reviewer_id'])} to {_name(con, changed['reviewer_id'])}.")
    if "priority" in changed:
        activity_service.record(con, actor, "task_edit", "task", tid,
                                f"{who} changed the priority from {policy.PRIORITY_LABEL[cur['priority']]} to {policy.PRIORITY_LABEL[changed['priority']]}.")
    if "title" in changed or "description" in changed:
        activity_service.record(con, actor, "task_edit", "task", tid, f"{who} edited the details.")
    return get_task(con, tid)


def comment(con: sqlite3.Connection, tid: int, actor: str, text: str) -> dict:
    _raw(con, tid)
    activity_service.record(con, actor, "task_comment", "task", tid, text)
    con.execute("UPDATE tasks SET updated_at=? WHERE id=?", (now(), tid))
    return get_task(con, tid)


def counts(con: sqlite3.Connection) -> dict:
    found = {r["status"]: r["n"] for r in con.execute("SELECT status, COUNT(*) AS n FROM tasks GROUP BY status")}
    return {s: found.get(s, 0) for s in policy.TASK_STATUSES}


def needing_attention(con: sqlite3.Connection) -> dict:
    """Blocked work, and work waiting for its review."""
    tasks = list_tasks(con)
    pick = lambda status: sorted((t for t in tasks if t["status"] == status), key=lambda t: (RANK[t["priority"]], t["id"]))
    return {"blocked": pick("blocked"), "in_review": pick("in_review")}
