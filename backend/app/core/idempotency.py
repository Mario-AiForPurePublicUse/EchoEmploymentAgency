"""Duplicate execution prevention.

A request that carries an Idempotency-Key runs once. Send it again with the same key (a double click, a
retry after a dropped connection) and you get the first answer back instead of a second execution.
"""
import json
import re
import sqlite3
from typing import Callable

from app.core.errors import Conflict, Invalid
from app.core.util import now

KEY = re.compile(r"^[A-Za-z0-9_\-:.]{8,100}$")


def run_once(con: sqlite3.Connection, key: str | None, action: str, work: Callable[[], dict]) -> dict:
    """Run `work` unless this key already ran it. `work` returns a dict, which is stored and replayed."""
    if not key:
        return work()
    if not KEY.match(key):
        raise Invalid("The request ID is not valid. Use 8 to 100 letters, numbers or - _ : .")
    if not con.in_transaction:
        con.execute("BEGIN IMMEDIATE")       # a second request with the same key waits here, then finds the first answer
    row = con.execute("SELECT action, result FROM idempotency WHERE key=?", (key,)).fetchone()
    if row is not None:
        if row["action"] != action:
            raise Conflict("That request ID was already used for something else. Start again to get a new one.")
        return json.loads(row["result"])
    result = work()
    try:
        con.execute("INSERT INTO idempotency(key,action,result,created_at) VALUES(?,?,?,?)", (key, action, json.dumps(result), now()))
    except sqlite3.IntegrityError:
        raise Conflict("That request is already being handled. Wait a moment and look again before trying once more.")
    return result
