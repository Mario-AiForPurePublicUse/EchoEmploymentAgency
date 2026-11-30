"""Small facts the program remembers between runs, such as how far through the support mailbox it has read."""
import sqlite3


def get(con: sqlite3.Connection, key: str, default: str = "") -> str:
    row = con.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
    return row["value"] if row else default


EMERGENCY_STOP = "execution.stopped"


def emergency_stopped(con: sqlite3.Connection) -> bool:
    """The emergency stop for everyone. It lives in the database, so a restart does not clear it: only a person's explicit resume does."""
    return get(con, EMERGENCY_STOP) == "1"


def put(con: sqlite3.Connection, key: str, value: str) -> None:
    con.execute("INSERT INTO meta(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, value))
