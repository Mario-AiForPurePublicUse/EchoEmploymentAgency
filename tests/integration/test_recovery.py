"""Gate A (Operational Reliability): upgrade, interruption, failure, backup, restore and rollback, using databases made by the real earlier releases.

The earlier code is read out of Git history (3.0.0 is commit 0b3e5d7, 4.0.0 is commit b6d431b) and run in separate processes, so the databases here are made by the code that
made the owner's real one, not by a imitation. Where the history is not available (a shallow clone) these tests are skipped and say so. Everything is in temporary folders.
"""
import hashlib
import os
import sqlite3
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

import helpers  # noqa: F401  (sets ECHO_DB and ECHO_BACKUP_DIR to scratch folders before the app is imported)

from app import ops
from app.core import config
from app.db import session

ROOT = Path(__file__).resolve().parents[2]
V3, V4 = "0b3e5d7", "b6d431b"
_cache: dict[str, Path | None] = {}
_scratch = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)


def old_backend(commit: str) -> Path | None:
    """The backend folder of an earlier release, extracted from Git into a temporary folder. None when Git or the commit is not there."""
    if commit not in _cache:
        target = Path(_scratch.name) / commit
        try:
            if subprocess.run(["git", "-C", str(ROOT), "cat-file", "-e", f"{commit}^{{commit}}"], capture_output=True).returncode:
                raise FileNotFoundError(commit)
            target.mkdir()
            archive = subprocess.run(["git", "-C", str(ROOT), "archive", commit, "backend"], capture_output=True, check=True)
            subprocess.run(["tar", "-x", "-C", str(target)], input=archive.stdout, check=True)
            _cache[commit] = target / "backend"
        except (OSError, subprocess.CalledProcessError):
            _cache[commit] = None
    return _cache[commit]


def need(commit: str) -> Path:
    path = old_backend(commit)
    if path is None:
        raise unittest.SkipTest(f"commit {commit} is not in this clone's history")
    return path


def run(code: str, backend: Path, db: Path, **env) -> subprocess.CompletedProcess:
    full = {**os.environ, "ECHO_DB": str(db), "ECHO_WORKER": "0", "PYTHONUTF8": "1", **env}
    return subprocess.run([sys.executable, "-c", f"import sys; sys.path.insert(0, {str(backend)!r})\n{code}"], capture_output=True, text=True, env=full, cwd=_scratch.name)


BUILD_V3 = '''
import uuid
from app.core import config
from app.db.session import connect, init_db
from app.services import account_service, onboarding_service, task_service, ticket_service, memory_service, chat_service, call_service, approval_service
from app.schemas.task import TaskIn
init_db()
with connect() as con:
    account_service.set_password(con, "krish", "an old password 123")
    onboarding_service.add_agent(con, "krish", name="Ana Lyst", job_title="Analyst", rank="Analyst", reports_to="claude-krish")
    task_service.create_task(con, TaskIn(title="Old task", owner_id="claude-krish"), "krish")
    memory_service.add(con, "claude-krish", "private", "note", "an old private note", "krish")
    g = chat_service.create_group(con, "krish", "Old group", ["ana-lyst"])
    chat_service.post(con, g["id"], "krish", "hello old group")
    ticket_service.ingest_email(con, {"message_id": "<o1@x>", "thread_id": "t1", "in_reply_to": "", "references": [], "from_addr": "old@customer.example", "to_addr": config.support_address(),
                                      "subject": "Please add exports", "body": "It would be great to add exports.", "at": "2026-11-27T12:00:00Z"})
    approval_service.request(con, "spend_money", "Old approval", "", "claude-krish")
    call_service.start(con, "board:krish", "krish")
    con.execute("INSERT INTO meta(key,value) VALUES('owner.note','keep me')")
'''
BUILD_V4 = BUILD_V3.replace("import uuid", "import uuid\nfrom app.services import employee_service, product_service, harness_service") + '''
with connect() as con:
    employee_service.create_draft(con, "krish", {"name": "Dee Raft", "job_title": "Researcher", "rank": "Analyst", "reports_to": "claude-krish", "responsibilities": ["Research."], "tools": ["read_knowledge"], "provider": "mock"})
    memory_service.add(con, "claude-krish", "shared", "fact", "A proposed company fact.", "claude-krish")
    product_service.create(con, "krish", {"id": "photo-app", "name": "Photo App", "support_address": "help@photo.example"})
    con.execute("INSERT INTO conversation_permissions(conversation_id,person_id,hear,context,speak,act) VALUES('board:krish','claude-krish',1,1,0,0)")
    from app.services import ack_service
    ack_service.set_mode(con, "krish", "ainanban", "simulated")
    ticket_service.ingest_email(con, {"message_id": "<o2@x>", "thread_id": "t2", "in_reply_to": "", "references": [], "from_addr": "new@customer.example", "to_addr": "x", "mailbox": config.support_address(),
                                      "subject": "Please add dark mode", "body": "It would be great to add a dark mode. Could you add it?", "at": "2026-11-28T12:00:00Z"})
'''
NEW = "from app.db.session import init_db\ninit_db()\nprint('upgraded')"


def dump(path: Path, tables=None) -> dict[str, list[tuple]]:
    con = sqlite3.connect(f"{Path(path).resolve().as_uri()}?mode=ro", uri=True)
    try:
        names = tables or [r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name")]
        return {t: [tuple(r) for r in con.execute(f'SELECT * FROM "{t}" ORDER BY 1')] for t in names}
    finally:
        con.close()


def checks(path: Path) -> tuple[str, int, int]:
    con = sqlite3.connect(path)
    try:
        con.execute("PRAGMA foreign_keys=ON")
        return con.execute("PRAGMA integrity_check").fetchone()[0], len(con.execute("PRAGMA foreign_key_check").fetchall()), con.execute("PRAGMA user_version").fetchone()[0]
    finally:
        con.close()


def digest(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


class Fixture(unittest.TestCase):
    """A database made by the 4.0.0 release, copied fresh for every test."""

    @classmethod
    def setUpClass(cls):
        cls.old = need(V4)
        cls.base = Path(_scratch.name) / "v4-master.sqlite3"
        if not cls.base.exists():
            done = run(BUILD_V4 + "\nprint('built')", cls.old, cls.base)
            if "built" not in done.stdout:
                raise unittest.SkipTest(f"could not build a 4.0.0 database: {done.stderr[-400:]}")
            con = sqlite3.connect(cls.base)
            con.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            con.execute("PRAGMA journal_mode=DELETE")
            con.close()

    def fresh(self) -> Path:
        folder = tempfile.mkdtemp(dir=_scratch.name)
        db = Path(folder) / "echo.sqlite3"
        src, dst = sqlite3.connect(self.base), sqlite3.connect(db)
        src.backup(dst)
        src.close()
        dst.close()
        return db


class Upgrade(Fixture):
    def test_a_version_4_database_is_upgraded_with_every_row_and_account_unchanged(self):
        db = self.fresh()
        before = dump(db)
        self.assertEqual(checks(db)[2], 4)
        done = run(NEW, Path(ROOT / "backend"), db)
        self.assertIn("upgraded", done.stdout, done.stderr[-600:])
        integrity, fk, version = checks(db)
        self.assertEqual((integrity, fk, version), ("ok", 0, 5))
        after = dump(db)
        for table, rows in before.items():
            width = len(rows[0]) if rows else 0
            self.assertEqual([r[:width] for r in after[table][:len(rows)]], rows, table)           # every old row, every old column, identical
        extra = {t: len(after[t]) - len(before[t]) for t in before if len(after[t]) != len(before[t])}
        self.assertLessEqual(set(extra), {"activity_log"}, extra)                                   # nothing was added or removed except log lines
        for must in ("users", "employees", "people", "channels", "messages", "tasks", "approvals", "memory", "products", "conversation_permissions", "meta", "acknowledgments", "tickets"):
            self.assertTrue(after[must], must)
        self.assertEqual(sqlite3.connect(db).execute("SELECT COUNT(*) FROM sqlite_master WHERE name='acknowledgments' AND sql LIKE '%uncertain%'").fetchone()[0], 1)    # the rebuilt table

    def test_the_old_database_is_kept_whole_read_only_and_never_replaced(self):
        db = self.fresh()
        before = dump(db)
        run(NEW, ROOT / "backend", db)
        copy = db.with_name(db.name + ".v4.bak")
        self.assertTrue(copy.exists())
        self.assertEqual(checks(copy)[2], 4)
        self.assertEqual(dump(copy), before)                                                        # exactly what the old release left
        self.assertFalse(os.access(copy, os.W_OK) and os.name != "nt")                              # protected from an accidental write
        first = digest(copy)
        con = sqlite3.connect(db)
        con.execute("PRAGMA user_version=4")                                                        # a second attempt, for whatever reason
        con.commit()
        con.close()
        run(NEW, ROOT / "backend", db)
        self.assertEqual(digest(copy), first)                                                       # the first copy is not overwritten
        self.assertEqual(list(db.parent.glob("*.partial")), [])

    def test_repeated_upgrades_change_nothing(self):
        db = self.fresh()
        run(NEW, ROOT / "backend", db)
        once = dump(db)
        for _ in range(3):
            self.assertIn("upgraded", run(NEW, ROOT / "backend", db).stdout)
        again = dump(db)
        self.assertEqual({t: rows for t, rows in again.items() if t != "activity_log"}, {t: rows for t, rows in once.items() if t != "activity_log"})


class Interruptions(Fixture):
    CRASH = '''
import os
from app.db import session
real = session.ensure_columns
def crash(con):
    os._exit(137)          # the process is killed in the middle of the upgrade, as a power cut or kill -9 would
session.ensure_columns = crash
from app.db.session import init_db
init_db()
'''

    def test_a_process_killed_mid_upgrade_leaves_a_database_that_upgrades_on_the_next_start(self):
        db = self.fresh()
        before = dump(db)
        done = run(self.CRASH, ROOT / "backend", db)
        self.assertEqual(done.returncode, 137)
        mid = checks(db)
        self.assertEqual((mid[0], mid[1], mid[2]), ("ok", 0, 4))                                    # not corrupt, still version 4: the step had not finished
        self.assertEqual(dump(db, list(before)), before)                                            # nothing the old release wrote was lost or changed by the interrupted attempt
        self.assertIn("upgraded", run(NEW, ROOT / "backend", db).stdout)
        self.assertEqual(checks(db), ("ok", 0, 5))
        after = dump(db)
        for table, rows in before.items():
            width = len(rows[0]) if rows else 0
            self.assertEqual([r[:width] for r in after[table][:len(rows)]], rows, table)
        self.assertEqual(dump(db.with_name(db.name + ".v4.bak")), before)                           # the safety copy was made before the interrupted step and is untouched

    def test_when_the_safety_copy_cannot_be_made_nothing_is_upgraded(self):
        db = self.fresh()
        before = dump(db)
        def no_space(*a, **k):
            raise OSError(28, "No space left on device")
        with mock.patch.object(config, "DB_PATH", db), mock.patch.object(session.os, "replace", side_effect=no_space):
            with self.assertRaises(RuntimeError) as e:
                session.init_db()
        self.assertIn("safety copy", str(e.exception))
        self.assertIn("No space left", str(e.exception))
        self.assertIn("Nothing was changed", str(e.exception))
        self.assertEqual(dump(db), before)                                                          # every row is as it was
        self.assertEqual(checks(db), ("ok", 0, 4))                                                  # and it is still a version 4 database, not half-upgraded
        self.assertEqual({p.name for p in db.parent.iterdir()} - {"echo.sqlite3-wal", "echo.sqlite3-shm"}, {"echo.sqlite3"})      # no half-made copy is left behind

    def test_an_unreadable_file_stops_with_a_plain_message_and_is_left_alone(self):
        folder = Path(tempfile.mkdtemp(dir=_scratch.name))
        db = folder / "echo.sqlite3"
        db.write_bytes(b"this was a database once, but it is not any more " * 200)
        before = digest(db)
        with mock.patch.object(config, "DB_PATH", db):
            with self.assertRaises(RuntimeError) as e:
                session.init_db()
        self.assertIn("not a readable Echo database", str(e.exception))
        self.assertIn("backup-recovery", str(e.exception))
        self.assertEqual(digest(db), before)

    def test_a_database_from_the_future_is_refused_not_changed(self):
        db = self.fresh()
        run(NEW, ROOT / "backend", db)
        con = sqlite3.connect(db)
        con.execute("PRAGMA user_version=99")
        con.commit()
        con.close()
        before = digest(db)
        with mock.patch.object(config, "DB_PATH", db):
            with self.assertRaises(RuntimeError) as e:
                session.init_db()
        self.assertIn("newer version", str(e.exception))
        self.assertEqual(digest(db), before)


class Rollback(Fixture):
    def test_going_back_to_the_previous_release_means_restoring_its_copy_and_loses_work_done_since(self):
        db = self.fresh()
        before = dump(db)
        run(NEW, ROOT / "backend", db)
        new_run = run('''
from app.db.session import connect
from app.services import task_service
from app.schemas.task import TaskIn
with connect() as con:
    task_service.create_task(con, TaskIn(title="Work done after the upgrade"), "krish")
print("worked")''', ROOT / "backend", db)
        self.assertIn("worked", new_run.stdout, new_run.stderr[-400:])
        refused = run(NEW, self.old, db)                                                            # the old release will not run on the new database
        self.assertNotEqual(refused.returncode, 0)
        self.assertIn("newer version of Echo Employment Agency", refused.stderr)
        restored = db.parent / "restored.sqlite3"
        con = sqlite3.connect(db.with_name(db.name + ".v4.bak"))
        out = sqlite3.connect(restored)
        con.backup(out)
        con.close()
        out.close()
        ok = run("from app.db.session import init_db\ninit_db()\nprint('old release started')", self.old, restored)           # the previous release runs on it
        self.assertIn("old release started", ok.stdout, ok.stderr[-500:])
        self.assertEqual(checks(restored)[2], 4)
        tasks = [r[0] for r in sqlite3.connect(restored).execute("SELECT title FROM tasks")]
        self.assertIn("Old task", tasks)
        self.assertNotIn("Work done after the upgrade", tasks)                                      # what was done after the snapshot is gone, and the runbook says so
        self.assertEqual({t: rows for t, rows in dump(restored).items() if t != "activity_log"}, {t: rows for t, rows in before.items() if t != "activity_log"})


class BackupsAndConnections(unittest.TestCase):
    def test_a_backup_taken_while_connections_are_open_and_the_log_is_unflushed_contains_the_committed_work(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            db = Path(folder) / "echo.sqlite3"
            with mock.patch.object(config, "DB_PATH", db):
                session.init_db()
                live = sqlite3.connect(db)
                live.execute("PRAGMA wal_autocheckpoint=0")                                          # keep everything in the -wal file
                live.execute("INSERT INTO meta(key,value) VALUES('in the wal','committed but not checkpointed')")
                live.commit()
                self.assertTrue(db.with_name(db.name + "-wal").exists())
                stop, errors = threading.Event(), []

                def writer():
                    n = 0
                    while not stop.is_set():
                        try:
                            c = sqlite3.connect(db, timeout=10)
                            c.execute("INSERT INTO meta(key,value) VALUES(?,?)", (f"w{n}", "x"))
                            c.commit()
                            c.close()
                            n += 1
                        except sqlite3.Error as err:
                            errors.append(err)
                t = threading.Thread(target=writer)
                t.start()
                try:
                    result = ops.backup(Path(folder) / "b")
                finally:
                    stop.set()
                    t.join()
                live.close()
                backup = Path(result["path"])
                self.assertEqual(errors, [])
                self.assertEqual(sorted(p.name for p in backup.parent.iterdir()), [backup.name])        # one file: no -wal, no -shm beside it
                self.assertEqual(checks(backup)[:2], ("ok", 0))
                self.assertEqual(sqlite3.connect(backup).execute("SELECT value FROM meta WHERE key='in the wal'").fetchone()[0], "committed but not checkpointed")
                restored = Path(folder) / "restored.sqlite3"
                ops.restore_to(backup, restored)
                self.assertEqual(checks(restored)[:2], ("ok", 0))
                with self.assertRaises(FileExistsError):
                    ops.restore_to(backup, restored)                                                 # a restore never overwrites


if __name__ == "__main__":
    unittest.main()
