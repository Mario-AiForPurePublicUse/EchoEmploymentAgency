from fastapi import APIRouter, Depends

from app.api.deps import current_user, requires
from app.db.session import connect
from app.schemas.model import ModelAssignments, ModelIn
from app.services import model_service

router = APIRouter()

BRAIN = "Only the administrator can change which model an agent runs on, or the list of models."


@router.get("/models")
def models():
    with connect() as con:
        return {"items": model_service.list_models(con)}


@router.post("/models", status_code=201, dependencies=[Depends(requires("intelligence", BRAIN))])
def add_model(body: ModelIn, user: dict = Depends(current_user)):
    with connect() as con:
        return model_service.add_model(con, body.id, body.label, body.provider, body.note, user["person_id"])


@router.delete("/models/{model_id:path}", dependencies=[Depends(requires("intelligence", BRAIN))])
def delete_model(model_id: str, user: dict = Depends(current_user)):
    with connect() as con:
        model_service.delete_model(con, model_id, user["person_id"])
    return {"ok": True}


@router.put("/agents/models", dependencies=[Depends(requires("intelligence", BRAIN))])
def set_models(body: ModelAssignments, user: dict = Depends(current_user)):
    """Change which model each named agent runs on. All of it is saved, or none of it."""
    with connect() as con:
        model_service.assign_models(con, body.assignments, user["person_id"])
        return {"ok": True}
