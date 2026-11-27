"""Promotions, and the announcement board where everyone can see them and praise them.

Moving someone up a level is a promotion. It changes their rank, is written to both logs, and is posted on the
announcement board for everyone to see. Anyone in the organization can praise a promotion once; praise can be taken back.
"""
import sqlite3

from app.core import policy
from app.core.errors import Invalid, NotFound
from app.core.util import now
from app.services import activity_service, org_service


def _item(con: sqlite3.Connection, row: sqlite3.Row, me: str | None) -> dict:
    praised = [r["person_id"] for r in con.execute("SELECT person_id FROM praise WHERE announcement_id=? ORDER BY rowid", (row["id"],))]
    return {"id": row["id"], "at": row["at"], "kind": row["kind"], "person": row["person_id"], "by": row["by_id"], "text": row["text"], "note": row["note"],
            "praised_by": praised, "praised": me in praised}


def promote(con: sqlite3.Connection, pid: str, to_rank: str, note: str, actor: str) -> dict:
    person = org_service.get_person(con, pid)
    if to_rank not in policy.RANKS:
        raise Invalid(f"Level must be one of: {', '.join(policy.RANKS)}.")
    if pid == actor:
        raise Invalid("You cannot promote yourself.")
    if person["rank"] == "Owner":
        raise Invalid(f"{person['name']} is the Owner, the top of the organization, so there is nothing above to promote to.")
    if to_rank == "Owner":
        raise Invalid("There is one Owner. Promote someone to C-Suite or below.")
    if policy.RANKS.index(to_rank) >= policy.RANKS.index(person["rank"]):
        raise Invalid(f"A promotion moves someone up. {person['name']} is already {person['rank']}, which is not below {to_rank}.")
    con.execute("UPDATE people SET rank=? WHERE id=?", (to_rank, pid))
    text = f"{person['name']} was promoted from {person['rank']} to {to_rank}."
    cur = con.execute("INSERT INTO announcements(at,kind,person_id,by_id,text,note) VALUES(?,?,?,?,?,?)", (now(), "promotion", pid, actor, text, note.strip()))
    activity_service.record(con, actor, "person_promoted", "person", pid, f"{org_service.get_person(con, actor)['name']} promoted {person['name']} from {person['rank']} to {to_rank}.")
    activity_service.record_decision(con, actor, "promotion", "person", pid, "promoted", f"{person['rank']} to {to_rank}" + (f": {note.strip()}" if note.strip() else ""))
    return _item(con, con.execute("SELECT * FROM announcements WHERE id=?", (cur.lastrowid,)).fetchone(), actor)


def board(con: sqlite3.Connection, me: str, limit: int = 20, before: int = 0) -> list[dict]:
    """The announcements, newest first. `before` is the id of the last one already seen."""
    rows = con.execute("SELECT * FROM announcements WHERE (?=0 OR id<?) ORDER BY id DESC LIMIT ?", (before, before, limit))
    return [_item(con, r, me) for r in rows]


def _announcement(con: sqlite3.Connection, aid: int) -> sqlite3.Row:
    row = con.execute("SELECT * FROM announcements WHERE id=?", (aid,)).fetchone()
    if row is None:
        raise NotFound("That announcement does not exist.")
    return row


def set_praise(con: sqlite3.Connection, aid: int, me: str, on: bool) -> dict:
    row = _announcement(con, aid)
    if row["person_id"] == me:
        raise Invalid("You cannot praise your own promotion. Someone else will.")
    if on:
        added = con.execute("INSERT OR IGNORE INTO praise(announcement_id,person_id,at) VALUES(?,?,?)", (aid, me, now())).rowcount
        if added:
            activity_service.record(con, me, "praised", "announcement", aid, f"{org_service.get_person(con, me)['name']} praised: {row['text']}")
    else:
        con.execute("DELETE FROM praise WHERE announcement_id=? AND person_id=?", (aid, me))
    return _item(con, row, me)
