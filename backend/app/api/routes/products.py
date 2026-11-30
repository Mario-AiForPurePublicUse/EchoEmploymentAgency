from fastapi import APIRouter, Body, Depends

from app.api.deps import current_user, requires
from app.core import policy
from app.core.errors import Forbidden
from app.db.session import connect
from app.services import ack_service, product_service as products, repo_service, ticket_service

router = APIRouter()
PRODUCTS = "Only the administrator can manage products."
manage = Depends(requires("products", PRODUCTS))


def _see(con, user: dict, pid: str) -> str:
    products.require_access(con, user["person_id"], pid)
    return user["person_id"]


@router.get("/products")
def list_products(user: dict = Depends(current_user)):
    """The products this account may open. AiNanBan is the first; each gets its own tab."""
    with connect() as con:
        return {"items": [p for p in products.list_products(con) if products.can_access(con, user["person_id"], p["id"])], "status": policy.PRODUCT_STATUS, "platforms": policy.PLATFORMS,
                "distribution": policy.DISTRIBUTION, "tests": policy.TEST_STATUS, "sources": policy.SOURCE_KINDS, "kinds": policy.STATUS_KINDS, "stages": policy.FEATURE_LABEL}


@router.post("/products", status_code=201, dependencies=[manage])
def create(body: dict = Body(...), user: dict = Depends(current_user)):
    with connect() as con:
        return products.create(con, user["person_id"], body)


@router.get("/products/{pid}/overview")
def overview(pid: str, user: dict = Depends(current_user)):
    with connect() as con:
        _see(con, user, pid)
        return products.overview(con, pid)


@router.get("/products/{pid}/development")
def development(pid: str, user: dict = Depends(current_user)):
    with connect() as con:
        _see(con, user, pid)
        return products.development(con, pid)


@router.get("/products/{pid}/support")
def support(pid: str, view: str = "all", user: dict = Depends(current_user)):
    """The product's own tickets: the same ticket system, filtered. Customer text in them is untrusted."""
    with connect() as con:
        _see(con, user, pid)
        return {"items": ticket_service.list_tickets(con, view=view, product_id=pid), "counts": ticket_service.counts(con, product_id=pid), "acknowledgments": ack_service.list_for_product(con, pid)}


@router.get("/products/{pid}/releases")
def releases(pid: str, user: dict = Depends(current_user)):
    with connect() as con:
        _see(con, user, pid)
        return {"items": products.releases(con, pid), "versions": products.versions(con, pid)}


@router.get("/products/{pid}/settings")
def settings(pid: str, user: dict = Depends(current_user)):
    with connect() as con:
        _see(con, user, pid)
        return {"product": products.get(con, pid), "members": products.members(con, pid), "routes": products.routes(con, pid), "integrations": products.integrations(con, pid),
                "templates": ack_service.templates(con, pid), "ack_mode": ack_service.mode(products.get(con, pid)), "categories": policy.TICKET_CATEGORIES}


@router.patch("/products/{pid}", dependencies=[manage])
def update(pid: str, body: dict = Body(...), user: dict = Depends(current_user)):
    with connect() as con:
        return products.update(con, user["person_id"], pid, body)


@router.put("/products/{pid}/members/{person}", dependencies=[manage])
def add_member(pid: str, person: str, body: dict = Body(default={}), user: dict = Depends(current_user)):
    with connect() as con:
        return {"items": products.set_member(con, user["person_id"], pid, person, str(body.get("responsibility", "")))}


@router.delete("/products/{pid}/members/{person}", dependencies=[manage])
def remove_member(pid: str, person: str, user: dict = Depends(current_user)):
    with connect() as con:
        return {"items": products.remove_member(con, user["person_id"], pid, person)}


@router.post("/products/{pid}/routes", status_code=201, dependencies=[manage])
def add_route(pid: str, body: dict = Body(...), user: dict = Depends(current_user)):
    with connect() as con:
        products.route(con, user["person_id"], str(body.get("address", "")), pid)
        return {"items": products.routes(con, pid)}


@router.post("/products/{pid}/releases", status_code=201, dependencies=[manage])
def add_release(pid: str, body: dict = Body(...), user: dict = Depends(current_user)):
    with connect() as con:
        return products.add_release(con, user["person_id"], pid, body)


@router.patch("/releases/{rid}", dependencies=[manage])
def update_release(rid: int, body: dict = Body(...), user: dict = Depends(current_user)):
    with connect() as con:
        return products.update_release(con, user["person_id"], rid, body)


@router.post("/releases/{rid}/request-approval", dependencies=[manage])
def request_release(rid: int, user: dict = Depends(current_user)):
    with connect() as con:
        return products.request_release_approval(con, user["person_id"], rid)


@router.post("/releases/{rid}/distributed", dependencies=[manage])
def distributed(rid: int, body: dict = Body(...), user: dict = Depends(current_user)):
    with connect() as con:
        return products.mark_distributed(con, user["person_id"], rid, str(body.get("evidence", "")), body.get("released_on"))


@router.post("/products/{pid}/status", status_code=201, dependencies=[manage])
def record_status(pid: str, body: dict = Body(...), user: dict = Depends(current_user)):
    with connect() as con:
        return products.record_status(con, user["person_id"], pid, str(body.get("kind", "")), str(body.get("value", "")), source=str(body.get("source", "manual")), origin=str(body.get("origin", "")),
                                      verification=str(body.get("verification", "unverified")), version=str(body.get("version", "")))


@router.post("/products/{pid}/integrations/simulate", dependencies=[manage])
def simulate(pid: str, user: dict = Depends(current_user)):
    """A labelled stand-in for a live integration. Nothing it writes counts as verified."""
    with connect() as con:
        return {"items": products.simulate_sync(con, user["person_id"], pid)}


@router.post("/products/{pid}/audits", status_code=201, dependencies=[manage])
def add_audit(pid: str, body: dict = Body(...), user: dict = Depends(current_user)):
    with connect() as con:
        if "findings" in body:
            return {"items": products.import_audit(con, user["person_id"], pid, str(body.get("document", "")), body["findings"])}
        return products.add_audit(con, user["person_id"], pid, str(body.get("title", "")), str(body.get("severity", "medium")), str(body.get("detail", "")))


@router.post("/audits/{aid}/review", dependencies=[manage])
def review_audit(aid: int, body: dict = Body(...), user: dict = Depends(current_user)):
    with connect() as con:
        return products.review_audit(con, user["person_id"], aid, bool(body.get("accept"))) or {"removed": True}


@router.post("/audits/{aid}/resolve", dependencies=[manage])
def resolve_audit(aid: int, body: dict = Body(...), user: dict = Depends(current_user)):
    with connect() as con:
        return products.resolve_audit(con, user["person_id"], aid, str(body.get("evidence", "")), str(body.get("state", "resolved")))


@router.put("/products/{pid}/templates/{category}", dependencies=[manage])
def set_template(pid: str, category: str, body: dict = Body(...), user: dict = Depends(current_user)):
    with connect() as con:
        return {"items": ack_service.set_template(con, user["person_id"], pid, category, str(body.get("subject", "")), str(body.get("body", "")), bool(body.get("enabled", True)))}


@router.put("/products/{pid}/ack-mode", dependencies=[manage])
def ack_mode(pid: str, body: dict = Body(...), user: dict = Depends(current_user)):
    with connect() as con:
        return ack_service.set_mode(con, user["person_id"], pid, str(body.get("mode", "")))


@router.post("/products/{pid}/ack-live/request", dependencies=[manage])
def request_live(pid: str, user: dict = Depends(current_user)):
    with connect() as con:
        return ack_service.request_live(con, user["person_id"], pid)


@router.post("/products/{pid}/ack-live/enable", dependencies=[manage])
def enable_live(pid: str, body: dict = Body(...), user: dict = Depends(current_user)):
    with connect() as con:
        return ack_service.enable_live(con, user["person_id"], pid, int(body.get("approval_id", 0)))


# --- the unassigned review queue and ticket ownership -------------------------------------------------------------------

@router.post("/tickets/{tid}/product", dependencies=[manage])
def set_ticket_product(tid: int, body: dict = Body(...), user: dict = Depends(current_user)):
    with connect() as con:
        return ticket_service.set_product(con, tid, str(body.get("product_id", "")), user["person_id"])


@router.post("/tickets/{tid}/assign", dependencies=[manage])
def assign_ticket(tid: int, body: dict = Body(...), user: dict = Depends(current_user)):
    with connect() as con:
        return ticket_service.assign(con, tid, body.get("person") or None, user["person_id"])


@router.post("/tickets/{tid}/priority", dependencies=[manage])
def ticket_priority(tid: int, body: dict = Body(...), user: dict = Depends(current_user)):
    with connect() as con:
        return ticket_service.set_priority(con, tid, str(body.get("priority", "")), user["person_id"])


@router.post("/tickets/{tid}/review", dependencies=[manage])
def resolve_review(tid: int, body: dict = Body(...), user: dict = Depends(current_user)):
    """A person decides about a message that was held because it claimed to continue a ticket it could not prove it belonged to: keep it apart, or add it to that ticket."""
    with connect() as con:
        return ticket_service.resolve_review(con, tid, user["person_id"], str(body.get("action", "")), body.get("into"))


# --- the product's repository, read-only ---------------------------------------------------------------------------------

@router.get("/products/{pid}/repository")
def repository(pid: str, user: dict = Depends(current_user)):
    """Where the repository is, when and at which commit it was last read, and what its own documents say: unavailable, stale, reported or verified, kept apart."""
    with connect() as con:
        _see(con, user, pid)
        return repo_service.facts(con, pid)


@router.post("/products/{pid}/repository/sources", status_code=201, dependencies=[manage])
def add_source(pid: str, body: dict = Body(...), user: dict = Depends(current_user)):
    with connect() as con:
        _see(con, user, pid)
        return repo_service.add_source(con, user["person_id"], pid, str(body.get("owner_repo", "")), str(body.get("branch", "main")))


@router.post("/products/{pid}/repository/sources/{sid}/refresh", dependencies=[manage])
def refresh_source(pid: str, sid: int, user: dict = Depends(current_user)):
    """Read it now. This is the only thing that ever contacts GitHub, and only when a person asks."""
    with connect() as con:
        _see(con, user, pid)
        if not any(s["id"] == sid for s in repo_service.sources(con, pid)):
            raise Forbidden("That repository does not belong to this product.")
        return repo_service.refresh(con, user["person_id"], sid)


@router.delete("/products/{pid}/repository/sources/{sid}", dependencies=[manage])
def remove_source(pid: str, sid: int, user: dict = Depends(current_user)):
    with connect() as con:
        _see(con, user, pid)
        if not any(s["id"] == sid for s in repo_service.sources(con, pid)):
            raise Forbidden("That repository does not belong to this product.")
        repo_service.remove_source(con, user["person_id"], sid)
        return {"ok": True}


@router.get("/products/{pid}/repository/imports")
def imports(pid: str, state: str | None = None, user: dict = Depends(current_user)):
    with connect() as con:
        _see(con, user, pid)
        return {"items": repo_service.imports(con, pid, state)}


@router.post("/products/{pid}/repository/imports", status_code=201, dependencies=[manage])
def import_document(pid: str, body: dict = Body(...), user: dict = Depends(current_user)):
    """A document from a local file or a paste. It is read and compared, and waits for review; nothing in it is run."""
    with connect() as con:
        _see(con, user, pid)
        return repo_service.import_text(con, user["person_id"], pid, str(body.get("kind", "")), str(body.get("text", "")), origin="a local file or paste")


@router.post("/products/{pid}/repository/imports/{iid}/review", dependencies=[manage])
def review_import(pid: str, iid: int, body: dict = Body(...), user: dict = Depends(current_user)):
    with connect() as con:
        _see(con, user, pid)
        if repo_service.get_import(con, iid)["product_id"] != pid:
            raise Forbidden("That import does not belong to this product.")
        return repo_service.review(con, user["person_id"], iid, bool(body.get("accept")), str(body.get("note", "")), bool(body.get("acknowledge_lost_ids")))
