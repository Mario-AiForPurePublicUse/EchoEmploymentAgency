import json
import sqlite3

from fastapi import APIRouter, Body, Depends

from app import ops
from app.api.deps import current_user, requires
from app.connectors import mail
from app.core import config, meta, policy
from app.core.errors import Failure, Invalid
from app.core.util import now
from app.db.session import connect
from app.intelligence import providers
from app.services import (account_service, ack_service, approval_service, budget_service, channel_service, media_service, meeting_service, repo_service, sandbox_service, delegation_service, employee_service, job_service, model_registry_service, notification_service,
                          face_service, product_service, resource_service, usage_service)

router = APIRouter()
INFRA = "Only the administrator can see and use the administration screens."
admin = Depends(requires("infrastructure", INFRA))
SECURITY_KINDS = ("tool_denied", "pairing_refused", "device_credential_issued", "device_invited", "resource_approved", "resource_revoked", "emergency_stop", "emergency_stop_cleared",
                  "conversation_revoked", "conversation_permissions", "employee_lifecycle", "employee_access_revoked", "model_state", "voice_interrupted", "work_paused", "job_cancelled")


def version_info() -> dict:
    try:
        entries = json.loads(config.CHANGELOG_PATH.read_text(encoding="utf-8")).get("entries", [])
    except (OSError, ValueError):
        entries = []
    top = entries[0] if entries else {}
    version = top.get("version", config.APP_VERSION_FALLBACK)
    return {"version": version, "date": top.get("date", ""), "build": f"{version}+{top.get('date', '').replace('-', '')}", "schema_version": config.SCHEMA_VERSION, "api_compat": config.API_COMPAT,
            "harness_schema_version": policy.HARNESS_SCHEMA_VERSION}


@router.get("/version")
def version():
    """The application version, build, database schema version, API compatibility level and harness schema version, together, so they cannot drift apart unseen."""
    return version_info()


@router.get("/admin/overview", dependencies=[admin])
def overview():
    with connect() as con:
        employees = []
        for e in employee_service.list_employees(con):
            employees.append({"id": e["id"], "uid": e["uid"], "name": e["name"], "job_title": e["job_title"], "rank": e["rank"], "department": e["department"], "lifecycle": e["lifecycle"], "lifecycle_label": e["lifecycle_label"],
                              "availability": e["status"], "provider": e["provider"], "model_id": e["model_id"], "resources": e["resources"], "harness_version": e["harness_version"],
                              "config_version": e["config_version"], "channels": channel_service.state(con, e["id"]), "qualification_missing": employee_service.qualification_complete(e)})
        mailbox = mail.get_connector().status()
        health = ops.health(con, mailbox)
        blocked = {"jobs": job_service.list_jobs(con, state="uncertain") + job_service.list_jobs(con, state="dead") + job_service.list_jobs(con, state="failed"),
                   "tasks": [dict(r) for r in con.execute("SELECT id,title,blocker FROM tasks WHERE status='blocked'")],
                   "acknowledgments": [dict(r) for r in con.execute("SELECT id,ticket_id,error_stage,error_code,error_detail FROM acknowledgments WHERE state='failed'")]}
        return {"version": version_info(), "employees": employees, "resources": resource_service.list_resources(con), "models": model_registry_service.list_models(con),
                "providers": providers.describe(), "jobs": {"counts": job_service.counts(con), "recent": job_service.list_jobs(con, limit=20), "stopped": job_service.stopped(con)},
                "delegations": delegation_service.list_delegations(con, 20),
                "products": [{"id": p["id"], "name": p["name"], "status": p["status_label"], "integrations": product_service.integrations(con, p["id"])} for p in product_service.list_products(con)],
                "approvals": approval_service.list_approvals(con, "pending"),
                "usage": {**usage_service.summary(con, 30), "cost": "Not recorded. No prices or spending are stored, so no cost is shown."},
                "backups": {"items": ops.list_backups()[:10], "last": meta.get(con, "backup.last") or None, "hours": config.backup_hours()},
                "health": health, "blocked": blocked, "mailbox": mailbox, "workload": policy.WORKLOAD,
                "costs": budget_service.summary(con), "sandbox": {**sandbox_service.capability(), "runs": sandbox_service.runs(con, 10)}, "accounts": account_service.accounts(con),
                "media": media_service.status(), "calls": meeting_service.live_floors(con), "repositories": [{"product": p["id"], "name": p["name"], "sources": repo_service.sources(con, p["id"])} for p in product_service.list_products(con)],
                "attachments": {"stored": con.execute("SELECT COUNT(*) FROM attachments WHERE state='clean'").fetchone()[0], "quarantined": con.execute("SELECT COUNT(*) FROM attachments WHERE state='quarantined'").fetchone()[0],
                                "rejected": con.execute("SELECT COUNT(*) FROM attachments WHERE state='rejected'").fetchone()[0]},
                "faces": face_service.overview(con),
                "sessions": [dict(r) for r in con.execute("SELECT s.id, s.user_login, s.created_at, s.last_seen, s.expires_at, s.address, s.agent FROM sessions s WHERE s.revoked_at IS NULL AND s.expires_at>? ORDER BY s.last_seen DESC", (now(),))],
                "security": [dict(r) for r in con.execute(f"SELECT * FROM activity_log WHERE kind IN ({','.join('?' * len(SECURITY_KINDS))}) ORDER BY id DESC LIMIT 40", SECURITY_KINDS)]}


@router.get("/admin/health", dependencies=[admin])
def health():
    with connect() as con:
        return ops.health(con, mail.get_connector().status())


@router.post("/admin/backups", status_code=201, dependencies=[admin])
def make_backup():
    with connect() as con:
        con.commit()
        try:
            result = ops.backup()
        except (RuntimeError, OSError, sqlite3.Error) as err:
            raise Failure("backup", "backup_failed", str(err), 500)
        meta.put(con, "backup.last", now())
        return result


@router.get("/admin/backups", dependencies=[admin])
def backups():
    return {"items": ops.list_backups()}


@router.post("/admin/backups/check", dependencies=[admin])
def check_backup(body: dict = Body(...)):
    """Restore a backup into a temporary file and compare it with the live database. Nothing live changes."""
    name = str(body.get("name", ""))
    if "/" in name or "\\" in name or not name.startswith("echo-"):
        raise Invalid("Choose one of the listed backups.")
    try:
        return ops.restore_check(config.backup_dir() / name)
    except (OSError, sqlite3.Error) as err:
        raise Failure("backup", "restore_check_failed", str(err), 500)


@router.get("/admin/delegations", dependencies=[admin])
def delegations():
    with connect() as con:
        return {"items": delegation_service.list_delegations(con)}


@router.post("/delegations", status_code=201, dependencies=[admin])
def delegate(body: dict = Body(...), user: dict = Depends(current_user)):
    with connect() as con:
        return delegation_service.delegate(con, user["person_id"], str(body.get("assigned_to", "")), str(body.get("objective", "")), product_id=body.get("product_id"), tools=body.get("tools"),
                                           data_scope=body.get("data_scope"), priority=str(body.get("priority", "normal")), deadline=body.get("deadline"), deliverable=str(body.get("deliverable", "")),
                                           verification=str(body.get("verification", "")), budget_tokens=body.get("budget_tokens"), needs_approval=bool(body.get("needs_approval")),
                                           parent_task_id=body.get("parent_task_id"), parent_delegation_id=body.get("parent_delegation_id"))


@router.post("/admin/accounts/{login}/suspend", dependencies=[admin])
def suspend_account(login: str, body: dict = Body(default={}), user: dict = Depends(current_user)):
    with connect() as con:
        return account_service.suspend(con, user["login"], login, str(body.get("reason", "")))


@router.post("/admin/accounts/{login}/resume", dependencies=[admin])
def resume_account(login: str, user: dict = Depends(current_user)):
    with connect() as con:
        return account_service.resume(con, user["login"], login)


@router.get("/admin/accounts", dependencies=[admin])
def list_accounts():
    with connect() as con:
        return {"items": account_service.accounts(con)}


@router.get("/admin/costs", dependencies=[admin])
def costs():
    """Prices, budgets and what is held or spent, each kind of figure on its own. No real spending has happened unless a paid provider was connected, and none is."""
    with connect() as con:
        return budget_service.summary(con)


@router.post("/admin/pricing", status_code=201, dependencies=[admin])
def add_price(body: dict = Body(...), user: dict = Depends(current_user)):
    with connect() as con:
        return budget_service.add_price(con, user["person_id"], provider=str(body.get("provider", "")), model=str(body.get("model", "")), currency=str(body.get("currency", "")),
                                        input_micro=body.get("input_micro"), output_micro=body.get("output_micro"), cached_input_micro=body.get("cached_input_micro", 0),
                                        tool_micro=body.get("tool_micro", 0), effective_from=str(body.get("effective_from", "")), source=str(body.get("source", "")))


@router.post("/admin/pricing/{pid}/approve", dependencies=[admin])
def approve_price(pid: int, user: dict = Depends(current_user)):
    with connect() as con:
        return budget_service.approve_price(con, user["person_id"], pid)


@router.post("/admin/budgets", status_code=201, dependencies=[admin])
def set_budget(body: dict = Body(...), user: dict = Depends(current_user)):
    with connect() as con:
        return budget_service.set_budget(con, user["person_id"], scope=str(body.get("scope", "")), scope_id=str(body.get("scope_id", "")), currency=str(body.get("currency", "")),
                                         limit_micro=body.get("limit_micro"), period=str(body.get("period", "total")))


@router.post("/admin/reservations/{rid}/invoice", dependencies=[admin])
def invoice(rid: int, body: dict = Body(...), user: dict = Depends(current_user)):
    with connect() as con:
        return budget_service.record_invoice(con, user["person_id"], rid, body.get("amount_micro"), str(body.get("note", "")))


@router.get("/admin/sandbox", dependencies=[admin])
def sandbox_state():
    """Whether running commands is possible on this computer, on what terms, and the recent runs."""
    with connect() as con:
        return {"capability": sandbox_service.capability(), "runs": sandbox_service.runs(con, 20)}
