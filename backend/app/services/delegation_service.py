"""Delegation: one employee (or a person) asks another employee to do a piece of work.

A delegation is a record and a job. It can only narrow authority, never widen it:
- the requester must be a person, or an Active employee who has the delegate tool and is marked as able to delegate;
- the tools, the knowledge and the budget handed down must each be inside what the assignee has, and inside what the requester has;
- the work stays inside the product both of them may access;
- it cannot go back up the chain (no loops), cannot nest deeper than policy.MAX_DELEGATION_DEPTH, cannot fan out past
  policy.MAX_DELEGATION_FANOUT children from one parent, and cannot keep more than policy.MAX_OPEN_PER_ROOT pieces open under one request;
- work that needs the owner waits for an approval that only a person can decide.
"""
import json
import secrets
import sqlite3

from app.core import policy
from app.core.errors import Conflict, Forbidden, Invalid, NotFound
from app.core.util import now
from app.services import activity_service, approval_service, employee_service, harness_service, job_service, org_service


EXTERNAL_TOOLS = {"run_commands", "write_files"}         # tools whose effects can reach outside Echo, so an uncertain outcome must be reconciled before a retry


def _row(con: sqlite3.Connection, did: int) -> sqlite3.Row:
    row = con.execute("SELECT * FROM delegations WHERE id=?", (did,)).fetchone()
    if row is None:
        raise NotFound("There is no delegation with that number.")
    return row


def view(con: sqlite3.Connection, row: sqlite3.Row) -> dict:
    d = dict(row)
    d["tools"], d["data_scope"] = json.loads(d["tools"]), json.loads(d["data_scope"])
    job = con.execute("SELECT state FROM jobs WHERE id=?", (d["job_id"],)).fetchone() if d["job_id"] else None
    d["job_state"] = job["state"] if job else None
    return d


def get(con: sqlite3.Connection, did: int) -> dict:
    return view(con, _row(con, did))


def list_delegations(con: sqlite3.Connection, limit: int = 100) -> list[dict]:
    return [view(con, r) for r in con.execute("SELECT * FROM delegations ORDER BY id DESC LIMIT ?", (limit,))]


def _chain(con: sqlite3.Connection, parent: sqlite3.Row | None) -> list[str]:
    """Everyone who has asked for this work so far, nearest first."""
    out = []
    while parent is not None:
        out.append(parent["requested_by"])
        parent = con.execute("SELECT * FROM delegations WHERE id=?", (parent["parent_delegation_id"],)).fetchone() if parent["parent_delegation_id"] else None
    return out


def delegate(con: sqlite3.Connection, requested_by: str, assigned_to: str, objective: str, *, parent_task_id: int | None = None, parent_delegation_id: int | None = None,
             product_id: str | None = None, tools: list[str] | None = None, data_scope: list[str] | None = None, priority: str = "normal", deadline: str | None = None,
             deliverable: str = "", verification: str = "", budget_tokens: int | None = None, needs_approval: bool = False, workload: int = 4,
             idempotency_key: str | None = None) -> dict:
    from app.services import product_service
    if not objective.strip():
        raise Invalid("Say what the objective is.")
    if idempotency_key:                                      # the same request again returns the delegation it already made, with no second record or approval
        seen = con.execute("SELECT delegation_id FROM jobs WHERE idempotency_key=?", (f"delegation:{idempotency_key}",)).fetchone()
        if seen and seen["delegation_id"]:
            return get(con, seen["delegation_id"])
    if requested_by == assigned_to:
        raise Invalid("Nobody can delegate work to themselves.")
    by, to = employee_service.get(con, requested_by), employee_service.get(con, assigned_to)
    if to["kind"] != "agent" or not to["has_record"]:
        raise Invalid("Work is delegated to an AI employee.")
    if by["kind"] == "agent":
        harness_service.authorize(con, requested_by, "delegate")
        if not by["can_delegate"]:
            raise Forbidden(f"{by['name']} has not been given the authority to delegate.")
    employee_service.require_working(con, assigned_to)
    if parent_delegation_id is None and by["kind"] == "agent":      # an employee passing work on is always part of the request it was given: it cannot start a fresh chain to dodge the limits
        open_one = con.execute("SELECT id FROM delegations WHERE assigned_to=? AND state='queued' ORDER BY id DESC LIMIT 1", (requested_by,)).fetchone()
        parent_delegation_id = open_one["id"] if open_one else None
    parent = _row(con, parent_delegation_id) if parent_delegation_id else None
    if parent and parent["assigned_to"] != requested_by:
        raise Forbidden("Only the person the work was delegated to can delegate part of it onward.")
    if assigned_to in _chain(con, parent) or (parent and assigned_to == parent["requested_by"]):
        raise Invalid(f"{to['name']} is already above this request in the chain, so this would loop.")
    depth = parent["depth"] + 1 if parent else 0
    if depth >= policy.MAX_DELEGATION_DEPTH:
        raise Invalid(f"Work cannot be passed on more than {policy.MAX_DELEGATION_DEPTH} times.")
    root = parent["root_id"] if parent else None
    siblings = (con.execute("SELECT COUNT(*) FROM delegations WHERE parent_delegation_id=? AND state IN ('proposed','queued')", (parent["id"],)).fetchone()[0] if parent
                else con.execute("SELECT COUNT(*) FROM delegations WHERE requested_by=? AND parent_delegation_id IS NULL AND parent_task_id IS ? AND state IN ('proposed','queued')", (requested_by, parent_task_id)).fetchone()[0])
    if siblings >= policy.MAX_DELEGATION_FANOUT:
        raise Invalid(f"At most {policy.MAX_DELEGATION_FANOUT} pieces of work can be open from one request.")
    if root and con.execute("SELECT COUNT(*) FROM delegations WHERE root_id=? AND state IN ('proposed','queued')", (root,)).fetchone()[0] >= policy.MAX_OPEN_PER_ROOT:
        raise Invalid(f"This request already has {policy.MAX_OPEN_PER_ROOT} pieces of work open.")

    tools = employee_service.check_tools(tools if tools is not None else [])
    allowed_tools = set(to["tools"]) & (set(by["tools"]) if by["kind"] == "agent" else set(policy.TOOLS))
    if "delegate" in tools and depth + 1 >= policy.MAX_DELEGATION_DEPTH:
        raise Invalid("The delegate tool cannot be handed to work at the deepest level.")
    if not set(tools) <= allowed_tools:
        raise Forbidden(f"These tools are beyond what {to['name']} or {by['name']} has: {', '.join(sorted(set(tools) - allowed_tools))}.")
    data_scope = list(dict.fromkeys(data_scope or []))
    allowed_scopes = set(to["knowledge_scopes"]) & (set(by["knowledge_scopes"]) if by["kind"] == "agent" else set(to["knowledge_scopes"]))
    if not set(data_scope) <= allowed_scopes:
        raise Forbidden(f"This knowledge scope is beyond what {to['name']} or {by['name']} may read: {', '.join(sorted(set(data_scope) - allowed_scopes))}.")
    if product_id:
        product_service.get(con, product_id)
        for who in (requested_by, assigned_to):
            if not product_service.can_access(con, who, product_id):
                raise Forbidden(f"{org_service.get_person(con, who)['name']} does not have access to that product.")
    if parent and parent["budget_tokens"] is not None and budget_tokens is None:
        raise Invalid("The request has a token budget, so the work passed on needs one too.")
    if budget_tokens is not None:
        if not isinstance(budget_tokens, int) or budget_tokens <= 0:
            raise Invalid("A token budget is a whole number above zero.")
        if parent and parent["budget_tokens"] is not None:
            spent = con.execute("SELECT COALESCE(SUM(budget_tokens),0) FROM delegations WHERE parent_delegation_id=? AND state<>'cancelled'", (parent["id"],)).fetchone()[0]
            if spent + budget_tokens > parent["budget_tokens"]:
                raise Forbidden(f"That is more than the {parent['budget_tokens'] - spent} tokens left of the request's budget.")
    if priority not in policy.PRIORITIES:
        raise Invalid("Priority is low, normal, high or critical.")
    correlation = (con.execute("SELECT correlation_id FROM delegations WHERE id=?", (parent["id"],)).fetchone()["correlation_id"] if parent else secrets.token_hex(8))

    approval = None
    if needs_approval:
        approval = approval_service.request(con, "approve_delegation", f"{by['name']} asks {to['name']}: {objective[:90]}", deliverable or objective, requested_by, parent_task_id,
                                            binding={"assigned_to": assigned_to, "objective": objective, "tools": sorted(tools), "scope": sorted(data_scope), "budget": budget_tokens, "product": product_id})
    cur = con.execute("""INSERT INTO delegations(requested_by,assigned_to,objective,parent_task_id,parent_delegation_id,depth,product_id,correlation_id,tools,data_scope,priority,deadline,
                         deliverable,verification,budget_tokens,approval_status,approval_id,state,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                      (requested_by, assigned_to, objective.strip(), parent_task_id, parent["id"] if parent else None, depth, product_id, correlation, json.dumps(sorted(tools)),
                       json.dumps(sorted(data_scope)), priority, deadline, deliverable, verification, budget_tokens, "pending" if approval else "not_required",
                       approval["id"] if approval else None, "proposed", now()))
    did = cur.lastrowid
    con.execute("UPDATE delegations SET root_id=? WHERE id=?", (root or did, did))
    job = job_service.enqueue(con, employee_id=assigned_to, channel="execution", kind="delegated", created_by=requested_by, title=objective[:120], workload=workload,
                              correlation_id=correlation, delegation_id=did, depth=depth, approval_id=approval["id"] if approval else None, task_id=parent_task_id, product_id=product_id,
                              idempotency_key=f"delegation:{idempotency_key}" if idempotency_key else None,
                              external_effect=bool(set(tools) & EXTERNAL_TOOLS),
                              payload={"objective": objective, "tools": sorted(tools), "scope": sorted(data_scope), "deliverable": deliverable, "verification": verification, "budget_tokens": budget_tokens})
    con.execute("UPDATE delegations SET job_id=?, state=? WHERE id=?", (job["id"], "queued", did))
    activity_service.record(con, requested_by, "delegated", "delegation", did, f"{by['name']} asked {to['name']} to: {objective[:120]}" + (" (waiting for approval)" if approval else ""))
    return get(con, did)
