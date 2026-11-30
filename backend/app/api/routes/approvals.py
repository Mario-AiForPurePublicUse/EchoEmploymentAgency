from fastapi import APIRouter, Body, Depends, Request

from app.api.deps import current_user, idempotency_key, requires
from app.core import idempotency
from app.db.session import connect
from app.schemas.approval import DecisionIn
from app.services import activity_service, approval_service

router = APIRouter()

APPROVALS = "Only the administrator can approve or decline a request."


@router.get("/approvals")
def approvals(status: str | None = None, user: dict = Depends(current_user)):
    with connect() as con:
        return {"items": approval_service.list_approvals(con, status, viewer=user["person_id"])}


@router.post("/approvals/{aid}/decision")
def decide(aid: int, body: DecisionIn, request: Request, user: dict = Depends(requires("approvals", APPROVALS))):
    with connect() as con:
        return idempotency.run_once(con, idempotency_key(request), f"decide:{aid}",
                                    lambda: approval_service.decide(con, aid, body.decision, body.note, user["person_id"]))


@router.get("/decisions")
def decisions(limit: int = 50, user: dict = Depends(current_user)):
    """The decision log, newest first. It can only be added to."""
    with connect() as con:
        return {"items": activity_service.decisions(con, max(1, min(limit, 200)), viewer=user["person_id"])}


@router.post("/approvals/{aid}/revoke")
def revoke(aid: int, body: dict = Body(default={}), user: dict = Depends(requires("approvals", APPROVALS))):
    """Withdraw an approval that has not been used yet."""
    with connect() as con:
        return approval_service.revoke(con, aid, user["person_id"], str(body.get("note", "")))
