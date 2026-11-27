"""The AiNanban API, version 1. Every route is under /api/ext/v1 and answers in one envelope:

    {"ok": true,  "data": {...}, "protocol_version": "1.0", "server_time": "..."}
    {"ok": false, "error": {"code": "scope_missing", "message": "plain English", ...}, "protocol_version": "1.0"}

Only /register and /token/refresh are open. Everything else needs `Authorization: Bearer <access token>` and a scope for what it does.
This is separate from the browser sign-in: reaching the server over Tailscale proves nothing here, and a cookie is never accepted.
The full contract is in docs/integrations/ainanban-api-v1.md.
"""
import re

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from app.connectors import mail
from app.core import policy
from app.core.errors import ExtError
from app.core.util import now
from app.db.session import connect
from app.schemas.support import RefreshIn, RegisterIn, ReplyIn, TicketIn
from app.services import assistant_service, audit_service, ticket_service

router = APIRouter(prefix="/ext/v1")


def envelope(data: dict, status: int = 200) -> JSONResponse:
    return JSONResponse({"ok": True, "data": data, "protocol_version": policy.PROTOCOL_VERSION, "server_time": now()}, status_code=status)


def _ticket_id(ref: str) -> int:
    found = re.fullmatch(r"(?:SUP-)?0*(\d+)", ref.strip(), flags=re.I)
    if not found:
        raise ExtError("not_found", "There is no such ticket for this assistant.", 404)
    return int(found.group(1))


@router.post("/register")
def register(body: RegisterIn, request: Request):
    """Exchange the administrator's one-time code for an access token and a refresh token."""
    with connect() as con:
        return envelope(assistant_service.register(con, body.code, request.client.host if request.client else "unknown", account_ref=body.account_ref, device=body.device,
                                                   app_version=body.app_version, protocol_version=body.protocol_version), 201)


@router.post("/token/refresh")
def refresh(body: RefreshIn):
    """Swap a refresh token for a new pair. A refresh token works once."""
    with connect() as con:
        return envelope(assistant_service.refresh(con, body.refresh_token))


@router.post("/token/revoke")
def sign_out(request: Request):
    with connect() as con:
        assistant_service.sign_out(con, assistant_service.authenticate(con, request.headers.get("Authorization")))
        return envelope({"revoked": True})


@router.get("/health")
def health(request: Request):
    """Is the connection good? Also the call an assistant makes when it reconnects: it says what it may do and whether support is reachable."""
    with connect() as con:
        a = assistant_service.authenticate(con, request.headers.get("Authorization"))
        assistant_service.require(a, "health:read")
        con.commit()                          # the sign-in is recorded; the network check below must not hold the database
        mailbox = mail.get_connector().status()
        return envelope({"status": "ok", "assistant": {"id": a["id"], "scopes": a["scopes"]}, "support_mailbox": {"connected": mailbox["connected"]}})


@router.post("/support/tickets")
def create_ticket(body: TicketIn, request: Request):
    """A support ticket. Sending the same request_id again returns the same ticket (200) instead of making another (201)."""
    with connect() as con:
        a = assistant_service.authenticate(con, request.headers.get("Authorization"))
        ticket, duplicate = ticket_service.create_from_assistant(con, a, client_request_id=body.request_id, category=body.category, subject=body.subject, body=body.body,
                                                                 external_message_id=body.external_message_id, requester_ref=body.requester_ref)
        return envelope({"ticket": ticket, "duplicate": duplicate}, 200 if duplicate else 201)


@router.post("/features")
def create_feature(body: TicketIn, request: Request):
    """A feature request. It becomes a ticket with the feature lifecycle, and nothing is built without a person's approval."""
    with connect() as con:
        a = assistant_service.authenticate(con, request.headers.get("Authorization"))
        ticket, duplicate = ticket_service.create_from_assistant(con, a, client_request_id=body.request_id, category="feature_request", subject=body.subject, body=body.body,
                                                                 external_message_id=body.external_message_id, requester_ref=body.requester_ref)
        return envelope({"ticket": ticket, "duplicate": duplicate}, 200 if duplicate else 201)


@router.get("/support/tickets")
def tickets(request: Request, status: str | None = None):
    with connect() as con:
        a = assistant_service.authenticate(con, request.headers.get("Authorization"))
        assistant_service.require(a, "support:read")
        return envelope({"tickets": ticket_service.list_for(con, a, status)})


@router.get("/support/tickets/{ref}")
def ticket(ref: str, request: Request):
    with connect() as con:
        a = assistant_service.authenticate(con, request.headers.get("Authorization"))
        assistant_service.require(a, "support:read")
        return envelope({"ticket": ticket_service.get_ticket_for(con, a, _ticket_id(ref))})


@router.post("/support/tickets/{ref}/reply")
def reply(ref: str, body: ReplyIn, request: Request):
    with connect() as con:
        a = assistant_service.authenticate(con, request.headers.get("Authorization"))
        t, duplicate = ticket_service.reply_from_assistant(con, a, _ticket_id(ref), body.request_id, body.body)
        return envelope({"ticket": t, "duplicate": duplicate}, 200 if duplicate else 201)


@router.get("/events")
def events(request: Request, after: int = 0, limit: int = 100):
    """What Echo has to tell this assistant, from the cursor it last saw. Reconnect and ask again from the same cursor: nothing is lost or repeated."""
    with connect() as con:
        a = assistant_service.authenticate(con, request.headers.get("Authorization"))
        assistant_service.require(a, "support:read")
        return envelope(assistant_service.events_after(con, a["id"], max(0, after), max(1, min(limit, 200))))


@router.get("/activity")
def activity(request: Request, after: int = 0, kind: str | None = None, limit: int = 100):
    """The audit records of the support work done for this assistant. Only its own are ever returned."""
    with connect() as con:
        a = assistant_service.authenticate(con, request.headers.get("Authorization"))
        assistant_service.require(a, "activity:read")
        if kind is not None and kind not in policy.AUDIT_KINDS:
            raise ExtError("invalid_request", f"kind must be one of: {', '.join(policy.AUDIT_KINDS)}.", 422)
        return envelope(audit_service.page(con, a["id"], max(0, after), kind, max(1, min(limit, 200))))
