from fastapi import APIRouter, Depends, Request

from app.api.deps import current_user, idempotency_key
from app.core import idempotency
from app.db.session import connect
from app.schemas.support import ConsentIn, FinalizeIn, ItemIn, MetricIn, MutedIn, PersonIn, ReviewIn, SegmentIn, SpokenIn
from app.services import call_service, meeting_service

router = APIRouter()


@router.get("/channels/{cid}/meetings")
def room_meetings(cid: str, limit: int = 20, user: dict = Depends(current_user)):
    """The meeting history of a room, and what was agreed last time so a new call or a text conversation can pick up from it."""
    with connect() as con:
        return {"items": meeting_service.list_for_channel(con, cid, user["person_id"], max(1, min(limit, 100))), "resume": meeting_service.resume_context(con, cid, user["person_id"])}


@router.get("/meetings/{mid}")
def notes(mid: int, user: dict = Depends(current_user)):
    with connect() as con:
        return meeting_service.notes(con, mid, user["person_id"])


@router.get("/meetings/{mid}/state")
def state(mid: int, user: dict = Depends(current_user)):
    with connect() as con:
        return meeting_service.state(con, mid, user["person_id"])


@router.post("/meetings/{mid}/consent")
def consent(mid: int, body: ConsentIn, user: dict = Depends(current_user)):
    with connect() as con:
        return meeting_service.consent(con, mid, user["person_id"], body.transcript)


@router.post("/meetings/{mid}/transcript", status_code=201)
def add_segment(mid: int, body: SegmentIn, user: dict = Depends(current_user)):
    with connect() as con:
        return meeting_service.add_segment(con, mid, user["person_id"], body.text, body.source)


@router.get("/meetings/{mid}/transcript")
def transcript(mid: int, after: int = 0, user: dict = Depends(current_user)):
    with connect() as con:
        return meeting_service.segments(con, mid, user["person_id"], after)


@router.post("/meetings/{mid}/items", status_code=201)
def propose(mid: int, body: ItemIn, request: Request, user: dict = Depends(current_user)):
    with connect() as con:
        return idempotency.run_once(con, idempotency_key(request), f"meeting:item:{mid}", lambda: meeting_service.propose(con, mid, body.kind, body.text, body.owner_id, user["person_id"]))


@router.post("/meetings/items/{iid}/review")
def review(iid: int, body: ReviewIn, user: dict = Depends(current_user)):
    with connect() as con:
        return meeting_service.review(con, iid, body.decision, user["person_id"])


@router.post("/meetings/items/{iid}/task", status_code=201)
def make_task(iid: int, request: Request, user: dict = Depends(current_user)):
    with connect() as con:
        return idempotency.run_once(con, idempotency_key(request), f"meeting:task:{iid}", lambda: meeting_service.make_task(con, iid, user["person_id"]))


@router.post("/meetings/{mid}/finalize")
def finalize(mid: int, body: FinalizeIn, user: dict = Depends(current_user)):
    with connect() as con:
        return meeting_service.finalize(con, mid, user["person_id"], body.text)


@router.post("/meetings/{mid}/attention")
def attention(mid: int, body: PersonIn, user: dict = Depends(current_user)):
    with connect() as con:
        return meeting_service.attention(con, mid, user["person_id"], body.person)


@router.put("/meetings/{mid}/muted")
def muted(mid: int, body: MutedIn, user: dict = Depends(current_user)):
    with connect() as con:
        return meeting_service.set_muted(con, mid, user["person_id"], body.muted)


@router.post("/meetings/{mid}/speaking")
def speaking(mid: int, user: dict = Depends(current_user)):
    """The signed-in person has started to speak. Whoever is speaking is cut off."""
    with connect() as con:
        return meeting_service.human_speaking(con, mid, user["person_id"])


@router.post("/meetings/{mid}/spoken")
def spoken(mid: int, body: SpokenIn, user: dict = Depends(current_user)):
    with connect() as con:
        return {"actions": meeting_service.spoken(con, mid, body.agent, body.token, user["person_id"])}


@router.get("/meetings/{mid}/events")
def events(mid: int, after: int = 0, user: dict = Depends(current_user)):
    with connect() as con:
        meeting_service.state(con, mid, user["person_id"])               # checks you may see this meeting
        return meeting_service.events(mid, after)


@router.get("/meetings/{mid}/metrics")
def metrics(mid: int, user: dict = Depends(current_user)):
    with connect() as con:
        return meeting_service.metrics(con, mid, user["person_id"])


@router.post("/meetings/{mid}/metrics", status_code=201)
def record(mid: int, body: MetricIn, user: dict = Depends(current_user)):
    with connect() as con:
        meeting_service.record_metric(con, mid, body.kind, body.value, body.person or user["person_id"], by=user["person_id"])
        return {"recorded": True}


@router.post("/calls/{call_id}/remove")
def remove(call_id: int, body: PersonIn, user: dict = Depends(current_user)):
    with connect() as con:
        return call_service.remove(con, call_id, user["person_id"], body.person)


@router.post("/calls/{call_id}/end")
def end(call_id: int, user: dict = Depends(current_user)):
    with connect() as con:
        return call_service.end_for_all(con, call_id, user["person_id"])
