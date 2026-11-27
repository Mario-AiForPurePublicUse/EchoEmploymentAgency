"""Linked external assistants: who they are, how they register, what they may do, and whether they are connected.

AiNanban is an external personal AI secretary. It has a profile in the organization (listed under External Agents),
an identifier, an owner in Echo, a set of scopes, and a connection. It is not one of Echo's own agents.

Registration: an administrator makes a one-time code. The assistant exchanges it for an access token (1 hour) and a
refresh token (30 days). Tokens are random, stored only as hashes, scoped, and revocable. A refresh token is used once
and replaced; presenting an old one again revokes the whole family. Tailscale only decides who can reach the server:
every call is authenticated here as well.
"""
import hashlib
import json
import secrets
import sqlite3
from datetime import datetime, timedelta, timezone

from app.core import auth, policy
from app.core.errors import ExtError, Invalid, NotFound
from app.core.util import now, seconds_since
from app.services import audit_service, org_service

LINK_MINUTES = 15
ACCESS_MINUTES = 60
REFRESH_DAYS = 30
ONLINE_SECONDS = 90
IDLE_SECONDS = 15 * 60
CODE_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"        # no 0, O, 1, I or L, so a code read aloud or typed by hand is not misread


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def _later(minutes: float = 0, days: float = 0) -> str:
    return (datetime.now(timezone.utc) + timedelta(minutes=minutes, days=days)).strftime("%Y-%m-%dT%H:%M:%SZ")


def ensure_ainanban(con: sqlite3.Connection) -> None:
    """AiNanban's profile, assistant record and thread. Safe to run on every start: it only adds what is missing."""
    con.execute("""INSERT OR IGNORE INTO people(id,name,kind,job_title,rank,status,reports_to,responsibilities,permissions,summary,color,origin)
                   VALUES('ainanban','AiNanban','agent','Personal AI Secretary','Agent','offline',NULL,?,?,?,?,'external')""",
                (json.dumps(["Acts as a personal secretary for its own user, on their device.", "Sends Echo its support requests and feature feedback."]), json.dumps(list(policy.ASSISTANT_SCOPES.values())),
                 "A native iPhone personal AI secretary, linked from outside. It keeps its user's knowledge, preferences, contacts and calendar itself; Echo receives only what it chooses to send.",
                 "#C25B2E"))
    con.execute("INSERT OR IGNORE INTO assistants(id,person_id,owner_id,scopes) VALUES('ainanban','ainanban','krish',?)", (json.dumps(list(policy.ASSISTANT_SCOPES)),))


def _raw(con: sqlite3.Connection, aid: str) -> sqlite3.Row:
    row = con.execute("SELECT * FROM assistants WHERE id=?", (aid,)).fetchone()
    if row is None:
        raise NotFound(f"There is no linked assistant called {aid}.")
    return row


def connection_state(row: sqlite3.Row) -> str:
    """unlinked | revoked | suspended, or how recently a linked assistant was heard from: online | idle | offline."""
    if row["status"] != "linked":
        return row["status"]
    if not row["last_seen_at"]:
        return "offline"
    age = seconds_since(row["last_seen_at"])
    return "online" if age <= ONLINE_SECONDS else "idle" if age <= IDLE_SECONDS else "offline"


def view(con: sqlite3.Connection, row: sqlite3.Row) -> dict:
    aid = row["id"]
    count = lambda sql: con.execute(sql, (aid,)).fetchone()[0]
    return {"id": aid, "person": org_service.get_person(con, row["person_id"]), "owner": row["owner_id"], "account_ref": row["account_ref"], "status": row["status"],
            "connection": connection_state(row), "scopes": json.loads(row["scopes"]), "protocol_version": row["protocol_version"],
            "app_version": row["app_version"], "device": row["device"], "registered_at": row["registered_at"], "last_seen_at": row["last_seen_at"],
            "open_tickets": count("SELECT COUNT(*) FROM tickets WHERE assistant_id=? AND status NOT IN ('resolved','closed')")}


def list_assistants(con: sqlite3.Connection) -> list[dict]:
    return [view(con, r) for r in con.execute("SELECT * FROM assistants ORDER BY id")]


def get(con: sqlite3.Connection, aid: str) -> dict:
    return view(con, _raw(con, aid))


def _scopes(wanted) -> list[str]:
    wanted = list(dict.fromkeys(wanted))
    bad = [s for s in wanted if s not in policy.ASSISTANT_SCOPES]
    if bad:
        raise Invalid(f"These are not scopes an assistant can have: {', '.join(bad)}. The scopes are: {', '.join(policy.ASSISTANT_SCOPES)}.")
    return wanted


# --- linking ------------------------------------------------------------------------------------------

def create_link_code(con: sqlite3.Connection, aid: str, scopes, by: str) -> dict:
    """A one-time code for the assistant to register with. It is shown once and only its hash is kept."""
    row = _raw(con, aid)
    granted = _scopes(scopes if scopes is not None else json.loads(row["scopes"]))
    con.execute("UPDATE link_codes SET used_at=? WHERE assistant_id=? AND used_at IS NULL", (now(), aid))          # a new code replaces any unused one
    code = "ECHO-" + "-".join("".join(secrets.choice(CODE_ALPHABET) for _ in range(4)) for _ in range(3))
    expires = _later(minutes=LINK_MINUTES)
    con.execute("INSERT INTO link_codes(code_hash,assistant_id,scopes,created_by,created_at,expires_at) VALUES(?,?,?,?,?,?)", (_digest(code), aid, json.dumps(granted), by, now(), expires))
    audit_service.record(con, aid, by, "connection", f"{org_service.get_person(con, by)['name']} made a one-time link code for {row['id']}.", permission="assistants",
                         explanation=f"The code works once and expires in {LINK_MINUTES} minutes.")
    return {"code": code, "expires_at": expires, "scopes": granted}


def _tokens(con: sqlite3.Connection, aid: str, scopes: list[str], family: str) -> dict:
    access, refresh = "eat_" + secrets.token_urlsafe(32), "ert_" + secrets.token_urlsafe(32)
    for kind, token, expires in (("access", access, _later(minutes=ACCESS_MINUTES)), ("refresh", refresh, _later(days=REFRESH_DAYS))):
        con.execute("INSERT INTO assistant_tokens(id,assistant_id,kind,token_hash,scopes,family,created_at,expires_at) VALUES(?,?,?,?,?,?,?,?)",
                    (secrets.token_hex(8), aid, kind, _digest(token), json.dumps(scopes), family, now(), expires))
    return {"access_token": access, "refresh_token": refresh, "token_type": "Bearer", "expires_in": ACCESS_MINUTES * 60, "refresh_expires_in": REFRESH_DAYS * 86400, "scopes": scopes}


def register(con: sqlite3.Connection, code: str, address: str, *, account_ref: str, device: str, app_version: str, protocol_version: str) -> dict:
    """Exchange a one-time code for credentials."""
    if auth.too_many_tries("ext:" + address):
        raise ExtError("rate_limited", "Too many wrong codes from this address. Wait a minute and try again.", 429)
    row = con.execute("SELECT * FROM link_codes WHERE code_hash=?", (_digest((code or "").strip().upper()),)).fetchone()
    if row is None:
        auth.record_failure("ext:" + address)
        raise ExtError("registration_code_invalid", "That code is not right. Ask the Echo administrator for a new one.", 401)
    if row["used_at"]:
        raise ExtError("registration_code_used", "That code has already been used, or was replaced. Ask the Echo administrator for a new one.", 401)
    if seconds_since(row["created_at"]) > LINK_MINUTES * 60:
        raise ExtError("registration_code_expired", f"That code expired. Codes last {LINK_MINUTES} minutes. Ask the Echo administrator for a new one.", 401)
    if not str(protocol_version).startswith("1."):
        raise ExtError("protocol_unsupported", f"This Echo speaks protocol {policy.PROTOCOL_VERSION}. Version {protocol_version} is not supported.", 426)
    aid = row["assistant_id"]
    con.execute("UPDATE link_codes SET used_at=? WHERE code_hash=?", (now(), row["code_hash"]))
    con.execute("UPDATE assistant_tokens SET revoked_at=? WHERE assistant_id=? AND revoked_at IS NULL", (now(), aid))        # registering again replaces every earlier credential
    scopes = json.loads(row["scopes"])
    con.execute("""UPDATE assistants SET status='linked', scopes=?, account_ref=?, device=?, app_version=?, protocol_version=?, registered_at=?, last_seen_at=? WHERE id=?""",
                (json.dumps(scopes), account_ref, device, app_version, protocol_version, now(), now(), aid))
    con.execute("UPDATE people SET status='active' WHERE id=(SELECT person_id FROM assistants WHERE id=?)", (aid,))
    audit_service.record(con, aid, aid, "connection", f"{aid} linked from {device or 'a device'} (app {app_version or 'unknown'}, protocol {protocol_version}).",
                         permission="registration", explanation="A valid one-time code was presented.", detail={"scopes": scopes})
    return {"assistant_id": aid, "protocol_version": policy.PROTOCOL_VERSION, **_tokens(con, aid, scopes, secrets.token_hex(6))}


def refresh(con: sqlite3.Connection, token: str) -> dict:
    """Swap a refresh token for a new pair. A refresh token works once; presenting a used one revokes everything it came from."""
    row = con.execute("SELECT * FROM assistant_tokens WHERE token_hash=? AND kind='refresh'", (_digest(token or ""),)).fetchone()
    if row is None:
        raise ExtError("token_invalid", "That refresh token is not recognised. Register again with a new code.", 401)
    if row["revoked_at"] and _raw(con, row["assistant_id"])["status"] == "revoked":
        raise ExtError("token_revoked", "The Echo administrator revoked this assistant's access. Register again with a new code.", 401)
    if row["revoked_at"]:
        con.execute("UPDATE assistant_tokens SET revoked_at=? WHERE family=? AND revoked_at IS NULL", (now(), row["family"]))
        audit_service.record(con, row["assistant_id"], "system", "error", "A refresh token that was already used was presented again, so every credential from that registration was revoked.",
                             permission="refresh", explanation="Reuse of a refresh token means it may have been copied.")
        con.commit()                 # the revocation must stand even though this call ends in an error
        raise ExtError("token_revoked", "That refresh token was already used or revoked. All its credentials were revoked. Register again with a new code.", 401)
    if seconds_since(row["created_at"]) > REFRESH_DAYS * 86400:
        raise ExtError("token_expired", "That refresh token expired. Register again with a new code.", 401)
    assistant = _raw(con, row["assistant_id"])
    if assistant["status"] != "linked":
        raise ExtError("assistant_" + assistant["status"], f"This assistant is {assistant['status']}.", 403)
    if not con.execute("UPDATE assistant_tokens SET revoked_at=? WHERE id=? AND revoked_at IS NULL", (now(), row["id"])).rowcount:
        con.execute("UPDATE assistant_tokens SET revoked_at=? WHERE family=? AND revoked_at IS NULL", (now(), row["family"]))        # a second refresh with the same token at the same moment is reuse
        audit_service.record(con, row["assistant_id"], "system", "error", "The same refresh token was presented twice at once, so every credential from that registration was revoked.",
                             permission="refresh", explanation="Reuse of a refresh token means it may have been copied.")
        con.commit()
        raise ExtError("token_revoked", "That refresh token was already used or revoked. All its credentials were revoked. Register again with a new code.", 401)
    con.execute("UPDATE assistant_tokens SET revoked_at=? WHERE family=? AND kind='access' AND revoked_at IS NULL", (now(), row["family"]))     # the old access token ends with the refresh that replaced it
    scopes = [s for s in json.loads(row["scopes"]) if s in json.loads(assistant["scopes"])]
    return {"assistant_id": assistant["id"], **_tokens(con, assistant["id"], scopes, row["family"])}


def authenticate(con: sqlite3.Connection, bearer: str | None) -> dict:
    """Who is calling. Returns the assistant with the scopes this token may use right now."""
    if not bearer or not bearer.lower().startswith("bearer "):
        raise ExtError("unauthenticated", "Send your access token as: Authorization: Bearer <token>.", 401)
    row = con.execute("SELECT * FROM assistant_tokens WHERE token_hash=? AND kind='access'", (_digest(bearer[7:].strip()),)).fetchone()
    if row is None:
        raise ExtError("unauthenticated", "That access token is not recognised.", 401)
    if row["revoked_at"]:
        raise ExtError("token_revoked", "That access token was revoked. Register again with a new code.", 401)
    if seconds_since(row["created_at"]) > ACCESS_MINUTES * 60:
        raise ExtError("token_expired", "That access token expired. Use your refresh token to get a new one.", 401)
    assistant = _raw(con, row["assistant_id"])
    if assistant["status"] != "linked":
        raise ExtError("assistant_" + assistant["status"], f"This assistant is {assistant['status']}.", 403)
    con.execute("UPDATE assistant_tokens SET last_used_at=? WHERE id=?", (now(), row["id"]))
    con.execute("UPDATE assistants SET last_seen_at=? WHERE id=?", (now(), assistant["id"]))
    granted = json.loads(assistant["scopes"])
    return {"id": assistant["id"], "person_id": assistant["person_id"], "owner_id": assistant["owner_id"], "scopes": [s for s in json.loads(row["scopes"]) if s in granted], "token_id": row["id"]}


def require(assistant: dict, scope: str) -> None:
    if scope not in assistant["scopes"]:
        raise ExtError("scope_missing", f"This credential does not have the scope {scope}. Ask the Echo administrator to grant it.", 403, scope=scope)


# --- the administrator's side ---------------------------------------------------------------------------

def revoke(con: sqlite3.Connection, aid: str, by: str) -> dict:
    """Cut the assistant off: every token stops working at once, and unused link codes are void."""
    row = _raw(con, aid)
    stamp = now()
    con.execute("UPDATE assistant_tokens SET revoked_at=? WHERE assistant_id=? AND revoked_at IS NULL", (stamp, aid))
    con.execute("UPDATE link_codes SET used_at=? WHERE assistant_id=? AND used_at IS NULL", (stamp, aid))
    con.execute("UPDATE assistants SET status='revoked' WHERE id=?", (aid,))
    con.execute("UPDATE people SET status='offline' WHERE id=?", (row["person_id"],))
    audit_service.record(con, aid, by, "connection", f"{org_service.get_person(con, by)['name']} revoked {aid}'s credentials.", permission="assistants",
                         explanation="Every token stopped working at once. A new link code is needed to connect again.")
    return get(con, aid)


def set_scopes(con: sqlite3.Connection, aid: str, scopes, by: str) -> dict:
    """What the assistant may do. It takes effect on the very next call, even for a token already handed out."""
    _raw(con, aid)
    granted = _scopes(scopes)
    con.execute("UPDATE assistants SET scopes=? WHERE id=?", (json.dumps(granted), aid))
    audit_service.record(con, aid, by, "connection", f"{org_service.get_person(con, by)['name']} changed what {aid} may do.", permission="assistants",
                         detail={"scopes": granted})
    return get(con, aid)


# --- what Echo tells the assistant: an outbox it reads from a cursor, so nothing is lost while it is offline ---------

def emit(con: sqlite3.Connection, assistant_id: str, type_: str, ref: str, data: dict) -> None:
    """Add one event to the assistant's outbox. It stays until the assistant has read past it, however long that takes."""
    con.execute("INSERT INTO ext_events(assistant_id,at,type,request_id,data) VALUES(?,?,?,?,?)", (assistant_id, now(), type_, ref, json.dumps(data)))


def events_after(con: sqlite3.Connection, assistant_id: str, after: int = 0, limit: int = 100) -> dict:
    """This assistant's events after the cursor `after`. Resuming from the last cursor seen after a dropped connection loses nothing and repeats nothing."""
    rows = con.execute("SELECT * FROM ext_events WHERE assistant_id=? AND id>? ORDER BY id LIMIT ?", (assistant_id, after, limit + 1)).fetchall()
    items = [{"id": r["id"], "at": r["at"], "type": r["type"], "ref": r["request_id"], "data": json.loads(r["data"])} for r in rows[:limit]]
    return {"events": items, "next_cursor": items[-1]["id"] if items else after, "has_more": len(rows) > limit}


def sign_out(con: sqlite3.Connection, assistant: dict) -> None:
    """The assistant ends its own session: every token from the registration this token came from stops working."""
    family = con.execute("SELECT family FROM assistant_tokens WHERE id=?", (assistant["token_id"],)).fetchone()["family"]
    con.execute("UPDATE assistant_tokens SET revoked_at=? WHERE family=? AND revoked_at IS NULL", (now(), family))
    audit_service.record(con, assistant["id"], assistant["id"], "connection", f"{assistant['id']} signed out.", permission="token")
