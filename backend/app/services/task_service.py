"""Tasks: structured work with a unique identifier (TSK-0001), a status, a priority, an owner and a reviewer.

The path is Requested, Active, In Review, Completed, with Blocked and Cancelled on the side. A task is only
completed once it has been reviewed, and the person who reviews it is never the person who did it.
Everything that happens to a task is written to the activity log, which is also the task's history.
"""
import sqlite3
from typing import Optional

from app.core import policy
from app.core.errors import Forbidden, Invalid, NotFound
from app.core.util import now, task_key
from app.schemas.task import TaskIn, TaskPatch
from app.services import activity_service, notification_service

RANK = {"critical": 0, "high": 1, "normal": 2, "low": 3}
EDITABLE = ("title", "description", "status", "priority", "owner_id", "reviewer_id", "blocker", "product_id", "project_id", "milestone_id", "objective_id", "due_at", "acceptance")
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


def list_tasks(con: sqlite3.Connection, product_id: str | None = None, viewer: str | None = None) -> list[dict]:
    """Tasks, oldest first. With a `viewer`, tasks of a product that person may not open are left out."""
    rows = [_task(r) for r in con.execute("SELECT * FROM tasks WHERE (? IS NULL OR product_id=?) ORDER BY id", (product_id, product_id))]
    if viewer:
        from app.services import product_service
        hidden = product_service.hidden_products(con, viewer)
        rows = [t for t in rows if t["product_id"] not in hidden]
    return rows


def require_access(con: sqlite3.Connection, tid: int, person: str) -> None:
    """A task of a product is for the people who may open the product."""
    from app.services import product_service
    row = _raw(con, tid)
    if row["product_id"] and not product_service.can_access(con, person, row["product_id"]):
        raise Forbidden("You do not have access to that task's product.")


def _links(con: sqlite3.Connection, owner: Optional[str], **ids) -> None:
    """A task's product, project, milestone and objective must exist, and its owner must be someone who may see the product."""
    from app.services import product_service
    for table, key in (("products", "product_id"), ("projects", "project_id"), ("milestones", "milestone_id"), ("objectives", "objective_id")):
        if ids.get(key) is not None and con.execute(f"SELECT 1 FROM {table} WHERE id=?", (ids[key],)).fetchone() is None:
            raise NotFound(f"There is no {key.replace('_id', '')} called {ids[key]}.")
    if ids.get("product_id") and owner and not product_service.can_access(con, owner, ids["product_id"]):
        raise Forbidden("That person does not have access to the task's product, so they cannot own the task.")


def get_task(con: sqlite3.Connection, tid: int, viewer: str | None = None) -> dict:
    if viewer:
        require_access(con, tid, viewer)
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
    _links(con, body.owner_id, product_id=body.product_id, project_id=body.project_id, milestone_id=body.milestone_id, objective_id=body.objective_id)
    if body.product_id:
        from app.services import product_service
        product_service.require_access(con, actor, body.product_id)
    cur = con.execute("""INSERT INTO tasks(title,description,status,priority,owner_id,reviewer_id,parent_id,created_by,created_at,updated_at,product_id,project_id,milestone_id,objective_id,due_at,acceptance)
                         VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                      (body.title, body.description, "requested", body.priority, body.owner_id, body.reviewer_id, body.parent_id, actor, t, t, body.product_id, body.project_id, body.milestone_id,
                       body.objective_id, body.due_at, body.acceptance))
    tid = cur.lastrowid
    _tell_owner(con, tid, body.title, body.owner_id, actor, body.product_id)
    activity_service.record(con, actor, "task_created", "task", tid, f"{_name(con, actor)} requested “{body.title}”.")
    return get_task(con, tid)


def _tell_owner(con: sqlite3.Connection, tid: int, title: str, owner: Optional[str], actor: str, product_id: Optional[str]) -> None:
    if owner and owner != actor and con.execute("SELECT kind FROM people WHERE id=?", (owner,)).fetchone()["kind"] == "human":
        notification_service.notify(con, [owner], "task_assigned", f"{task_key(tid)} was assigned to you", title[:100], subject=("task", tid), product_id=product_id, dedupe=f"assigned:task:{tid}:{owner}")


def update_task(con: sqlite3.Connection, tid: int, patch: TaskPatch, actor: str) -> dict:
    cur = _raw(con, tid)
    require_access(con, tid, actor)
    if patch.product_id:
        from app.services import product_service
        product_service.require_access(con, actor, patch.product_id)
    fields = patch.model_dump(exclude_unset=True)
    for key in ("owner_id", "reviewer_id"):
        if key in fields:
            _person_or_none(con, fields[key])
    owner = fields["owner_id"] if "owner_id" in fields else cur["owner_id"]
    reviewer = fields["reviewer_id"] if "reviewer_id" in fields else cur["reviewer_id"]
    status = fields.get("status", cur["status"])
    _links(con, owner, **{k: fields.get(k, cur[k]) for k in ("product_id", "project_id", "milestone_id", "objective_id")})
    if status != cur["status"] and status in ("active", "in_review", "completed"):
        from app.services import project_service
        waiting = project_service.open_dependencies(con, tid)
        if waiting:
            raise Invalid(f"It waits for {', '.join(task_key(i) for i in waiting)}, which {'is' if len(waiting) == 1 else 'are'} not finished yet.")
        if status == "in_review" and (fields.get("acceptance", cur["acceptance"]) or "").strip() and not project_service.evidence(con, tid):
            raise Invalid("This task has acceptance criteria, so add at least one piece of evidence before it goes to review.")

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
        _tell_owner(con, tid, cur["title"], changed["owner_id"], actor, cur["product_id"])
    if changed.get("status") in ("blocked", "completed"):
        admins = notification_service.admins(con)
        notification_service.notify(con, admins, "task_blocked" if changed["status"] == "blocked" else "task_done", f"{task_key(tid)} is {policy.TASK_LABEL[changed['status']]}: {cur['title'][:80]}",
                                    changed.get("blocker", "") if changed["status"] == "blocked" else "", subject=("task", tid), product_id=cur["product_id"], dedupe=f"task:{tid}:{changed['status']}")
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
    require_access(con, tid, actor)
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
