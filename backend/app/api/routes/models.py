from fastapi import APIRouter

from app.db.session import connect
from app.schemas.agent import ModelIn
from app.services import agent_service

router = APIRouter()


@router.get("/models")
def models():
    with connect() as con:
        return {"items": agent_service.list_models(con)}


@router.post("/models", status_code=201)
def add_model(body: ModelIn):
    with connect() as con:
        return agent_service.add_model(con, body.id, body.label, body.provider, body.note)


@router.delete("/models/{model_id:path}")
def delete_model(model_id: str):
    with connect() as con:
        agent_service.delete_model(con, model_id)
    return {"ok": True}
