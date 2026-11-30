"""What a paired device calls. It has its own credential (a bearer token), never the browser cookie, and can reach only these paths, only for its own resource,
and only for the scopes it was given. Echo never connects to the device: the device connects out and asks for work."""
from fastapi import APIRouter, Body, Header, Request

from app.core import auth, policy
from app.core.errors import Failure
from app.db.session import connect
from app.services import device_service, job_service, resource_service

router = APIRouter(prefix="/device/v1")


def _device(con, authorization: str | None, scope: str) -> dict:
    device = device_service.authenticate(con, authorization)
    device_service.need(device, scope)
    return device


@router.post("/pair", status_code=201)
def pair(request: Request, body: dict = Body(...)):
    """Present a pairing code with the device's identity and what it can run. The answer is a claim secret, not a credential: an administrator must approve the device first."""
    address = request.client.host if request.client else ""
    with connect() as con:
        return device_service.pair(con, str(body.get("code", "")), address, body.get("identity", {}), body.get("capabilities", {}))


@router.post("/credentials")
def credentials(body: dict = Body(...)):
    """After approval, the device collects its credential once."""
    with connect() as con:
        return device_service.collect_credential(con, str(body.get("pairing_id", "")), str(body.get("claim_secret", "")))


@router.post("/heartbeat")
def heartbeat(body: dict = Body(default={}), authorization: str | None = Header(default=None)):
    with connect() as con:
        d = _device(con, authorization, "heartbeat")
        resource_service.heartbeat(con, d["resource"]["id"], int(body.get("load", 0) or 0))
        return {"ok": True, "state": d["resource"]["state"], "stopped": job_service.stopped(con)}


@router.post("/capabilities")
def capabilities(body: dict = Body(...), authorization: str | None = Header(default=None)):
    with connect() as con:
        d = _device(con, authorization, "capabilities")
        resource_service.report_capabilities(con, d["resource"]["id"], body.get("capabilities", {}))
        return resource_service.report_models(con, d["resource"]["id"], body.get("models", [])) if "models" in body else {"resource": resource_service.get(con, d["resource"]["id"])}


@router.post("/work/claim")
def claim(authorization: str | None = Header(default=None)):
    with connect() as con:
        d = _device(con, authorization, "work:claim")
        return {"job": device_service.bridge_claim(con, d)}


def _job(con, authorization: str | None, jid: int) -> dict:
    d = _device(con, authorization, "work:report")
    device_service.own_job(con, d, jid)
    return d


@router.post("/work/{jid}/heartbeat")
def job_heartbeat(jid: int, body: dict = Body(...), authorization: str | None = Header(default=None)):
    with connect() as con:
        _job(con, authorization, jid)
        return job_service.heartbeat(con, jid, str(body.get("lease_token", "")), body.get("checkpoint"))


@router.post("/work/{jid}/progress")
def job_progress(jid: int, body: dict = Body(...), authorization: str | None = Header(default=None)):
    """A streamed piece of work: a step, a tool, evidence, a blocker, or a chunk of the answer. Never private reasoning."""
    with connect() as con:
        _job(con, authorization, jid)
        job_service.progress(con, jid, str(body.get("lease_token", "")), str(body.get("text", "")), str(body.get("kind", "step")))
        return {"ok": True}


@router.post("/work/{jid}/complete")
def job_complete(jid: int, body: dict = Body(...), authorization: str | None = Header(default=None)):
    with connect() as con:
        _job(con, authorization, jid)
        tokens = body.get("tokens")
        return job_service.complete(con, jid, str(body.get("lease_token", "")), body.get("result"), tuple(tokens) if tokens else None, str(body.get("model_id", "")))


@router.post("/work/{jid}/fail")
def job_fail(jid: int, body: dict = Body(...), authorization: str | None = Header(default=None)):
    """Report a failure with its stage, code and cause: all three are kept as given."""
    with connect() as con:
        _job(con, authorization, jid)
        return job_service.fail(con, jid, str(body.get("lease_token", "")), str(body.get("stage", "device")), str(body.get("code", "failed")), str(body.get("detail", "")),
                                bool(body.get("retryable", True)), bool(body.get("outcome_known", False)))


@router.post("/work/{jid}/cancelled")
def job_cancelled(jid: int, body: dict = Body(...), authorization: str | None = Header(default=None)):
    with connect() as con:
        _job(con, authorization, jid)
        return job_service.acknowledge_cancel(con, jid, str(body.get("lease_token", "")))
