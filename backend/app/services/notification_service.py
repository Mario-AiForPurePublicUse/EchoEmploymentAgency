"""Notifications: one in-app list per person, with the rules that keep it from becoming noise.

- A notification says what happened and where (kind, title, subject). The same event is never delivered twice to the same person: each carries a
  dedupe key, and a repeat is ignored (or, for a busy conversation, folded into the unread one: `coalesce`).
- A person can mute a kind, set the lowest urgency they want, and set quiet hours, for everything or for one product. Muted and too-low-urgency
  notifications are not stored. During quiet hours a notification is held: stored, but not counted or shown as new until the hours end, unless it is urgent.
- Reading one marks it read. Nothing here sends anything outside Echo. Web push or a native notification would be another delivery channel reading the same rows.

Web push is prepared, not sent. A browser can register a push subscription (stored here, one per device, removed when the account is suspended). What a push would carry is decided by
`push_payload`: it leaves this computer for the browser vendor's push service, so it says only that something of a kind is waiting, never what: no title, text, name, number, product or
customer. The page shows the real notification after the person is signed in. Sending needs VAPID keys and an encryption library that are not part of this release (`push_status`).
"""
import base64
import ipaddress
import json
import secrets
import sqlite3
from datetime import datetime, timezone
from urllib.parse import urlsplit

from app.core import policy
from app.core.errors import Invalid
from app.core.util import now
from app.services import org_service


def admins(con: sqlite3.Connection) -> list[str]:
    return [r["person_id"] for r in con.execute("SELECT person_id FROM users WHERE role='admin'")]


def _prefs(con: sqlite3.Connection, pid: str, product_id: str | None) -> dict:
    rows = {r["product_id"]: r for r in con.execute("SELECT * FROM notification_prefs WHERE person_id=?", (pid,))}
    row = rows.get(product_id or "") or rows.get("")
    return {"muted_kinds": json.loads(row["muted_kinds"]) if row else [], "min_urgency": row["min_urgency"] if row else "low",
            "quiet_start": row["quiet_start"] if row else "", "quiet_end": row["quiet_end"] if row else ""}


def _quiet(prefs: dict, at: datetime | None = None) -> bool:
    start, end = prefs["quiet_start"], prefs["quiet_end"]
    if not start or not end:
        return False
    t = (at or datetime.now(timezone.utc)).strftime("%H:%M")
    return start <= t < end if start <= end else (t >= start or t < end)


def notify(con: sqlite3.Connection, people: list[str], kind: str, title: str, body: str = "", *, urgency: str = "normal", subject: tuple[str, str] = ("", ""),
           product_id: str | None = None, dedupe: str | None = None, coalesce: bool = False) -> int:
    """Tell these people. Returns how many notifications were created or refreshed."""
    if kind not in policy.NOTIFICATION_KINDS or urgency not in policy.URGENCY:
        raise Invalid("That is not a notification kind or urgency.")
    key = dedupe or f"{kind}:{subject[0]}:{subject[1]}"
    n = 0
    for pid in dict.fromkeys(people):
        p = _prefs(con, pid, product_id)
        if kind in p["muted_kinds"] or policy.URGENCY[urgency] < policy.URGENCY[p["min_urgency"]]:
            continue
        cur = con.execute("INSERT OR IGNORE INTO notifications(person_id,kind,urgency,title,body,subject_type,subject_id,product_id,dedupe_key,created_at) VALUES(?,?,?,?,?,?,?,?,?,?)",
                          (pid, kind, urgency, title[:200], body[:500], subject[0], str(subject[1]), product_id, key, now()))
        if cur.rowcount:
            n += 1
        elif coalesce:
            n += con.execute("UPDATE notifications SET title=?, body=?, read_at=NULL, created_at=? WHERE person_id=? AND dedupe_key=?", (title[:200], body[:500], now(), pid, key)).rowcount
    return n


def _view(row: sqlite3.Row, prefs: dict) -> dict:
    d = dict(row)
    d["kind_label"] = policy.NOTIFICATION_KINDS.get(d["kind"], d["kind"])
    d["unread"] = d["read_at"] is None
    d["held"] = d["unread"] and d["urgency"] != "high" and _quiet(prefs)
    return d


def list_for(con: sqlite3.Connection, pid: str, unread_only: bool = False, limit: int = 50) -> list[dict]:
    prefs = _prefs(con, pid, None)
    rows = con.execute("SELECT * FROM notifications WHERE person_id=? AND (?=0 OR read_at IS NULL) ORDER BY created_at DESC, id DESC LIMIT ?", (pid, 1 if unread_only else 0, limit))
    items = [_view(r, _prefs(con, pid, r["product_id"]) if r["product_id"] else prefs) for r in rows]
    return items


def unread_count(con: sqlite3.Connection, pid: str) -> int:
    return sum(1 for n in list_for(con, pid, unread_only=True, limit=200) if not n["held"])


def mark_read(con: sqlite3.Connection, pid: str, ids: list[int] | None = None) -> int:
    if ids is None:
        return con.execute("UPDATE notifications SET read_at=? WHERE person_id=? AND read_at IS NULL", (now(), pid)).rowcount
    return sum(con.execute("UPDATE notifications SET read_at=? WHERE person_id=? AND id=? AND read_at IS NULL", (now(), pid, i)).rowcount for i in ids)


def get_prefs(con: sqlite3.Connection, pid: str, product_id: str | None = None) -> dict:
    return _prefs(con, pid, product_id)


def set_prefs(con: sqlite3.Connection, pid: str, product_id: str | None, *, muted_kinds=None, min_urgency=None, quiet_start=None, quiet_end=None) -> dict:
    cur = _prefs(con, pid, product_id)
    muted = cur["muted_kinds"] if muted_kinds is None else list(muted_kinds)
    low = cur["min_urgency"] if min_urgency is None else min_urgency
    qs, qe = cur["quiet_start"] if quiet_start is None else quiet_start, cur["quiet_end"] if quiet_end is None else quiet_end
    if any(k not in policy.NOTIFICATION_KINDS for k in muted) or low not in policy.URGENCY:
        raise Invalid("Choose listed notification kinds and a listed urgency.")
    for t in (qs, qe):
        if t and not (len(t) == 5 and t[2] == ":" and t[:2].isdigit() and t[3:].isdigit() and int(t[:2]) < 24 and int(t[3:]) < 60):
            raise Invalid("Quiet hours are times like 22:00 (UTC).")
    if bool(qs) != bool(qe):
        raise Invalid("Set both the start and the end of quiet hours, or neither.")
    con.execute("""INSERT INTO notification_prefs(person_id,product_id,muted_kinds,min_urgency,quiet_start,quiet_end) VALUES(?,?,?,?,?,?)
                   ON CONFLICT(person_id,product_id) DO UPDATE SET muted_kinds=excluded.muted_kinds, min_urgency=excluded.min_urgency, quiet_start=excluded.quiet_start, quiet_end=excluded.quiet_end""",
                (pid, product_id or "", json.dumps(muted), low, qs, qe))
    return _prefs(con, pid, product_id)


def sweep_deadlines(con: sqlite3.Connection, hours: int = 24) -> int:
    """Tasks due within the next day that are not finished: tell their owner once per task per day."""
    n = 0
    for t in con.execute("SELECT id, title, owner_id, due_at, product_id FROM tasks WHERE due_at IS NOT NULL AND due_at<=? AND status NOT IN ('completed','cancelled') AND owner_id IS NOT NULL", (now(hours * 60),)):
        who = [t["owner_id"]] if org_service.get_person(con, t["owner_id"])["kind"] == "human" else admins(con)
        n += notify(con, who, "deadline", f"Due soon: {t['title']}", f"Due {t['due_at']}.", urgency="high" if t["due_at"] < now() else "normal",
                    subject=("task", t["id"]), product_id=t["product_id"], dedupe=f"deadline:{t['id']}:{now()[:10]}")
    return n


# --- web push, prepared -----------------------------------------------------------------------------------------------

def push_payload(n: dict) -> dict:
    """What would be sent to a device's push service for this notification: only that something of this kind is waiting. Nothing from the notification itself is in it."""
    return {"title": "Echo", "body": f"{policy.NOTIFICATION_KINDS.get(n['kind'], 'Something new')}: open Echo to read it.", "tag": f"echo-{n['kind']}", "url": "./#notifications"}


def _b64(value: str, size: int, what: str) -> None:
    try:
        raw = base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))
    except (ValueError, TypeError) as err:
        raise Invalid(f"The {what} is not valid.") from err
    if len(raw) != size:
        raise Invalid(f"The {what} is the wrong length.")


def subscribe(con: sqlite3.Connection, pid: str, endpoint: str, p256dh: str, auth: str, agent: str = "") -> dict:
    """Register this device's push subscription for this person. The address must be an https web address of a push service; the keys must be the right size."""
    u = urlsplit(endpoint or "")
    host = (u.hostname or "").lower()
    try:
        ipaddress.ip_address(host)
        literal = True
    except ValueError:
        literal = False
    if u.scheme != "https" or not host or u.username or u.password or len(endpoint) > 500 or literal or host == "localhost" or host.endswith((".local", ".localhost", ".internal", ".lan")) or "." not in host:
        raise Invalid("A push address is the https address of a browser's push service, by name.")
    _b64(p256dh, 65, "public key")
    _b64(auth, 16, "authentication secret")
    sid = secrets.token_hex(8)
    con.execute("""INSERT INTO push_subscriptions(id,person_id,endpoint,p256dh,auth,user_agent,created_at) VALUES(?,?,?,?,?,?,?)
                   ON CONFLICT(endpoint) DO UPDATE SET person_id=excluded.person_id, p256dh=excluded.p256dh, auth=excluded.auth, user_agent=excluded.user_agent""", (sid, pid, endpoint, p256dh, auth, agent[:200], now()))
    return {"subscribed": True}


def unsubscribe(con: sqlite3.Connection, pid: str, endpoint: str) -> int:
    return con.execute("DELETE FROM push_subscriptions WHERE person_id=? AND endpoint=?", (pid, endpoint)).rowcount     # only one's own


def push_status(con: sqlite3.Connection, pid: str) -> dict:
    return {"subscriptions": con.execute("SELECT COUNT(*) FROM push_subscriptions WHERE person_id=?", (pid,)).fetchone()[0], "sending": False,
            "blocked_by": "Sending needs a VAPID key pair and a push-encryption library, which this release does not include. Subscriptions are stored for when it does.",
            "payload_example": push_payload({"kind": "ticket"})}
