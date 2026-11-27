from fastapi import APIRouter

from app.core import config
from app.db.session import connect
from app.schemas.agent import ModelAssignments
from app.services import agent_service

router = APIRouter()


@router.get("/me")
def me():
    with connect() as con:
        return agent_service.get_person(con, config.ME)


@router.get("/people")
def people():
    with connect() as con:
        return {"items": agent_service.list_people(con), "manager": config.MANAGER, "me": config.ME}


@router.put("/agents/models")
def set_models(body: ModelAssignments):
    """Change which model each named agent runs on. All of it is saved, or none of it."""
    with connect() as con:
        return {"items": agent_service.assign_models(con, body.assignments)}
