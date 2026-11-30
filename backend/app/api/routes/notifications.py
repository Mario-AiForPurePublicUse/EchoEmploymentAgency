from fastapi import APIRouter, Body, Depends, Request

from app.api.deps import current_user
from app.core import policy
from app.db.session import connect
from app.services import notification_service as notes

router = APIRouter()


@router.get("/notifications")
def list_notifications(unread: bool = False, user: dict = Depends(current_user)):
    with connect() as con:
        return {"items": notes.list_for(con, user["person_id"], unread), "unread": notes.unread_count(con, user["person_id"]), "kinds": policy.NOTIFICATION_KINDS}


@router.post("/notifications/read")
def mark_read(body: dict = Body(default={}), user: dict = Depends(current_user)):
    with connect() as con:
        n = notes.mark_read(con, user["person_id"], body.get("ids"))
        return {"marked": n, "unread": notes.unread_count(con, user["person_id"])}


@router.get("/notifications/prefs")
def get_prefs(product: str | None = None, user: dict = Depends(current_user)):
    with connect() as con:
        return notes.get_prefs(con, user["person_id"], product)


@router.put("/notifications/prefs")
def set_prefs(body: dict = Body(...), user: dict = Depends(current_user)):
    with connect() as con:
        return notes.set_prefs(con, user["person_id"], body.get("product_id"), muted_kinds=body.get("muted_kinds"), min_urgency=body.get("min_urgency"),
                               quiet_start=body.get("quiet_start"), quiet_end=body.get("quiet_end"))


@router.get("/notifications/push")
def push_status(user: dict = Depends(current_user)):
    """Whether this person has devices registered for push, and why nothing is sent yet."""
    with connect() as con:
        return notes.push_status(con, user["person_id"])


@router.post("/notifications/push/subscribe", status_code=201)
def push_subscribe(request: Request, body: dict = Body(...), user: dict = Depends(current_user)):
    keys = body.get("keys") or {}
    with connect() as con:
        return notes.subscribe(con, user["person_id"], str(body.get("endpoint", "")), str(keys.get("p256dh", "")), str(keys.get("auth", "")), request.headers.get("user-agent", ""))


@router.post("/notifications/push/unsubscribe")
def push_unsubscribe(body: dict = Body(...), user: dict = Depends(current_user)):
    with connect() as con:
        return {"removed": notes.unsubscribe(con, user["person_id"], str(body.get("endpoint", "")))}
