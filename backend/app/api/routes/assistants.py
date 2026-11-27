from fastapi import APIRouter, Depends, Request

from app.api.deps import current_user, requires
from app.core import config
from app.db.session import connect
from app.schemas.support import LinkCodeIn, ScopesIn
from app.services import assistant_service, audit_service

router = APIRouter()
ASSISTANTS = "Only the administrator can link, change or revoke an external assistant."


@router.get("/assistants")
def assistants():
    """The linked external assistants, such as AiNanban, with whether each is connected."""
    with connect() as con:
        return {"items": assistant_service.list_assistants(con)}


@router.post("/assistants/{aid}/link-code", dependencies=[Depends(requires("assistants", ASSISTANTS))])
def link_code(aid: str, body: LinkCodeIn, request: Request, user: dict = Depends(current_user)):
    """A one-time code for the assistant to register with. It is shown once."""
    with connect() as con:
        made = assistant_service.create_link_code(con, aid, body.scopes, user["person_id"])
        return {**made, "server_url": config.public_url() or str(request.base_url).rstrip("/")}


@router.post("/assistants/{aid}/revoke", dependencies=[Depends(requires("assistants", ASSISTANTS))])
def revoke(aid: str, user: dict = Depends(current_user)):
    with connect() as con:
        return assistant_service.revoke(con, aid, user["person_id"])


@router.put("/assistants/{aid}/scopes", dependencies=[Depends(requires("assistants", ASSISTANTS))])
def scopes(aid: str, body: ScopesIn, user: dict = Depends(current_user)):
    with connect() as con:
        return assistant_service.set_scopes(con, aid, body.scopes, user["person_id"])


@router.get("/assistants/{aid}/audit", dependencies=[Depends(requires("assistants", ASSISTANTS))])
def audit(aid: str, after: int = 0, kind: str | None = None):
    """The audit records for this assistant, for its administrator to read. Append-only."""
    with connect() as con:
        assistant_service.get(con, aid)
        return audit_service.page(con, aid, max(0, after), kind, 100)
