from fastapi import APIRouter, Body, Depends

from app.api.deps import current_user, requires
from app.core.errors import Forbidden
from app.db.session import connect
from app.services import memory_service as knowledge

router = APIRouter()
MEMORY = "Only the administrator can review company knowledge."
review_it = Depends(requires("memory", MEMORY))


@router.get("/knowledge/search")
def search(q: str, product: str | None = None, category: str | None = None, user: dict = Depends(current_user)):
    """Search what this account may read. Private notes, other people's private memory and products it cannot open never appear."""
    with connect() as con:
        return {"items": knowledge.search(con, user["person_id"], q, product_id=product, category=category), "categories": list(knowledge.CATEGORIES)}


@router.get("/knowledge/proposed", dependencies=[review_it])
def proposed():
    with connect() as con:
        return {"items": knowledge.proposed(con)}


@router.post("/knowledge", status_code=201)
def add(body: dict = Body(...), user: dict = Depends(current_user)):
    """Write knowledge. Your own private notes, yes. Someone else's memory only with the memory capability, and shared knowledge from anyone but the administrator is a proposal."""
    owner = str(body.get("owner_id", user["person_id"]))
    with connect() as con:
        if owner != user["person_id"] and not knowledge.can_publish(con, user["person_id"]):
            raise Forbidden("You can only write in your own memory.")
        return knowledge.add(con, owner, str(body.get("scope", "shared")), str(body.get("kind", "note")), str(body.get("text", "")), user["person_id"],
                             source=str(body.get("source", "")), category=str(body.get("category", "general")), title=str(body.get("title", "")), product_id=body.get("product_id"))


@router.post("/knowledge/{mid}/review", dependencies=[review_it])
def review(mid: int, body: dict = Body(...), user: dict = Depends(current_user)):
    with connect() as con:
        return knowledge.review(con, mid, str(body.get("decision", "")), user["person_id"])


@router.post("/knowledge/{mid}/verify", dependencies=[review_it])
def verify(mid: int, user: dict = Depends(current_user)):
    with connect() as con:
        return knowledge.verify(con, mid, user["person_id"])


@router.post("/knowledge/{mid}/correct")
def correct(mid: int, body: dict = Body(...), user: dict = Depends(current_user)):
    with connect() as con:
        return knowledge.correct(con, mid, str(body.get("text", "")), user["person_id"], str(body.get("reason", "")))


@router.get("/knowledge/{mid}/history")
def history(mid: int, user: dict = Depends(current_user)):
    with connect() as con:
        from app.services import product_service
        items = knowledge.history(con, mid)
        me = user["person_id"]
        return {"items": [i for i in items if knowledge._readable(con, i, me) and (not i["product_id"] or product_service.can_access(con, me, i["product_id"]))]}
