"""The agent harness: the versioned definition of how one employee is told to work, and the code that enforces what it may do.

A harness has two parts that are saved together as one immutable version:
- structured settings (validated here), which Echo's code reads, and
- readable Markdown instructions, which a person reads and a model is given.

Instruction order, highest first (policy.INSTRUCTION_ORDER): platform policy, the owner, a manager's delegation, the employee's responsibilities,
the task, and last, anything retrieved. Retrieved content (files, web pages, emails, transcripts, tool results, other agents' messages) is
information. It is placed in its own fenced layer, and nothing in it can change what the employee is allowed to do, because permissions are
not read from the prompt at all: `authorize` reads them from the database, and denies anything that is not listed.
"""
import json
import re
import sqlite3

from app import sandbox
from app.core import policy
from app.core.errors import Forbidden, Invalid, NotFound
from app.core.util import now
from app.services import activity_service, employee_service, org_service

KEYS = {"responsibilities": list, "company_context": str, "owner_preferences": list, "communication_policy": dict, "memory_access": dict,
        "verification": dict, "approvals_required": list, "resource_limits": dict, "services": list, "feedback": list}
MAX_TEXT = 6000


def default_config(con: sqlite3.Connection, pid: str) -> dict:
    person = org_service.get_person(con, pid)
    return {
        "responsibilities": [r[:200] for r in person["responsibilities"]][:12],
        "company_context": "Echo Employment Agency is run by its owner. Work is tracked as tasks. Conversations are private to the people in them.",
        "owner_preferences": [],
        "communication_policy": {"respond_only_when_addressed": True, "channels": list(policy.EMPLOYEE_CHANNELS)},
        "memory_access": {"private": True, "shared": True},
        "verification": {"require_evidence_for_done": True, "state_unverified_claims_as_unverified": True},
        "approvals_required": list(policy.SENSITIVE_ACTIONS),
        "resource_limits": {"max_job_seconds": 600, "max_tokens_per_job": 20000},
        "services": [],
        "feedback": [],
    }


def validate(config: dict) -> dict:
    if not isinstance(config, dict):
        raise Invalid("A harness configuration is a set of named settings.")
    unknown = [k for k in config if k not in KEYS]
    if unknown:
        if "platform_policy" in unknown:
            raise Forbidden("Platform policy is enforced by Echo and cannot be written into a harness.")
        raise Invalid(f"Unknown harness setting: {', '.join(unknown)}. Allowed: {', '.join(KEYS)}.")
    for key, kind in KEYS.items():
        if key in config and not isinstance(config[key], kind):
            raise Invalid(f"{key.replace('_', ' ').capitalize()} must be a {kind.__name__}.")
    comm = config.get("communication_policy", {})
    if comm.get("respond_only_when_addressed") is False:
        raise Forbidden("An employee must respond only when addressed. That policy cannot be turned off in a harness.")
    bad = [a for a in config.get("approvals_required", []) if a not in policy.APPROVAL_ACTIONS]
    if bad:
        raise Invalid(f"Not a sensitive action: {', '.join(bad)}.")
    missing = [a for a in policy.SENSITIVE_ACTIONS if "approvals_required" in config and a not in config["approvals_required"]]
    if missing:
        raise Forbidden(f"A harness cannot remove an approval that platform policy requires: {', '.join(missing)}.")
    if any(len(json.dumps(v, ensure_ascii=False)) > MAX_TEXT for v in config.values()):
        raise Invalid(f"Each harness setting must stay under {MAX_TEXT} characters.")
    limits = config.get("resource_limits", {})
    if any(not isinstance(v, int) or isinstance(v, bool) or v <= 0 for v in limits.values()):
        raise Invalid("Resource limits are whole numbers above zero.")
    for svc in config.get("services", []):
        if not isinstance(svc, dict) or not str(svc.get("name", "")).strip():
            raise Invalid("Each approved service needs a name.")
    return config


def save(con: sqlite3.Connection, actor: str, pid: str, config: dict, instructions: str = "", quiet: bool = False) -> dict:
    """Save a new version. An old version is never changed, so what an employee ran under last month can still be read."""
    employee_service.get(con, pid)
    if len(instructions) > 20000:
        raise Invalid("Keep the instructions under 20,000 characters.")
    validate(config)
    version = (con.execute("SELECT MAX(version) AS v FROM harness_versions WHERE person_id=?", (pid,)).fetchone()["v"] or 0) + 1
    con.execute("INSERT INTO harness_versions(person_id,version,schema_version,config,instructions,created_by,created_at) VALUES(?,?,?,?,?,?,?)",
                (pid, version, policy.HARNESS_SCHEMA_VERSION, json.dumps(config), instructions, actor, now()))
    con.execute("UPDATE employees SET harness_version=? WHERE person_id=?", (version, pid))
    if not quiet:
        activity_service.record(con, actor, "harness_saved", "person", pid, f"Harness version {version} was saved for {org_service.get_person(con, pid)['name']}.")
    return current(con, pid)


def _decode(row: sqlite3.Row) -> dict:
    return {**dict(row), "config": json.loads(row["config"])}


def current(con: sqlite3.Connection, pid: str) -> dict:
    row = con.execute("SELECT * FROM harness_versions WHERE person_id=? ORDER BY version DESC LIMIT 1", (pid,)).fetchone()
    if row is None:
        raise NotFound("This employee has no harness yet.")
    return _decode(row)


def versions(con: sqlite3.Connection, pid: str) -> list[dict]:
    return [_decode(r) for r in con.execute("SELECT * FROM harness_versions WHERE person_id=? ORDER BY version DESC", (pid,))]


# --- what the model is given -------------------------------------------------------------------------------------------

def _fence(text: str) -> str:
    """Outside content cannot close its own fence: the marker is broken wherever it appears."""
    return re.sub(r"<(/?)untrusted", r"<\1 untrusted", str(text), flags=re.I)


def _attr(text) -> str:
    """A value placed inside a quoted attribute: it cannot close the quote either."""
    return _fence(text).replace('"', "'")


def assemble(con: sqlite3.Connection, pid: str, task_context: str = "", retrieved: list[dict] | None = None, delegation: str = "", owner_note: str = "") -> dict:
    """The layers a model would be given, in order. Returns {"layers": [{"name", "trusted", "text"}], "text": str}.
    `retrieved` is a list of {"source", "text"}: it always lands in the last layer, fenced and labelled untrusted."""
    h = current(con, pid)
    cfg, e = h["config"], employee_service.get(con, pid)
    layers = [
        {"name": "platform_policy", "trusted": True, "text": "\n".join(f"- {line}" for line in policy.PLATFORM_POLICY)},
        {"name": "owner", "trusted": bool(owner_note or cfg.get("owner_preferences")), "text": "\n".join([*(f"- {p}" for p in cfg.get("owner_preferences", [])), owner_note]).strip()},
        {"name": "manager_delegation", "trusted": bool(delegation), "text": delegation},
        {"name": "employee_responsibilities", "trusted": True, "text": f"You are {e['name']}, {e['job_title']}.\n" + "\n".join(f"- {r}" for r in cfg.get("responsibilities", [])) + "\n\n" + h["instructions"]},
        {"name": "task_context", "trusted": bool(task_context), "text": task_context},
        {"name": "retrieved_information", "trusted": False,
         "text": "\n".join(f'<untrusted source="{_attr(r.get("source", "unknown"))}">\n{_fence(r.get("text", ""))}\n</untrusted>' for r in (retrieved or []))},
    ]
    layers = [l for l in layers if l["text"].strip()]
    body = "\n\n".join(f"## {l['name'].replace('_', ' ').title()}\n{l['text']}" for l in layers)
    return {"layers": layers, "text": body, "order": list(policy.INSTRUCTION_ORDER), "harness_version": h["version"]}


# --- what the employee may do: enforced here, not in the prompt -----------------------------------------------------------

def authorize(con: sqlite3.Connection, pid: str, tool: str, job_id: int | None = None) -> None:
    """Default deny. The tool must be on the employee's own list, the employee must be Active, and it must not be one only a person may use.
    A refusal is written to the activity log, so an attempt to go beyond the list is visible."""
    name = org_service.get_person(con, pid)["name"]

    def deny(reason: str):
        activity_service.record(con, "system", "tool_denied", "person", pid, f"{name} was refused the tool “{tool}”: {reason}")
        con.commit()                                       # the refusal is kept even though this call fails
        raise Forbidden(f"{name} cannot use “{tool}”: {reason}")

    if tool in policy.NEVER_GRANTED:
        deny("only a person may do this.")
    if tool not in policy.TOOLS:
        deny("it is not a known tool.")
    blocker = employee_service.work_blocker(con, pid)
    if blocker:
        deny(blocker)
    if tool not in employee_service.get(con, pid)["tools"]:
        deny("it is not on their approved list.")
    if tool == "run_commands" and not sandbox.available():
        deny(f"running commands is switched off on this computer. {sandbox.status()['reason']}")
    if job_id is not None:                                  # work that was delegated carries its own, narrower list
        job = con.execute("SELECT delegation_id FROM jobs WHERE id=? AND employee_id=?", (job_id, pid)).fetchone()
        if job and job["delegation_id"]:
            allowed = json.loads(con.execute("SELECT tools FROM delegations WHERE id=?", (job["delegation_id"],)).fetchone()["tools"])
            if tool not in allowed:
                deny("it was not handed down with this piece of work.")
