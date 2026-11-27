from fastapi import APIRouter

from app.db.session import connect

router = APIRouter()


@router.get("/health")
def health():
    """Open to everyone, so it says nothing but whether the server and its database are working."""
    with connect() as con:
        con.execute("SELECT 1 FROM people LIMIT 1").fetchone()
    return {"ok": True}
