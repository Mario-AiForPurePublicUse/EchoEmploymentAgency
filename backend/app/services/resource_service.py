"""Computing resources: the NAS, computers, phones and approved remote services that can store models or run them.

Storage and inference are different things. A device is storage only until it reports a runtime, and Echo never assumes a NAS can run what it
stores. A resource is Proposed until a person approves it, and Revoked when its access is withdrawn. Whether it answers is separate: a heartbeat
newer than the limit (longer for a phone, which comes and goes) is Online, an older one is Stale, none yet is Never Seen.
"""
import json
import re
import sqlite3
from datetime import datetime, timezone

from app.core import policy
from app.core.errors import Conflict, Forbidden, Invalid, NotFound
from app.core.util import now, seconds_since
from app.services import activity_service, org_service

ID = re.compile(r"^[a-z0-9][a-z0-9-]{0,39}$")
JSON_FIELDS = ("gpu", "runtimes", "constraints", "availability", "work_kinds")


def _slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:40] or "device"


def stale_after(kind: str) -> int:
    return policy.MOBILE_HEARTBEAT_STALE_SECONDS if kind in policy.INTERMITTENT_KINDS else policy.HEARTBEAT_STALE_SECONDS


def view(con: sqlite3.Connection, row: sqlite3.Row) -> dict:
    d = dict(row)
    for k in JSON_FIELDS:
        d[k] = json.loads(d[k])
    d["kind_label"] = policy.RESOURCE_KINDS.get(d["kind"], d["kind"])
    d["state_label"] = policy.RESOURCE_STATES[d["state"]]
    d["inference_capable"] = bool(d["runtimes"])
    d["role"] = "inference" if d["runtimes"] else "storage only"
    d["intermittent"] = bool(d["intermittent"])
    d["simulated"] = bool(d["simulated"])
    if d["state"] == "revoked":
        d["connection"] = "revoked"
    elif not d["last_heartbeat"]:
        d["connection"] = "never seen"
    else:
        d["connection"] = "online" if seconds_since(d["last_heartbeat"]) <= stale_after(d["kind"]) else "stale"
    running = con.execute("SELECT COUNT(*) FROM jobs WHERE resource_id=? AND state='running'", (d["id"],)).fetchone()[0]
    d["running"] = running
    d["available"] = d["state"] == "approved" and d["connection"] == "online" and d["inference_capable"] and running < d["concurrency"] and not d["availability"].get("paused")
    # one word for the screen: simulated | blocked | unavailable | busy | available | configured
    d["status"] = ("simulated" if d["simulated"] else "blocked" if d["state"] == "revoked" else "unavailable" if d["state"] == "approved" and d["connection"] != "online"
                   else "busy" if d["state"] == "approved" and running >= d["concurrency"] else "available" if d["available"] else "configured")
    d["models"] = [dict(r) for r in con.execute("SELECT model_id, runtime, loaded, reported_at FROM resource_models WHERE resource_id=?", (d["id"],))]
    return d


def get(con: sqlite3.Connection, rid: str) -> dict:
    row = con.execute("SELECT * FROM resources WHERE id=?", (rid,)).fetchone()
    if row is None:
        raise NotFound(f"There is no computing resource called {rid}.")
    return view(con, row)


def list_resources(con: sqlite3.Connection) -> list[dict]:
    return [view(con, r) for r in con.execute("SELECT * FROM resources ORDER BY name")]


def _clean(data: dict) -> dict:
    if data.get("kind") not in policy.RESOURCE_KINDS:
        raise Invalid(f"Kind must be one of: {', '.join(policy.RESOURCE_KINDS)}.")
    if any(r not in policy.RUNTIMES for r in data.get("runtimes", [])):
        raise Invalid(f"Runtimes must be from: {', '.join(policy.RUNTIMES)}.")
    for k in ("ram_mb", "storage_gb"):
        if data.get(k) is not None and (not isinstance(data[k], int) or isinstance(data[k], bool) or data[k] < 0):
            raise Invalid(f"{k.replace('_', ' ')} is a whole number of zero or more.")
    conc = data.get("concurrency", 1)
    if not isinstance(conc, int) or isinstance(conc, bool) or not 1 <= conc <= 64:
        raise Invalid("Concurrency is a whole number from 1 to 64.")
    if not 0 <= data.get("reserve_interactive", 0) < conc:
        raise Invalid("Reserved slots must be fewer than the concurrency, so something can still run.")
    return data


def register(con: sqlite3.Connection, actor: str, data: dict, simulated: bool = False) -> dict:
    data = _clean(data)
    rid = data.get("id") or _slug(data.get("name", ""))
    if not ID.match(rid):
        raise Invalid("A resource id uses lower-case letters, numbers and - only.")
    if con.execute("SELECT 1 FROM resources WHERE id=?", (rid,)).fetchone():
        raise Conflict(f"There is already a computing resource called {rid}.")
    if not str(data.get("name", "")).strip():
        raise Invalid("A computing resource needs a name.")
    con.execute("""INSERT INTO resources(id,name,kind,os,arch,ram_mb,gpu,storage_gb,runtimes,connectivity,concurrency,reserve_interactive,constraints,availability,intermittent,simulated,created_by,created_at)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (rid, data["name"].strip(), data["kind"], data.get("os", ""), data.get("arch", ""), data.get("ram_mb"), json.dumps(data.get("gpu", [])), data.get("storage_gb"),
                 json.dumps(data.get("runtimes", [])), data.get("connectivity", ""), data.get("concurrency", 1), data.get("reserve_interactive", 0),
                 json.dumps(data.get("constraints", {})), json.dumps(data.get("availability", {})), 1 if data["kind"] in policy.INTERMITTENT_KINDS else 0, 1 if simulated else 0, actor, now()))
    activity_service.record(con, actor, "resource_registered", "resource", rid, f"{data['name']} was registered as a computing resource (Proposed).")
    return get(con, rid)


def approve(con: sqlite3.Connection, actor: str, rid: str) -> dict:
    r = get(con, rid)
    if org_service.get_person(con, actor)["kind"] != "human":
        raise Forbidden("Only a person can approve a computing resource.")
    if r["state"] == "revoked":
        raise Invalid("A revoked resource cannot be approved again. Pair it again as a new device.")
    con.execute("UPDATE resources SET state='approved', approved_by=?, approved_at=? WHERE id=?", (actor, now(), rid))
    activity_service.record_decision(con, actor, "resource", "resource", rid, "approved", "")
    activity_service.record(con, actor, "resource_approved", "resource", rid, f"{org_service.get_person(con, actor)['name']} approved {r['name']}.")
    return get(con, rid)


def revoke(con: sqlite3.Connection, actor: str, rid: str) -> dict:
    """Withdraw a resource. Its credentials stop working, and any work it was running loses its lease, so it is handled as the lease rules say."""
    r = get(con, rid)
    if org_service.get_person(con, actor)["kind"] != "human":
        raise Forbidden("Only a person can revoke a computing resource.")
    con.execute("UPDATE resources SET state='revoked', revoked_at=? WHERE id=?", (now(), rid))
    con.execute("UPDATE device_credentials SET revoked_at=? WHERE resource_id=? AND revoked_at IS NULL", (now(), rid))
    con.execute("UPDATE jobs SET lease_expires_at=? WHERE resource_id=? AND state='running'", (now(-1), rid))
    from app.services import job_service
    job_service.reap(con)
    for m in con.execute("SELECT model_id FROM resource_models WHERE resource_id=?", (rid,)).fetchall():
        from app.services import model_registry_service
        model_registry_service.set_loaded(con, m["model_id"])
    activity_service.record_decision(con, actor, "resource", "resource", rid, "revoked", "")
    activity_service.record(con, actor, "resource_revoked", "resource", rid, f"{org_service.get_person(con, actor)['name']} revoked {r['name']}: its credentials stopped working and its running work was released.")
    return get(con, rid)


def heartbeat(con: sqlite3.Connection, rid: str, load: int = 0) -> dict:
    r = get(con, rid)
    if r["state"] != "approved":
        raise Forbidden(f"{r['name']} is {r['state_label']}, so it cannot report in.")
    con.execute("UPDATE resources SET last_heartbeat=?, load=? WHERE id=?", (now(), max(0, int(load)), rid))
    return get(con, rid)


def report_capabilities(con: sqlite3.Connection, rid: str, caps: dict) -> dict:
    """What the device says about itself. Stored as reported; nothing is assumed beyond it."""
    get(con, rid)
    allowed = {k: caps[k] for k in ("os", "arch", "ram_mb", "storage_gb", "gpu", "runtimes", "connectivity", "constraints") if k in caps}
    _clean({"kind": "linux", "runtimes": allowed.get("runtimes", []), "ram_mb": allowed.get("ram_mb"), "storage_gb": allowed.get("storage_gb")})
    if allowed:
        con.execute("UPDATE resources SET " + ", ".join(f"{k}=?" for k in allowed) + " WHERE id=?",
                    (*(json.dumps(v) if k in JSON_FIELDS else v for k, v in allowed.items()), rid))
    return get(con, rid)


def report_models(con: sqlite3.Connection, rid: str, models: list[dict]) -> dict:
    """The models a device says it holds. A model not in the registry is ignored and named in the answer, because only registered models can be scheduled."""
    from app.services import model_registry_service
    get(con, rid)
    unknown = []
    con.execute("DELETE FROM resource_models WHERE resource_id=?", (rid,))
    for m in models:
        if con.execute("SELECT 1 FROM model_registry WHERE id=?", (m.get("id"),)).fetchone() is None:
            unknown.append(str(m.get("id")))
            continue
        con.execute("INSERT INTO resource_models(resource_id,model_id,runtime,loaded,reported_at) VALUES(?,?,?,?,?)", (rid, m["id"], m.get("runtime", ""), 1 if m.get("loaded") else 0, now()))
    for row in con.execute("SELECT id FROM model_registry").fetchall():
        model_registry_service.set_loaded(con, row["id"])
    return {"resource": get(con, rid), "unknown": unknown}


def sweep_stale(con: sqlite3.Connection) -> int:
    """A device that stopped reporting (a phone that went to sleep) loses its running work, which is requeued or held by the lease rules."""
    from app.services import job_service
    n = 0
    for r in con.execute("SELECT id, kind, last_heartbeat FROM resources WHERE state='approved'").fetchall():
        if r["last_heartbeat"] and seconds_since(r["last_heartbeat"]) > stale_after(r["kind"]):
            n += con.execute("UPDATE jobs SET lease_expires_at=? WHERE resource_id=? AND state='running' AND lease_expires_at>=?", (now(-1), r["id"], now())).rowcount
    if n:
        job_service.reap(con)
    return n
