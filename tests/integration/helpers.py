"""Shared set-up for the integration tests: one scratch database for the whole run, and a way to make a throwaway one."""
import contextlib
import os
import sys
import tempfile
from pathlib import Path
from unittest import mock

_tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
os.environ.setdefault("ECHO_DB", str(Path(_tmp.name) / "shared.sqlite3"))       # must be set before the app is imported
os.environ.setdefault("ECHO_BACKUP_DIR", str(Path(_tmp.name) / "backups"))     # a test must never write a backup into the real data folder
os.environ.setdefault("ECHO_WORKER", "0")            # the background worker is exercised directly, never on a timer
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))

from fastapi.testclient import TestClient   # noqa: E402

from app.core import config   # noqa: E402
from app.db import session   # noqa: E402
from app.db.session import connect   # noqa: E402
from app.main import app   # noqa: E402
from app.services import account_service   # noqa: E402

PASSWORD = "krish test password"


def start_app() -> TestClient:
    """Start the app on the shared scratch database and give Krish a password."""
    client = TestClient(app)
    client.__enter__()
    with connect() as con:
        account_service.set_password(con, "krish", PASSWORD)
    return client


def sign_in(login: str = "krish", password: str = PASSWORD, **headers) -> TestClient:
    client = TestClient(app, headers=headers)
    reply = client.post("/api/login", json={"login": login, "password": password})
    assert reply.status_code == 200, reply.text
    return client


@contextlib.contextmanager
def fresh_database(sample: bool = True):
    """A brand-new database in a temporary folder, for tests that must not disturb the shared one."""
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder, \
         mock.patch.object(config, "DB_PATH", Path(folder) / "fresh.sqlite3"), \
         mock.patch.dict(os.environ, {"ECHO_SAMPLE": "1" if sample else "0"}):
        session.init_db()
        yield
