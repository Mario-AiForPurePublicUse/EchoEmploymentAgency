from fastapi import APIRouter, Depends

from app.api.deps import current_user
from app.db.session import connect
from app.services import activity_service, home_service

router = APIRouter()


@router.get("/home")
def home(user: dict = Depends(current_user)):
    with connect() as con:
        return home_service.overview(con, user["person_id"])


@router.get("/activity")
def activity(limit: int = 30, before: int = 0, user: dict = Depends(current_user)):
    """The activity log, newest first. It can only be added to."""
    with connect() as con:
        return {"items": activity_service.recent(con, max(1, min(limit, 100)), before, viewer=user["person_id"])}
