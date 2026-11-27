from fastapi import APIRouter

from app.db.session import connect

router = APIRouter()


@router.get("/health")
def health():
    with connect() as con:
        people = con.execute("SELECT COUNT(*) FROM people").fetchone()[0]
    return {"ok": True, "people": people}
