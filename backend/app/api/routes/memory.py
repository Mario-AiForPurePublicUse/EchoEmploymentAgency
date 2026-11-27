from fastapi import APIRouter, Depends

from app.api.deps import current_user, requires
from app.db.session import connect
from app.schemas.memory import MemoryIn
from app.services import memory_service

router = APIRouter()

MEMORY = "Only the administrator can change what is kept in memory."


@router.get("/memory")
def memory(owner_id: str = "claude-krish", user: dict = Depends(current_user)):
    with connect() as con:
        return {"items": memory_service.list_memory(con, owner_id, user["person_id"])}


@router.post("/memory", status_code=201, dependencies=[Depends(requires("memory", MEMORY))])
def add_memory(body: MemoryIn, user: dict = Depends(current_user)):
    with connect() as con:
        return memory_service.add(con, body.owner_id, body.scope, body.kind, body.text, user["person_id"])


@router.delete("/memory/{memory_id}", dependencies=[Depends(requires("memory", MEMORY))])
def forget(memory_id: int, user: dict = Depends(current_user)):
    with connect() as con:
        memory_service.forget(con, memory_id, user["person_id"])
    return {"ok": True}
