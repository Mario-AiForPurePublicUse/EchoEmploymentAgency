import sqlite3
from contextlib import contextmanager
from typing import Iterator

from app.core import config
from app.db.models import SCHEMA


@contextmanager
def connect() -> Iterator[sqlite3.Connection]:
    """One connection per request. Commits when the block ends, rolls back if it raises."""
    con = sqlite3.connect(config.DB_PATH, timeout=10)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON")
    try:
        yield con
        con.commit()
    except BaseException:
        con.rollback()
        raise
    finally:
        con.close()


def init_db() -> None:
    """Create the tables, and fill them with the sample content the first time only."""
    config.DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    with connect() as con:
        con.execute("PRAGMA journal_mode = WAL")
        con.executescript(SCHEMA)
        if con.execute("SELECT 1 FROM people LIMIT 1").fetchone() is None:
            from app.db.seed import seed
            seed(con)
