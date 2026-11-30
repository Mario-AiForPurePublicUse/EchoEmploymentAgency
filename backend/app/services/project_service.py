"""Company objectives, projects and milestones, and what ties a task to them: dependencies and evidence.

There is one task table. A product's workspace, a project and an objective are filtered views of it (tasks.product_id, project_id, milestone_id,
objective_id), so nothing is tracked twice. A task with acceptance criteria cannot go to review without at least one piece of evidence.
"""
import sqlite3

from app.core.errors import Conflict, Forbidden, Invalid, NotFound
from app.core.util import now, task_key
from app.services import activity_service, org_service, product_service


def _one(con: sqlite3.Connection, table: str, rid: int, what: str) -> dict:
    row = con.execute(f"SELECT * FROM {table} WHERE id=?", (rid,)).fetchone()
    if row is None:
        raise NotFound(f"There is no {what} with that number.")
    return dict(row)


def add_objective(con: sqlite3.Connection, actor: str, title: str, description: str = "", owner_id: str | None = None) -> dict:
    if not title.strip():
        raise Invalid("An objective needs a title.")
    if owner_id:
        org_service.get_person(con, owner_id)
    cur = con.execute("INSERT INTO objectives(title,description,owner_id,created_at) VALUES(?,?,?,?)", (title.strip()[:200], description[:2000], owner_id, now()))
    activity_service.record(con, actor, "objective_added", "objective", cur.lastrowid, f"Objective “{title.strip()[:80]}” was added.")
    return _one(con, "objectives", cur.lastrowid, "objective")


def add_project(con: sqlite3.Connection, actor: str, title: str, *, objective_id: int | None = None, product_id: str | None = None, description: str = "", owner_id: str | None = None) -> dict:
    if not title.strip():
        raise Invalid("A project needs a title.")
    if objective_id:
        _one(con, "objectives", objective_id, "objective")
    if product_id:
        product_service.get(con, product_id)
    cur = con.execute("INSERT INTO projects(title,description,objective_id,product_id,owner_id,created_at) VALUES(?,?,?,?,?,?)", (title.strip()[:200], description[:2000], objective_id, product_id, owner_id, now()))
    return _one(con, "projects", cur.lastrowid, "project")


def add_milestone(con: sqlite3.Connection, actor: str, title: str, *, project_id: int | None = None, product_id: str | None = None, due_at: str | None = None) -> dict:
    if not title.strip() or not (project_id or product_id):
        raise Invalid("A milestone needs a title and a project or a product.")
    if project_id:
        proj = _one(con, "projects", project_id, "project")
        product_id = product_id or proj["product_id"]
    if product_id:
        product_service.get(con, product_id)
    cur = con.execute("INSERT INTO milestones(title,project_id,product_id,due_at,created_at) VALUES(?,?,?,?,?)", (title.strip()[:200], project_id, product_id, due_at, now()))
    return _one(con, "milestones", cur.lastrowid, "milestone")


def set_milestone_status(con: sqlite3.Connection, actor: str, mid: int, status: str) -> dict:
    if status not in ("open", "done", "dropped"):
        raise Invalid("A milestone is open, done or dropped.")
    m = _one(con, "milestones", mid, "milestone")
    if status == "done":
        open_tasks = con.execute("SELECT COUNT(*) FROM tasks WHERE milestone_id=? AND status NOT IN ('completed','cancelled')", (mid,)).fetchone()[0]
        if open_tasks:
            raise Conflict(f"{open_tasks} task{'s' if open_tasks != 1 else ''} in this milestone {'are' if open_tasks != 1 else 'is'} not finished.")
    con.execute("UPDATE milestones SET status=? WHERE id=?", (status, mid))
    return _one(con, "milestones", mid, "milestone")


def overview(con: sqlite3.Connection) -> dict:
    """Objectives with their projects, milestones and how many tasks are done, so cross-product work reads as one picture."""
    def progress(where: str, arg) -> dict:
        rows = con.execute(f"SELECT status, COUNT(*) n FROM tasks WHERE {where}=? GROUP BY status", (arg,)).fetchall()
        total, done = sum(r["n"] for r in rows), sum(r["n"] for r in rows if r["status"] == "completed")
        return {"tasks": total, "done": done}
    out = []
    for o in con.execute("SELECT * FROM objectives ORDER BY id"):
        projects = [{**dict(p), **progress("project_id", p["id"]), "milestones": [dict(m) | progress("milestone_id", m["id"]) for m in con.execute("SELECT * FROM milestones WHERE project_id=? ORDER BY COALESCE(due_at,'9999')", (p["id"],))]}
                    for p in con.execute("SELECT * FROM projects WHERE objective_id=? ORDER BY id", (o["id"],))]
        out.append({**dict(o), "projects": projects, **progress("objective_id", o["id"])})
    return {"objectives": out}


# --- dependencies and evidence --------------------------------------------------------------------------------------

def add_dependency(con: sqlite3.Connection, actor: str, tid: int, depends_on: int) -> list[int]:
    from app.services import task_service
    _one(con, "tasks", tid, "task")
    _one(con, "tasks", depends_on, "task")
    task_service.require_access(con, tid, actor)
    task_service.require_access(con, depends_on, actor)
    if tid == depends_on:
        raise Invalid("A task cannot depend on itself.")
    seen, queue = set(), [depends_on]
    while queue:                                       # would the other task, directly or not, already wait for this one?
        cur = queue.pop()
        if cur == tid:
            raise Invalid("That would make a loop: the other task already waits for this one.")
        if cur not in seen:
            seen.add(cur)
            queue += [r["depends_on"] for r in con.execute("SELECT depends_on FROM task_dependencies WHERE task_id=?", (cur,))]
    con.execute("INSERT OR IGNORE INTO task_dependencies(task_id,depends_on) VALUES(?,?)", (tid, depends_on))
    activity_service.record(con, actor, "task_dependency", "task", tid, f"{task_key(tid)} now waits for {task_key(depends_on)}.")
    return dependencies(con, tid)


def dependencies(con: sqlite3.Connection, tid: int) -> list[int]:
    return [r["depends_on"] for r in con.execute("SELECT depends_on FROM task_dependencies WHERE task_id=? ORDER BY depends_on", (tid,))]


def open_dependencies(con: sqlite3.Connection, tid: int) -> list[int]:
    return [r["id"] for r in con.execute("SELECT t.id FROM task_dependencies d JOIN tasks t ON t.id=d.depends_on WHERE d.task_id=? AND t.status NOT IN ('completed','cancelled')", (tid,))]


def add_evidence(con: sqlite3.Connection, actor: str, tid: int, kind: str, text: str) -> list[dict]:
    from app.services import task_service
    _one(con, "tasks", tid, "task")
    task_service.require_access(con, tid, actor)
    if kind not in ("test_result", "link", "note", "file", "log") or not text.strip():
        raise Invalid("Evidence is a test result, link, note, file or log, with some text.")
    con.execute("INSERT INTO task_evidence(task_id,kind,text,added_by,at) VALUES(?,?,?,?,?)", (tid, kind, text.strip()[:2000], actor, now()))
    activity_service.record(con, actor, "task_evidence", "task", tid, f"Evidence added to {task_key(tid)} ({kind}).")
    return evidence(con, tid)


def verify_evidence(con: sqlite3.Connection, actor: str, eid: int) -> dict:
    row = _one(con, "task_evidence", eid, "evidence item")
    if org_service.get_person(con, actor)["kind"] != "human" or actor == row["added_by"]:
        raise Forbidden("Evidence is verified by a person other than whoever added it.")
    con.execute("UPDATE task_evidence SET verified_by=?, verified_at=? WHERE id=?", (actor, now(), eid))
    return _one(con, "task_evidence", eid, "evidence item")


def evidence(con: sqlite3.Connection, tid: int) -> list[dict]:
    return [dict(r) for r in con.execute("SELECT * FROM task_evidence WHERE task_id=? ORDER BY id", (tid,))]
