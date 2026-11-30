"""Persistent memory: what Claude Krish keeps from one conversation to the next.

A memory is private (only its owner and the person the owner reports to can read it) or shared (anyone signed in).
Forgetting hides a memory from the lists but keeps the record, and is written to the activity log.
"""
import json
import re
import sqlite3

from app.core.errors import Forbidden, Invalid, NotFound
from app.core.util import now
from app.services import activity_service

KINDS = ("fact", "preference", "decision", "note")
SCOPES = ("private", "shared")
CATEGORIES = ("general", "sop", "decision", "project_doc", "meeting", "evidence", "feedback", "mistake", "verification_improvement", "product")
RECURRING = 3          # the same kind of mistake this many times becomes a proposed improvement to how work is checked


def can_publish(con: sqlite3.Connection, pid: str) -> bool:
    """May this person's shared knowledge count at once, and may they approve others'? Only an account whose role has the memory capability (the administrator)."""
    from app.core import policy
    row = con.execute("SELECT role FROM users WHERE person_id=?", (pid,)).fetchone()
    return pid == "system" or bool(row) and policy.can(row["role"], "memory")


def _is_human(con: sqlite3.Connection, pid: str) -> bool:
    row = con.execute("SELECT kind FROM people WHERE id=?", (pid,)).fetchone()
    return bool(row) and row["kind"] == "human"


def _manager_of(con: sqlite3.Connection, pid: str) -> str | None:
    row = con.execute("SELECT reports_to FROM people WHERE id=?", (pid,)).fetchone()
    return row["reports_to"] if row else None


def _readable(con: sqlite3.Connection, row: sqlite3.Row, me: str) -> bool:
    return row["scope"] == "shared" or me in (row["owner_id"], _manager_of(con, row["owner_id"]))


def list_memory(con: sqlite3.Connection, owner_id: str, me: str) -> list[dict]:
    from app.services import product_service
    rows = con.execute("SELECT * FROM memory WHERE owner_id=? AND forgotten_at IS NULL AND superseded_by IS NULL AND review='approved' ORDER BY id DESC", (owner_id,))
    return [dict(r) for r in rows if _readable(con, r, me) and (not r["product_id"] or product_service.can_access(con, me, r["product_id"]))]


def add(con: sqlite3.Connection, owner_id: str, scope: str, kind: str, text: str, by: str, source: str = "", at: str | None = None, quiet: bool = False, *,
        category: str = "general", title: str = "", product_id: str | None = None, provenance: dict | None = None, retain_days: int | None = None) -> dict:
    """Write a memory. Shared knowledge written by an AI employee is only proposed: it is not company knowledge until a person approves it."""
    if scope not in SCOPES or kind not in KINDS or category not in CATEGORIES:
        raise Invalid("Choose a type, a category, and whether it is private or shared.")
    if con.execute("SELECT 1 FROM people WHERE id=?", (owner_id,)).fetchone() is None:
        raise NotFound(f"There is no one called {owner_id}.")
    if product_id:
        from app.services import product_service
        product_service.require_access(con, by, product_id) if _is_human(con, by) else product_service.get(con, product_id)
    review = "proposed" if scope == "shared" and not can_publish(con, by) else "approved"      # only the administrator publishes company knowledge directly
    prov = {"source": source or "unspecified", "by": by, **(provenance or {})}
    cur = con.execute("""INSERT INTO memory(owner_id,scope,kind,text,source,created_by,created_at,category,title,product_id,review,provenance,retain_until) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                      (owner_id, scope, kind, text, source, by, at or now(), category, title[:200], product_id, review, json.dumps(prov), now(retain_days * 1440) if retain_days else None))
    if not quiet:        # onboarding adds a whole briefing and writes one line about it instead
        activity_service.record(con, by, "memory_added" if review == "approved" else "memory_proposed", "memory", cur.lastrowid, f"{'Added to' if review == 'approved' else 'Proposed for'} {owner_id}'s {scope} memory ({kind}): {text}", at=at)
    return _full(con.execute("SELECT * FROM memory WHERE id=?", (cur.lastrowid,)).fetchone())


def _full(row: sqlite3.Row) -> dict:
    d = dict(row)
    d["provenance"] = json.loads(d["provenance"] or "{}")
    return d


def _row(con: sqlite3.Connection, mid: int) -> sqlite3.Row:
    row = con.execute("SELECT * FROM memory WHERE id=?", (mid,)).fetchone()
    if row is None:
        raise NotFound("That knowledge does not exist.")
    return row


def proposed(con: sqlite3.Connection) -> list[dict]:
    """Shared knowledge waiting for a person to approve or reject it."""
    return [_full(r) for r in con.execute("SELECT * FROM memory WHERE review='proposed' AND forgotten_at IS NULL ORDER BY id")]


def review(con: sqlite3.Connection, mid: int, decision: str, by: str) -> dict:
    """A person approves or rejects proposed knowledge. Approved knowledge is still marked unverified until someone verifies it."""
    row = _row(con, mid)
    if not can_publish(con, by):
        raise Forbidden("Only the administrator can approve knowledge as company fact.")
    if row["review"] != "proposed":
        raise Invalid("Only proposed knowledge is reviewed.")
    if decision not in ("approve", "reject"):
        raise Invalid("Choose approve or reject.")
    con.execute("UPDATE memory SET review=?, reviewed_by=?, reviewed_at=? WHERE id=?", ("approved" if decision == "approve" else "rejected", by, now(), mid))
    activity_service.record(con, by, "memory_reviewed", "memory", mid, f"Proposed knowledge was {decision}d: {row['text'][:100]}")
    return _full(_row(con, mid))


def verify(con: sqlite3.Connection, mid: int, by: str) -> dict:
    row = _row(con, mid)
    if not can_publish(con, by):
        raise Forbidden("Only the administrator can mark knowledge as verified.")
    if row["review"] != "approved":
        raise Invalid("Approve it first.")
    con.execute("UPDATE memory SET verification='verified', reviewed_by=?, reviewed_at=? WHERE id=?", (by, now(), mid))
    return _full(_row(con, mid))


def correct(con: sqlite3.Connection, mid: int, text: str, by: str, reason: str = "") -> dict:
    """Correct knowledge. The old version is kept and points to the new one, so the history can be read. A correction by an AI employee to shared knowledge is only proposed."""
    row = _row(con, mid)
    if row["superseded_by"]:
        raise Invalid("That version was already replaced. Correct the newer one.")
    if not _readable(con, row, by):
        raise Forbidden("That memory is private.")
    prov = json.loads(row["provenance"] or "{}")
    new = add(con, row["owner_id"], row["scope"], row["kind"], text, by, source=f"correction of #{mid}", quiet=True, category=row["category"], title=row["title"], product_id=row["product_id"],
              provenance={**prov, "corrects": mid, "reason": reason})
    con.execute("UPDATE memory SET version=? WHERE id=?", (row["version"] + 1, new["id"]))
    if new["review"] == "approved":
        con.execute("UPDATE memory SET superseded_by=? WHERE id=?", (new["id"], mid))
    activity_service.record(con, by, "memory_corrected", "memory", mid, f"Knowledge #{mid} was corrected" + ("" if new["review"] == "approved" else " (proposed, waiting for approval)") + f": {text[:100]}")
    return _full(_row(con, new["id"]))


def history(con: sqlite3.Connection, mid: int) -> list[dict]:
    """Every version of one piece of knowledge, oldest first."""
    chain, row = [], _row(con, mid)
    while True:
        chain.append(_full(row))
        earlier = json.loads(row["provenance"] or "{}").get("corrects")
        if not earlier:
            break
        row = _row(con, earlier)
    chain.reverse()
    nxt = con.execute("SELECT * FROM memory WHERE superseded_by IS NOT NULL AND id=?", (chain[-1]["id"],)).fetchone()
    while nxt and nxt["superseded_by"]:
        chain.append(_full(_row(con, nxt["superseded_by"])))
        nxt = con.execute("SELECT * FROM memory WHERE id=?", (nxt["superseded_by"],)).fetchone()
    return chain


def search(con: sqlite3.Connection, me: str, query: str, *, product_id: str | None = None, category: str | None = None, limit: int = 30) -> list[dict]:
    """Search what this person may read: approved shared knowledge, their own and their reports' private notes, and a product's knowledge only if they may see the product."""
    from app.services import product_service
    words = [w for w in re.findall(r"\w+", query.lower()) if len(w) > 1][:6]
    if not words:
        raise Invalid("Type a word or two to search for.")
    sql = "SELECT * FROM memory WHERE forgotten_at IS NULL AND superseded_by IS NULL AND review='approved' AND (? IS NULL OR product_id=?) AND (? IS NULL OR category=?)"
    sql += "".join(" AND (lower(text) LIKE ? OR lower(title) LIKE ?)" for _ in words) + " ORDER BY id DESC LIMIT 500"
    args = [product_id, product_id, category, category] + [x for w in words for x in (f"%{w}%", f"%{w}%")]
    out = []
    for r in con.execute(sql, args):
        if not _readable(con, r, me):
            continue
        if r["product_id"] and not product_service.can_access(con, me, r["product_id"]):
            continue
        out.append(_full(r))
        if len(out) >= limit:
            break
    return out


def readable_by_employee(con: sqlite3.Connection, employee: str, job_id: int | None = None) -> list[dict]:
    """What an AI employee's harness lets it read: its own private memory, shared knowledge if "shared" is in its scopes, and each product it was given. Nothing else, and never another employee's private memory."""
    scopes = json.loads((con.execute("SELECT knowledge_scopes FROM employees WHERE person_id=?", (employee,)).fetchone() or {"knowledge_scopes": "[]"})["knowledge_scopes"])
    if job_id is not None:                                  # work that was delegated can read only the knowledge handed down with it
        job = con.execute("SELECT delegation_id FROM jobs WHERE id=? AND employee_id=?", (job_id, employee)).fetchone()
        if job and job["delegation_id"]:
            handed = json.loads(con.execute("SELECT data_scope FROM delegations WHERE id=?", (job["delegation_id"],)).fetchone()["data_scope"])
            scopes = [x for x in scopes if x in handed]
    out = []
    for r in con.execute("SELECT * FROM memory WHERE forgotten_at IS NULL AND superseded_by IS NULL AND review='approved' ORDER BY id DESC"):
        if r["scope"] == "private":
            ok = r["owner_id"] == employee
        elif r["product_id"]:
            ok = f"product:{r['product_id']}" in scopes
        else:
            ok = "shared" in scopes
        if ok:
            out.append(_full(r))
    return out


def record_mistake(con: sqlite3.Connection, employee: str, text: str, tag: str, by: str) -> dict:
    """Write down a mistake and its correction in the employee's own memory. The same tag repeated becomes a proposed improvement to how work is verified."""
    tag = re.sub(r"[^a-z0-9_-]+", "-", tag.lower()).strip("-")[:40]
    if not tag or not text.strip():
        raise Invalid("A mistake needs a short tag and a description.")
    m = add(con, employee, "private", "note", text, by, source="mistake", category="mistake", provenance={"tag": tag})
    n = con.execute("SELECT COUNT(*) FROM memory WHERE owner_id=? AND category='mistake' AND forgotten_at IS NULL AND json_extract(provenance,'$.tag')=?", (employee, tag)).fetchone()[0]
    already = con.execute("SELECT 1 FROM memory WHERE category='verification_improvement' AND json_extract(provenance,'$.tag')=? AND json_extract(provenance,'$.employee')=? AND forgotten_at IS NULL", (tag, employee)).fetchone()
    if n >= RECURRING and not already:
        add(con, employee, "shared", "decision", f"Proposed check: “{tag}” has gone wrong {n} times. Add a step that verifies it before work is reported as done.", by, source="recurring mistake",
            category="verification_improvement", provenance={"tag": tag, "employee": employee, "count": n})
        proposal = con.execute("SELECT id FROM memory WHERE category='verification_improvement' ORDER BY id DESC LIMIT 1").fetchone()
        con.execute("UPDATE memory SET review='proposed' WHERE id=?", (proposal["id"],))
    return m


def purge_expired(con: sqlite3.Connection) -> int:
    """Knowledge written with a retention period is forgotten when it ends. The record stays, hidden, as everywhere else."""
    return con.execute("UPDATE memory SET forgotten_at=? WHERE retain_until IS NOT NULL AND retain_until<? AND forgotten_at IS NULL", (now(), now())).rowcount


def forget(con: sqlite3.Connection, memory_id: int, by: str) -> None:
    row = con.execute("SELECT * FROM memory WHERE id=? AND forgotten_at IS NULL", (memory_id,)).fetchone()
    if row is None:
        raise NotFound("That memory does not exist, or it was already forgotten.")
    if not _readable(con, row, by):
        raise Forbidden("That memory is private.")
    con.execute("UPDATE memory SET forgotten_at=?, forgotten_by=? WHERE id=?", (now(), by, memory_id))
    activity_service.record(con, by, "memory_forgotten", "memory", memory_id, f"Forgot a memory: {row['text']}")
