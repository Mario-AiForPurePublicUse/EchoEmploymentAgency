"""The audit records kept for each linked assistant, such as AiNanban.

Every operation Echo performs on behalf of an assistant is written here: requests received, messages exchanged, tasks
accepted, actions performed, sources used, a short reason for each decision, the permission exercised, approval
decisions, support communications, errors and failures, completed results, and what is still outstanding.

The table is append-only (the database refuses to change or remove a row). Each row names the assistant it belongs to
and the identity that was responsible. An assistant can read only its own rows, through its own token.
"""
import json
import sqlite3

from app.core import policy
from app.core.errors import Invalid
from app.core.util import now


def _row(r: sqlite3.Row) -> dict:
    return {"id": r["id"], "at": r["at"], "kind": r["kind"], "actor": r["actor"], "owner": r["owner_id"], "request_id": r["request_id"], "summary": r["summary"],
            "explanation": r["explanation"], "permission": r["permission"], "sources": json.loads(r["sources"]), "detail": json.loads(r["detail"])}


def record(con: sqlite3.Connection, assistant_id: str, actor: str, kind: str, summary: str, *, request_id: str = "", explanation: str = "",
           permission: str = "", sources=(), detail: dict | None = None, at: str | None = None) -> None:
    if kind not in policy.AUDIT_KINDS:
        raise Invalid(f"“{kind}” is not a kind of audit record. The kinds are: {', '.join(policy.AUDIT_KINDS)}.")
    owner = con.execute("SELECT owner_id FROM assistants WHERE id=?", (assistant_id,)).fetchone()["owner_id"]
    con.execute("INSERT INTO ext_audit(at,assistant_id,owner_id,actor,kind,request_id,summary,explanation,permission,sources,detail) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                (at or now(), assistant_id, owner, actor, kind, request_id, summary, explanation, permission, json.dumps(list(sources)), json.dumps(detail or {})))


def page(con: sqlite3.Connection, assistant_id: str, after: int = 0, kind: str | None = None, limit: int = 100) -> dict:
    """This assistant's records, oldest first from the cursor `after`. Nobody else's are ever returned."""
    if kind is not None and kind not in policy.AUDIT_KINDS:
        raise Invalid(f"“{kind}” is not a kind of audit record.")
    rows = con.execute("SELECT * FROM ext_audit WHERE assistant_id=? AND id>? AND (? IS NULL OR kind=?) ORDER BY id LIMIT ?", (assistant_id, after, kind, kind, limit + 1)).fetchall()
    more = len(rows) > limit
    items = [_row(r) for r in rows[:limit]]
    return {"items": items, "next_cursor": items[-1]["id"] if items else after, "has_more": more}
