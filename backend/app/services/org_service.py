"""The organization: people, profiles and the reporting chart.

The chart is built from `reports_to`, so adding a person who reports to someone adds a box under them.
Nothing here lists specific people; Krish and Claude Krish are only rows in the people table.
"""
import base64
import json
import re
import sqlite3
from collections import defaultdict

from app.core import config, policy
from app.core.errors import Invalid, NotFound
from app.services import activity_service

PICTURE = re.compile(r"^data:image/(png|jpeg|webp);base64,([A-Za-z0-9+/=]+)$")
PICTURE_MAGIC = {"png": b"\x89PNG", "jpeg": b"\xff\xd8\xff", "webp": b"RIFF"}
PICTURE_LIMIT = 150_000       # characters of the data URL, about 110 KB of image
EDITABLE = ("name", "job_title", "rank", "status", "responsibilities", "permissions", "summary", "reports_to", "color", "fields", "voice")
COLOR = re.compile(r"^#[0-9A-Fa-f]{6}$")
MAX_FIELDS = 12


def _person(row: sqlite3.Row) -> dict:
    d = dict(row)
    d["responsibilities"] = json.loads(d["responsibilities"])
    d["permissions"] = json.loads(d["permissions"])
    d["fields"] = json.loads(d["fields"])
    d["voice"] = {**policy.VOICE_DEFAULT, **json.loads(d["voice"])}
    d["email"] = config.support_address() if d["kind"] == "agent" and d["origin"] == "internal" else ""        # every Echo agent is linked with the one support mailbox
    d["employee_type"] = "External Agent" if d["origin"] == "external" else policy.EMPLOYEE_TYPES[d["kind"]]
    d["status_label"] = policy.PRESENCE[d["status"]]
    d["rank_order"] = policy.RANKS.index(d["rank"])
    return d


def _who(con: sqlite3.Connection, pid: str) -> str:
    row = con.execute("SELECT name FROM people WHERE id=?", (pid,)).fetchone()
    return row["name"] if row else pid


def _with_lifecycle(con: sqlite3.Connection, people: list[dict]) -> list[dict]:
    """The owner's decision about each AI employee (Draft, Approved, Active, ...). A person or an external assistant is always Active."""
    found = {r["person_id"]: r["lifecycle"] for r in con.execute("SELECT person_id, lifecycle FROM employees")}
    for p in people:
        p["lifecycle"] = found.get(p["id"], "active")
    return people


def list_people(con: sqlite3.Connection) -> list[dict]:
    return sorted(_with_lifecycle(con, [_person(r) for r in con.execute("SELECT * FROM people")]), key=lambda p: (p["rank_order"], p["name"]))


def get_person(con: sqlite3.Connection, pid: str) -> dict:
    row = con.execute("SELECT * FROM people WHERE id=?", (pid,)).fetchone()
    if row is None:
        raise NotFound(f"There is no one called {pid}.")
    return _with_lifecycle(con, [_person(row)])[0]


def org_tree(con: sqlite3.Connection) -> list[dict]:
    """The chart from the top down: [{'id': ..., 'reports': [...]}]. Anyone who reports to someone sits under them."""
    people = [p for p in list_people(con) if p["origin"] == "internal"]       # linked external assistants have their own section
    known = {p["id"] for p in people}
    children, roots = defaultdict(list), []
    for p in people:
        (children[p["reports_to"]] if p["reports_to"] in known else roots).append(p)

    def build(p: dict, above: frozenset) -> dict:
        return {"id": p["id"], "reports": [build(c, above | {p["id"]}) for c in children[p["id"]] if c["id"] not in above]}

    return [build(r, frozenset({r["id"]})) for r in roots]


def _reports_under(con: sqlite3.Connection, pid: str) -> set[str]:
    found, queue = set(), [pid]
    while queue:
        for r in con.execute("SELECT id FROM people WHERE reports_to=?", (queue.pop(),)):
            if r["id"] not in found:
                found.add(r["id"])
                queue.append(r["id"])
    return found


def _voice(v: dict) -> dict:
    """A voice setting, checked. It says how someone sounds; it never touches what they know, can do or answer for."""
    merged = {**policy.VOICE_DEFAULT, **{k: v[k] for k in policy.VOICE_DEFAULT if k in v}}
    if merged["provider"] not in policy.VOICE_PROVIDERS:
        raise Invalid(f"Voice provider must be one of: {', '.join(policy.VOICE_PROVIDERS)}.")
    if merged["tone"] not in policy.VOICE_TONES or merged["style"] not in policy.VOICE_STYLES:
        raise Invalid("Choose a tone and a communication style from the lists.")
    if not re.fullmatch(r"[a-z]{2,3}(-[A-Za-z0-9]{2,8})*", str(merged["language"])):
        raise Invalid("Language must look like en-US or en-GB.")
    try:
        merged["speed"] = round(float(merged["speed"]), 2)
    except (TypeError, ValueError):
        raise Invalid("Speaking speed must be a number between 0.5 and 2.")
    if not 0.5 <= merged["speed"] <= 2.0:
        raise Invalid("Speaking speed must be between 0.5 and 2.")
    merged["voice"] = str(merged["voice"]).strip()[:80]
    return merged


def update_profile(con: sqlite3.Connection, pid: str, actor: str, fields: dict) -> dict:
    """Change the editable parts of a profile. Rank and presence must come from the fixed lists."""
    current = get_person(con, pid)
    changes = {}
    for key, value in fields.items():
        if key not in EDITABLE:
            raise Invalid(f"{key} cannot be changed here.")
        if key == "rank" and value not in policy.RANKS:
            raise Invalid(f"Rank must be one of: {', '.join(policy.RANKS)}.")
        if key == "status" and value not in policy.PRESENCE:
            raise Invalid("Status must be Active, Away or Offline.")
        if key == "job_title" and not value.strip():
            raise Invalid("A job title cannot be empty.")
        if key == "name" and not value.strip():
            raise Invalid("A name cannot be empty.")
        if key == "color":
            if not COLOR.match(value or ""):
                raise Invalid("Choose a colour like #0E3A36: a hash sign and six letters or numbers.")
            value = value.upper()
        if key == "voice":
            value = _voice(value)
        if key == "fields":
            value = [{"label": f["label"].strip(), "value": f["value"].strip()} for f in value if f["label"].strip() or f["value"].strip()]
            if len(value) > MAX_FIELDS:
                raise Invalid(f"Keep to {MAX_FIELDS} extra details or fewer.")
            if any(not f["label"] for f in value):
                raise Invalid("Every extra detail needs a label, such as “Time zone”.")
        if key in ("responsibilities", "permissions"):
            value = [line.strip() for line in value if line.strip()]
            if len(value) > 12 or any(len(line) > 200 for line in value):
                raise Invalid(f"Keep to 12 {'responsibilities' if key == 'responsibilities' else 'abilities'} of 200 characters or fewer.")
        if key == "reports_to" and value is not None:
            if value == pid:
                raise Invalid("Nobody can report to themselves.")
            get_person(con, value)
            if value in _reports_under(con, pid):
                raise Invalid("That would make a loop: they already sit above this person.")
        if value != current[key]:
            changes[key] = value
    if not changes:
        return current
    sets = ", ".join(f"{k}=?" for k in changes)
    con.execute(f"UPDATE people SET {sets} WHERE id=?",
                (*(json.dumps(v) if k in ("responsibilities", "permissions", "fields", "voice") else v for k, v in changes.items()), pid))
    names = ", ".join(k.replace("_", " ") for k in changes)
    activity_service.record(con, actor, "profile_updated", "person", pid, f"{_who(con, actor)} updated {current['name']}'s profile ({names}).")
    return get_person(con, pid)


def set_picture(con: sqlite3.Connection, pid: str, actor: str, data_url: str) -> dict:
    current = get_person(con, pid)
    match = PICTURE.match(data_url or "")
    if not match or len(data_url) > PICTURE_LIMIT:
        raise Invalid("Use a PNG, JPEG or WebP picture of about 100 KB or less.")
    try:
        raw = base64.b64decode(match.group(2), validate=True)
    except ValueError:
        raise Invalid("That picture could not be read. Try another file.")
    if not raw.startswith(PICTURE_MAGIC[match.group(1)]):
        raise Invalid("That file is not really a picture of that type. Try another file.")
    con.execute("UPDATE people SET picture=? WHERE id=?", (data_url, pid))
    activity_service.record(con, actor, "profile_updated", "person", pid, f"{_who(con, actor)} changed {current['name']}'s picture.")
    return get_person(con, pid)


def clear_picture(con: sqlite3.Connection, pid: str, actor: str) -> dict:
    current = get_person(con, pid)
    con.execute("UPDATE people SET picture='' WHERE id=?", (pid,))
    activity_service.record(con, actor, "profile_updated", "person", pid, f"{_who(con, actor)} removed {current['name']}'s picture.")
    return get_person(con, pid)


def create_person(con: sqlite3.Connection, *, id: str, name: str, kind: str, job_title: str, rank: str, reports_to: str | None,
                  responsibilities: list[str] = (), permissions: list[str] = (), status: str = "active", summary: str = "",
                  color: str = "#6B7C78", model_id: str | None = None, actor: str = "system", register_employee: bool = True) -> dict:
    """Add someone to the organization. Not offered on any screen yet: it is how the chart grows later."""
    if rank not in policy.RANKS or kind not in policy.EMPLOYEE_TYPES or status not in policy.PRESENCE:
        raise Invalid("Rank, type or status is not one of the allowed values.")
    if reports_to is not None:
        get_person(con, reports_to)
    con.execute("INSERT INTO people(id,name,kind,job_title,rank,status,reports_to,responsibilities,permissions,summary,color,model_id) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                (id, name, kind, job_title, rank, status, reports_to, json.dumps(list(responsibilities)), json.dumps(list(permissions)), summary, color, model_id))
    activity_service.record(con, actor, "person_added", "person", id, f"{name} joined as {job_title}.")
    if kind == "agent" and register_employee:
        from app.services import employee_service
        employee_service.ensure_rows(con)                # a quick-added agent is Approved, not Active: nothing runs it until the owner activates it
        if actor != "system":                            # a person who adds an agent gives it its face too; the start-up pass covers the rest
            from app.services import face_service
            face_service.provision(con, id, "approved", actor)
    return get_person(con, id)
