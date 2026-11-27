from fastapi import APIRouter, Depends

from app.api.deps import current_user
from app.db.session import connect
from app.services import usage_service

router = APIRouter()


@router.get("/usage")
def usage(days: int = 7, user: dict = Depends(current_user)):
    """Which agent is using the most, over the last 7 or 30 days."""
    with connect() as con:
        sample = con.execute("SELECT 1 FROM meta WHERE key='sample'").fetchone() is not None
        return {**usage_service.summary(con, days), "sample": sample}
