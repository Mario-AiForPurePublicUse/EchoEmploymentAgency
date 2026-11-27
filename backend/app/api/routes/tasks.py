from fastapi import APIRouter

from app.core import config
from app.db.session import connect
from app.schemas.task import CommentIn, DecisionIn, TicketIn, TicketPatch
from app.services import task_service

router = APIRouter()


@router.get("/tickets")
def tickets():
    with connect() as con:
        return {"items": task_service.list_tickets(con)}


@router.post("/tickets", status_code=201)
def new_ticket(body: TicketIn):
    with connect() as con:
        return task_service.create_ticket(con, body, config.ME)


@router.get("/tickets/{tid}")
def ticket(tid: int):
    with connect() as con:
        return task_service.get_ticket(con, tid)


@router.patch("/tickets/{tid}")
def change_ticket(tid: int, body: TicketPatch):
    with connect() as con:
        return task_service.update_ticket(con, tid, body, config.ME)


@router.post("/tickets/{tid}/comments", status_code=201)
def comment(tid: int, body: CommentIn):
    with connect() as con:
        return task_service.comment(con, tid, config.ME, body.text)


@router.post("/tickets/{tid}/decision")
def decision(tid: int, body: DecisionIn):
    with connect() as con:
        return task_service.decide(con, tid, body.decision, body.note, config.ME)


@router.get("/board/table")
def table():
    """What is on the table in the Board Room: decisions for Krish, blocked work, work in progress, what is next."""
    with connect() as con:
        return task_service.table(con)
