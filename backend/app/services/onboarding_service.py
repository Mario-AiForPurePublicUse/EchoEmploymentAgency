"""Adding an agent to the organization, and onboarding it.

Onboarding has two halves.

Automatic, done here the moment the agent is added:
- the base abilities every agent has (policy.BASE_ABILITIES), and
- a briefing about the organization, written into the agent's memory from what is true right now.

Work for the team, opened here as tasks and done by them afterwards: bringing the new agent up to date and giving
it the abilities its job needs (edited on its profile). The agent starts Offline: nothing runs it until a model is connected.
"""
import re
import sqlite3

from app.core import config, policy
from app.core.errors import Conflict, Invalid
from app.core.util import task_key
from app.schemas.task import TaskIn
from app.services import activity_service, memory_service, model_service, org_service, task_service

COLORS = ("#7A4CC2", "#B3541E", "#1F6F8B", "#8A5300", "#2F5F9E", "#B3321B", "#0F6F6A", "#6B3FB5")


def _slug(con: sqlite3.Connection, name: str) -> str:
    base = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "agent"
    taken = {r["id"] for r in con.execute("SELECT id FROM people")}
    pid, n = base, 2
    while pid in taken:
        pid, n = f"{base}-{n}", n + 1
    return pid


def briefing(con: sqlite3.Connection, pid: str) -> list[str]:
    """What a new agent is told about the organization. Every line is built from the data as it is now."""
    me = org_service.get_person(con, pid)
    people = [p for p in org_service.list_people(con) if p["origin"] == "internal"]
    by_id = {p["id"]: p for p in people}
    owner = next(p for p in people if p["reports_to"] is None)
    manager = by_id.get(config.MANAGER)
    boss = by_id[me["reports_to"]]
    team = [p for p in people if p["reports_to"] == pid]
    lines = [
        f"Echo Employment Agency is owned by {owner['name']} ({owner['job_title']})." + (f" {manager['name']} is the project manager." if manager and manager["id"] != owner["id"] else ""),
        f"The organization has {len(people)} people: " + "; ".join(f"{p['name']}, {p['job_title']} ({p['rank']}, {p['employee_type']})" for p in people) + ".",
        "Who reports to whom: " + "; ".join(f"{p['name']} reports to {by_id[p['reports_to']]['name']}" for p in people if p["reports_to"]) + ".",
        f"You are {me['name']}, {me['job_title']} ({me['rank']}). You report to {boss['name']}." + (f" {', '.join(t['name'] for t in team)} report to you." if team else ""),
        "The levels, from the top: " + ", ".join(policy.RANKS) + ". What each level may do has not been described yet.",
        "Work is tracked as tasks with unique IDs. A task is Requested, then Active. It can be Blocked, always with a reason. It goes In Review, checked by someone other than its owner, and then Completed.",
        f"Ask {owner['name']} for approval before you: " + "; ".join(a[0].lower() + a[1:] for a in policy.SENSITIVE_ACTIONS.values()) + ". An approval can be used once.",
        f"Conversations are private to the people in them unless they are shared. Your private memory can be read only by you and {boss['name']}.",
    ]
    return lines


def add_agent(con: sqlite3.Connection, actor: str, *, name: str, job_title: str, rank: str, reports_to: str, model_id: str | None = None, summary: str = "") -> dict:
    name = name.strip()
    if rank not in policy.RANKS:
        raise Invalid(f"Level must be one of: {', '.join(policy.RANKS)}.")
    if rank == "Owner":
        raise Invalid("There is one Owner. Choose C-Suite or below for a new agent.")
    if con.execute("SELECT 1 FROM people WHERE lower(name)=lower(?)", (name,)).fetchone():
        raise Conflict(f"There is already someone called {name}. Choose another name.")
    boss = org_service.get_person(con, reports_to)           # raises if there is no such person
    if boss["origin"] == "external":
        raise Invalid(f"{boss['name']} is an external assistant, so no one in Echo can report to it.")
    if model_id is None:
        model_id = boss["model_id"] or org_service.get_person(con, config.MANAGER)["model_id"]
    if model_id:
        model_service.check_selectable(con, model_id)
    pid = _slug(con, name)
    n_agents = con.execute("SELECT COUNT(*) FROM people WHERE kind='agent'").fetchone()[0]
    org_service.create_person(con, id=pid, name=name, kind="agent", job_title=job_title, rank=rank, reports_to=reports_to, permissions=list(policy.BASE_ABILITIES),
                              status="offline", summary=summary, color=COLORS[n_agents % len(COLORS)], model_id=model_id, actor=actor)
    notes = briefing(con, pid)
    for text in notes:
        memory_service.add(con, pid, "shared", "fact", text, actor, source="onboarding", quiet=True)
    owner = reports_to if boss["kind"] == "agent" else config.MANAGER
    reviewer = config.OWNER if owner != config.OWNER else None
    parent = task_service.create_task(con, TaskIn(
        title=f"Onboard {name}", priority="normal", owner_id=owner, reviewer_id=reviewer,
        description=f"{name} was added as {job_title} ({rank}), reporting to {boss['name']}. The base abilities and a briefing on the organization were added automatically. "
                    f"Now the team fine-tunes {name}: brings them up to date and gives them the abilities their job needs."), actor)
    for title in (f"Bring {name} up to date on current work and decisions", f"Give {name} their abilities: edit the Abilities on their profile",
                  f"Check that {name} can do the work of a {job_title}"):
        task_service.create_task(con, TaskIn(title=title, owner_id=owner, reviewer_id=reviewer, parent_id=parent["id"]), actor)
    con.execute("UPDATE people SET onboarding_task=? WHERE id=?", (parent["id"], pid))
    activity_service.record(con, actor, "agent_onboarded", "person", pid,
                            f"{name} was onboarded: base abilities given, {len(notes)} notes on the organization added to their memory, and {task_key(parent['id'])} opened for the team to fine-tune them.")
    return org_service.get_person(con, pid)
