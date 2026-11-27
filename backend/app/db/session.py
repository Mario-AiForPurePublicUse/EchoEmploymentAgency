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
    """Create the tables on first start, with sample content unless ECHO_SAMPLE=0. Stop plainly on a database from an older version."""
    config.DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    with connect() as con:
        con.execute("PRAGMA journal_mode = WAL")
        exists = con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='people'").fetchone() is not None
        version = con.execute("PRAGMA user_version").fetchone()[0]
        if exists and version != config.SCHEMA_VERSION:
            raise RuntimeError(
                f"{config.DB_PATH} was made by an earlier version of Echo Employment Agency (database version {version}, "
                f"this one needs {config.SCHEMA_VERSION}). It holds only sample content. Delete that file and start again.")
        con.executescript(SCHEMA)
        if not exists:
            from app.db.seed import seed
            seed(con, sample=config.sample_content())
            con.execute(f"PRAGMA user_version = {config.SCHEMA_VERSION}")
