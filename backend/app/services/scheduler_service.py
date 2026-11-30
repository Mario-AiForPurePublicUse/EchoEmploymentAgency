"""Choosing where a piece of work runs. It never changes which model an employee uses, and never moves local work to a paid service.

The inputs are the employee's own settings (the resources it may use, its model, whether it must stay local), what the job needs (workload class,
memory, context size) and what the resources report. A resource is a candidate only if every one of these holds:
- it is approved, online (a recent heartbeat), able to run something, and in the employee's own list;
- for a model from the registry: the model is Approved or Available (never Discovered, Quarantined, Verified or Retired), the resource reports having it,
  and it has the memory and context the model needs;
- it has a free slot. Voice and text may use every slot; background work leaves the resource's reserved slots free;
- phones and other intermittent devices only take background work, because they come and go;
- a local-only employee never runs on a remote service.
Among the candidates it prefers one that already has the model loaded (so the weights are not loaded twice), then the least busy. Many employees can
share one runtime: each job carries its employee, so contexts stay separate (see intelligence.providers). If nothing qualifies, it says exactly why
for each resource, rather than trying a different model or a paid one.
"""
import sqlite3

from app.core import policy
from app.core.errors import Failure
from app.services import employee_service, model_registry_service, org_service, resource_service


def _reasons(con: sqlite3.Connection, e: dict, model: dict | None, r: dict, workload: int, min_context: int) -> list[str]:
    why = []
    if r["state"] != "approved":
        why.append(f"{r['state_label']}")
    if r["connection"] != "online":
        why.append(f"not online ({r['connection']})")
    if r["state"] == "approved" and r["kind"] != "remote_service" and not r["inference_capable"]:
        why.append("storage only, it reports no runtime")
    if e["privacy"] == "local_only" and r["kind"] == "remote_service":
        why.append("the employee must stay local")
    if r["intermittent"] and workload < 3:
        why.append("a phone cannot take real-time or interactive work")
    if r["availability"].get("paused"):
        why.append("paused by its availability policy")
    if model is not None:
        have = next((m for m in r["models"] if m["model_id"] == model["id"]), None)
        if have is None:
            why.append(f"it does not report {model['name']}")
        if model["runtimes"] and r["runtimes"] and not set(model["runtimes"]) & set(r["runtimes"]):
            why.append("no runtime in common with the model")
        if model["memory_mb"] and r["ram_mb"] is not None and r["ram_mb"] < model["memory_mb"]:
            why.append(f"{r['ram_mb']} MB of memory is less than the {model['memory_mb']} MB the model needs")
        if min_context and model["context_tokens"] and model["context_tokens"] < min_context:
            why.append(f"the model's context ({model['context_tokens']}) is smaller than the {min_context} needed")
    slots = r["concurrency"] - (r["reserve_interactive"] if workload >= 3 else 0)
    if r["running"] >= slots:
        why.append("no free slot" + (" (the rest are kept for voice and text)" if workload >= 3 and r["running"] < r["concurrency"] else ""))
    return why


def place(con: sqlite3.Connection, employee_id: str, *, workload: int = 4, min_context: int = 0) -> dict:
    """Where this employee's next job should run: {"resource_id", "model_id", "reason"}. Raises Failure("scheduler", ...) with every reason when nothing can."""
    employee_service.require_working(con, employee_id)
    e = employee_service.get(con, employee_id)
    name = org_service.get_person(con, employee_id)["name"]
    if workload not in policy.WORKLOAD:
        raise Failure("scheduler", "bad_workload", f"Workload class {workload} does not exist.", 422)
    if not e["model_id"]:
        raise Failure("scheduler", "no_model", f"{name} has no model assigned.", 409)
    registered = con.execute("SELECT 1 FROM model_registry WHERE id=?", (e["model_id"],)).fetchone()
    model = model_registry_service.get(con, e["model_id"]) if registered else None
    if model is not None and not model["schedulable"]:
        raise Failure("scheduler", "model_not_schedulable", f"{model['name']} is {model['state_label']}. Only Approved or Available models can be scheduled.", 409)
    if not e["resources"]:
        raise Failure("scheduler", "no_resource_assigned", f"{name} has no computing resource assigned.", 409)
    candidates, refused = [], {}
    for rid in e["resources"]:
        r = resource_service.get(con, rid)
        if model is None and r["kind"] != "remote_service":
            refused[rid] = ["this model is not in the registry, so it runs only on an approved remote service"]
            continue
        why = _reasons(con, e, model, r, workload, min_context)
        if model is None and e["privacy"] == "local_only":
            why.append("the employee must stay local")
        (refused.__setitem__(rid, why) if why else candidates.append(r))
    if not candidates:
        detail = "; ".join(f"{rid}: {', '.join(w)}" for rid, w in refused.items())
        raise Failure("scheduler", "no_capacity", f"No resource can take this work for {name}. {detail}", 503)
    loaded = {r["id"] for r in candidates if model and any(m["model_id"] == model["id"] and m["loaded"] for m in r["models"])}
    best = min(candidates, key=lambda r: (r["id"] not in loaded, r["running"] / r["concurrency"], r["id"]))
    return {"resource_id": best["id"], "model_id": e["model_id"], "reason": "model already loaded there" if best["id"] in loaded else "least busy that qualifies"}


def assign(con: sqlite3.Connection, jid: int) -> dict:
    """Fix a queued job's resource and model now, so it is only ever claimed by that resource."""
    from app.services import job_service
    job = job_service.get(con, jid)
    placement = place(con, job["employee_id"], workload=job["workload"])
    con.execute("UPDATE jobs SET resource_id=?, model_id=?, version=version+1 WHERE id=? AND state='queued'", (placement["resource_id"], placement["model_id"], jid))
    return {**job_service.get(con, jid), "placement": placement}
