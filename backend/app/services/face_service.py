"""The face of an AI employee: made once, kept, shown the same everywhere, changed only by a person's approved decision.

What this guarantees, and where:
- One identity per employee, made by `provision`. It reads before it writes, inside a write lock, and the primary key refuses a second row, so two requests (or two processes) racing to make the
  same employee's face produce one face.
- Nothing else changes it. The only writers are `approve` (status), `set_material` (how it is drawn, same face), `replace` (a new face; needs an approval that names this employee and this revision)
  and `repair` (rebuilds a missing or damaged still from the stored definition; never makes a new face).
- Every change is a line in visual_history that cannot be edited, with the face it replaced, and a line in the activity log.
- A face that was made before this feature, for an employee that already has a picture, starts as proposed. Until a person approves it, the picture the employee already has stays in use.
"""
import json
import sqlite3

from app import face as engine
from app.core import policy
from app.core.errors import Conflict, Forbidden, Invalid, NotFound
from app.core.util import now
from app.face import generator, geometry, portrait
from app.services import activity_service, approval_service, org_service

MATERIALS = ("flat", "glass", "fluffy")
PREF_VALUES = {
    "provider": ("open-bot-avatar", "static-portrait", "disabled"),
    "video": ("auto", "on", "off"),
    "quality": ("automatic", "standard", "enhanced", "power-efficient", "static"),
    "reduced_motion": ("system", "on", "off"),
}
DEFAULT_PREFS = {"provider": "open-bot-avatar", "video": "auto", "quality": "automatic", "reduced_motion": "system", "auto_resource": True}
# Providers the engine knows about. A provider that cannot run here says why, in words, instead of silently doing nothing.
PROVIDERS = [
    {"id": "open-bot-avatar", "label": "Open Bot Avatar", "available": True, "detail": f"Animated character drawn in the browser (Open Bot Avatar {engine.UPSTREAM['version']}, MIT). No GPU needed."},
    {"id": "static-portrait", "label": "Static portrait", "available": True, "detail": "The same face as a still image. Nothing animates and nothing is drawn continuously."},
    {"id": "disabled", "label": "Disabled", "available": True, "detail": "No face is shown for this employee. Their identity is kept."},
    {"id": "audio2face", "label": "NVIDIA Audio2Face", "available": False,
     "detail": "Prepared and not available. It needs an NVIDIA GPU computing resource with Audio2Face installed, and none is connected. Choosing it is refused until one is."},
]


def _lock(con: sqlite3.Connection) -> None:
    """Take the write lock now when no transaction is open, so a read that decides what to write cannot go stale. Inside a transaction that already wrote, the lock is already held."""
    if not con.in_transaction:
        con.execute("BEGIN IMMEDIATE")


def _fingerprint(defn: dict, body: str, eyes: str, depth: int, material: str, svg: str) -> str:
    return portrait.digest(json.dumps(defn, sort_keys=True, separators=(",", ":")), body, eyes, str(depth), material, svg)


def _row(con: sqlite3.Connection, pid: str) -> sqlite3.Row | None:
    return con.execute("SELECT * FROM visual_identities WHERE person_id=?", (pid,)).fetchone()


def _public(row: sqlite3.Row, owner: bool) -> dict:
    """What a viewer may see. A proposed face is the administrator's to look at; everyone else sees no face yet."""
    out = {"person_id": row["person_id"], "status": row["status"], "revision": row["revision"], "family": row["family"], "definition": json.loads(row["definition"]),
           "body_color": row["body_color"], "color_name": row["color_name"], "eye_color": row["eye_color"], "material": row["material"], "depth": row["depth"],
           "integrity": row["integrity"], "created_at": row["created_at"], "approved_at": row["approved_at"], "approved_by": row["approved_by"]}
    if owner:
        out.update({"seed": row["seed"], "nonce": row["nonce"], "generator_revision": row["generator_revision"], "face_engine": row["face_engine"], "contract": row["contract"],
                    "signature": row["signature"]})
    return out


def _taken(con: sqlite3.Connection) -> list[dict]:
    """Every face in use, including the one a replacement replaces, so a new face is also unlike the old one."""
    return [{"family": r["family"], "body_color": r["body_color"], "signature": r["signature"]}
            for r in con.execute("SELECT family, body_color, signature FROM visual_identities")]


def _history(con: sqlite3.Connection, pid: str, actor: str, event: str, revision: int, detail: str, before: dict | None, integrity: str) -> None:
    con.execute("INSERT INTO visual_history(person_id,at,actor,event,revision,detail,before,integrity) VALUES(?,?,?,?,?,?,?,?)",
                (pid, now(), actor, event, revision, detail, json.dumps(before or {}), integrity))


def _snapshot(row: sqlite3.Row) -> dict:
    return {k: row[k] for k in ("revision", "seed", "nonce", "generator_revision", "face_engine", "definition", "family", "body_color", "color_name", "eye_color", "material", "depth",
                                "signature", "integrity", "status")}


def _name(con: sqlite3.Connection, pid: str) -> str:
    return org_service.get_person(con, pid)["name"]


def uid_of(con: sqlite3.Connection, pid: str) -> str:
    row = con.execute("SELECT uid FROM employees WHERE person_id=?", (pid,)).fetchone()
    if not row:
        raise NotFound("That is not an employee, so it has no face.")
    return row["uid"]


def _make(con: sqlite3.Connection, seed: str) -> tuple[generator.Character, str, str]:
    """A distinguishable valid character for this seed, its portrait and its fingerprint."""
    character = generator.generate(seed, _taken(con))
    svg = portrait.portrait_svg(character.definition, character.body_color, character.eye_color)
    return character, svg, _fingerprint(character.definition, character.body_color, character.eye_color, character.depth, character.material, svg)


def provision(con: sqlite3.Connection, pid: str, status: str, actor: str = "system") -> dict:
    """The employee's face: the one it already has, or, if it has none, a new one made now. Calling this again never makes another. `status` is only used when the face is new."""
    if status not in ("proposed", "approved"):
        raise Invalid("A new face is either proposed or approved.")
    _lock(con)
    existing = _row(con, pid)
    if existing:
        return _public(existing, True)
    seed = uid_of(con, pid)
    for attempt in range(8):
        character, svg, fingerprint = _make(con, seed)
        try:
            con.execute("""INSERT INTO visual_identities(person_id,status,revision,seed,nonce,generator_revision,face_engine,contract,definition,family,body_color,color_name,eye_color,material,depth,
                           signature,portrait,integrity,created_at,approved_at,approved_by) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                        (pid, status, 1, seed, character.nonce, generator.GENERATOR_REVISION, engine.VERSION, engine.CONTRACT, json.dumps(character.definition, sort_keys=True),
                         character.family, character.body_color, character.color_name, character.eye_color, character.material, character.depth, character.signature, svg, fingerprint,
                         now(), now() if status == "approved" else None, actor if status == "approved" else None))
        except sqlite3.IntegrityError:
            row = _row(con, pid)                                           # another request made it first: that one is the face
            if row:
                return _public(row, True)
            continue                                                       # the signature was taken between the read and the write: look again, the generator skips taken ones
        _history(con, pid, actor, "created", 1, f"A {character.color_name.lower()} {generator.LABELS[character.family].lower()} was made for {_name(con, pid)} ({status}).", None, fingerprint)
        activity_service.record(con, actor, "visual_identity_created", "face", pid, f"{_name(con, pid)} was given a face: a {character.color_name.lower()} {generator.LABELS[character.family].lower()}, {status}.")
        con.execute("INSERT OR IGNORE INTO visual_prefs(person_id,updated_at,updated_by) VALUES(?,?,?)", (pid, now(), actor))
        return _public(_row(con, pid), True)
    raise Conflict("A face could not be made because other faces were being made at the same moment. Try again.")


def ensure_all(con: sqlite3.Connection) -> None:
    """Every employee has a face. Run at start: an employee that was there before this feature gets a proposed face, and keeps the picture it has until a person approves it."""
    for r in con.execute("SELECT person_id FROM employees WHERE person_id NOT IN (SELECT person_id FROM visual_identities) ORDER BY created_at, person_id").fetchall():
        provision(con, r["person_id"], "proposed")
    for r in con.execute("SELECT person_id FROM visual_identities WHERE person_id NOT IN (SELECT person_id FROM visual_prefs)").fetchall():
        con.execute("INSERT OR IGNORE INTO visual_prefs(person_id,updated_at,updated_by) VALUES(?,?,?)", (r["person_id"], now(), "system"))


# --- reading ----------------------------------------------------------------------------------------------------------

def get(con: sqlite3.Connection, pid: str, owner: bool) -> dict:
    row = _row(con, pid)
    if not row or (row["status"] != "approved" and not owner):
        raise NotFound("That employee has no face to show yet.")
    return {**_public(row, owner), "preferences": preferences(con, pid)}


def listing(con: sqlite3.Connection, owner: bool) -> list[dict]:
    """The faces a viewer may see. Anyone signed in sees approved ones; the administrator also sees proposals."""
    rows = con.execute("SELECT * FROM visual_identities WHERE (? OR status='approved') ORDER BY created_at, person_id", (1 if owner else 0,)).fetchall()
    return [{**_public(r, owner), "preferences": preferences(con, r["person_id"])} for r in rows]


def portrait_of(con: sqlite3.Connection, pid: str, owner: bool) -> str:
    row = _row(con, pid)
    if not row or (row["status"] != "approved" and not owner):
        raise NotFound("That employee has no face to show yet.")
    return row["portrait"]


def history(con: sqlite3.Connection, pid: str) -> list[dict]:
    return [{**dict(r), "before": json.loads(r["before"])} for r in con.execute("SELECT * FROM visual_history WHERE person_id=? ORDER BY id DESC", (pid,))]


def overview(con: sqlite3.Connection) -> dict:
    """For the Administration screen."""
    rows = con.execute("SELECT status, COUNT(*) AS n FROM visual_identities GROUP BY status").fetchall()
    return {"engine": engine.VERSION, "upstream": engine.UPSTREAM, "faces": {r["status"]: r["n"] for r in rows}, "employees": con.execute("SELECT COUNT(*) FROM employees").fetchone()[0]}


# --- preferences ------------------------------------------------------------------------------------------------------

def preferences(con: sqlite3.Connection, pid: str) -> dict:
    row = con.execute("SELECT * FROM visual_prefs WHERE person_id=?", (pid,)).fetchone()
    if not row:
        return {**DEFAULT_PREFS}
    return {"provider": row["provider"], "video": row["video"], "quality": row["quality"], "reduced_motion": row["reduced_motion"], "auto_resource": bool(row["auto_resource"])}


def set_preferences(con: sqlite3.Connection, actor: str, pid: str, data: dict) -> dict:
    """Visual Appearance settings. They change how the face is shown, never which face it is."""
    _need_person(con, actor, "change how an employee's face is shown")
    if not _row(con, pid):
        raise NotFound("That employee has no face yet.")
    unknown = sorted(set(data) - set(PREF_VALUES) - {"auto_resource"})
    if unknown:
        hint = " A face cannot be regenerated or replaced here: ask for a replacement, and a person approves it." if {"definition", "seed", "body_color", "eye_color", "family", "replace", "regenerate"} & set(unknown) else ""
        raise Invalid(f"These settings do not exist: {', '.join(unknown)}.{hint}")
    if data.get("provider") == "audio2face":
        raise Invalid(PROVIDERS[-1]["detail"])
    current = preferences(con, pid)
    new = dict(current)
    for key, allowed in PREF_VALUES.items():
        if key in data:
            if data[key] not in allowed:
                raise Invalid(f"“{data[key]}” is not a choice for {key.replace('_', ' ')}. The choices are: {', '.join(allowed)}.")
            new[key] = data[key]
    if "auto_resource" in data:
        if not isinstance(data["auto_resource"], bool):
            raise Invalid("Automatic resource allocation is on or off.")
        new["auto_resource"] = data["auto_resource"]
    con.execute("""INSERT INTO visual_prefs(person_id,provider,video,quality,reduced_motion,auto_resource,updated_at,updated_by) VALUES(?,?,?,?,?,?,?,?)
                   ON CONFLICT(person_id) DO UPDATE SET provider=excluded.provider, video=excluded.video, quality=excluded.quality, reduced_motion=excluded.reduced_motion,
                   auto_resource=excluded.auto_resource, updated_at=excluded.updated_at, updated_by=excluded.updated_by""",
                (pid, new["provider"], new["video"], new["quality"], new["reduced_motion"], 1 if new["auto_resource"] else 0, now(), actor))
    changed = [k for k in new if new[k] != current[k]]
    if changed:
        activity_service.record(con, actor, "visual_prefs_changed", "face", pid, f"{org_service.get_person(con, actor)['name']} changed how {_name(con, pid)}'s face is shown: " +
                                ", ".join(f"{k.replace('_', ' ')} {current[k]} to {new[k]}" for k in changed) + ".")
    return new


def _need_person(con: sqlite3.Connection, actor: str, what: str) -> None:
    if org_service.get_person(con, actor)["kind"] != "human":
        raise Forbidden(f"Only a person can {what}. An employee cannot change its own face or anyone else's.")


# --- changes to the face ----------------------------------------------------------------------------------------------

def approve(con: sqlite3.Connection, actor: str, pid: str) -> dict:
    """A person accepts the proposed face. From now on it is the one shown."""
    _need_person(con, actor, "approve a face")
    _lock(con)
    row = _row(con, pid)
    if not row:
        raise NotFound("That employee has no face yet.")
    if row["status"] == "approved":
        return _public(row, True)
    con.execute("UPDATE visual_identities SET status='approved', approved_at=?, approved_by=? WHERE person_id=? AND status='proposed'", (now(), actor, pid))
    _history(con, pid, actor, "approved", row["revision"], f"{org_service.get_person(con, actor)['name']} approved the face.", None, row["integrity"])
    activity_service.record(con, actor, "visual_identity_approved", "face", pid, f"{org_service.get_person(con, actor)['name']} approved {_name(con, pid)}'s face.")
    return _public(_row(con, pid), True)


def set_material(con: sqlite3.Connection, actor: str, pid: str, material: str) -> dict:
    """How the face is drawn: flat, glass or fluffy. The same face, so it is not a replacement."""
    _need_person(con, actor, "change a face's material")
    if material not in MATERIALS:
        raise Invalid(f"“{material}” is not a material. The choices are: {', '.join(MATERIALS)}.")
    _lock(con)
    row = _row(con, pid)
    if not row:
        raise NotFound("That employee has no face yet.")
    if row["material"] == material:
        return _public(row, True)
    fingerprint = _fingerprint(json.loads(row["definition"]), row["body_color"], row["eye_color"], row["depth"], material, row["portrait"])
    con.execute("UPDATE visual_identities SET material=?, integrity=? WHERE person_id=?", (material, fingerprint, pid))
    _history(con, pid, actor, "material_changed", row["revision"], f"Material {row['material']} to {material}. The face is the same.", _snapshot(row), fingerprint)
    activity_service.record(con, actor, "visual_material_changed", "face", pid, f"{org_service.get_person(con, actor)['name']} changed {_name(con, pid)}'s material from {row['material']} to {material}.")
    return _public(_row(con, pid), True)


def request_replacement(con: sqlite3.Connection, actor: str, pid: str, reason: str) -> dict:
    """Ask for a new face. It is the owner's decision, so this is an approval request that names this employee and the face as it is now."""
    _need_person(con, actor, "ask for a new face")
    row = _row(con, pid)
    if not row:
        raise NotFound("That employee has no face yet.")
    reason = reason.strip()
    if not reason:
        raise Invalid("Say why the face should be replaced. The reason is kept with the change.")
    return approval_service.request(con, "replace_visual_identity", f"Give {_name(con, pid)} a new face",
                                    f"{_name(con, pid)} is recognized by this face. A new one replaces it for everyone, and the old one is kept in the history. Reason: {reason[:300]}", actor,
                                    binding={"person": pid, "revision": row["revision"]})


def replacement_state(con: sqlite3.Connection, pid: str) -> dict:
    """Where a request for a new face stands: waiting for a decision, approved and not yet used, or neither. Only requests for the face as it is now count."""
    row = _row(con, pid)
    if not row:
        raise NotFound("That employee has no face yet.")
    binding = approval_service._canonical({"person": pid, "revision": row["revision"]})
    found = {"pending": None, "approved": None}
    for a in con.execute("SELECT * FROM approvals WHERE action='replace_visual_identity' AND binding=? AND consumed_at IS NULL AND revoked_at IS NULL ORDER BY id DESC", (binding,)):
        if a["expires_at"] and a["expires_at"] < now():
            continue
        slot = "pending" if a["status"] == "pending" else "approved" if a["status"] == "approved" else None
        if slot and not found[slot]:
            found[slot] = {"id": a["id"], "summary": a["summary"], "requested_at": a["requested_at"], "decided_by": a["decided_by"], "decided_at": a["decided_at"]}
    return found


def replace(con: sqlite3.Connection, actor: str, pid: str, approval_id: int) -> dict:
    """Make the new face an approved request asked for. The approval is used up by it."""
    _need_person(con, actor, "replace a face")
    _lock(con)
    row = _row(con, pid)
    if not row:
        raise NotFound("That employee has no face yet.")
    approval_service.consume(con, approval_id, "replace_visual_identity", binding={"person": pid, "revision": row["revision"]})
    revision = row["revision"] + 1
    seed = f"{uid_of(con, pid)}|face-{revision}"
    character, svg, fingerprint = _make(con, seed)
    con.execute("""UPDATE visual_identities SET status='approved', revision=?, seed=?, nonce=?, generator_revision=?, face_engine=?, contract=?, definition=?, family=?, body_color=?,
                   color_name=?, eye_color=?, material=?, depth=?, signature=?, portrait=?, integrity=?, approved_at=?, approved_by=? WHERE person_id=?""",
                (revision, seed, character.nonce, generator.GENERATOR_REVISION, engine.VERSION, engine.CONTRACT, json.dumps(character.definition, sort_keys=True), character.family,
                 character.body_color, character.color_name, character.eye_color, character.material, character.depth, character.signature, svg, fingerprint, now(), actor, pid))
    who = org_service.get_person(con, actor)["name"]
    _history(con, pid, actor, "replaced", revision, f"{who} replaced the face (approval {approval_id}).", _snapshot(row), fingerprint)
    activity_service.record(con, actor, "visual_identity_replaced", "face", pid, f"{who} replaced {_name(con, pid)}'s face (revision {revision}). The old face is kept in the history.")
    return _public(_row(con, pid), True)


# --- checking and recovering ------------------------------------------------------------------------------------------

def verify(con: sqlite3.Connection, pid: str) -> dict:
    """Is the stored face whole? Returns {ok, problems}. Each problem says what is wrong; nothing is changed."""
    row = _row(con, pid)
    if not row:
        return {"ok": False, "problems": ["there is no face stored for this employee"]}
    problems = []
    try:
        defn = json.loads(row["definition"])
    except ValueError as err:
        return {"ok": False, "problems": [f"the stored definition is not readable ({err})"]}
    for issue in geometry.check(defn, strict=False):
        problems.append(f"definition: {issue}")
    for label, colour in (("body colour", row["body_color"]), ("eye colour", row["eye_color"])):
        if not portrait.HEX.match(colour or ""):
            problems.append(f"{label} is not #rrggbb")
    if row["material"] not in MATERIALS:
        problems.append(f"material {row['material']!r} is not known")
    if not problems:
        expected = portrait.portrait_svg(defn, row["body_color"], row["eye_color"])
        if row["portrait"] != expected:
            problems.append("the neutral portrait is missing or does not match the definition")
        if row["integrity"] != _fingerprint(defn, row["body_color"], row["eye_color"], row["depth"], row["material"], row["portrait"]):
            problems.append("the integrity fingerprint does not match what is stored")
    return {"ok": not problems, "problems": problems}


def repair(con: sqlite3.Connection, actor: str, pid: str) -> dict:
    """Rebuild what is only derived, and prove it is the same face. Two ways are tried in turn: redraw the still from the stored definition, or make the face again from its seed with the
    generator revision that made it. A way is accepted only if its result has exactly the fingerprint the face was stored with. If neither does, nothing is changed and the problems are
    reported: something other than derived data was altered, and the way out is a backup. A repair can never make a new face."""
    _lock(con)
    row = _row(con, pid)
    if not row:
        raise NotFound("That employee has no face yet.")
    before = verify(con, pid)
    if before["ok"]:
        return {"ok": True, "repaired": False, "problems": []}

    def stored():
        return json.loads(row["definition"]), row["body_color"], row["eye_color"], row["depth"], row["family"]

    def again():
        if row["generator_revision"] != generator.GENERATOR_REVISION:
            raise ValueError(f"it was made by generator {row['generator_revision']} and this is {generator.GENERATOR_REVISION}")
        c = generator.character_from(row["seed"], row["nonce"])
        if not c:
            raise ValueError("the seed no longer gives a valid face")
        return c.definition, c.body_color, c.eye_color, c.depth, c.family

    tried = []
    for how, source in (("the still redrawn from the stored definition", stored), ("the face made again from its seed", again)):
        try:
            defn, body, eyes, depth, family = source()
            svg = portrait.portrait_svg(defn, body, eyes)
        except ValueError as err:
            tried.append(f"{how}: {err}")
            continue
        if _fingerprint(defn, body, eyes, depth, row["material"], svg) != row["integrity"]:
            tried.append(f"{how}: it does not match the fingerprint the face was stored with")
            continue
        con.execute("UPDATE visual_identities SET definition=?, body_color=?, eye_color=?, depth=?, family=?, portrait=? WHERE person_id=?", (json.dumps(defn, sort_keys=True), body, eyes, depth, family, svg, pid))
        after = verify(con, pid)
        _history(con, pid, actor, "repaired", row["revision"], f"{how}. Was wrong: {'; '.join(before['problems'])}", None, row["integrity"])
        activity_service.record(con, actor, "visual_identity_repaired", "face", pid, f"{_name(con, pid)}'s face was repaired ({how}). It is the same face.")
        return {"ok": after["ok"], "repaired": True, "how": how, "problems": after["problems"]}
    return {"ok": False, "repaired": False, "problems": before["problems"] + tried + ["Restore the database from a backup: see docs/runbooks/backup-recovery.md."]}
