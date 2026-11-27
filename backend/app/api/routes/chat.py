from fastapi import APIRouter, Depends, Request

from app import intelligence
from app.api.deps import current_user, idempotency_key
from app.core import idempotency
from app.db.session import connect
from app.schemas.chat import ArchiveIn, GroupIn, MessageIn, PersonRef
from app.services import call_service, chat_service, meeting_service, thinking_service

router = APIRouter()


@router.get("/channels")
def channels(user: dict = Depends(current_user)):
    with connect() as con:
        return {"items": chat_service.list_channels(con, user["person_id"])}


@router.post("/channels", status_code=201)
def create_group(body: GroupIn, request: Request, user: dict = Depends(current_user)):
    """Start a group chat. Sending the same request twice makes one."""
    me = user["person_id"]
    with connect() as con:
        return idempotency.run_once(con, idempotency_key(request), "group:create", lambda: chat_service.create_group(con, me, body.name, body.members))


@router.post("/channels/direct")
def direct(body: PersonRef, user: dict = Depends(current_user)):
    """The direct conversation with one person. It is started the first time, and the same one comes back after."""
    with connect() as con:
        return chat_service.direct(con, user["person_id"], body.person)


@router.get("/channels/{cid}")
def channel(cid: str, user: dict = Depends(current_user)):
    with connect() as con:
        return chat_service.get_channel(con, cid, user["person_id"])


@router.get("/channels/{cid}/messages")
def messages(cid: str, after: int = 0, before: int = 0, limit: int = 100, user: dict = Depends(current_user)):
    """The newest messages, or the ones after `after` (new arrivals), or the ones before `before` (earlier history)."""
    with connect() as con:
        return chat_service.messages(con, cid, user["person_id"], after, before, max(1, min(limit, 200)))


@router.post("/channels/{cid}/messages", status_code=201)
def post_message(cid: str, body: MessageIn, request: Request, user: dict = Depends(current_user)):
    me = user["person_id"]
    with connect() as con:
        chat_service.get_channel(con, cid, me)         # you must be allowed to open it before you write in it

        def send() -> dict:
            message = chat_service.post(con, cid, me, body.text)
            backend = intelligence.get_backend()
            backend.on_message(con, cid, message)
            if cid.startswith("call:"):                   # words typed in a call's chat are heard by the meeting's agents too
                row = con.execute("SELECT m.id FROM meetings m WHERE m.call_id=? AND m.ended_at IS NULL", (int(cid.split(":")[1]),)).fetchone()
                if row:
                    meeting_service.add_segment(con, row["id"], me, body.text, "speech", store=False)
            return {**message, "delivery": backend.status()}

        return idempotency.run_once(con, idempotency_key(request), f"message:{cid}", send)


@router.post("/channels/{cid}/members", status_code=201)
def add_member(cid: str, body: PersonRef, request: Request, user: dict = Depends(current_user)):
    me = user["person_id"]
    with connect() as con:
        return idempotency.run_once(con, idempotency_key(request), f"members:{cid}", lambda: chat_service.add_member(con, cid, me, body.person))


@router.put("/channels/{cid}/archived")
def archive(cid: str, body: ArchiveIn, user: dict = Depends(current_user)):
    with connect() as con:
        return chat_service.set_archived(con, cid, user["person_id"], body.archived)


@router.get("/channels/{cid}/thinking")
def thinking(cid: str, after: int = 0, user: dict = Depends(current_user)):
    """What the agents in this room are doing about it, and whether anything is connected to do it."""
    with connect() as con:
        return {**thinking_service.trace(con, cid, user["person_id"], after), "brain": intelligence.get_backend().status()}


@router.get("/channels/{cid}/call")
def room_call(cid: str, user: dict = Depends(current_user)):
    """The call running from this room, if there is one."""
    with connect() as con:
        return {"call": call_service.active_for(con, cid, user["person_id"])}
