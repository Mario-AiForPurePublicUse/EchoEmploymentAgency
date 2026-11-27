from fastapi import APIRouter, Depends, Request

from app.api.deps import idempotency_key, requires
from app.core import idempotency
from app.db.session import connect
from app.schemas.approval import DecisionIn
from app.services import activity_service, approval_service

router = APIRouter()

APPROVALS = "Only the administrator can approve or decline a request."


@router.get("/approvals")
def approvals(status: str | None = None):
    with connect() as con:
        return {"items": approval_service.list_approvals(con, status)}


@router.post("/approvals/{aid}/decision")
def decide(aid: int, body: DecisionIn, request: Request, user: dict = Depends(requires("approvals", APPROVALS))):
    with connect() as con:
        return idempotency.run_once(con, idempotency_key(request), f"decide:{aid}",
                                    lambda: approval_service.decide(con, aid, body.decision, body.note, user["person_id"]))


@router.get("/decisions")
def decisions(limit: int = 50):
    """The decision log, newest first. It can only be added to."""
    with connect() as con:
        return {"items": activity_service.decisions(con, max(1, min(limit, 200)))}
