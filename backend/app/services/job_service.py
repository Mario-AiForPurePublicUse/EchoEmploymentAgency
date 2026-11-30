"""Durable work: a queue that survives a restart and never runs one piece of work twice.

Everything is in the database, nothing in memory, so a restart picks up exactly where it stopped. The rules:

- Claiming is atomic. One worker takes a job inside one write transaction and receives a lease: a secret token and an expiry. Two workers can
  never hold the same job, and the same job never starts twice from a duplicate delivery (an idempotency key returns the job already made).
- Whoever holds the lease must show its token to heartbeat, checkpoint, finish or fail the job. A worker whose lease expired, whose job was
  cancelled, or whose employee was suspended in the meantime is refused, so a stale worker cannot complete work it no longer has authority for.
- A job that fails is retried a bounded number of times with a growing delay, and then it is dead. Its failure keeps the stage, the code and the
  cause (rule: a refusal, a send failure and a missing device are never all rewritten as "timeout").
- A job that may have changed something outside Echo (external_effect) is never retried blindly. If its outcome is unknown it becomes
  Uncertain, and a person reconciles it (it happened, or it did not) before anything runs again.
- A job that needs an approval waits for it and is cancelled if it is declined.
- Emergency stop, a lifecycle change or a pause stops new claims at once; running jobs are told at their next heartbeat.

Voice, text and execution are separate channels with separate queues, flags and cancellation: see channel_service.
"""
import hashlib
import json
import secrets
import sqlite3
from datetime import datetime, timezone

from app.core import config, meta, policy
from app.core.errors import Conflict, Failure, Forbidden, Invalid, NotFound
from app.core.util import now
from app.services import activity_service, employee_service, org_service, usage_service

STOPPED_KEY = meta.EMERGENCY_STOP


def _row(con: sqlite3.Connection, jid: int) -> sqlite3.Row:
    row = con.execute("SELECT * FROM jobs WHERE id=?", (jid,)).fetchone()
    if row is None:
        raise NotFound("There is no job with that number.")
    return row


def view(row: sqlite3.Row, secret: bool = False) -> dict:
    d = dict(row)
    for key in ("payload", "checkpoint"):
        d[key] = json.loads(d[key] or "{}")
    d["result"] = json.loads(d["result"]) if d["result"] else None
    d["key"] = f"JOB-{d['id']:05d}"
    d["state_label"] = d["state"].replace("_", " ").capitalize()
    d["workload_label"] = policy.WORKLOAD[d["workload"]]
    d["cancel_requested"] = bool(d["cancel_requested"])
    d["external_effect"] = bool(d["external_effect"])
    if not secret:
        d.pop("lease_token", None)
    return d


def get(con: sqlite3.Connection, jid: int) -> dict:
    return view(_row(con, jid))


def events(con: sqlite3.Connection, jid: int) -> list[dict]:
    _row(con, jid)
    return [{**dict(r), "data": json.loads(r["data"])} for r in con.execute("SELECT * FROM job_events WHERE job_id=? ORDER BY id", (jid,))]


def _event(con: sqlite3.Connection, job: sqlite3.Row | dict, kind: str, **data) -> None:
    con.execute("INSERT INTO job_events(job_id,at,kind,data,correlation_id) VALUES(?,?,?,?,?)", (job["id"], now(), kind, json.dumps(data, default=str), job["correlation_id"]))


def _write(con: sqlite3.Connection) -> None:
    """Start the write transaction now, so a second worker waits here and then sees what the first one did."""
    if not con.in_transaction:
        con.execute("BEGIN IMMEDIATE")


def stopped(con: sqlite3.Connection) -> bool:
    return meta.emergency_stopped(con)


def channel_flag(con: sqlite3.Connection, pid: str, channel: str, flag: str) -> bool:
    row = con.execute(f"SELECT {flag} FROM employee_channels WHERE person_id=? AND channel=?", (pid, channel)).fetchone()
    return bool(row) and bool(row[flag])


def check_budget(con: sqlite3.Connection, employee_id: str) -> None:
    """Refuse when the employee has used its daily token limit. Used when work is queued and before every model call."""
    limit = con.execute("SELECT daily_token_limit FROM employees WHERE person_id=?", (employee_id,)).fetchone()
    if limit and limit["daily_token_limit"] is not None:
        used = con.execute("SELECT COALESCE(SUM(input_tokens+output_tokens),0) FROM usage WHERE person_id=? AND at>=?", (employee_id, now()[:10] + "T00:00:00Z")).fetchone()[0]
        if used >= limit["daily_token_limit"]:
            raise Failure("budget", "daily_token_limit_reached", f"{employee_id} has used {used} of {limit['daily_token_limit']} tokens today.", 429)


# --- making work -----------------------------------------------------------------------------------------------------

def enqueue(con: sqlite3.Connection, *, employee_id: str, channel: str, kind: str, created_by: str, payload: dict | None = None, title: str = "", workload: int = 4,
            correlation_id: str | None = None, idempotency_key: str | None = None, parent_job_id: int | None = None, delegation_id: int | None = None, depth: int = 0,
            approval_id: int | None = None, external_effect: bool = False, deadline: str | None = None, task_id: int | None = None, product_id: str | None = None,
            max_attempts: int = policy.MAX_ATTEMPTS, not_before: str | None = None) -> dict:
    if channel not in policy.EMPLOYEE_CHANNELS or workload not in policy.WORKLOAD:
        raise Invalid("Choose a channel (voice, text, execution) and a workload class from 1 to 5.")
    _write(con)
    if idempotency_key:
        seen = con.execute("SELECT * FROM jobs WHERE idempotency_key=?", (idempotency_key,)).fetchone()
        if seen:
            return view(seen)                                  # the same delivery again: the first job is the answer
    employee_service.require_working(con, employee_id)
    if approval_id:                                                    # the approval must be this requester's, and one approval gates one piece of work
        asked = con.execute("SELECT requested_by FROM approvals WHERE id=?", (approval_id,)).fetchone()
        if asked is None or asked["requested_by"] not in (employee_id, created_by):
            raise Forbidden("That approval was not given to this employee or to whoever is queueing the work, so it cannot gate it.")
        if con.execute("SELECT 1 FROM jobs WHERE approval_id=?", (approval_id,)).fetchone():
            raise Conflict("That approval already gates another piece of work. An approval is for one thing.")
    if kind.startswith("reference.") != employee_service.is_fixture(employee_id):
        raise Forbidden("Reference work and fixture identities belong together: a fixture runs only reference work, and reference work runs only for a fixture.")
    if stopped(con) or channel_flag(con, employee_id, channel, "stopped"):
        raise Forbidden("Execution is stopped. Nothing new can be queued until a person clears the emergency stop.")
    waiting = con.execute("SELECT COUNT(*) FROM jobs WHERE workload=? AND state IN ('queued','awaiting_approval')", (workload,)).fetchone()[0]
    if waiting >= policy.QUEUE_LIMIT[workload]:
        raise Failure("queue", "queue_full", f"{waiting} jobs of class {workload} ({policy.WORKLOAD[workload]}) are already waiting; the limit is {policy.QUEUE_LIMIT[workload]}.", 429)
    check_budget(con, employee_id)
    state = "awaiting_approval" if approval_id else "queued"
    stamp = now()
    cur = con.execute("""INSERT INTO jobs(employee_id,channel,kind,title,payload,state,workload,max_attempts,correlation_id,parent_job_id,delegation_id,depth,idempotency_key,approval_id,
                         external_effect,deadline,not_before,task_id,product_id,created_by,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                      (employee_id, channel, kind, title[:200], json.dumps(payload or {}), state, workload, max_attempts, correlation_id or secrets.token_hex(8), parent_job_id, delegation_id,
                       depth, idempotency_key, approval_id, 1 if external_effect else 0, deadline, not_before, task_id, product_id, created_by, stamp, stamp))
    job = _row(con, cur.lastrowid)
    _event(con, job, "queued", by=created_by, state=state)
    return view(job)


def release_gated(con: sqlite3.Connection) -> int:
    """Jobs waiting for an approval: approved ones are queued, declined or revoked ones are cancelled with the reason. A queued job whose approval was revoked or expired meanwhile
    is cancelled too: an approval is checked again when the work is about to start, not only when it was given."""
    n = 0
    for j in con.execute("""SELECT j.*, a.status AS astatus, a.note AS anote, a.revoked_at AS arevoked, a.expires_at AS aexpires FROM jobs j JOIN approvals a ON a.id=j.approval_id
                            WHERE (j.state='awaiting_approval' AND (a.status<>'pending' OR a.revoked_at IS NOT NULL)) OR (j.state='queued' AND j.attempts=0 AND (a.revoked_at IS NOT NULL OR (a.expires_at IS NOT NULL AND a.expires_at<?)))""", (now(),)).fetchall():
        if j["arevoked"]:
            _finish(con, j, "cancelled", error=("approval", "revoked", "A person revoked the approval this work depended on."))
        elif j["state"] == "queued":
            _finish(con, j, "cancelled", error=("approval", "expired", f"The approval this work depended on expired at {j['aexpires']} before it started."))
        elif j["astatus"] == "approved":
            con.execute("UPDATE jobs SET state='queued', updated_at=?, version=version+1 WHERE id=?", (now(), j["id"]))
            _event(con, j, "approved")
        else:
            _finish(con, j, "cancelled", error=("approval", "declined", j["anote"] or "A person declined the approval this work was waiting for."))
        n += 1
    return n


# --- taking work -----------------------------------------------------------------------------------------------------

def _running_on(con: sqlite3.Connection, resource_id: str) -> int:
    return con.execute("SELECT COUNT(*) FROM jobs WHERE state='running' AND resource_id=?", (resource_id,)).fetchone()[0]


def _eligible(con: sqlite3.Connection, job: sqlite3.Row, resource_id: str) -> bool:
    """May this resource take this job? The job's own placement, the employee's list of resources, its privacy, what a phone may take, and that the resource has the model."""
    if job["resource_id"] and job["resource_id"] != resource_id:
        return False
    e = con.execute("SELECT resources, privacy FROM employees WHERE person_id=?", (job["employee_id"],)).fetchone()
    r = con.execute("SELECT kind FROM resources WHERE id=?", (resource_id,)).fetchone()
    if e is None or r is None or resource_id not in json.loads(e["resources"]):
        return False
    if e["privacy"] == "local_only" and r["kind"] == "remote_service":
        return False
    if r["kind"] in policy.INTERMITTENT_KINDS and job["workload"] < 3:
        return False
    if job["model_id"]:
        if not con.execute("SELECT 1 FROM resource_models WHERE resource_id=? AND model_id=?", (resource_id, job["model_id"])).fetchone():
            return False
        reg = con.execute("SELECT state FROM model_registry WHERE id=?", (job["model_id"],)).fetchone()
        if reg and reg["state"] not in policy.SCHEDULABLE_MODEL_STATES:
            return False
    return True


def claim(con: sqlite3.Connection, worker: str, *, employee_id: str | None = None, channel: str | None = None, resource_id: str | None = None,
          max_workload: int = 5, lease_seconds: int = policy.LEASE_SECONDS, kinds: tuple[str, ...] | None = None) -> dict | None:
    """Take the next job, or None. Chooses by class first (voice before text before urgent before background), then the employee with the fewest jobs
    running, then the oldest. A resource keeps its reserved slots free for voice and text. The returned job carries the lease_token."""
    _write(con)
    if stopped(con) or not config.activation_enabled():       # nothing is handed to a worker while Echo is stopped or activation is off
        return None
    reap(con)
    release_gated(con)
    room = None
    if resource_id:
        res = con.execute("SELECT concurrency, reserve_interactive FROM resources WHERE id=? AND state='approved'", (resource_id,)).fetchone()
        if res is None:
            raise Forbidden("That computing resource is not approved, so it cannot take work.")
        busy = _running_on(con, resource_id)
        if busy >= res["concurrency"]:
            return None
        room = res["concurrency"] - res["reserve_interactive"] - busy      # slots a background job may use; voice and text may use the reserved ones as well
    sql = """SELECT j.* FROM jobs j JOIN employees e ON e.person_id=j.employee_id
             LEFT JOIN employee_channels c ON c.person_id=j.employee_id AND c.channel=j.channel
             WHERE j.state='queued' AND e.lifecycle='active' AND COALESCE(c.paused,0)=0 AND COALESCE(c.stopped,0)=0 AND (j.not_before IS NULL OR j.not_before<=?) AND j.workload<=?"""
    args: list = [now(), max_workload]
    if employee_id:
        sql, args = sql + " AND j.employee_id=?", args + [employee_id]
    if channel:
        sql, args = sql + " AND j.channel=?", args + [channel]
    if room is not None and room <= 0:
        sql += " AND j.workload<=2"
    if kinds:
        sql, args = sql + f" AND j.kind IN ({','.join('?' for _ in kinds)})", args + list(kinds)
    sql += " ORDER BY j.workload, (SELECT COUNT(*) FROM jobs r WHERE r.employee_id=j.employee_id AND r.state='running'), j.id LIMIT 80"
    row = next((r for r in con.execute(sql, args).fetchall() if not resource_id or _eligible(con, r, resource_id)), None)
    if row is None:
        return None
    token = secrets.token_hex(16)
    done = con.execute("""UPDATE jobs SET state='running', lease_token=?, lease_owner=?, lease_expires_at=?, heartbeat_at=?, attempts=attempts+1, resource_id=COALESCE(?,resource_id),
                          started_at=COALESCE(started_at,?), updated_at=?, version=version+1 WHERE id=? AND state='queued' AND version=?""",
                        (token, worker, now(lease_seconds / 60), now(), resource_id, now(), now(), row["id"], row["version"])).rowcount
    if not done:
        return None
    job = _row(con, row["id"])
    _event(con, job, "claimed", worker=worker, attempt=job["attempts"], resource=resource_id, token=_digest(token))
    return view(job, secret=True)


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()[:16]


def _already_completed(con: sqlite3.Connection, jid: int, token: str, result: dict | None) -> dict | None:
    """The same worker saying the same thing twice (its first answer was lost on the way back) gets the same answer, not an error and not a second completion. It must hold the
    token of the claim that finished the job, and send the same result; anything else is refused as before."""
    job = _row(con, jid)
    if job["state"] != "succeeded" or not token:
        return None
    claimed = con.execute("SELECT data FROM job_events WHERE job_id=? AND kind='claimed' ORDER BY id DESC LIMIT 1", (jid,)).fetchone()
    if claimed and json.loads(claimed["data"]).get("token") == _digest(token) and json.loads(job["result"] or "{}") == (result or {}):
        return view(job)
    return None


def _held(con: sqlite3.Connection, jid: int, token: str) -> sqlite3.Row:
    """The job, if this token still holds a live lease on it. Anything else is refused with the reason."""
    _write(con)                                            # read the job inside the write transaction, so a cancel or a stop cannot slip in between this check and the update
    job = _row(con, jid)
    if job["state"] != "running" or not token or job["lease_token"] != token:
        raise Conflict(f"This worker no longer holds {view(job)['key']}. It is {job['state']}, and its result is not accepted.")
    if job["lease_expires_at"] < now():
        raise Conflict(f"The lease on {view(job)['key']} expired at {job['lease_expires_at']}, so the result is not accepted.")
    if not employee_service.is_working(con, job["employee_id"]) or stopped(con) or channel_flag(con, job["employee_id"], job["channel"], "stopped"):
        _finish(con, job, "cancelled", error=("authority", "revoked", "The employee was stopped, suspended or paused while the job was running."))
        con.commit()                                           # the cancellation must be kept even though this call is refused
        raise Conflict("The employee's authority to run this job was withdrawn, so it was cancelled and the result is not accepted.")
    return job


def heartbeat(con: sqlite3.Connection, jid: int, token: str, checkpoint: dict | None = None, lease_seconds: int = policy.LEASE_SECONDS) -> dict:
    """Extend the lease and optionally save progress. Tells the worker if it has been asked to cancel."""
    job = _held(con, jid, token)
    if job["cancel_requested"]:
        return {"cancel": True, "lease_expires_at": job["lease_expires_at"]}
    con.execute("UPDATE jobs SET lease_expires_at=?, heartbeat_at=?, checkpoint=COALESCE(?,checkpoint), updated_at=?, version=version+1 WHERE id=? AND state='running' AND lease_token=?",
                (now(lease_seconds / 60), now(), json.dumps(checkpoint) if checkpoint is not None else None, now(), jid, token))
    if checkpoint is not None:
        _event(con, job, "checkpoint", **checkpoint)
    return {"cancel": False, "lease_expires_at": now(lease_seconds / 60)}


def progress(con: sqlite3.Connection, jid: int, token: str, text: str, kind: str = "step", **data) -> None:
    """A line of visible progress: a tool in use, evidence, a blocker. Never the model's private reasoning."""
    job = _held(con, jid, token)
    if kind not in ("step", "tool", "evidence", "blocker", "chunk"):
        raise Invalid("A progress line is a step, tool, evidence, blocker or chunk.")
    _event(con, job, kind, text=text[:1000], **data)


def _finish(con: sqlite3.Connection, job: sqlite3.Row, state: str, result: dict | None = None, error: tuple | None = None) -> None:
    stage, code, detail = error or ("", "", "")
    con.execute("""UPDATE jobs SET state=?, result=?, error_stage=?, error_code=?, error_detail=?, lease_token=NULL, lease_expires_at=NULL, finished_at=?, updated_at=?, version=version+1 WHERE id=? AND state NOT IN ('succeeded','failed','cancelled','dead')""",
                (state, json.dumps(result) if result is not None else None, stage, code, detail[:2000], now(), now(), job["id"]))
    _event(con, job, state, stage=stage, code=code, detail=detail[:500])


def complete(con: sqlite3.Connection, jid: int, token: str, result: dict | None = None, tokens: tuple[int, int] | None = None, model_id: str = "") -> dict:
    again = _already_completed(con, jid, token, result)
    if again:
        return again
    job = _held(con, jid, token)
    if job["cancel_requested"]:
        _finish(con, job, "cancelled", error=("cancel", "cancelled", "Cancelled while it ran, so its result was not kept."))
        con.commit()
        raise Conflict("This job was cancelled while it ran, so its result is not accepted.")
    _finish(con, job, "succeeded", result or {})
    if tokens and (model_id or job["model_id"]):
        usage_service.record(con, job["employee_id"], model_id or job["model_id"], "task", tokens[0], tokens[1])
    return get(con, jid)


def fail(con: sqlite3.Connection, jid: int, token: str, stage: str, code: str, detail: str, retryable: bool = True, outcome_known: bool = False) -> dict:
    """The worker reports a failure. It is retried with a delay while attempts remain, unless the job could have changed something outside Echo and the
    worker cannot say it did not (outcome_known=False): then it waits, Uncertain, for a person."""
    job = _held(con, jid, token)
    error = (stage[:60], code[:80], detail)
    if job["external_effect"] and not outcome_known:
        _finish(con, job, "uncertain", error=error)
    elif retryable and job["attempts"] < job["max_attempts"] and not job["cancel_requested"]:
        delay = 5 * 2 ** (job["attempts"] - 1)
        con.execute("""UPDATE jobs SET state='queued', lease_token=NULL, lease_expires_at=NULL, resource_id=NULL, not_before=?, error_stage=?, error_code=?, error_detail=?,
                       updated_at=?, version=version+1 WHERE id=?""", (now(delay / 60), error[0], error[1], detail[:2000], now(), jid))
        _event(con, job, "retry_scheduled", stage=stage, code=code, detail=detail[:500], after_seconds=delay)
    else:
        _finish(con, job, "dead" if retryable and job["attempts"] >= job["max_attempts"] else "failed", error=error)
    return get(con, jid)


def reap(con: sqlite3.Connection) -> int:
    """Deal with every running job whose lease ran out (the worker crashed, a phone went to sleep, the server restarted)."""
    n = 0
    for job in con.execute("SELECT * FROM jobs WHERE state='running' AND lease_expires_at<?", (now(),)).fetchall():
        n += 1
        why = ("lease", "lease_expired", f"The worker {job['lease_owner']} stopped reporting; its lease ended at {job['lease_expires_at']}.")
        if job["cancel_requested"]:
            _finish(con, job, "cancelled", error=("cancel", "cancelled", "Cancelled; the worker had already stopped."))
        elif job["external_effect"]:
            _finish(con, job, "uncertain", error=("lease", "lease_expired_outcome_unknown", why[2] + " It may have changed something outside Echo, so it will not run again until a person reconciles it."))
        elif employee_service.work_blocker(con, job["employee_id"]) or stopped(con):
            _finish(con, job, "cancelled", error=("authority", "revoked", why[2] + " The employee may no longer work (not Active, activation off, or emergency stop), so it was not put back in the queue."))
        elif job["attempts"] >= job["max_attempts"]:
            _finish(con, job, "dead", error=(*why[:2], why[2] + f" It has been tried {job['attempts']} times."))
        else:
            con.execute("""UPDATE jobs SET state='queued', lease_token=NULL, lease_expires_at=NULL, resource_id=NULL, error_stage=?, error_code=?, error_detail=?, updated_at=?, version=version+1 WHERE id=?""",
                        (*why, now(), job["id"]))
            _event(con, job, "requeued", **dict(zip(("stage", "code", "detail"), why)))
    return n


def reconcile(con: sqlite3.Connection, jid: int, actor: str, outcome: str, note: str) -> dict:
    """A person says what really happened to an uncertain job. Only then can it finish or run again."""
    job = _row(con, jid)
    if job["state"] != "uncertain":
        raise Conflict("Only an uncertain job needs reconciling.")
    if org_service.get_person(con, actor)["kind"] != "human":
        raise Forbidden("Only a person can reconcile an uncertain outcome.")
    if outcome not in ("happened", "did_not_happen") or not note.strip():
        raise Invalid("Say whether it happened or did not happen, and write down how you checked.")
    if outcome == "happened":
        _finish(con, job, "succeeded", {"reconciled": "happened", "note": note[:500], "by": actor})
    else:
        con.execute("UPDATE jobs SET state='queued', lease_token=NULL, resource_id=NULL, error_stage='', error_code='', error_detail='', updated_at=?, version=version+1 WHERE id=?", (now(), jid))
        _event(con, job, "reconciled_requeued", note=note[:500], by=actor)
    activity_service.record_decision(con, actor, "reconcile", "job", jid, outcome, note)
    return get(con, jid)


# --- stopping --------------------------------------------------------------------------------------------------------

def cancel(con: sqlite3.Connection, jid: int, actor: str, reason: str = "Cancelled by a person.") -> dict:
    """A queued job is cancelled at once. A running one is asked to stop at its next heartbeat, and its result is refused if it finishes anyway."""
    job = _row(con, jid)
    if job["state"] in policy.JOB_FINAL:
        raise Conflict("That job already finished.")
    if job["state"] == "running":
        con.execute("UPDATE jobs SET cancel_requested=1, updated_at=?, version=version+1 WHERE id=?", (now(), jid))
        _event(con, job, "cancel_requested", by=actor, reason=reason)
    else:
        _finish(con, job, "cancelled", error=("cancel", "cancelled", reason))
    return get(con, jid)


def acknowledge_cancel(con: sqlite3.Connection, jid: int, token: str) -> dict:
    job = _held(con, jid, token)
    _finish(con, job, "cancelled", error=("cancel", "cancelled", "The worker stopped when asked."))
    return get(con, jid)


def halt(con: sqlite3.Connection, pid: str | None = None) -> dict:
    """What the emergency stop does to work, for one employee or for everyone:
    - A running job loses its lease now and is cancelled, so nothing its worker sends back is accepted.
    - A running job that may have changed something outside Echo (external effect) cannot honestly be called cancelled: the worker may be mid-way. It becomes Uncertain, is listed
      in the answer, and stays so until a person reconciles it. Echo does not undo what already happened.
    - Queued, scheduled and approval-waiting jobs are held, not destroyed: they stay as they are and cannot be claimed until a person resumes and says what to do with them."""
    scope, args = (" AND employee_id=?", [pid]) if pid else ("", [])
    cancelled, uncertain = 0, []
    for job in con.execute(f"SELECT * FROM jobs WHERE state='running'{scope}", args).fetchall():
        if job["external_effect"]:
            _finish(con, job, "uncertain", error=("stop", "emergency_stop_outcome_unknown", "The emergency stop reached this job while it ran. It may already have changed something outside Echo; check, then reconcile it."))
            uncertain.append(view(job)["key"])
        else:
            _finish(con, job, "cancelled", error=("stop", "stopped", "Emergency stop."))
            cancelled += 1
    return {"cancelled": cancelled, "uncertain": uncertain, "held": held_count(con, pid)}


def held_count(con: sqlite3.Connection, pid: str | None = None) -> int:
    scope, args = (" AND employee_id=?", [pid]) if pid else ("", [])
    return con.execute(f"SELECT COUNT(*) FROM jobs WHERE state IN ('queued','awaiting_approval'){scope}", args).fetchone()[0]


def cancel_held(con: sqlite3.Connection, pid: str | None, actor: str) -> int:
    scope, args = (" AND employee_id=?", [pid]) if pid else ("", [])
    rows = con.execute(f"SELECT * FROM jobs WHERE state IN ('queued','awaiting_approval'){scope}", args).fetchall()
    for job in rows:
        _finish(con, job, "cancelled", error=("stop", "cancelled_at_resume", f"Held by the emergency stop, then cancelled by {actor} when they resumed."))
    return len(rows)


def reconcile_money(con: sqlite3.Connection) -> dict:
    from app.services import budget_service
    return budget_service.reconcile(con)


def stop_employee(con: sqlite3.Connection, pid: str, reason: str, channel: str | None = None) -> int:
    """End every unfinished job of one employee, on one channel or all. Running jobs lose their lease on the spot, so nothing they send is accepted."""
    n = 0
    sql, args = "SELECT * FROM jobs WHERE employee_id=? AND state IN ('queued','running','awaiting_approval')", [pid]       # an uncertain job stays: only a person can say what happened to it
    if channel:
        sql, args = sql + " AND channel=?", args + [channel]
    for job in con.execute(sql, args).fetchall():
        _finish(con, job, "cancelled", error=("stop", "stopped", reason))
        n += 1
    return n


def list_jobs(con: sqlite3.Connection, *, employee_id: str | None = None, state: str | None = None, limit: int = 100) -> list[dict]:
    rows = con.execute("SELECT * FROM jobs WHERE (? IS NULL OR employee_id=?) AND (? IS NULL OR state=?) ORDER BY id DESC LIMIT ?", (employee_id, employee_id, state, state, limit))
    return [view(r) for r in rows]


def counts(con: sqlite3.Connection) -> dict:
    out = {s: 0 for s in policy.JOB_STATES}
    for r in con.execute("SELECT state, COUNT(*) n FROM jobs GROUP BY state"):
        out[r["state"]] = r["n"]
    return out
