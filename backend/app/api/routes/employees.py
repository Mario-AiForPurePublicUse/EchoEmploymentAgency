from fastapi import APIRouter, Body, Depends

from app.api.deps import current_user, requires
from app.core import config, policy
from app.core.errors import Invalid
from app.db.session import connect
from app.services import channel_service, employee_service, harness_service, job_service, routing_service, scheduler_service

router = APIRouter()
ORG = "Only the administrator can change the organization."
INFRA = "Only the administrator can use these controls."
see = Depends(requires("infrastructure", "Only the administrator can see employee configuration, harnesses and work."))


@router.get("/employees", dependencies=[see])
def employees():
    with connect() as con:
        return {"items": employee_service.list_employees(con), "lifecycle": policy.LIFECYCLE_LABEL, "next": policy.LIFECYCLE_NEXT, "tools": policy.TOOLS, "never": policy.NEVER_GRANTED,
                "qualification_tests": policy.QUALIFICATION_TESTS, "activation_enabled": config.activation_enabled(), "providers": policy.PROVIDER_KINDS, "channels": policy.EMPLOYEE_CHANNELS}


@router.get("/employees/{pid}", dependencies=[see])
def employee(pid: str):
    with connect() as con:
        return {**employee_service.get(con, pid), "channel_state": channel_service.state(con, pid) if employee_service.get(con, pid)["has_record"] else None}


@router.post("/employees", status_code=201, dependencies=[Depends(requires("organization", ORG))])
def create(body: dict = Body(...), user: dict = Depends(current_user)):
    """The employee wizard saves here. The result is a Draft: it cannot send messages, join calls, take work or call a model."""
    with connect() as con:
        return employee_service.create_draft(con, user["person_id"], body)


@router.patch("/employees/{pid}", dependencies=[Depends(requires("organization", ORG))])
def configure(pid: str, body: dict = Body(...), user: dict = Depends(current_user)):
    with connect() as con:
        return employee_service.configure(con, user["person_id"], pid, body)


@router.post("/employees/{pid}/lifecycle", dependencies=[Depends(requires("organization", ORG))])
def lifecycle(pid: str, body: dict = Body(...), user: dict = Depends(current_user)):
    with connect() as con:
        return employee_service.transition(con, user["person_id"], pid, str(body.get("to", "")), str(body.get("note", "")))


@router.post("/employees/{pid}/qualification", dependencies=[Depends(requires("organization", ORG))])
def qualification(pid: str, body: dict = Body(...), user: dict = Depends(current_user)):
    with connect() as con:
        return employee_service.record_qualification(con, user["person_id"], pid, str(body.get("test", "")), str(body.get("state", "")), str(body.get("method", "")), str(body.get("note", "")))


@router.get("/employees/{pid}/history", dependencies=[see])
def history(pid: str):
    with connect() as con:
        return {"items": employee_service.history(con, pid)}


@router.get("/employees/{pid}/harness", dependencies=[see])
def harness(pid: str):
    with connect() as con:
        return {"current": harness_service.current(con, pid), "versions": [{"version": v["version"], "created_by": v["created_by"], "created_at": v["created_at"]} for v in harness_service.versions(con, pid)],
                "instruction_order": policy.INSTRUCTION_ORDER, "platform_policy": list(policy.PLATFORM_POLICY)}


@router.put("/employees/{pid}/harness", dependencies=[Depends(requires("organization", ORG))])
def save_harness(pid: str, body: dict = Body(...), user: dict = Depends(current_user)):
    with connect() as con:
        return harness_service.save(con, user["person_id"], pid, body.get("config", {}), str(body.get("instructions", "")))


@router.get("/employees/{pid}/channels", dependencies=[see])
def channels(pid: str):
    with connect() as con:
        return channel_service.state(con, pid)


@router.post("/employees/{pid}/controls", dependencies=[Depends(requires("infrastructure", INFRA))])
def controls(pid: str, body: dict = Body(...), user: dict = Depends(current_user)):
    """Separate controls: mute, interrupt voice, pause or resume work, and the emergency stop. Each touches only its own channel."""
    me, action = user["person_id"], str(body.get("action", ""))
    with connect() as con:
        if action in ("mute", "unmute"):
            return channel_service.mute(con, me, pid, action == "mute")
        if action == "interrupt":
            return channel_service.interrupt_voice(con, me, pid)
        if action in ("pause", "resume"):
            return channel_service.pause_work(con, me, pid, action == "pause")
        if action == "stop":
            return channel_service.emergency_stop(con, me, pid)
        if action == "clear_stop":
            return channel_service.clear_emergency_stop(con, me, pid, held=body.get("held"))
    raise Invalid("Choose mute, unmute, interrupt, pause, resume, stop or clear_stop.")


@router.put("/conversations/{cid}/permissions/{person}", dependencies=[Depends(requires("infrastructure", INFRA))])
def set_permissions(cid: str, person: str, body: dict = Body(...), user: dict = Depends(current_user)):
    """What this person may do in this conversation: hear, receive its context, speak, act. Four separate rights."""
    with connect() as con:
        return routing_service.set_permissions(con, user["person_id"], cid, person, **{k: body[k] for k in ("hear", "context", "speak", "act") if k in body})


@router.post("/conversations/{cid}/permissions/{person}/revoke", dependencies=[Depends(requires("infrastructure", INFRA))])
def revoke_permissions(cid: str, person: str, user: dict = Depends(current_user)):
    """Take everything away: they cannot hear, see context, speak or act here, and a live call cuts them off at once."""
    with connect() as con:
        result = routing_service.revoke(con, user["person_id"], cid, person)
        if cid.startswith("call:"):
            from app.services import meeting_service
            meeting_service.revoke_everywhere(con, person)
        return result


@router.post("/controls/emergency-stop", dependencies=[Depends(requires("infrastructure", INFRA))])
def emergency(body: dict = Body(default={}), user: dict = Depends(current_user)):
    with connect() as con:
        return channel_service.clear_emergency_stop(con, user["person_id"], held=body.get("held")) if body.get("clear") else channel_service.emergency_stop(con, user["person_id"])


@router.get("/jobs", dependencies=[see])
def jobs(employee: str | None = None, state: str | None = None):
    with connect() as con:
        return {"items": job_service.list_jobs(con, employee_id=employee, state=state), "counts": job_service.counts(con), "stopped": job_service.stopped(con), "workload": policy.WORKLOAD}


@router.get("/jobs/{jid}", dependencies=[see])
def job(jid: int):
    with connect() as con:
        return {**job_service.get(con, jid), "events": job_service.events(con, jid)}


@router.post("/jobs/{jid}/cancel", dependencies=[Depends(requires("infrastructure", INFRA))])
def cancel(jid: int, user: dict = Depends(current_user)):
    with connect() as con:
        return channel_service.cancel_task(con, user["person_id"], jid)


@router.post("/jobs/{jid}/reconcile", dependencies=[Depends(requires("infrastructure", INFRA))])
def reconcile(jid: int, body: dict = Body(...), user: dict = Depends(current_user)):
    with connect() as con:
        return job_service.reconcile(con, jid, user["person_id"], str(body.get("outcome", "")), str(body.get("note", "")))


@router.get("/scheduler/preview", dependencies=[see])
def preview(employee: str, workload: int = 4):
    """Where this employee's next job would run, or exactly why nothing can take it."""
    with connect() as con:
        return scheduler_service.place(con, employee, workload=workload)
