from fastapi import APIRouter, Body, Depends, Request

from app.api.deps import current_user, requires
from app.core import policy
from app.db.session import connect
from app.intelligence import providers
from app.services import device_service, model_registry_service as models, resource_service as resources

router = APIRouter()
INFRA = "Only the administrator can manage models and computing devices."
need = Depends(requires("infrastructure", INFRA))


@router.get("/registry/models", dependencies=[need])
def list_models(state: str | None = None):
    with connect() as con:
        return {"items": models.list_models(con, state), "states": policy.MODEL_STATES, "next": policy.MODEL_NEXT, "storage": models.storages(con), "runtimes": policy.RUNTIMES}


@router.post("/registry/models", status_code=201, dependencies=[need])
def add_model(body: dict = Body(...), user: dict = Depends(current_user)):
    with connect() as con:
        return models.register(con, user["person_id"], body)


@router.patch("/registry/models/{mid}", dependencies=[need])
def update_model(mid: str, body: dict = Body(...), user: dict = Depends(current_user)):
    with connect() as con:
        return models.update(con, user["person_id"], mid, body)


@router.post("/registry/models/{mid}/integrity", dependencies=[need])
def integrity(mid: str, body: dict = Body(...), user: dict = Depends(current_user)):
    with connect() as con:
        return models.record_integrity(con, user["person_id"], mid, str(body.get("sha256", "")), body.get("size_bytes"))


@router.post("/registry/models/{mid}/state", dependencies=[need])
def model_state(mid: str, body: dict = Body(...), user: dict = Depends(current_user)):
    with connect() as con:
        return models.transition(con, user["person_id"], mid, str(body.get("to", "")), str(body.get("reason", "")))


@router.post("/registry/import-reported", dependencies=[need])
def import_reported(user: dict = Depends(current_user)):
    """Record the NAS inventory the owner reported. Nothing is read from the NAS."""
    with connect() as con:
        return models.import_reported(con, user["person_id"])


@router.post("/registry/storage", status_code=201, dependencies=[need])
def add_storage(body: dict = Body(...), user: dict = Depends(current_user)):
    with connect() as con:
        return models.add_storage(con, user["person_id"], str(body.get("id", "")), str(body.get("label", "")), str(body.get("location", "")), str(body.get("kind", "models")), body.get("resource_id"), str(body.get("note", "")))


@router.get("/registry/resources", dependencies=[need])
def list_resources():
    with connect() as con:
        return {"items": resources.list_resources(con), "kinds": policy.RESOURCE_KINDS, "scopes": policy.DEVICE_SCOPES}


@router.post("/registry/resources", status_code=201, dependencies=[need])
def add_resource(body: dict = Body(...), user: dict = Depends(current_user)):
    with connect() as con:
        return resources.register(con, user["person_id"], body)


@router.post("/registry/resources/{rid}/approve", dependencies=[need])
def approve_resource(rid: str, body: dict = Body(default={}), user: dict = Depends(current_user)):
    with connect() as con:
        return device_service.approve(con, user["person_id"], rid, body.get("scopes"), body.get("work_kinds"))


@router.post("/registry/resources/{rid}/revoke", dependencies=[need])
def revoke_resource(rid: str, user: dict = Depends(current_user)):
    with connect() as con:
        return resources.revoke(con, user["person_id"], rid)


@router.get("/registry/providers", dependencies=[need])
def list_providers():
    """Every provider kind, with what is declared, what is verified and what Echo emulates. None except the test provider is connected."""
    return {"items": providers.describe()}


@router.post("/devices/invites", status_code=201, dependencies=[need])
def invite(request: Request, user: dict = Depends(current_user)):
    """A short-lived, single-use pairing code. It is shown once."""
    with connect() as con:
        return device_service.create_invite(con, user["person_id"], str(request.base_url).rstrip("/"))
