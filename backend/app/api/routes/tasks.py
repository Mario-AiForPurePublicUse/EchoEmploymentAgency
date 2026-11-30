from fastapi import APIRouter, Depends, Request

from app.api.deps import current_user, idempotency_key
from app.core import idempotency
from app.db.session import connect
from app.schemas.task import CommentIn, TaskIn, TaskPatch
from app.services import task_service

router = APIRouter()


@router.get("/tasks")
def tasks(user: dict = Depends(current_user)):
    with connect() as con:
        return {"items": task_service.list_tasks(con, viewer=user["person_id"])}


@router.post("/tasks", status_code=201)
def new_task(body: TaskIn, request: Request, user: dict = Depends(current_user)):
    with connect() as con:
        return idempotency.run_once(con, idempotency_key(request), "create_task", lambda: task_service.create_task(con, body, user["person_id"]))


@router.get("/tasks/{tid}")
def task(tid: int, user: dict = Depends(current_user)):
    with connect() as con:
        return task_service.get_task(con, tid, viewer=user["person_id"])


@router.patch("/tasks/{tid}")
def change_task(tid: int, body: TaskPatch, user: dict = Depends(current_user)):
    with connect() as con:
        return task_service.update_task(con, tid, body, user["person_id"])


@router.post("/tasks/{tid}/comments", status_code=201)
def comment(tid: int, body: CommentIn, request: Request, user: dict = Depends(current_user)):
    with connect() as con:
        return idempotency.run_once(con, idempotency_key(request), f"comment:{tid}", lambda: task_service.comment(con, tid, user["person_id"], body.text))
