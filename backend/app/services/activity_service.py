"""The activity log and the decision log. Both can only be added to: the database refuses to change or remove a row."""
import sqlite3

from app.core.util import now


def record(con: sqlite3.Connection, actor_id: str, kind: str, subject_type: str, subject_id, text: str, at: str | None = None) -> None:
    """Add one line to the activity log: who did what, to what, in plain words."""
    con.execute("INSERT INTO activity_log(at,actor_id,kind,subject_type,subject_id,text) VALUES(?,?,?,?,?,?)",
                (at or now(), actor_id, kind, subject_type, str(subject_id), text))


def record_decision(con: sqlite3.Connection, decided_by: str, kind: str, subject_type: str, subject_id, decision: str, note: str = "",
                    at: str | None = None) -> None:
    """Add one line to the decision log: who decided what about what, and why."""
    con.execute("INSERT INTO decision_log(at,decided_by,kind,subject_type,subject_id,decision,note) VALUES(?,?,?,?,?,?,?)",
                (at or now(), decided_by, kind, subject_type, str(subject_id), decision, note))


def _shown(row: dict, hidden: dict[str, set[str]]) -> bool:
    return str(row["subject_id"]) not in hidden.get(row["subject_type"], ())


def recent(con: sqlite3.Connection, limit: int = 15, before: int = 0, leave_out: tuple[str, ...] = (), viewer: str | None = None) -> list[dict]:
    """The newest activity first. `before` is the id of the last line already seen; `leave_out` names subject types to skip.
    With a `viewer`, lines about a product that person may not open are left out."""
    marks = ",".join("?" for _ in leave_out) or "''"
    hidden = None
    if viewer:
        from app.services import product_service
        hidden = product_service.hidden_subjects(con, viewer)
    out, seen = [], before
    while len(out) < limit:
        rows = [dict(r) for r in con.execute(f"SELECT * FROM activity_log WHERE (? = 0 OR id < ?) AND subject_type NOT IN ({marks}) ORDER BY id DESC LIMIT ?",
                                             (seen, seen, *leave_out, limit * 3))]
        if not rows:
            break
        out += [r for r in rows if hidden is None or _shown(r, hidden)]
        seen = rows[-1]["id"]
        if len(rows) < limit * 3:
            break
    return out[:limit]


def for_subject(con: sqlite3.Connection, subject_type: str, subject_id) -> list[dict]:
    rows = con.execute("SELECT * FROM activity_log WHERE subject_type=? AND subject_id=? ORDER BY id", (subject_type, str(subject_id)))
    return [dict(r) for r in rows]


def decisions(con: sqlite3.Connection, limit: int = 50, viewer: str | None = None) -> list[dict]:
    rows = [dict(r) for r in con.execute("SELECT * FROM decision_log ORDER BY id DESC LIMIT ?", (limit * 3 if viewer else limit,))]
    if viewer:
        from app.services import product_service
        hidden = product_service.hidden_subjects(con, viewer)
        rows = [r for r in rows if _shown(r, hidden)]
    return rows[:limit]
