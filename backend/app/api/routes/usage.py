from fastapi import APIRouter

from app.db.session import connect
from app.services import usage_service

router = APIRouter()


@router.get("/usage")
def usage():
    with connect() as con:
        return usage_service.summary(con)
