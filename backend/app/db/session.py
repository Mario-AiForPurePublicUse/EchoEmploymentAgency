import sqlite3
from contextlib import contextmanager
from typing import Iterator

from app.core import config
from app.db.models import CHANNEL_COLUMNS, SCHEMA, USER_COLUMNS, V4_COLUMNS


@contextmanager
def connect() -> Iterator[sqlite3.Connection]:
    """One connection per request. Commits when the block ends, rolls back if it raises."""
    con = sqlite3.connect(config.DB_PATH, timeout=10)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON")
    con.execute("PRAGMA secure_delete = ON")          # removed text (an expired transcript, say) is overwritten, not left in the file
    try:
        yield con
        con.commit()
    except BaseException:
        con.rollback()
        raise
    finally:
        con.close()


def _rebuild(table: str, columns: str, keep: str) -> str:
    """SQLite cannot change a CHECK in place, so a table is copied into a new one with the same name.
    Written the way the SQLite documentation prescribes: new table, copy, drop the old, rename the new."""
    return f"""CREATE TABLE {table}_new({columns});
      INSERT INTO {table}_new({keep}) SELECT {keep} FROM {table};
      DROP TABLE {table};
      ALTER TABLE {table}_new RENAME TO {table};"""


def _from_2(con: sqlite3.Connection) -> None:
    """Version 3: direct messages, group chats and call chats; more platform roles; extra profile details; usage; agents added on the platform; the linked external assistant AiNanban.
    Nothing is lost: every row is copied across, and the whole step happens or none of it does."""
    con.execute("PRAGMA foreign_keys = OFF")        # the tables are rebuilt, so the ones that point at them must not object meanwhile
    con.executescript(f"""BEGIN;
      {_rebuild("channels", CHANNEL_COLUMNS, "id,kind,visibility,name,created_at")}
      {_rebuild("users", USER_COLUMNS, "login,person_id,role,password_hash,session_days,enter_sends")}
      ALTER TABLE people ADD COLUMN fields TEXT NOT NULL DEFAULT '[]';
      ALTER TABLE people ADD COLUMN onboarding_task INTEGER REFERENCES tasks(id);
      ALTER TABLE people ADD COLUMN origin TEXT NOT NULL DEFAULT 'internal';
      ALTER TABLE people ADD COLUMN voice TEXT NOT NULL DEFAULT '{{}}';
      ALTER TABLE approvals ADD COLUMN approval_class TEXT NOT NULL DEFAULT 'operational';
      ALTER TABLE approvals ADD COLUMN ticket_id INTEGER;
      UPDATE people SET rank = CASE rank WHEN 'Executive' THEN 'C-Suite' WHEN 'Lead' THEN 'Agent' WHEN 'Specialist' THEN 'Analyst' WHEN 'Associate' THEN 'Analyst' ELSE rank END;
      PRAGMA user_version = 3;
      COMMIT;""")
    con.execute("PRAGMA foreign_keys = ON")


def ensure_columns(con: sqlite3.Connection) -> None:
    """Add the version 4 columns to tables that were made by an earlier version. A column that is already there is skipped."""
    for table, columns in V4_COLUMNS.items():
        have = {r["name"] for r in con.execute(f"PRAGMA table_info({table})")}
        for name, definition in columns:
            if name not in have:
                con.execute(f"ALTER TABLE {table} ADD COLUMN {name} {definition}")


def _from_3(con: sqlite3.Connection) -> None:
    """Version 4: employees, harnesses, models, computing devices, durable work, products, knowledge review and notifications.
    Only adds: new tables and new columns with defaults. Every existing row is untouched, and the step can be run again if it stops halfway."""
    con.executescript(SCHEMA)
    ensure_columns(con)
    con.execute("PRAGMA user_version = 4")


UPGRADES = {2: _from_2, 3: _from_3}      # the database version each step starts from


def _keep_copy(version: int) -> None:
    """Before an upgrade, keep a copy of the database as it was, next to it (echo.sqlite3.v3.bak). An upgrade only adds, but a copy costs nothing and cannot be undone any other way."""
    target = config.DB_PATH.with_name(f"{config.DB_PATH.name}.v{version}.bak")
    if target.exists():
        return
    source, copy = sqlite3.connect(config.DB_PATH), sqlite3.connect(target)
    try:
        source.backup(copy)
        copy.execute("PRAGMA journal_mode = DELETE")
    finally:
        copy.close()
        source.close()


def init_db() -> None:
    """Create the tables on first start, with sample content unless ECHO_SAMPLE=0.
    A database from the previous version is upgraded in place; an older or newer one stops with a plain message."""
    config.DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    with connect() as con:
        con.execute("PRAGMA journal_mode = WAL")
        exists = con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='people'").fetchone() is not None
        version = con.execute("PRAGMA user_version").fetchone()[0]
        if exists and 0 < version < config.SCHEMA_VERSION:
            _keep_copy(version)
        while exists and version < config.SCHEMA_VERSION:
            if version not in UPGRADES:
                raise RuntimeError(
                    f"{config.DB_PATH} was made by an earlier version of Echo Employment Agency (database version {version}, "
                    f"this one needs {config.SCHEMA_VERSION}) and cannot be upgraded. It holds only sample content. Delete that file and start again.")
            UPGRADES[version](con)
            version = con.execute("PRAGMA user_version").fetchone()[0]
        if exists and version > config.SCHEMA_VERSION:
            raise RuntimeError(
                f"{config.DB_PATH} was made by a newer version of Echo Employment Agency (database version {version}, "
                f"this one understands {config.SCHEMA_VERSION}). Update the program, or point ECHO_DB at another file.")
        con.executescript(SCHEMA)
        ensure_columns(con)
        if not exists:
            from app.db.seed import seed
            seed(con, sample=config.sample_content())
            con.execute(f"PRAGMA user_version = {config.SCHEMA_VERSION}")
        from app.services import assistant_service, employee_service, product_service
        assistant_service.ensure_ainanban(con)           # AiNanban's profile and record, whether the database is new or upgraded
        employee_service.ensure_rows(con)                # every agent has an employee record; an agent from an older database is Approved, not Active
        product_service.ensure_ainanban(con)             # the first product workspace
