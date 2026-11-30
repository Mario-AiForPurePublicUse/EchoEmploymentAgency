"""Keeping Echo running: backups, restoring them, and saying truthfully whether it is healthy. The same code on macOS and Windows.

- A backup is a consistent copy of the live database made with SQLite's own backup call (safe while Echo is running), checked straight away, kept in
  data/backups (or ECHO_BACKUP_DIR), and the oldest are removed past ECHO_BACKUP_KEEP.
- A backup is only trusted once it has been restored: restore_check opens it, checks its integrity and compares every table's row count with the
  live database, which tells a good backup from one that merely exists.
- health() runs independent checks and reports each one with its own detail. A check that cannot run is reported as failed, with the reason, not skipped.
- The database must live on a local disk. It is not safe in a synchronized folder (OneDrive, iCloud, Dropbox, Google Drive) or on a network share:
  location_warnings() says so for the configured path.
"""
import shutil
import sqlite3
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from app.core import config, meta, policy
from app.core.util import now, seconds_since

SYNC_HINTS = ("onedrive", "icloud", "mobile documents", "dropbox", "google drive", "googledrive", "synologydrive", "box sync", "sharepoint")
STAMP = "%Y%m%d-%H%M%S-%f"       # names sort in time order, even for two backups in the same second


def location_warnings(path: Path | None = None) -> list[str]:
    p = str(path or config.DB_PATH)
    low = p.lower()
    out = [f"The database is inside a synchronized folder ({hint}). A sync client can copy or lock the file while Echo writes to it and corrupt it. Move it with ECHO_DB." for hint in SYNC_HINTS if hint in low][:1]
    if p.startswith("\\\\") or p.startswith("//") or low.startswith("/net/") or low.startswith("/mnt/") and "nas" in low:
        out.append("The database looks like it is on a network share. SQLite does not lock reliably over a network file system. Use a local disk.")
    return out


def _connect(path: Path, readonly: bool = False) -> sqlite3.Connection:
    # A read-only open needs a proper file URI: "file:///C:/Users/..." on Windows, with spaces and non-ASCII characters percent-encoded.
    con = sqlite3.connect(f"{Path(path).resolve().as_uri()}?mode=ro", uri=True, timeout=10) if readonly else sqlite3.connect(path, timeout=10)
    con.row_factory = sqlite3.Row
    return con


def _counts(con: sqlite3.Connection) -> dict:
    tables = [r["name"] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name")]
    return {t: con.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0] for t in tables}


def backup(dest_dir: Path | None = None) -> dict:
    """Copy the live database into a new file, check the copy, and prune old ones."""
    folder = dest_dir or config.backup_dir()
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / f"echo-{datetime.now(timezone.utc).strftime(STAMP)}.sqlite3"
    n = 1
    while target.exists():
        target = folder / f"echo-{datetime.now(timezone.utc).strftime(STAMP)}-{n}.sqlite3"
        n += 1
    source = _connect(config.DB_PATH)
    try:
        out = sqlite3.connect(target)
        try:
            source.backup(out)
            out.execute("PRAGMA journal_mode = DELETE")          # one self-contained file, with no -wal or -shm beside it
        finally:
            out.close()
    finally:
        source.close()
    result = verify(target)
    if not result["ok"]:
        target.unlink(missing_ok=True)
        raise RuntimeError(f"The backup was made but failed its check, so it was removed: {result['problem']}")
    for old in sorted(folder.glob("echo-*.sqlite3"))[:-config.backup_keep()]:
        old.unlink(missing_ok=True)
    return {"path": str(target), "bytes": target.stat().st_size, "tables": len(result["counts"]), "rows": sum(result["counts"].values())}


def verify(path: Path) -> dict:
    """Open a backup read-only, check its integrity and schema version, and count its rows."""
    try:
        con = _connect(Path(path), readonly=True)
    except sqlite3.Error as err:
        return {"ok": False, "problem": f"could not be opened: {err}", "counts": {}}
    try:
        check = con.execute("PRAGMA integrity_check").fetchone()[0]
        version = con.execute("PRAGMA user_version").fetchone()[0]
        if check != "ok":
            return {"ok": False, "problem": f"integrity check said: {check}", "counts": {}}
        if version != config.SCHEMA_VERSION:
            return {"ok": False, "problem": f"schema version {version}, this Echo needs {config.SCHEMA_VERSION}", "counts": {}}
        return {"ok": True, "problem": "", "counts": _counts(con), "version": version}
    except sqlite3.Error as err:
        return {"ok": False, "problem": f"could not be read: {err}", "counts": {}}
    finally:
        con.close()


def restore_check(path: Path) -> dict:
    """Restore a backup into a temporary file and compare it with the live database table by table. Nothing live is touched."""
    first = verify(path)
    if not first["ok"]:
        return {"ok": False, "problem": first["problem"], "differences": []}
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        copy = Path(tmp) / "restored.sqlite3"
        src = _connect(Path(path), readonly=True)
        dst = sqlite3.connect(copy)
        try:
            src.backup(dst)
            dst.execute("PRAGMA journal_mode = DELETE")
        finally:
            src.close()
            dst.close()
        restored = verify(copy)
    if not restored["ok"]:
        return {"ok": False, "problem": f"the restored copy failed its check: {restored['problem']}", "differences": []}
    live = _connect(config.DB_PATH, readonly=True)
    try:
        now_counts = _counts(live)
    finally:
        live.close()
    diffs = [{"table": t, "backup": restored["counts"].get(t), "live": now_counts.get(t)} for t in sorted(set(now_counts) | set(restored["counts"])) if restored["counts"].get(t) != now_counts.get(t)]
    return {"ok": True, "problem": "", "differences": diffs, "tables": len(restored["counts"]), "rows": sum(restored["counts"].values())}


def restore_to(path: Path, target: Path) -> dict:
    """Write a verified backup to a new file. It will not overwrite an existing file: move the old one away yourself, then point ECHO_DB at the result or put it in place."""
    if Path(target).exists():
        raise FileExistsError(f"{target} already exists. Restoring never overwrites a database.")
    first = verify(path)
    if not first["ok"]:
        raise RuntimeError(f"That backup cannot be restored: {first['problem']}")
    src = _connect(Path(path), readonly=True)
    dst = sqlite3.connect(target)
    try:
        src.backup(dst)
        dst.execute("PRAGMA journal_mode = WAL")                 # the live database runs in WAL mode; a restored one starts the same way
    finally:
        src.close()
        dst.close()
    return {"path": str(target), "rows": sum(first["counts"].values())}


def list_backups() -> list[dict]:
    folder = config.backup_dir()
    return [{"name": p.name, "bytes": p.stat().st_size, "at": datetime.fromtimestamp(p.stat().st_mtime, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")} for p in sorted(folder.glob("echo-*.sqlite3"), reverse=True)] if folder.exists() else []


def backup_due(con: sqlite3.Connection) -> bool:
    hours = config.backup_hours()
    last = meta.get(con, "backup.last")
    return bool(hours) and (not last or seconds_since(last) >= hours * 3600)


# --- health ------------------------------------------------------------------------------------------------------

def _check(name: str, ok: bool, detail: str, severity: str = "fail") -> dict:
    return {"name": name, "ok": ok, "detail": detail, "severity": "ok" if ok else severity}


def health(con: sqlite3.Connection, mail_status: dict | None = None) -> dict:
    checks = []
    try:
        quick = con.execute("PRAGMA quick_check").fetchone()[0]
        checks.append(_check("Database", quick == "ok", "Readable and consistent." if quick == "ok" else f"quick_check said: {quick}"))
        v = con.execute("PRAGMA user_version").fetchone()[0]
        checks.append(_check("Schema version", v == config.SCHEMA_VERSION, f"Database version {v}; this Echo needs {config.SCHEMA_VERSION}."))
    except sqlite3.Error as err:
        checks.append(_check("Database", False, f"Could not be read: {err}"))
    warns = location_warnings()
    checks.append(_check("Database location", not warns, warns[0] if warns else "On a local path.", "warn"))
    free = shutil.disk_usage(config.DB_PATH.parent if config.DB_PATH.parent.exists() else config.ROOT).free
    checks.append(_check("Disk space", free > 1_000_000_000, f"{free // 1_000_000} MB free where the database lives." + ("" if free > 1_000_000_000 else " Less than 1 GB."), "warn"))
    last, error = meta.get(con, "worker.last_run"), meta.get(con, "worker.last_error")
    if config.worker_enabled():
        stale = bool(last) and seconds_since(last) > 3 * config.worker_seconds() + 30
        checks.append(_check("Background worker", not stale and bool(last), "Has not run yet." if not last else (f"Last ran {int(seconds_since(last))} s ago, longer than expected." if stale else f"Last ran {int(seconds_since(last))} s ago."),
                             "warn" if not last else "fail"))
    else:
        checks.append(_check("Background worker", True, "Switched off (ECHO_WORKER=0).", "warn"))
    checks.append(_check("Last worker cycle", not error, error or "No problem recorded.", "warn"))
    stuck = con.execute("SELECT COUNT(*) FROM jobs WHERE state='running' AND lease_expires_at<?", (now(),)).fetchone()[0]
    uncertain = con.execute("SELECT COUNT(*) FROM jobs WHERE state='uncertain'").fetchone()[0]
    checks.append(_check("Jobs", not stuck and not uncertain, f"{stuck} running with an expired lease, {uncertain} waiting for a person to reconcile.", "warn"))
    stopped = con.execute("SELECT value FROM meta WHERE key='execution.stopped'").fetchone()
    checks.append(_check("Emergency stop", not (stopped and stopped["value"] == "1"), "Execution is stopped." if stopped and stopped["value"] == "1" else "Not engaged.", "warn"))
    lastb = meta.get(con, "backup.last")
    if config.backup_hours():
        late = not lastb or seconds_since(lastb) > 2 * config.backup_hours() * 3600
        checks.append(_check("Backup", not late, "No backup has been made yet." if not lastb else f"Last backup {int(seconds_since(lastb) // 3600)} h ago.", "warn"))
    else:
        checks.append(_check("Backup", True, "Scheduled backups are off (ECHO_BACKUP_HOURS=0).", "warn"))
    crash = config.DB_PATH.parent / "crash-loop.json"
    checks.append(_check("Server restarts", not crash.exists(), "No crash loop recorded." if not crash.exists() else
                         f"Echo stopped itself after repeated crashes ({crash.read_text(encoding='utf-8')[:200]}). Fix what its log says, then run Echo.command start --reset-crash-loop."))
    import importlib.util
    sockets = any(importlib.util.find_spec(m) for m in ("websockets", "wsproto"))
    checks.append(_check("Call audio", sockets, "The WebSocket package is installed, so people in a call can set up audio between them." if sockets else
                         "The websockets package is not installed, so people in a call cannot connect their audio. Run Echo.command setup (Windows: Echo.bat setup).", "warn"))
    if mail_status is not None:
        checks.append(_check("Support mailbox", mail_status.get("connected", False), "Connected." if mail_status.get("connected") else f"Not connected: {mail_status.get('problem', '')}", "warn"))
    failed = [c for c in checks if c["severity"] == "fail"]
    return {"ok": not failed, "checks": checks, "failed": [c["name"] for c in failed], "at": now()}


def alert(con: sqlite3.Connection, report: dict) -> int:
    """Tell the administrators about a failed or worrying check. Once per check per day, so a problem that lasts does not repeat."""
    from app.services import notification_service
    n = 0
    for c in report["checks"]:
        if c["ok"]:
            continue
        n += notification_service.notify(con, notification_service.admins(con), "infrastructure", f"{c['name']}: {c['detail'][:120]}", subject=("health", c["name"]),
                                         urgency="high" if c["severity"] == "fail" else "normal", dedupe=f"health:{c['name']}:{now()[:10]}")
    return n
