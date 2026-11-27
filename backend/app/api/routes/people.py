from fastapi import APIRouter, Depends

from app import intelligence
from app.api.deps import current_user, requires
from app.core import config, policy
from app.core.util import board_id
from app.db.session import connect
from app.schemas.people import PictureIn, ProfilePatch
from app.services import account_service, org_service

router = APIRouter()

ORGANIZATION = "Only the administrator can change profiles."


@router.get("/people")
def people(user: dict = Depends(current_user)):
    """Everyone's profile, plus who is signed in and where their private Board Room is."""
    with connect() as con:
        return {"items": org_service.list_people(con), "manager": config.MANAGER, "me": user["person_id"], "board": board_id(user["person_id"]),
                "user": account_service.payload(con, user),
                "vocabulary": {"ranks": list(policy.RANKS), "presence": policy.PRESENCE, "sensitive_actions": policy.SENSITIVE_ACTIONS}}


@router.get("/people/{pid}")
def person(pid: str):
    with connect() as con:
        return org_service.get_person(con, pid)


@router.patch("/people/{pid}", dependencies=[Depends(requires("organization", ORGANIZATION))])
def update_profile(pid: str, body: ProfilePatch, user: dict = Depends(current_user)):
    with connect() as con:
        return org_service.update_profile(con, pid, user["person_id"], body.model_dump(exclude_unset=True))


@router.put("/people/{pid}/picture", dependencies=[Depends(requires("organization", ORGANIZATION))])
def set_picture(pid: str, body: PictureIn, user: dict = Depends(current_user)):
    with connect() as con:
        return org_service.set_picture(con, pid, user["person_id"], body.picture)


@router.delete("/people/{pid}/picture", dependencies=[Depends(requires("organization", ORGANIZATION))])
def clear_picture(pid: str, user: dict = Depends(current_user)):
    with connect() as con:
        return org_service.clear_picture(con, pid, user["person_id"])


@router.get("/org")
def org():
    """The chart from the top down."""
    with connect() as con:
        return {"roots": org_service.org_tree(con)}


@router.get("/manager")
def manager():
    """Whether anything answers for the project manager yet."""
    return intelligence.get_backend().status()
