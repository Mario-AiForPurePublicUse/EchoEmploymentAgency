"""Adding a computing device, and what an approved device may do.

The steps, in order:
1. An administrator makes a pairing invitation: a short-lived, single-use code, shown once (and written as an echo-pair:// link that a QR code can carry later).
2. The device presents the code with its identity and what it can run. Echo makes a Proposed resource and gives the device a claim secret.
3. The administrator sees the proposal and approves it. Tailscale membership alone grants nothing: only this step does.
4. The device shows its claim secret and receives scoped, revocable credentials, once.
5. The device then reports in (heartbeat, capabilities, models), takes inference work Echo assigned to it, streams progress, and sends results.

The device connects out to Echo. Echo never connects in, installs anything, or runs commands on it. A credential opens only the device bridge
(never the rest of Echo's API), only for its own resource, only for the scopes it was given, and only until it is revoked.
Pairing attempts are rate limited per address like sign-in is, and a used, expired or unknown code all get the same answer.
"""
import hashlib
import json
import re
import secrets
import sqlite3

from app.core import auth, policy
from app.core.errors import Conflict, Failure, Forbidden, Invalid
from app.core.util import now
from app.services import activity_service, job_service, org_service, resource_service

PREFIX = "echo-pair://"


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def create_invite(con: sqlite3.Connection, actor: str, base_url: str = "") -> dict:
    if org_service.get_person(con, actor)["kind"] != "human":
        raise Forbidden("Only a person can invite a device.")
    code = "-".join(secrets.token_hex(2).upper() for _ in range(3))
    expires = now(policy.PAIRING_MINUTES)
    con.execute("INSERT INTO device_invites(code_hash,created_by,created_at,expires_at) VALUES(?,?,?,?)", (_digest(code), actor, now(), expires))
    activity_service.record(con, actor, "device_invited", "resource", "", f"{org_service.get_person(con, actor)['name']} made a device pairing invitation that expires at {expires}.")
    return {"code": code, "expires_at": expires, "link": f"{PREFIX}pair?code={code}" + (f"&server={base_url}" if base_url else ""), "minutes": policy.PAIRING_MINUTES}


def pair(con: sqlite3.Connection, code: str, address: str, identity: dict, capabilities: dict) -> dict:
    """The device presents its code. One use only; a replay, an expired code and a wrong one are all refused the same way."""
    if auth.too_many_tries(address):
        raise Failure("pairing", "rate_limited", "Too many pairing attempts from this address. Wait a few minutes.", 429)
    row = con.execute("SELECT * FROM device_invites WHERE code_hash=?", (_digest(code or ""),)).fetchone()
    if row is None or row["used_at"] or row["expires_at"] < now():
        auth.record_failure(address)
        activity_service.record(con, "system", "pairing_refused", "resource", "", f"A pairing attempt from {address or 'an unknown address'} was refused: the code was unknown, already used or expired.")
        con.commit()                                               # the refusal is recorded even though the request fails
        raise Failure("pairing", "invalid_code", "That pairing code is not valid. Ask the administrator for a new one.", 403)
    done = con.execute("UPDATE device_invites SET used_at=? WHERE code_hash=? AND used_at IS NULL", (now(), row["code_hash"])).rowcount
    if not done:
        raise Failure("pairing", "invalid_code", "That pairing code is not valid. Ask the administrator for a new one.", 403)
    name = str(identity.get("name", "")).strip() or "New device"
    kind = identity.get("kind", "")
    base = resource_service._slug(name)
    rid, n = base, 2
    while con.execute("SELECT 1 FROM resources WHERE id=?", (rid,)).fetchone():
        rid, n = f"{base}-{n}", n + 1
    res = resource_service.register(con, "device", {"id": rid, "name": name, "kind": kind, "os": identity.get("os", ""), "arch": identity.get("arch", ""),
                                                    "ram_mb": capabilities.get("ram_mb"), "storage_gb": capabilities.get("storage_gb"), "gpu": capabilities.get("gpu", []),
                                                    "runtimes": capabilities.get("runtimes", []), "connectivity": address, "concurrency": capabilities.get("concurrency", 1),
                                                    "constraints": capabilities.get("constraints", {}), "reserve_interactive": 0}, simulated=bool(identity.get("simulated")))
    secret = secrets.token_urlsafe(24)
    con.execute("UPDATE device_invites SET resource_id=?, claim_hash=? WHERE code_hash=?", (rid, _digest(secret), row["code_hash"]))
    activity_service.record(con, "device", "device_proposed", "resource", rid, f"{name} presented a pairing code and is waiting for approval.")
    return {"pairing_id": rid, "claim_secret": secret, "status": "pending_approval", "resource": res}


def approve(con: sqlite3.Connection, actor: str, rid: str, scopes: list[str] | None = None, work_kinds: list[str] | None = None) -> dict:
    """Approving a device says two separate things: which calls it may make (scopes) and which kinds of job it may take (work_kinds, "inference" unless the person says more).
    Approval never means "any job": a device claims only the kinds listed here, only for employees that list it as a resource."""
    scopes = list(dict.fromkeys(scopes or list(policy.DEVICE_SCOPES)))
    if any(s not in policy.DEVICE_SCOPES for s in scopes):
        raise Invalid(f"Scopes must be from: {', '.join(policy.DEVICE_SCOPES)}.")
    kinds = list(dict.fromkeys(work_kinds or ["inference"]))
    if not kinds or any(not re.match(policy.WORK_KIND, str(k)) for k in kinds):
        raise Invalid("A device takes jobs of kind “inference” or “reference.<name>”, and nothing else.")
    res = resource_service.approve(con, actor, rid)
    con.execute("UPDATE resources SET work_kinds=? WHERE id=?", (json.dumps(kinds), rid))
    res = resource_service.get(con, rid)
    con.execute("INSERT INTO meta(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (f"device.scopes.{rid}", json.dumps(scopes)))
    return res


def collect_credential(con: sqlite3.Connection, pairing_id: str, claim_secret: str) -> dict:
    """After approval the device shows its claim secret and receives its credential. It can do this once."""
    inv = con.execute("SELECT * FROM device_invites WHERE resource_id=?", (pairing_id,)).fetchone()
    if inv is None or not secrets.compare_digest(inv["claim_hash"], _digest(claim_secret or "")):
        raise Failure("credential", "invalid_claim", "That pairing identifier and secret do not match.", 403)
    res = resource_service.get(con, pairing_id)
    if res["state"] == "revoked":
        raise Failure("credential", "revoked", "This device was revoked.", 403)
    if res["state"] != "approved":
        return {"status": "pending_approval"}
    if inv["claimed_at"]:
        raise Failure("credential", "already_collected", "The credential for this device was already collected. Revoke the device and pair it again if it was lost.", 409)
    scopes = json.loads((con.execute("SELECT value FROM meta WHERE key=?", (f"device.scopes.{pairing_id}",)).fetchone() or {"value": json.dumps(list(policy.DEVICE_SCOPES))})["value"])
    if not con.execute("UPDATE device_invites SET claimed_at=? WHERE resource_id=? AND claimed_at IS NULL", (now(), pairing_id)).rowcount:
        raise Failure("credential", "already_collected", "The credential for this device was already collected. Revoke the device and pair it again if it was lost.", 409)
    token = secrets.token_urlsafe(32)
    con.execute("INSERT INTO device_credentials(id,resource_id,token_hash,scopes,created_at) VALUES(?,?,?,?,?)", (secrets.token_hex(6), pairing_id, _digest(token), json.dumps(scopes), now()))
    activity_service.record(con, "system", "device_credential_issued", "resource", pairing_id, f"{res['name']} collected its credential (scopes: {', '.join(scopes)}).")
    return {"status": "approved", "token": token, "scopes": scopes, "resource_id": pairing_id}


def authenticate(con: sqlite3.Connection, bearer: str | None) -> dict:
    """Who is calling the device bridge. Returns {"resource", "scopes"}; a missing, unknown or revoked credential is refused."""
    token = (bearer or "").removeprefix("Bearer ").strip()
    row = con.execute("SELECT * FROM device_credentials WHERE token_hash=?", (_digest(token),)).fetchone() if token else None
    if row is None or row["revoked_at"]:
        raise Failure("device_auth", "invalid_credential", "The device credential is missing, unknown or revoked.", 401)
    res = resource_service.get(con, row["resource_id"])
    if res["state"] != "approved":
        raise Failure("device_auth", "resource_not_approved", f"{res['name']} is {res['state_label']}.", 403)
    con.execute("UPDATE device_credentials SET last_used_at=? WHERE id=?", (now(), row["id"]))
    return {"resource": res, "scopes": json.loads(row["scopes"]), "suspended": bool(row["suspended_at"])}


def need(device: dict, scope: str) -> None:
    if scope not in device["scopes"]:
        raise Failure("device_auth", "scope_missing", f"This credential does not include “{scope}”.", 403)
    if device.get("suspended") and scope.startswith("work:"):
        raise Failure("device_auth", "emergency_stop", "The emergency stop is on: this device may report in, but it takes and reports no work until a person resumes.", 423)


def suspend_all(con: sqlite3.Connection) -> int:
    """The emergency stop: every live credential stops taking and reporting work at once. The device is not revoked or unpaired; a person's resume restores it."""
    return con.execute("UPDATE device_credentials SET suspended_at=? WHERE revoked_at IS NULL AND suspended_at IS NULL", (now(),)).rowcount


def resume_all(con: sqlite3.Connection) -> int:
    return con.execute("UPDATE device_credentials SET suspended_at=NULL WHERE suspended_at IS NOT NULL").rowcount


# --- what an approved device does -----------------------------------------------------------------------------------

def bridge_claim(con: sqlite3.Connection, device: dict) -> dict | None:
    """Give the device the next job it was approved for and that is assigned to it, with its lease. Its resource must be approved and have room, the employee must list it
    as a resource, and the job's kind must be one the person approved this device for."""
    need(device, "work:claim")
    return job_service.claim(con, device["resource"]["id"], resource_id=device["resource"]["id"], kinds=tuple(device["resource"]["work_kinds"]))


def own_job(con: sqlite3.Connection, device: dict, jid: int) -> None:
    """A device may touch only jobs that are leased to it."""
    job = con.execute("SELECT resource_id FROM jobs WHERE id=?", (jid,)).fetchone()
    if job is None or job["resource_id"] != device["resource"]["id"]:
        raise Failure("device_auth", "not_your_job", "That job is not leased to this device.", 403)


def revoke(con: sqlite3.Connection, actor: str, rid: str) -> dict:
    return resource_service.revoke(con, actor, rid)
