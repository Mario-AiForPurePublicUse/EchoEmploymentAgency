from fastapi import APIRouter, Depends

from app.api.deps import current_user
from app.db.session import connect
from app.services import announcement_service

router = APIRouter()


@router.get("/announcements")
def announcements(limit: int = 20, before: int = 0, user: dict = Depends(current_user)):
    """The announcement board. Everyone signed in can see it."""
    with connect() as con:
        return {"items": announcement_service.board(con, user["person_id"], max(1, min(limit, 100)), before)}


@router.put("/announcements/{aid}/praise")
def praise(aid: int, user: dict = Depends(current_user)):
    with connect() as con:
        return announcement_service.set_praise(con, aid, user["person_id"], True)


@router.delete("/announcements/{aid}/praise")
def unpraise(aid: int, user: dict = Depends(current_user)):
    with connect() as con:
        return announcement_service.set_praise(con, aid, user["person_id"], False)
