"""The model registry: every model Echo knows about, where it is stored, and whether it may be used.

A model is Discovered, Quarantined, Verified, Approved, Available or Retired (policy.MODEL_STATES). Only an Approved or Available model can be
scheduled. A quarantined or retired one never can. Available is not set by hand: it is what a device reports when the model is loaded there.

Echo never opens, loads, downloads, moves or deletes a model file. A record says where the file is (a storage mapping plus a path inside it,
both written down by a person) and what people have reported about it. Size and checksum are only ever set by a person or by a future
read-only scan an administrator authorizes; until then they are empty, not guessed.
"""
import json
import re
import sqlite3
from typing import Protocol

from app.core import policy
from app.core.errors import Conflict, Failure, Forbidden, Invalid, NotFound
from app.core.util import now
from app.services import activity_service, org_service

ID = re.compile(r"^[a-z0-9][a-z0-9._-]{0,79}$")
SHA = re.compile(r"^[0-9a-f]{64}$")

# What the owner reported about the NAS. It is a list of names the owner wrote down, not something Echo has looked at.
REPORTED = {
    "host": "zimacube-pro.tailce68b3.ts.net",
    "library": "/Volumes/models/library/",
    "quarantine": "/Volumes/models/_quarantine/",
    "library_entries": ["flux2-klein-4b-gguf-q8", "faster-whisper-base.en", "flint-40B-A2.5B", "gemma-4-26b-a4b", "gemma-4-E4B-it", "ornith-1.5-35b",
                        "qwen3-30b-a3b-instruct-2507", "qwen3.6-35b-a3b", "sarvam-30b"],
    "quarantine_entries": ["faster-whisper-small", "faster-whisper-base", "faster-whisper-base.en.download-cache-20261112T020400Z", "flux2-klein-4b-20261120",
                           "gemma-4-12b-from-dev-pc-20261112", "gemma-4-31b-it-qat-q4_0-20261122"],
}


class Discovery(Protocol):
    def scan(self, storage: dict) -> list[dict]:
        """Read-only: list what is at a storage mapping. Never loads, moves or changes anything."""


class DiscoveryDisabled:
    """The only discovery there is for now. A scan needs an administrator's authorization and a device that can read the location; neither exists yet."""

    def scan(self, storage: dict) -> list[dict]:
        raise Failure("discovery", "not_authorized", "Reading a storage location has not been authorized. Enter what is stored there by hand, or import the owner's list.", 403)


def _slug(name: str) -> str:
    return re.sub(r"[^a-z0-9._-]+", "-", name.lower()).strip("-.")[:80]


def _view(row: sqlite3.Row) -> dict:
    d = dict(row)
    for k in ("modalities", "runtimes", "performance"):
        d[k] = json.loads(d[k])
    d["state_label"] = policy.MODEL_STATES[d["state"]]
    d["schedulable"] = d["state"] in policy.SCHEDULABLE_MODEL_STATES
    d["integrity"] = "verified" if d["verified_at"] and d["sha256"] else "not verified"
    return d


def get(con: sqlite3.Connection, mid: str) -> dict:
    row = con.execute("SELECT * FROM model_registry WHERE id=?", (mid,)).fetchone()
    if row is None:
        raise NotFound(f"There is no model called {mid} in the registry.")
    return _view(row)


def list_models(con: sqlite3.Connection, state: str | None = None) -> list[dict]:
    return [_view(r) for r in con.execute("SELECT * FROM model_registry WHERE (? IS NULL OR state=?) ORDER BY name", (state, state))]


def schedulable(con: sqlite3.Connection, mid: str) -> bool:
    row = con.execute("SELECT state FROM model_registry WHERE id=?", (mid,)).fetchone()
    return bool(row) and row["state"] in policy.SCHEDULABLE_MODEL_STATES


# --- storage mappings: where things are, written down, never opened -----------------------------------------------------

def add_storage(con: sqlite3.Connection, actor: str, sid: str, label: str, location: str, kind: str = "models", resource_id: str | None = None, note: str = "") -> dict:
    if not ID.match(sid) or not label.strip() or not location.strip():
        raise Invalid("A storage mapping needs an id (letters, numbers . _ -), a label and a location.")
    if con.execute("SELECT 1 FROM storage_mappings WHERE id=?", (sid,)).fetchone():
        raise Conflict(f"There is already a storage mapping called {sid}.")
    con.execute("INSERT INTO storage_mappings(id,label,kind,location,resource_id,note,created_at) VALUES(?,?,?,?,?,?,?)", (sid, label.strip(), kind, location.strip(), resource_id, note, now()))
    activity_service.record(con, actor, "storage_added", "storage", sid, f"Storage mapping {label} was recorded at {location}. Echo has not opened it.")
    return dict(con.execute("SELECT * FROM storage_mappings WHERE id=?", (sid,)).fetchone())


def storages(con: sqlite3.Connection) -> list[dict]:
    return [dict(r) for r in con.execute("SELECT * FROM storage_mappings ORDER BY id")]


# --- the records ---------------------------------------------------------------------------------------------------------

def register(con: sqlite3.Connection, actor: str, data: dict, state: str = "discovered") -> dict:
    mid = data.get("id") or _slug(data.get("name", ""))
    if not ID.match(mid or ""):
        raise Invalid("A model id uses lower-case letters, numbers and . _ - only.")
    if con.execute("SELECT 1 FROM model_registry WHERE id=?", (mid,)).fetchone():
        raise Conflict(f"{mid} is already in the registry.")
    if state not in ("discovered", "quarantined"):
        raise Invalid("A model enters the registry as Discovered or Quarantined.")
    if data.get("storage_id") and con.execute("SELECT 1 FROM storage_mappings WHERE id=?", (data["storage_id"],)).fetchone() is None:
        raise Invalid(f"There is no storage mapping called {data['storage_id']}.")
    con.execute("""INSERT INTO model_registry(id,name,family,version,provenance,storage_id,path,format,quantization,size_bytes,licence,modalities,runtimes,memory_mb,context_tokens,state,state_reason,source,created_at,updated_at)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (mid, data.get("name") or mid, data.get("family", ""), data.get("version", ""), data.get("provenance", ""), data.get("storage_id"), data.get("path", ""), data.get("format", ""),
                 data.get("quantization", ""), data.get("size_bytes"), data.get("licence", ""), json.dumps(data.get("modalities", [])), json.dumps(data.get("runtimes", [])),
                 data.get("memory_mb"), data.get("context_tokens"), state, data.get("state_reason", ""), data.get("source", "manual"), now(), now()))
    activity_service.record(con, actor, "model_registered", "model", mid, f"{data.get('name') or mid} was added to the model registry as {policy.MODEL_STATES[state]}.")
    return get(con, mid)


def update(con: sqlite3.Connection, actor: str, mid: str, patch: dict) -> dict:
    m = get(con, mid)
    allowed = ("name", "family", "version", "provenance", "path", "format", "quantization", "size_bytes", "licence", "modalities", "runtimes", "memory_mb", "context_tokens", "qualification")
    sets = {k: v for k, v in patch.items() if k in allowed and v != m[k]}
    if "runtimes" in sets and any(r not in policy.RUNTIMES for r in sets["runtimes"]):
        raise Invalid(f"Runtimes must be from: {', '.join(policy.RUNTIMES)}.")
    if not sets:
        return m
    con.execute("UPDATE model_registry SET " + ", ".join(f"{k}=?" for k in sets) + ", updated_at=? WHERE id=?",
                (*(json.dumps(v) if k in ("modalities", "runtimes") else v for k, v in sets.items()), now(), mid))
    return get(con, mid)


def record_integrity(con: sqlite3.Connection, actor: str, mid: str, sha256: str, size_bytes: int) -> dict:
    """A person (or a future authorized scan) writes down the checksum and size they measured. It is only a record: Echo does not read the file."""
    get(con, mid)
    if not SHA.match(sha256 or "") or not isinstance(size_bytes, int) or size_bytes <= 0:
        raise Invalid("Give the SHA-256 checksum as 64 hexadecimal characters, and the size in bytes.")
    con.execute("UPDATE model_registry SET sha256=?, size_bytes=?, verified_at=?, updated_at=? WHERE id=?", (sha256, size_bytes, now(), now(), mid))
    activity_service.record(con, actor, "model_integrity", "model", mid, f"{org_service.get_person(con, actor)['name']} recorded a checksum for {mid}.")
    return get(con, mid)


def transition(con: sqlite3.Connection, actor: str, mid: str, to: str, reason: str = "") -> dict:
    m = get(con, mid)
    if org_service.get_person(con, actor)["kind"] != "human":
        raise Forbidden("Only a person can change a model's state.")
    if to == "available":
        raise Invalid("A model becomes Available when a device reports it loaded. It cannot be set by hand.")
    if to not in policy.MODEL_NEXT.get(m["state"], ()):
        raise Invalid(f"{m['name']} is {m['state_label']}. From there it can go to: {', '.join(policy.MODEL_STATES[s] for s in policy.MODEL_NEXT[m['state']]) or 'nowhere'}.")
    if to == "verified" and m["integrity"] != "verified":
        raise Invalid("Record the checksum and size first. A model is Verified only when its integrity has been recorded.")
    if to == "approved":
        if not m["licence"].strip():
            raise Invalid("Record the licence before approving a model for use.")
        if m["state"] != "verified" and m["state"] != "available":
            raise Invalid("Only a Verified model can be approved.")
    if to in ("quarantined", "retired") and not reason.strip():
        raise Invalid("Say why.")
    con.execute("UPDATE model_registry SET state=?, state_reason=?, updated_at=? WHERE id=?", (to, reason, now(), mid))
    if to == "approved":
        con.execute("INSERT OR IGNORE INTO models(id,label,provider,note) VALUES(?,?,?,?)", (mid, m["name"], "Local", "From the model registry"))
    elif to in ("quarantined", "retired") and not con.execute("SELECT 1 FROM people WHERE model_id=?", (mid,)).fetchone():
        con.execute("DELETE FROM models WHERE id=? AND provider='Local'", (mid,))
    activity_service.record_decision(con, actor, "model_state", "model", mid, to, reason)
    activity_service.record(con, actor, "model_state", "model", mid, f"{org_service.get_person(con, actor)['name']} moved {m['name']} from {m['state_label']} to {policy.MODEL_STATES[to]}.")
    return get(con, mid)


def set_loaded(con: sqlite3.Connection, mid: str) -> None:
    """Called when a device reports the model loaded (or no longer loaded). Approved and Available follow it."""
    state = con.execute("SELECT state FROM model_registry WHERE id=?", (mid,)).fetchone()
    if state is None or state["state"] not in ("approved", "available"):
        return
    loaded = con.execute("SELECT 1 FROM resource_models rm JOIN resources r ON r.id=rm.resource_id WHERE rm.model_id=? AND rm.loaded=1 AND r.state='approved'", (mid,)).fetchone()
    con.execute("UPDATE model_registry SET state=?, updated_at=? WHERE id=?", ("available" if loaded else "approved", now(), mid))


def import_reported(con: sqlite3.Connection, actor: str) -> dict:
    """Record the NAS inventory the owner reported: the storage locations, a NAS that is storage only, and every listed entry as Discovered (library) or
    Quarantined. Nothing is read from the NAS. Running it twice adds nothing new."""
    from app.services import resource_service
    r = REPORTED
    if con.execute("SELECT 1 FROM resources WHERE id='zimacube-pro'").fetchone() is None:
        resource_service.register(con, actor, {"id": "zimacube-pro", "name": "ZimaCube Pro (NAS)", "kind": "nas", "connectivity": r["host"],
                                               "runtimes": [], "availability": {"note": "Owner-reported. Storage only until a runtime is reported."}})
    for sid, label, loc in (("nas-library", "NAS model library", r["library"]), ("nas-quarantine", "NAS model quarantine", r["quarantine"])):
        if con.execute("SELECT 1 FROM storage_mappings WHERE id=?", (sid,)).fetchone() is None:
            add_storage(con, actor, sid, label, loc, resource_id="zimacube-pro", note="Owner-reported. Echo has not opened this location.")
    added = 0
    for storage, names, state in (("nas-library", r["library_entries"], "discovered"), ("nas-quarantine", r["quarantine_entries"], "quarantined")):
        for name in names:
            mid = _slug(f"{'quarantine-' if state == 'quarantined' else ''}{name}")
            if con.execute("SELECT 1 FROM model_registry WHERE id=?", (mid,)).fetchone() is None:
                register(con, actor, {"id": mid, "name": name, "storage_id": storage, "path": name, "source": "owner_reported",
                                      "provenance": "Owner-reported inventory. Contents, size, checksum and licence have not been verified.",
                                      "state_reason": "Quarantined by the owner on the NAS." if state == "quarantined" else ""}, state=state)
                added += 1
    return {"added": added, "models": len(list_models(con))}
