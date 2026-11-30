from fastapi import APIRouter, Body, Depends

from app.api.deps import current_user, requires
from app.db.session import connect
from app.services import project_service as projects, task_service

router = APIRouter()
ORG = "Only the administrator can plan company objectives."
plan = Depends(requires("organization", ORG))


@router.get("/objectives")
def overview():
    with connect() as con:
        return projects.overview(con)


@router.post("/objectives", status_code=201, dependencies=[plan])
def add_objective(body: dict = Body(...), user: dict = Depends(current_user)):
    with connect() as con:
        return projects.add_objective(con, user["person_id"], str(body.get("title", "")), str(body.get("description", "")), body.get("owner_id"))


@router.post("/projects", status_code=201, dependencies=[plan])
def add_project(body: dict = Body(...), user: dict = Depends(current_user)):
    with connect() as con:
        return projects.add_project(con, user["person_id"], str(body.get("title", "")), objective_id=body.get("objective_id"), product_id=body.get("product_id"), description=str(body.get("description", "")), owner_id=body.get("owner_id"))


@router.post("/milestones", status_code=201, dependencies=[plan])
def add_milestone(body: dict = Body(...), user: dict = Depends(current_user)):
    with connect() as con:
        return projects.add_milestone(con, user["person_id"], str(body.get("title", "")), project_id=body.get("project_id"), product_id=body.get("product_id"), due_at=body.get("due_at"))


@router.post("/milestones/{mid}/status", dependencies=[plan])
def milestone_status(mid: int, body: dict = Body(...), user: dict = Depends(current_user)):
    with connect() as con:
        return projects.set_milestone_status(con, user["person_id"], mid, str(body.get("status", "")))


@router.get("/tasks/{tid}/evidence")
def get_evidence(tid: int, user: dict = Depends(current_user)):
    with connect() as con:
        task_service.require_access(con, tid, user["person_id"])
        return {"items": projects.evidence(con, tid), "depends_on": projects.dependencies(con, tid)}


@router.post("/tasks/{tid}/evidence", status_code=201)
def add_evidence(tid: int, body: dict = Body(...), user: dict = Depends(current_user)):
    with connect() as con:
        return {"items": projects.add_evidence(con, user["person_id"], tid, str(body.get("kind", "note")), str(body.get("text", "")))}


@router.post("/evidence/{eid}/verify", dependencies=[plan])
def verify_evidence(eid: int, user: dict = Depends(current_user)):
    with connect() as con:
        return projects.verify_evidence(con, user["person_id"], eid)


@router.post("/tasks/{tid}/dependencies", status_code=201)
def add_dependency(tid: int, body: dict = Body(...), user: dict = Depends(current_user)):
    with connect() as con:
        return {"depends_on": projects.add_dependency(con, user["person_id"], tid, int(body.get("depends_on", 0)))}
