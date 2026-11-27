"""Look after accounts from the command line. Run from the backend folder:

    python -m app.cli accounts              list the accounts and whether each has a password
    python -m app.cli set-password <login>   set a password, read from standard input as UTF-8
    python -m app.cli has-passwords          exit status 0 when someone can sign in, 1 when nobody can

The launcher in scripts/ (echo.py) asks for the password and calls this, on macOS and on Windows.
"""
import sys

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
        if command == "has-passwords":
            return 0 if account_service.anyone_can_sign_in(con) else 1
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
