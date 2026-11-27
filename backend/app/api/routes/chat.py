from fastapi import APIRouter

from app.core import config
from app.db.session import connect
from app.schemas.chat import GroupIn, MembersChange, MessageIn
from app.services import chat_service

router = APIRouter()


@router.get("/channels")
def channels():
    with connect() as con:
        return {"items": chat_service.list_channels(con)}


@router.post("/channels", status_code=201)
def new_group(body: GroupIn):
    with connect() as con:
        return chat_service.create_group(con, body.name, body.purpose, body.members)


@router.get("/channels/{cid}")
def channel(cid: str):
    with connect() as con:
        return {**chat_service.get_channel(con, cid), "people": chat_service.members_detail(con, cid), "max": config.MAX_GROUP}


@router.post("/channels/{cid}/members")
def members(cid: str, body: MembersChange):
    with connect() as con:
        chat_service.change_members(con, cid, body.add, body.remove)
        return {**chat_service.get_channel(con, cid), "people": chat_service.members_detail(con, cid), "max": config.MAX_GROUP}


@router.post("/channels/{cid}/archive")
def archive(cid: str):
    with connect() as con:
        return chat_service.archive(con, cid)


@router.get("/channels/{cid}/messages")
def messages(cid: str, after: int = 0, limit: int = 300):
    """Messages after the given message number, or the latest ones when none is given."""
    with connect() as con:
        return {"items": chat_service.messages(con, cid, after, max(1, min(limit, 500)))}


@router.post("/channels/{cid}/messages", status_code=201)
def post_message(cid: str, body: MessageIn):
    with connect() as con:
        return chat_service.post(con, cid, config.ME, body.text)
