"""The face of an AI employee: who has one, what it looks like, how it is shown, and the few ways it can change.

Anyone signed in can see an approved face, as they can see a name. A proposed face, its history and its settings are the administrator's. Nothing here can make a face by itself: faces are made
when an employee is, by employee_service and at start-up, and are replaced only by an approved request."""
from fastapi import APIRouter, Body, Depends
from fastapi.responses import Response

from app import face as engine
from app.api.deps import current_user, requires
from app.core import policy
from app.db.session import connect
from app.services import face_service

router = APIRouter()
ORG = "Only the administrator can change how an employee looks."
admin = Depends(requires("organization", ORG))


def _owner(user: dict) -> bool:
    return policy.can(user["role"], "organization")


@router.get("/face/providers")
def providers(user: dict = Depends(current_user)):
    return {"engine": engine.VERSION, "upstream": engine.UPSTREAM, "providers": face_service.PROVIDERS, "materials": face_service.MATERIALS,
            "choices": {k: list(v) for k, v in face_service.PREF_VALUES.items()}}


@router.get("/face/identities")
def identities(user: dict = Depends(current_user)):
    with connect() as con:
        return {"items": face_service.listing(con, _owner(user))}


@router.get("/face/identities/{pid}")
def identity(pid: str, user: dict = Depends(current_user)):
    with connect() as con:
        return face_service.get(con, pid, _owner(user))


@router.get("/face/portrait/{pid}.svg")
def portrait(pid: str, user: dict = Depends(current_user)):
    """The neutral portrait as an image. Echo drew it from the stored definition, and the headers keep a browser from running anything in it."""
    with connect() as con:
        svg = face_service.portrait_of(con, pid, _owner(user))
    return Response(svg, media_type="image/svg+xml", headers={"Content-Security-Policy": "default-src 'none'; style-src 'none'; sandbox", "X-Content-Type-Options": "nosniff",
                                                              "Cache-Control": "private, no-cache"})


@router.get("/face/identities/{pid}/history", dependencies=[admin])
def history(pid: str):
    with connect() as con:
        return {"items": face_service.history(con, pid)}


@router.put("/face/identities/{pid}/preferences", dependencies=[admin])
def preferences(pid: str, body: dict = Body(...), user: dict = Depends(current_user)):
    with connect() as con:
        return face_service.set_preferences(con, user["person_id"], pid, body)


@router.post("/face/identities/{pid}/approve", dependencies=[admin])
def approve(pid: str, user: dict = Depends(current_user)):
    with connect() as con:
        return face_service.approve(con, user["person_id"], pid)


@router.post("/face/identities/{pid}/material", dependencies=[admin])
def material(pid: str, body: dict = Body(...), user: dict = Depends(current_user)):
    with connect() as con:
        return face_service.set_material(con, user["person_id"], pid, str(body.get("material", "")))


@router.post("/face/identities/{pid}/replacement", status_code=201, dependencies=[admin])
def ask_replacement(pid: str, body: dict = Body(...), user: dict = Depends(current_user)):
    with connect() as con:
        return face_service.request_replacement(con, user["person_id"], pid, str(body.get("reason", "")))


@router.get("/face/identities/{pid}/replacement", dependencies=[admin])
def replacement(pid: str):
    with connect() as con:
        return face_service.replacement_state(con, pid)


@router.post("/face/identities/{pid}/replace", dependencies=[admin])
def replace(pid: str, body: dict = Body(...), user: dict = Depends(current_user)):
    with connect() as con:
        return face_service.replace(con, user["person_id"], pid, int(body.get("approval_id", 0)))


@router.get("/face/identities/{pid}/verify", dependencies=[admin])
def verify(pid: str):
    with connect() as con:
        return face_service.verify(con, pid)


@router.post("/face/identities/{pid}/repair", dependencies=[admin])
def repair(pid: str, user: dict = Depends(current_user)):
    with connect() as con:
        return face_service.repair(con, user["person_id"], pid)
