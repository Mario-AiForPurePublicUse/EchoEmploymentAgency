"""Persistent memory: what Claude Krish keeps from one conversation to the next.

A memory is private (only its owner and the person the owner reports to can read it) or shared (anyone signed in).
Forgetting hides a memory from the lists but keeps the record, and is written to the activity log.
"""
import sqlite3

from app.core.errors import Forbidden, Invalid, NotFound
from app.core.util import now
from app.services import activity_service

KINDS = ("fact", "preference", "decision", "note")
SCOPES = ("private", "shared")


def _manager_of(con: sqlite3.Connection, pid: str) -> str | None:
    row = con.execute("SELECT reports_to FROM people WHERE id=?", (pid,)).fetchone()
    return row["reports_to"] if row else None


def _readable(con: sqlite3.Connection, row: sqlite3.Row, me: str) -> bool:
    return row["scope"] == "shared" or me in (row["owner_id"], _manager_of(con, row["owner_id"]))


def list_memory(con: sqlite3.Connection, owner_id: str, me: str) -> list[dict]:
    rows = con.execute("SELECT * FROM memory WHERE owner_id=? AND forgotten_at IS NULL ORDER BY id DESC", (owner_id,))
    return [dict(r) for r in rows if _readable(con, r, me)]


def add(con: sqlite3.Connection, owner_id: str, scope: str, kind: str, text: str, by: str, source: str = "", at: str | None = None, quiet: bool = False) -> dict:
    if scope not in SCOPES or kind not in KINDS:
        raise Invalid("Choose a type and whether it is private or shared.")
    if con.execute("SELECT 1 FROM people WHERE id=?", (owner_id,)).fetchone() is None:
        raise NotFound(f"There is no one called {owner_id}.")
    cur = con.execute("INSERT INTO memory(owner_id,scope,kind,text,source,created_by,created_at) VALUES(?,?,?,?,?,?,?)",
                      (owner_id, scope, kind, text, source, by, at or now()))
    if not quiet:        # onboarding adds a whole briefing and writes one line about it instead
        activity_service.record(con, by, "memory_added", "memory", cur.lastrowid, f"Added to {owner_id}'s {scope} memory ({kind}): {text}", at=at)
    return dict(con.execute("SELECT * FROM memory WHERE id=?", (cur.lastrowid,)).fetchone())


def forget(con: sqlite3.Connection, memory_id: int, by: str) -> None:
    row = con.execute("SELECT * FROM memory WHERE id=? AND forgotten_at IS NULL", (memory_id,)).fetchone()
    if row is None:
        raise NotFound("That memory does not exist, or it was already forgotten.")
    if not _readable(con, row, by):
        raise Forbidden("That memory is private.")
    con.execute("UPDATE memory SET forgotten_at=?, forgotten_by=? WHERE id=?", (now(), by, memory_id))
    activity_service.record(con, by, "memory_forgotten", "memory", memory_id, f"Forgot a memory: {row['text']}")
