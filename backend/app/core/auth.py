"""Authentication: password hashes and server-side sessions.

Only a salted hash of each password is stored. A correct password starts a session: a random token goes to
the browser in a cookie, and only its SHA-256 is kept here. Because sessions live in the database they can
be listed, signed out one by one, and ended everywhere. Changing a password ends the other sessions.
"""
import hashlib
import hmac
import secrets
import sqlite3
import time

from app.core.errors import Invalid
from app.core.util import now

COOKIE = "echo_session"
ITERATIONS = 600_000
MIN_LENGTH = 10
SESSION_DAYS = (1, 7, 30)
TOUCH_MINUTES = 1         # how often "last active" is refreshed
TRIES = 5                 # wrong passwords allowed from one address...
WINDOW = 60               # ...in this many seconds

DAMAGED = "The saved password for this account is damaged. Set it again: run Echo.command (Mac) or Echo.bat (Windows) with the argument set-password."


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, ITERATIONS)
    return f"pbkdf2_sha256${ITERATIONS}${salt.hex()}${digest.hex()}"


def check_password(stored: str, password: str) -> bool:
    parts = stored.split("$")
    if len(parts) != 4 or parts[0] != "pbkdf2_sha256":
        raise Invalid(DAMAGED)
    try:
        iterations, salt, expected = int(parts[1]), bytes.fromhex(parts[2]), bytes.fromhex(parts[3])
    except ValueError:
        raise Invalid(DAMAGED)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, iterations)
    return hmac.compare_digest(digest, expected)


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def describe_agent(user_agent: str) -> str:
    """A short, readable name for a browser, such as 'Chrome on Windows'."""
    ua = user_agent or ""
    browser = next((name for mark, name in (("Edg/", "Edge"), ("OPR/", "Opera"), ("Firefox/", "Firefox"), ("Chrome/", "Chrome"), ("Safari/", "Safari")) if mark in ua), "A browser")
    system = next((name for mark, name in (("Windows", "Windows"), ("iPhone", "iPhone"), ("iPad", "iPad"), ("Android", "Android"), ("Macintosh", "Mac"), ("Linux", "Linux")) if mark in ua), "")
    return f"{browser} on {system}" if system else browser


def start_session(con: sqlite3.Connection, login: str, days: int, address: str, user_agent: str) -> tuple[str, str]:
    """Begin a session. Returns the secret token for the cookie and the public id shown in the list of sessions."""
    token, session_id = secrets.token_urlsafe(32), secrets.token_hex(8)
    con.execute("INSERT INTO sessions(id,user_login,token_hash,created_at,last_seen,expires_at,address,agent) VALUES(?,?,?,?,?,?,?,?)",
                (session_id, login, _digest(token), now(), now(), now(days * 24 * 60), address, describe_agent(user_agent)))
    return token, session_id


def user_for_token(con: sqlite3.Connection, token: str | None) -> dict | None:
    """The account a cookie belongs to, or None when it is missing, unknown, expired or signed out."""
    if not token:
        return None
    row = con.execute(
        "SELECT s.id AS session_id, s.expires_at, s.last_seen, s.revoked_at, u.login, u.person_id, u.role, u.suspended_at, p.name "
        "FROM sessions s JOIN users u ON u.login = s.user_login JOIN people p ON p.id = u.person_id WHERE s.token_hash=?",
        (_digest(token),)).fetchone()
    if row is None or row["revoked_at"] or row["expires_at"] <= now() or row["suspended_at"]:
        return None                    # a suspended account is not signed in anywhere, at once: every request, and every open WebSocket on its next check
    if row["last_seen"] <= now(-TOUCH_MINUTES):
        con.execute("UPDATE sessions SET last_seen=? WHERE id=?", (now(), row["session_id"]))
    return {"login": row["login"], "person_id": row["person_id"], "name": row["name"], "role": row["role"], "session_id": row["session_id"]}


def sessions_for(con: sqlite3.Connection, login: str, current_id: str) -> list[dict]:
    rows = con.execute("SELECT id, created_at, last_seen, address, agent FROM sessions WHERE user_login=? AND revoked_at IS NULL AND expires_at > ? "
                       "ORDER BY last_seen DESC", (login, now()))
    return [{**dict(r), "current": r["id"] == current_id} for r in rows]


def revoke(con: sqlite3.Connection, login: str, session_id: str) -> bool:
    return con.execute("UPDATE sessions SET revoked_at=? WHERE id=? AND user_login=? AND revoked_at IS NULL", (now(), session_id, login)).rowcount > 0


def revoke_others(con: sqlite3.Connection, login: str, keep_id: str | None) -> int:
    return con.execute("UPDATE sessions SET revoked_at=? WHERE user_login=? AND id != ? AND revoked_at IS NULL", (now(), login, keep_id or "")).rowcount


# Wrong guesses per address, kept in memory. Enough to make guessing from one device impractical.
_failures: dict[str, list[float]] = {}


def too_many_tries(address: str) -> bool:
    moment = time.monotonic()
    recent = [t for t in _failures.get(address, []) if moment - t < WINDOW]
    _failures[address] = recent
    return len(recent) >= TRIES


def record_failure(address: str) -> None:
    _failures.setdefault(address, []).append(time.monotonic())


def reset_tries() -> None:
    _failures.clear()
