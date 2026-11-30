import os
import sqlite3
import stat
from contextlib import contextmanager
from typing import Iterator

from app.core import config
from app.db.models import ACK_COLUMNS, CHANNEL_COLUMNS, SCHEMA, USER_COLUMNS, V4_COLUMNS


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


def _from_4(con: sqlite3.Connection) -> None:
    """Version 5: pricing and budgets, attachments, repository imports, sandbox runs, media grants and signalling, a reason for held tickets, the kinds of job a device may take,
    suspended accounts and credentials, and two more acknowledgment states (attempted, uncertain). Everything is added; the acknowledgment table is copied across with every row,
    and the old state "sent" keeps its meaning. If it stops halfway it can be run again."""
    con.executescript(SCHEMA)
    ensure_columns(con)
    sql = con.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name='acknowledgments'").fetchone()
    if sql is not None and "uncertain" not in sql["sql"]:
        keep = ",".join(r["name"] for r in con.execute("PRAGMA table_info(acknowledgments)"))
        con.execute("PRAGMA foreign_keys = OFF")
        con.executescript(f"""BEGIN;
          {_rebuild("acknowledgments", ACK_COLUMNS, keep)}
          COMMIT;""")
        con.execute("PRAGMA foreign_keys = ON")
    con.execute("PRAGMA user_version = 5")


UPGRADES = {2: _from_2, 3: _from_3, 4: _from_4}      # the database version each step starts from


def _keep_copy(version: int) -> None:
    """Before an upgrade, keep a copy of the database as it was, next to it (echo.sqlite3.v3.bak). One copy per version, never replaced, and made read-only, so a second attempt
    (or a later upgrade) cannot overwrite the pristine one. If the copy cannot be made (no space, no permission) the upgrade does not start: nothing has been changed."""
    target = config.DB_PATH.with_name(f"{config.DB_PATH.name}.v{version}.bak")
    if target.exists():
        return
    partial = target.with_name(target.name + ".partial")
    try:
        partial.unlink(missing_ok=True)
        source, copy = sqlite3.connect(config.DB_PATH), sqlite3.connect(partial)
        try:
            source.backup(copy)
            copy.execute("PRAGMA journal_mode = DELETE")
        finally:
            copy.close()
            source.close()
        os.replace(partial, target)                           # the name appears only when the copy is whole
        os.chmod(target, stat.S_IREAD)
    except (OSError, sqlite3.Error) as err:
        partial.unlink(missing_ok=True)
        raise RuntimeError(f"Echo did not upgrade {config.DB_PATH.name}, because it could not make its safety copy first ({type(err).__name__}: {err}). "
                           f"Nothing was changed. Free some disk space or check the folder's permissions, then start again.") from err


def init_db() -> None:
    """Create the tables on first start, with sample content unless ECHO_SAMPLE=0.
    A database from the previous version is upgraded in place; an older or newer one stops with a plain message.
    A file that is not a readable database stops with one too, and is left exactly as it was."""
    config.DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    try:
        _init_db()
    except sqlite3.OperationalError as err:
        raise RuntimeError(f"The database {config.DB_PATH} could not be opened or changed ({err}). If the disk is full or another program has it open, fix that and start again. Nothing was discarded.") from err
    except sqlite3.DatabaseError as err:
        raise RuntimeError(f"{config.DB_PATH} is not a readable Echo database ({err}). It was left exactly as it is. If it is damaged, restore a backup: see docs/runbooks/backup-recovery.md.") from err


def _init_db() -> None:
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
        from app.services import assistant_service, employee_service, face_service, product_service
        assistant_service.ensure_ainanban(con)           # AiNanban's profile and record, whether the database is new or upgraded
        employee_service.ensure_rows(con)                # every agent has an employee record; an agent from an older database is Approved, not Active
        face_service.ensure_all(con)                     # every employee has a face; one from before this feature gets a proposed face and keeps its picture until approved
        product_service.ensure_ainanban(con)             # the first product workspace
