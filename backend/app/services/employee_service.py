"""Employee identity, lifecycle and configuration.

An employee is a people row (name, picture, rank, who they report to, voice) plus an employees row (everything that makes an AI employee
something Echo can run). The employees row has a permanent identifier that never changes when the model, the voice or the computer changes,
and a lifecycle the owner controls: Draft, Awaiting Qualification, Awaiting Approval, Approved, Active, Paused, Maintenance, Suspended, Retired.

Three things this module keeps apart:
- Rank (people.rank) is where someone sits in the organization. Tools and limits (here) are what they may do. Neither decides the other.
- Lifecycle is the owner's decision. Availability (people.status: Active, Away, Offline) is whether they can answer right now.
- Approval and activation are separate steps. Nothing is activated while ECHO_ALLOW_ACTIVATION is off, which it is in this release.

Humans and external assistants have no employees row: they are always treated as active. Draft, suspended and retired agents cannot send
messages, join calls, take work or call a model; require_present and require_working are the two checks the rest of Echo uses.
"""
import json
import re
import secrets
import sqlite3

from app.core import config, meta, policy
from app.core.errors import Conflict, Forbidden, Invalid, NotFound
from app.core.util import now
from app.services import activity_service, org_service

BASE_TOOLS = ("send_message", "read_knowledge", "write_knowledge", "manage_tasks")
SCOPE = re.compile(r"^(shared|product:[a-z0-9][a-z0-9-]{0,39})$")
JSON_FIELDS = ("communication", "aliases", "tools", "knowledge_scopes", "resources", "qualification")
EDITABLE = ("department", "personality", "communication", "aliases", "provider", "tools", "knowledge_scopes", "resources", "privacy", "can_delegate",
            "daily_token_limit", "monthly_spend_cents")
PERSON_FIELDS = ("name", "job_title", "rank", "reports_to", "responsibilities", "summary", "voice", "color")


def _uid() -> str:
    return "EMP-" + secrets.token_hex(4).upper()


def _row(con: sqlite3.Connection, pid: str) -> sqlite3.Row | None:
    return con.execute("SELECT * FROM employees WHERE person_id=?", (pid,)).fetchone()


def _decode(row: sqlite3.Row) -> dict:
    d = dict(row)
    for key in JSON_FIELDS:
        d[key] = json.loads(d[key])
    d["can_delegate"] = bool(d["can_delegate"])
    d["lifecycle_label"] = policy.LIFECYCLE_LABEL[d["lifecycle"]]
    return d


def get(con: sqlite3.Connection, pid: str) -> dict:
    """The employee record joined to the person. A human, or an external assistant, has no record and is shown as active."""
    person = org_service.get_person(con, pid)
    row = _row(con, pid)
    if row is None:
        return {**person, "person_id": pid, "uid": "", "lifecycle": "active", "lifecycle_label": "Active", "department": "", "tools": [], "resources": [], "aliases": [],
                "knowledge_scopes": [], "communication": {}, "qualification": {"required": [], "results": {}}, "can_delegate": False, "has_record": False}
    return {**person, **_decode(row), "has_record": True, "fixture": is_fixture(pid)}


def permission_version(con: sqlite3.Connection, pid: str) -> int | None:
    """Which version of an employee's permissions this is: it rises with every recorded change (tools, scopes, resources, lifecycle). None for a person, who has no such record."""
    if _row(con, pid) is None:
        return None
    return con.execute("SELECT COALESCE(MAX(version),0) FROM employee_history WHERE person_id=?", (pid,)).fetchone()[0]


def lifecycle(con: sqlite3.Connection, pid: str) -> str:
    row = _row(con, pid)
    return row["lifecycle"] if row else "active"


def require_present(con: sqlite3.Connection, pid: str) -> None:
    """May this person be in a conversation and send text? A draft, suspended or retired employee may not."""
    state = lifecycle(con, pid)
    if state not in policy.PRESENT_STATES:
        raise Forbidden(f"{org_service.get_person(con, pid)['name']} is {policy.LIFECYCLE_LABEL[state]}, so they cannot take part in conversations.")


def is_fixture(pid: str) -> bool:
    """A test identity. Its id says so, everywhere it is shown, and it may run only reference work (see job_service.enqueue)."""
    return pid.startswith(policy.FIXTURE_PREFIX)


def work_blocker(con: sqlite3.Connection, pid: str) -> str:
    """Why this person may not do work right now, or "" if they may. This is the one rule every entry point uses: queueing and claiming a job, delegating, placing work on a
    computer, calling a model, using a tool, speaking in a call, and a worker still holding a lease. Two things must both be true for an AI employee: the owner moved them to
    Active, and activation is switched on (ECHO_ALLOW_ACTIVATION=1). With activation off, an employee who was Active before, or one restored from a backup, still does nothing.
    A person, and an assistant that runs outside Echo, are not run by Echo, so this does not apply to them."""
    row = _row(con, pid)
    if row is None:
        return ""
    name = org_service.get_person(con, pid)["name"]
    if row["lifecycle"] not in policy.WORKING_STATES:
        return f"{name} is {policy.LIFECYCLE_LABEL[row['lifecycle']]}, not Active, so they cannot do work."
    if not config.activation_enabled():
        return f"Employee activation is switched off (ECHO_ALLOW_ACTIVATION is not 1), so {name} cannot do work even though they are Active."
    if meta.emergency_stopped(con):
        return f"The emergency stop is on, so {name} cannot do work until a person resumes."
    return ""


def require_working(con: sqlite3.Connection, pid: str) -> None:
    """May this person take work, call a model or speak? Only an Active employee, and only while activation is on."""
    blocker = work_blocker(con, pid)
    if blocker:
        raise Forbidden(blocker)


def is_working(con: sqlite3.Connection, pid: str) -> bool:
    return not work_blocker(con, pid)


def list_employees(con: sqlite3.Connection) -> list[dict]:
    return [get(con, p["id"]) for p in org_service.list_people(con) if p["kind"] == "agent" and p["origin"] == "internal"]


# --- validation: one place, used by the wizard, by reconfiguration and by the harness ---------------------------------

def check_tools(tools) -> list[str]:
    tools = list(dict.fromkeys(tools or []))
    for t in tools:
        if t in policy.NEVER_GRANTED:
            raise Invalid(f"“{t}” can never be granted to an agent. {policy.NEVER_GRANTED[t]} Only a person does that.")
        if t not in policy.TOOLS:
            raise Invalid(f"“{t}” is not a tool. Choose from: {', '.join(policy.TOOLS)}.")
    return tools


def _check(con: sqlite3.Connection, key: str, value, pid: str = ""):
    if key == "tools":
        return check_tools(value)
    if key == "knowledge_scopes":
        value = list(dict.fromkeys(value or []))
        if any(not SCOPE.match(str(s)) for s in value):
            raise Invalid("Knowledge access is “shared” or “product:<product id>”.")
        return value
    if key == "provider":
        if value and value not in policy.PROVIDER_KINDS:
            raise Invalid(f"Provider must be one of: {', '.join(policy.PROVIDER_KINDS)}.")
        return value or ""
    if key == "resources":
        value = list(dict.fromkeys(value or []))
        for rid in value:
            if con.execute("SELECT 1 FROM resources WHERE id=?", (rid,)).fetchone() is None:
                raise Invalid(f"There is no computing resource called {rid}.")
        return value
    if key == "privacy":
        if value not in ("any", "local_only"):
            raise Invalid("Privacy is “any” or “local_only”.")
        return value
    if key == "aliases":
        aliases = [str(a).strip() for a in (value or []) if str(a).strip()]
        taken = {r["name"].lower() for r in con.execute("SELECT name FROM people WHERE id<>?", (pid,))}
        for other in con.execute("SELECT person_id, aliases FROM employees WHERE person_id<>?", (pid,)):
            taken |= {a.lower() for a in json.loads(other["aliases"])}
        clash = next((a for a in aliases if a.lower() in taken), None)
        if clash:
            raise Conflict(f"“{clash}” already names someone else. Choose a different alias so people are not mixed up.")
        return aliases[:8]
    if key == "can_delegate":
        return 1 if value else 0
    if key in ("daily_token_limit", "monthly_spend_cents"):
        if value in (None, ""):
            return None
        if not isinstance(value, int) or isinstance(value, bool) or value < 0:
            raise Invalid("A limit is a whole number of zero or more, or empty for no limit.")
        return value
    if key == "communication":
        if not isinstance(value, dict):
            raise Invalid("Communication preferences are a set of named settings.")
        return {str(k)[:40]: str(v)[:300] for k, v in value.items()}
    if key == "personality":
        return str(value or "")[:1500]
    if key == "department":
        return str(value or "").strip()[:80]
    return value


def _history(con: sqlite3.Connection, pid: str, actor: str, change: str, before: dict, after: dict) -> int:
    version = con.execute("SELECT config_version FROM employees WHERE person_id=?", (pid,)).fetchone()["config_version"] + 1
    con.execute("UPDATE employees SET config_version=?, updated_at=? WHERE person_id=?", (version, now(), pid))
    con.execute("INSERT INTO employee_history(person_id,version,at,actor,change,before,after) VALUES(?,?,?,?,?,?,?)",
                (pid, version, now(), actor, change, json.dumps(before, default=str), json.dumps(after, default=str)))
    return version


def history(con: sqlite3.Connection, pid: str) -> list[dict]:
    get(con, pid)
    return [{**dict(r), "before": json.loads(r["before"]), "after": json.loads(r["after"])} for r in con.execute("SELECT * FROM employee_history WHERE person_id=? ORDER BY id DESC", (pid,))]


# --- creating and changing -------------------------------------------------------------------------------------------

def ensure_rows(con: sqlite3.Connection) -> None:
    """Every internal agent has an employee record. One from an older database is Approved (the owner added it) but not Active, because nothing runs it."""
    for p in con.execute("SELECT id, model_id FROM people WHERE kind='agent' AND origin='internal' AND id NOT IN (SELECT person_id FROM employees)").fetchall():
        manager = p["id"] == config.MANAGER
        tools = list(BASE_TOOLS) + (["delegate", "draft_reply"] if manager else [])
        con.execute("INSERT INTO employees(person_id,uid,lifecycle,tools,knowledge_scopes,can_delegate,created_by,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?)",
                    (p["id"], _uid(), "approved", json.dumps(tools), json.dumps(["shared"]), 1 if manager else 0, "system", now(), now()))
        from app.services import harness_service
        harness_service.save(con, "system", p["id"], harness_service.default_config(con, p["id"]), "", quiet=True)


def require_person(con: sqlite3.Connection, actor: str, what: str) -> None:
    if org_service.get_person(con, actor)["kind"] != "human":
        raise Forbidden(f"Only a person can {what}. An employee cannot change its own authority or anyone else's.")


def create_draft(con: sqlite3.Connection, actor: str, data: dict) -> dict:
    """The employee wizard saves here. The employee exists but cannot do anything: it is a Draft."""
    require_person(con, actor, "add an employee")
    name = str(data.get("name", "")).strip()
    if not name:
        raise Invalid("A name cannot be empty.")
    if con.execute("SELECT 1 FROM people WHERE lower(name)=lower(?)", (name,)).fetchone():
        raise Conflict(f"There is already someone called {name}. Choose another name.")
    rank, boss = data.get("rank", "Agent"), data.get("reports_to")
    if rank == "Owner":
        raise Invalid("There is one Owner. Choose C-Suite or below for a new employee.")
    if not str(data.get("job_title", "")).strip():
        raise Invalid("A job title cannot be empty.")
    if boss is None or org_service.get_person(con, boss)["origin"] == "external":
        raise Invalid("Choose who this employee reports to. It must be someone in Echo.")
    from app.services import onboarding_service
    pid = onboarding_service._slug(con, name)
    n = con.execute("SELECT COUNT(*) FROM people WHERE kind='agent'").fetchone()[0]
    clean = {k: _check(con, k, data[k], pid) for k in EDITABLE if k in data}
    tools = clean.get("tools", list(BASE_TOOLS))
    org_service.create_person(con, id=pid, name=name, kind="agent", job_title=data["job_title"].strip(), rank=rank, reports_to=boss, status="offline",
                              responsibilities=[r.strip() for r in data.get("responsibilities", []) if r.strip()][:12], permissions=[policy.TOOLS[t] for t in tools],
                              summary=str(data.get("summary", ""))[:300], color=onboarding_service.COLORS[n % len(onboarding_service.COLORS)], actor=actor, register_employee=False)
    if data.get("model_id"):
        from app.services import model_service
        model_service.check_selectable(con, data["model_id"])
        con.execute("UPDATE people SET model_id=? WHERE id=?", (data["model_id"], pid))
    if data.get("voice"):
        org_service.update_profile(con, pid, actor, {"voice": data["voice"]})
    required = [t for t in data.get("qualification_required", list(policy.QUALIFICATION_TESTS)) if t in policy.QUALIFICATION_TESTS]
    con.execute("""INSERT INTO employees(person_id,uid,department,lifecycle,personality,communication,aliases,provider,tools,knowledge_scopes,resources,privacy,can_delegate,
                   daily_token_limit,monthly_spend_cents,qualification,created_by,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (pid, _uid(), clean.get("department", ""), "draft", clean.get("personality", ""), json.dumps(clean.get("communication", {})), json.dumps(clean.get("aliases", [])),
                 clean.get("provider", ""), json.dumps(tools), json.dumps(clean.get("knowledge_scopes", ["shared"])), json.dumps(clean.get("resources", [])),
                 clean.get("privacy", "any"), clean.get("can_delegate", 0), clean.get("daily_token_limit"), clean.get("monthly_spend_cents"),
                 json.dumps({"required": required, "results": {}}), actor, now(), now()))
    from app.services import face_service, harness_service
    harness_service.save(con, actor, pid, data.get("harness") or harness_service.default_config(con, pid), str(data.get("instructions", "")), quiet=True)
    face_service.provision(con, pid, "approved", actor)                    # a new employee is given its face with its record, and keeps it for good
    con.execute("INSERT INTO employee_history(person_id,version,at,actor,change,before,after) VALUES(?,?,?,?,?,?,?)",
                (pid, 1, now(), actor, "created as a draft", "{}", json.dumps({"name": name, "tools": tools})))
    activity_service.record(con, actor, "employee_drafted", "person", pid, f"{org_service.get_person(con, actor)['name']} saved a draft employee, {name}. A draft cannot do anything.")
    return get(con, pid)


def configure(con: sqlite3.Connection, actor: str, pid: str, patch: dict) -> dict:
    """Change an employee's settings. Every change is recorded with what it was before. The employee's identity, memory and history are not touched."""
    current = get(con, pid)
    if not current["has_record"]:
        raise Invalid("Only an AI employee has these settings.")
    if current["lifecycle"] == "retired":
        raise Invalid("A retired employee cannot be changed.")
    require_person(con, actor, "change an employee's settings")
    before, after, sets = {}, {}, {}
    for key in EDITABLE:
        if key in patch:
            value = _check(con, key, patch[key], pid)
            if value != current[key] and not (key == "can_delegate" and bool(value) == current[key]):
                before[key], after[key], sets[key] = current[key], value, value
    person_patch = {k: patch[k] for k in PERSON_FIELDS if k in patch and patch[k] != current.get(k)}
    if "model_id" in patch and patch["model_id"] != current["model_id"]:
        if patch["model_id"]:
            from app.services import model_service
            model_service.check_selectable(con, patch["model_id"])
        before["model_id"], after["model_id"] = current["model_id"], patch["model_id"]
        con.execute("UPDATE people SET model_id=? WHERE id=?", (patch["model_id"] or None, pid))
    if person_patch:
        for k in person_patch:
            before[k], after[k] = current.get(k), person_patch[k]
        org_service.update_profile(con, pid, actor, person_patch)
    if sets:
        marks = ", ".join(f"{k}=?" for k in sets)
        con.execute(f"UPDATE employees SET {marks} WHERE person_id=?", (*(json.dumps(v) if k in JSON_FIELDS else v for k, v in sets.items()), pid))
        if "tools" in sets:
            con.execute("UPDATE people SET permissions=? WHERE id=?", (json.dumps([policy.TOOLS[t] for t in sets["tools"]]), pid))
    if not before:
        return current
    _history(con, pid, actor, "changed " + ", ".join(k.replace("_", " ") for k in before), before, after)
    activity_service.record(con, actor, "employee_configured", "person", pid, f"{org_service.get_person(con, actor)['name']} changed {current['name']}'s " + ", ".join(k.replace("_", " ") for k in before) + ".")
    return get(con, pid)


# --- qualification ---------------------------------------------------------------------------------------------------

def record_qualification(con: sqlite3.Connection, actor: str, pid: str, test: str, state: str, method: str, note: str = "") -> dict:
    """Write down the result of one qualification test. `method` says how: simulated (a deterministic check in Echo), manual (a person watched it), automated (a real run)."""
    require_person(con, actor, "record a qualification result")
    e = get(con, pid)
    if test not in policy.QUALIFICATION_TESTS or state not in ("passed", "failed") or method not in ("simulated", "manual", "automated"):
        raise Invalid("Choose a listed test, passed or failed, and how it was run.")
    if method == "automated":
        raise Invalid("Automated qualification needs a real model, and none is connected, so it cannot be recorded.")
    if not e["has_record"]:
        raise Invalid("Only an AI employee is qualified.")
    q = e["qualification"]
    q["results"][test] = {"state": state, "method": method, "by": actor, "at": now(), "note": note[:300]}
    con.execute("UPDATE employees SET qualification=? WHERE person_id=?", (json.dumps(q), pid))
    _history(con, pid, actor, f"qualification: {test} {state} ({method})", {}, {test: q["results"][test]})
    return get(con, pid)


def qualification_complete(e: dict, *, real_only: bool = False) -> list[str]:
    """The required tests that still have no passing result. With real_only, a simulated pass does not count."""
    q = e["qualification"]
    return [t for t in q.get("required", []) if q["results"].get(t, {}).get("state") != "passed" or (real_only and q["results"][t]["method"] == "simulated")]


# --- lifecycle -------------------------------------------------------------------------------------------------------

def _human(con: sqlite3.Connection, pid: str) -> bool:
    return org_service.get_person(con, pid)["kind"] == "human"


def transition(con: sqlite3.Connection, actor: str, pid: str, to: str, note: str = "") -> dict:
    """Move an employee through its lifecycle. Only a person decides this, and each step has to be one the lifecycle allows."""
    e = get(con, pid)
    if not e["has_record"]:
        raise Invalid("Only an AI employee has a lifecycle.")
    if not _human(con, actor):
        raise Forbidden("Only a person can change an employee's lifecycle. An employee cannot approve, activate or release itself or another.")
    cur = e["lifecycle"]
    if to not in policy.LIFECYCLE_NEXT.get(cur, ()):
        raise Invalid(f"{e['name']} is {policy.LIFECYCLE_LABEL[cur]}. From there they can go to: {', '.join(policy.LIFECYCLE_LABEL[s] for s in policy.LIFECYCLE_NEXT[cur]) or 'nowhere, they are retired'}.")
    if cur == "draft" and to == "awaiting_qualification" and not e["responsibilities"]:
        raise Invalid("Write at least one responsibility before qualification.")
    if to == "awaiting_approval":
        missing = qualification_complete(e)
        if missing:
            raise Invalid(f"These qualification tests have no passing result yet: {', '.join(missing)}.")
    if to == "active":
        if not config.activation_enabled():
            raise Forbidden("Activation is switched off in this release. No model is connected, so no employee can be activated yet.")
        missing = qualification_complete(e, real_only=True)
        if missing:
            raise Invalid(f"Activation needs real, not simulated, passing results for: {', '.join(missing)}.")
        if not e["model_id"] or not e["provider"]:
            raise Invalid("Choose a provider and a model before activation.")
    stamps = ", activated_at=?, activated_by=?" if to == "active" and not e["activated_at"] else ""
    args = (to, now(), now(), actor) if stamps else (to, now())
    con.execute(f"UPDATE employees SET lifecycle=?, updated_at=?{stamps} WHERE person_id=?", (*args, pid))
    if to == "retired":
        con.execute("UPDATE employees SET retired_at=? WHERE person_id=?", (now(), pid))
    _history(con, pid, actor, f"lifecycle: {cur} to {to}", {"lifecycle": cur}, {"lifecycle": to, "note": note})
    activity_service.record_decision(con, actor, "lifecycle", "person", pid, f"{policy.LIFECYCLE_LABEL[cur]} to {policy.LIFECYCLE_LABEL[to]}", note)
    activity_service.record(con, actor, "employee_lifecycle", "person", pid, f"{org_service.get_person(con, actor)['name']} moved {e['name']} from {policy.LIFECYCLE_LABEL[cur]} to {policy.LIFECYCLE_LABEL[to]}.")
    if to not in policy.WORKING_STATES:
        from app.services import job_service
        job_service.stop_employee(con, pid, f"Employee is now {policy.LIFECYCLE_LABEL[to]}")
    if to in ("suspended", "retired"):
        _revoke_access(con, pid, to)
    return get(con, pid)


def _revoke_access(con: sqlite3.Connection, pid: str, why: str) -> None:
    """Suspending or retiring removes what the employee could reach. Their history stays."""
    con.execute("UPDATE conversation_permissions SET hear=0, context=0, speak=0, act=0, revoked_at=? WHERE person_id=? AND revoked_at IS NULL", (now(), pid))
    con.execute("UPDATE call_participants SET state='removed', left_at=? WHERE person_id=? AND state IN ('invited','joined')", (now(), pid))
    con.execute("UPDATE people SET status='offline' WHERE id=?", (pid,))
    from app.services import meeting_service
    meeting_service.revoke_everywhere(con, pid)           # also ends the person's media credentials
    activity_service.record(con, "system", "employee_access_revoked", "person", pid, f"{why}: conversation permissions, call seats and running work were revoked.")
