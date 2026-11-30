"""Look after accounts from the command line. Run from the backend folder:

    python -m app.cli accounts              list the accounts and whether each has a password
    python -m app.cli set-password <login>   set a password, read from standard input as UTF-8
    python -m app.cli has-passwords          exit status 0 when someone can sign in, 3 when nobody can (1 is left for a crash)
    python -m app.cli backup                 copy the live database to a new checked backup file
    python -m app.cli health                 run the health checks; exit status 1 if one has failed
    python -m app.cli check-backup [file]    restore a backup (the newest if none is named) into a temporary file and compare it with the live database
    python -m app.cli restore <file> <new>   write a verified backup to a new file. It never overwrites an existing one.

The launcher in scripts/ (echo.py), started by Echo.command or Echo.bat, asks for the password and calls this, on macOS and on Windows.
"""
import sys
from pathlib import Path

from app import ops
from app.core import config, meta
from app.core.util import now
from app.core.errors import Invalid, NotFound
from app.db.session import connect, init_db
from app.services import account_service


def main(argv: list[str]) -> int:
    init_db()
    command = argv[0] if argv else ""
    with connect() as con:
        if command == "accounts":
            for a in account_service.accounts(con):
                print(f"{a['login']}  ({a['name']}, {a['role']})  password: {'set' if a['has_password'] else 'not set yet'}")
            return 0
        if command == "backup":
            con.commit()
            result = ops.backup()
            meta.put(con, "backup.last", now())
            print(f"Backup saved: {result['path']} ({result['rows']} rows in {result['tables']} tables, checked).")
            return 0
        if command == "health":
            report = ops.health(con)
            for c in report["checks"]:
                print(f"{'OK  ' if c['ok'] else ('FAIL' if c['severity'] == 'fail' else 'WARN')}  {c['name']}: {c['detail']}")
            return 0 if report["ok"] else 1
        if command == "check-backup":
            path = Path(argv[1]) if len(argv) > 1 else next((config.backup_dir() / b["name"] for b in ops.list_backups()), None)
            if path is None:
                print("There are no backups yet. Run: backup", file=sys.stderr)
                return 2
            result = ops.restore_check(path)
            print(f"{path.name}: {'restored and checked' if result['ok'] else 'FAILED: ' + result['problem']}")
            for d in result.get("differences", []):
                print(f"  {d['table']}: {d['backup']} rows in the backup, {d['live']} in the live database")
            return 0 if result["ok"] else 1
        if command == "restore" and len(argv) == 3:
            try:
                result = ops.restore_to(Path(argv[1]), Path(argv[2]))
            except (FileExistsError, RuntimeError) as err:
                print(str(err), file=sys.stderr)
                return 2
            print(f"Restored {result['rows']} rows to {result['path']}. Put it where ECHO_DB points when Echo is stopped.")
            return 0
        if command == "has-passwords":
            return 0 if account_service.anyone_can_sign_in(con) else 3
        if command == "set-password" and len(argv) == 2:
            try:
                who = account_service.set_password(con, argv[1], sys.stdin.buffer.read().decode("utf-8").rstrip("\r\n"))
            except (Invalid, NotFound) as err:
                print(str(err), file=sys.stderr)
                return 2
            print(f"Password saved for {who['login']}.")
            return 0
    print(__doc__, file=sys.stderr)
    return 64


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
