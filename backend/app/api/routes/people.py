from fastapi import APIRouter, Depends, Request

from app import intelligence
from app.api.deps import current_user, idempotency_key, requires
from app.core import config, idempotency, policy
from app.core.util import board_id
from app.db.session import connect
from app.schemas.people import AgentIn, PictureIn, ProfilePatch, PromotionIn
from app.services import account_service, announcement_service, onboarding_service, org_service

router = APIRouter()

ORGANIZATION = "Only the administrator can change profiles or add agents."
PROMOTE = "Only an administrator or a super user can promote people."


@router.get("/people")
def people(user: dict = Depends(current_user)):
    """Everyone's profile, plus who is signed in and where their private Board Room is."""
    with connect() as con:
        return {"items": org_service.list_people(con), "manager": config.MANAGER, "me": user["person_id"], "board": board_id(user["person_id"]),
                "user": account_service.payload(con, user),
                "vocabulary": policy.vocabulary()}


@router.post("/people", status_code=201, dependencies=[Depends(requires("organization", ORGANIZATION))])
def add_agent(body: AgentIn, request: Request, user: dict = Depends(current_user)):
    """Add an AI agent. It is onboarded straight away; sending the same request twice adds one."""
    with connect() as con:
        return idempotency.run_once(con, idempotency_key(request), "agent:add", lambda: onboarding_service.add_agent(
            con, user["person_id"], name=body.name, job_title=body.job_title, rank=body.rank, reports_to=body.reports_to, model_id=body.model_id, summary=body.summary))


@router.post("/people/{pid}/promote", status_code=201, dependencies=[Depends(requires("promote", PROMOTE))])
def promote(pid: str, body: PromotionIn, request: Request, user: dict = Depends(current_user)):
    """Move someone up a level and announce it on the announcement board."""
    with connect() as con:
        return idempotency.run_once(con, idempotency_key(request), f"promote:{pid}", lambda: announcement_service.promote(con, pid, body.to_rank, body.note, user["person_id"]))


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
