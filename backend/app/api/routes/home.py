from fastapi import APIRouter

from app.db.session import connect
from app.services import activity_service, home_service

router = APIRouter()


@router.get("/home")
def home():
    with connect() as con:
        return home_service.overview(con)


@router.get("/activity")
def activity(limit: int = 30, before: int = 0):
    """The activity log, newest first. It can only be added to."""
    with connect() as con:
        return {"items": activity_service.recent(con, max(1, min(limit, 100)), before)}
