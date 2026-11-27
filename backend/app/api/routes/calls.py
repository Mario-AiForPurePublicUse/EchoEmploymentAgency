from fastapi import APIRouter, Depends, Request

from app import intelligence
from app.api.deps import current_user, idempotency_key
from app.core import idempotency
from app.db.session import connect
from app.schemas.chat import PersonRef
from app.services import call_service

router = APIRouter()


def _with_brain(call: dict) -> dict:
    """Every call answer says whether anything is connected to answer for the agents in it."""
    return {**call, "brain": intelligence.get_backend().status()}


@router.post("/channels/{cid}/calls", status_code=201)
def start(cid: str, request: Request, user: dict = Depends(current_user)):
    """Start a call from a room, or rejoin the one running there. Sending it twice starts one call."""
    me = user["person_id"]
    with connect() as con:
        return _with_brain(idempotency.run_once(con, idempotency_key(request), f"call:start:{cid}", lambda: call_service.start(con, cid, me)))


@router.get("/calls/{call_id}")
def get(call_id: int, user: dict = Depends(current_user)):
    """The call. Asking for it also tells the server this person's page is still open."""
    with connect() as con:
        return _with_brain(call_service.get(con, call_id, user["person_id"], heartbeat=True))


@router.post("/calls/{call_id}/join")
def join(call_id: int, user: dict = Depends(current_user)):
    with connect() as con:
        return _with_brain(call_service.join(con, call_id, user["person_id"]))


@router.post("/calls/{call_id}/leave")
def leave(call_id: int, user: dict = Depends(current_user)):
    with connect() as con:
        return _with_brain(call_service.leave(con, call_id, user["person_id"]))


@router.post("/calls/{call_id}/invite")
def invite(call_id: int, body: PersonRef, request: Request, user: dict = Depends(current_user)):
    me = user["person_id"]
    with connect() as con:
        return _with_brain(idempotency.run_once(con, idempotency_key(request), f"call:invite:{call_id}", lambda: call_service.invite(con, call_id, me, body.person)))
