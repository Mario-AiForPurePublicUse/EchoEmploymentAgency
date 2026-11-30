from fastapi import APIRouter, Depends
from fastapi.responses import FileResponse

from app import background
from app.api.deps import current_user, requires
from app.connectors import mail
from app.core import config, meta
from app.db.session import connect
from app.schemas.support import AnalysisIn, DraftIn, StageIn, TicketPatch
from app.services import attachment_service, ticket_service

router = APIRouter()
SUPPORT = "Only the administrator can work the support queue."


@router.get("/support/overview", dependencies=[Depends(requires("support", SUPPORT))])
def overview():
    """The mailbox and the background worker, said plainly, and the numbers for the queue."""
    with connect() as con:
        return {"mailbox": mail.get_connector().status(), "counts": ticket_service.counts(con),
                "worker": {"enabled": config.worker_enabled(), "seconds": config.worker_seconds(), "last_run": meta.get(con, "worker.last_run") or None, "last_error": meta.get(con, "worker.last_error")}}


@router.get("/support/tickets", dependencies=[Depends(requires("support", SUPPORT))])
def tickets(view: str = "queue", category: str | None = None):
    with connect() as con:
        return {"items": ticket_service.list_tickets(con, view=view, category=category)}


@router.get("/support/tickets/{tid}", dependencies=[Depends(requires("support", SUPPORT))])
def ticket(tid: int):
    with connect() as con:
        return ticket_service.get_ticket(con, tid, mark_read=True)


@router.patch("/support/tickets/{tid}", dependencies=[Depends(requires("support", SUPPORT))])
def patch(tid: int, body: TicketPatch, user: dict = Depends(current_user)):
    with connect() as con:
        if body.category:
            ticket_service.set_category(con, tid, body.category, user["person_id"])
        if body.status:
            ticket_service.set_status(con, tid, body.status, user["person_id"])
        return ticket_service.get_ticket(con, tid)


@router.post("/support/tickets/{tid}/draft", status_code=201, dependencies=[Depends(requires("support", SUPPORT))])
def draft(tid: int, body: DraftIn, user: dict = Depends(current_user)):
    with connect() as con:
        return ticket_service.draft_reply(con, tid, body.body, user["person_id"])


@router.post("/support/messages/{mid}/approve", dependencies=[Depends(requires("support", SUPPORT))])
def approve(mid: int, user: dict = Depends(current_user)):
    """Approve a drafted reply. That is the authorization to send it, and it is sent straight away. If sending fails, the reason is kept; the worker retries a temporary failure, and a person can press Try Again."""
    with connect() as con:
        return ticket_service.approve_reply(con, mid, user["person_id"])


@router.post("/support/messages/{mid}/discard", dependencies=[Depends(requires("support", SUPPORT))])
def discard(mid: int, user: dict = Depends(current_user)):
    with connect() as con:
        return ticket_service.discard_draft(con, mid, user["person_id"])


@router.post("/support/messages/{mid}/retry", dependencies=[Depends(requires("support", SUPPORT))])
def retry(mid: int):
    with connect() as con:
        return ticket_service.retry_failed(con, mid)


@router.put("/support/tickets/{tid}/analysis", dependencies=[Depends(requires("support", SUPPORT))])
def analysis(tid: int, body: AnalysisIn, user: dict = Depends(current_user)):
    with connect() as con:
        return ticket_service.set_analysis(con, tid, user["person_id"], **body.model_dump())


@router.post("/support/tickets/{tid}/stage", dependencies=[Depends(requires("support", SUPPORT))])
def stage(tid: int, body: StageIn, user: dict = Depends(current_user)):
    with connect() as con:
        return ticket_service.advance(con, tid, body.to, user["person_id"], body.note, body.release_id)


@router.post("/support/poll", dependencies=[Depends(requires("support", SUPPORT))])
def poll():
    """Read the mailbox and send approved replies now, instead of waiting for the next cycle."""
    return background.run_once()


@router.get("/support/tickets/{tid}/attachments")
def attachments(tid: int, user: dict = Depends(requires("support", SUPPORT))):
    """What came with the emails of this ticket, and what became of each. The sender's file name is text to show, never a path."""
    with connect() as con:
        return {"items": attachment_service.for_ticket(con, tid, user["person_id"]), "limits": {"max_bytes": attachment_service.MAX_BYTES, "per_ticket": attachment_service.MAX_PER_TICKET,
                                                                                               "days": attachment_service.ATTACHMENT_DAYS}}


@router.get("/support/tickets/{tid}/attachments/{aid}")
def download(tid: int, aid: str, user: dict = Depends(requires("support", SUPPORT))):
    """Only a clean attachment, only for someone who works support and may see the ticket's product, and always as a download: never shown in the page."""
    with connect() as con:
        path, a = attachment_service.open_for_download(con, tid, aid, user["person_id"])
    return FileResponse(path, media_type="application/octet-stream", content_disposition_type="attachment", filename=a["safe_name"],
                        headers={"X-Content-Type-Options": "nosniff", "Content-Security-Policy": "sandbox; default-src 'none'", "Cache-Control": "private, no-store", "Referrer-Policy": "no-referrer"})


@router.delete("/support/tickets/{tid}/attachments/{aid}")
def delete_attachment(tid: int, aid: str, user: dict = Depends(requires("support", SUPPORT))):
    with connect() as con:
        return attachment_service.delete(con, tid, aid, user["person_id"])
