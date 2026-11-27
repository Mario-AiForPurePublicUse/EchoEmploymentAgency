from fastapi import APIRouter, Depends, Request

from app import intelligence
from app.api.deps import current_user, idempotency_key
from app.core import idempotency
from app.db.session import connect
from app.schemas.chat import MessageIn
from app.services import chat_service

router = APIRouter()


@router.get("/channels")
def channels(user: dict = Depends(current_user)):
    with connect() as con:
        return {"items": chat_service.list_channels(con, user["person_id"])}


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
            return {**message, "delivery": backend.status()}

        return idempotency.run_once(con, idempotency_key(request), f"message:{cid}", send)
