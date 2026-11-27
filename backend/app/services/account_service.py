"""Accounts: who can sign in, their passwords, and their preferences. An account is separate from a person's rank."""
import sqlite3

from app.core import auth, policy
from app.core.errors import Invalid, NotFound
from app.services import activity_service


def normalise(login: str) -> str:
    return login.strip().lower()


def find(con: sqlite3.Connection, login: str) -> sqlite3.Row | None:
    return con.execute(
        "SELECT u.login, u.person_id, u.role, u.password_hash, u.session_days, u.enter_sends, p.name "
        "FROM users u JOIN people p ON p.id = u.person_id WHERE u.login=?", (normalise(login),)).fetchone()


def payload(con: sqlite3.Connection, user: dict) -> dict:
    """What the screens may know about the signed-in person: who they are, what the account may do, and their preferences."""
    row = find(con, user["login"])
    return {"login": row["login"], "person_id": row["person_id"], "name": row["name"], "role": row["role"],
            "role_label": policy.ROLE_LABEL[row["role"]], "can": list(policy.CAPABILITIES.get(row["role"], ())),
            "preferences": {"session_days": row["session_days"], "enter_sends": bool(row["enter_sends"])}}


def accounts(con: sqlite3.Connection) -> list[dict]:
    rows = con.execute("SELECT u.login, u.role, u.password_hash, p.name FROM users u JOIN people p ON p.id = u.person_id ORDER BY u.login")
    return [{"login": r["login"], "name": r["name"], "role": policy.ROLE_LABEL[r["role"]], "has_password": bool(r["password_hash"])} for r in rows]


def _check_new_password(password: str) -> None:
    if len(password) < auth.MIN_LENGTH:
        raise Invalid(f"Use at least {auth.MIN_LENGTH} characters.")


def set_password(con: sqlite3.Connection, login: str, password: str) -> dict:
    """Set a password from the command line. Signs the account out everywhere."""
    _check_new_password(password)
    row = find(con, login)
    if row is None:
        names = ", ".join(a["login"] for a in accounts(con))
        raise NotFound(f"There is no account called {login.strip()}. The accounts are: {names}.")
    con.execute("UPDATE users SET password_hash=? WHERE login=?", (auth.hash_password(password), row["login"]))
    auth.revoke_others(con, row["login"], None)
    activity_service.record(con, row["person_id"], "password_set", "account", row["login"], f"A new password was set for {row['name']}.")
    return {"login": row["login"], "name": row["name"]}


def change_password(con: sqlite3.Connection, user: dict, current: str, new: str) -> None:
    """Change your own password. Every other session is signed out."""
    row = find(con, user["login"])
    if not auth.check_password(row["password_hash"], current):
        raise Invalid("The current password is not right.")
    _check_new_password(new)
    if new == current:
        raise Invalid("Choose a password that is different from the current one.")
    con.execute("UPDATE users SET password_hash=? WHERE login=?", (auth.hash_password(new), row["login"]))
    ended = auth.revoke_others(con, row["login"], user["session_id"])
    activity_service.record(con, row["person_id"], "password_changed", "account", row["login"],
                            f"{row['name']} changed their password." + (f" {ended} other session{'s' if ended != 1 else ''} signed out." if ended else ""))


def set_preferences(con: sqlite3.Connection, user: dict, session_days: int | None, enter_sends: bool | None) -> dict:
    if session_days is not None:
        if session_days not in auth.SESSION_DAYS:
            raise Invalid("Choose 1, 7 or 30 days.")
        con.execute("UPDATE users SET session_days=? WHERE login=?", (session_days, user["login"]))
    if enter_sends is not None:
        con.execute("UPDATE users SET enter_sends=? WHERE login=?", (1 if enter_sends else 0, user["login"]))
    return payload(con, user)


def anyone_can_sign_in(con: sqlite3.Connection) -> bool:
    return con.execute("SELECT 1 FROM users WHERE password_hash != '' LIMIT 1").fetchone() is not None
