"""Running a command for an employee, inside the sandbox, with every run written down.

The checks, in order, and each refusal is recorded with its reason: the employee is Active and activation is on; `run_commands` is on the employee's own list (and on the list
handed down with a delegated piece of work); a verified boundary exists on this computer (otherwise the capability is off, see app.sandbox); the program is one the owner
approved (ECHO_SANDBOX_EXECUTABLES, empty by default, so nothing runs until a person decides). Then the run gets a task workspace of its own and the limits. What is recorded is
the command, the limits, the outcome and which limit stopped it: never the output (it may hold anything) and never a secret that was handed over.
"""
import json
import sqlite3

from app import sandbox
from app.core import config
from app.core.errors import Failure, Forbidden
from app.core.util import now
from app.services import activity_service, harness_service, org_service


def capability() -> dict:
    """What the Administration screen shows: is running commands possible here, and on what terms."""
    st = sandbox.status()
    return {**st, "executables": config.sandbox_executables(), "workspace_root": str(config.workspace_root()), "default_limits": sandbox.Limits().as_dict()}


def _record(con: sqlite3.Connection, employee_id: str, job_id: int | None, argv: list[str], limits: dict) -> int:
    cur = con.execute("INSERT INTO sandbox_runs(employee_id,job_id,provider,command,state,limits,started_at) VALUES(?,?,?,?,?,?,?)",
                      (employee_id, job_id, sandbox.status()["provider"], json.dumps(argv), "running", json.dumps(limits), now()))
    con.commit()                                      # the attempt is written down before anything runs, so a crash in the middle still leaves its trace
    return cur.lastrowid


def _finish(con: sqlite3.Connection, rid: int, state: str, code: int | None, violations: list[str], output_bytes: int) -> None:
    con.execute("UPDATE sandbox_runs SET state=?, exit_code=?, violations=?, output_bytes=?, finished_at=? WHERE id=?", (state, code, json.dumps(violations), output_bytes, now(), rid))
    con.commit()


def run(con: sqlite3.Connection, employee_id: str, argv: list[str], *, job_id: int | None = None, references: list | None = None, limits: sandbox.Limits | None = None,
        secrets_in: dict[str, str] | None = None) -> dict:
    harness_service.authorize(con, employee_id, "run_commands", job_id)             # Active, activation on, the tool is on its list, and on the delegated list if there is one
    limits = limits or sandbox.Limits()
    rid = _record(con, employee_id, job_id, argv, limits.as_dict())
    name = org_service.get_person(con, employee_id)["name"]
    try:
        workspace = sandbox.new_workspace(config.workspace_root(), f"{employee_id}-{job_id or 'adhoc'}")
        result = sandbox.run(workspace, argv, executables=config.sandbox_executables(), references=[*(references or [])], limits=limits, secrets_in=secrets_in)
    except sandbox.Unavailable as err:
        _finish(con, rid, "refused", None, [str(err)], 0)
        raise Failure("sandbox", "no_boundary", str(err), 503) from err
    except sandbox.Refused as err:
        _finish(con, rid, "refused", None, [str(err)], 0)
        raise Failure("sandbox", "refused", str(err), 403) from err
    except OSError as err:
        _finish(con, rid, "failed_to_start", None, [f"{type(err).__name__}: {err}"], 0)
        raise Failure("sandbox", "start_failed", f"{type(err).__name__}: {err}", 500) from err
    _finish(con, rid, result.state, result.exit_code, result.violations, result.output_bytes)
    activity_service.record(con, employee_id, "sandbox_run", "sandbox_run", rid, f"{name} ran a command in the sandbox: {result.state}" + (f" ({'; '.join(result.violations)})" if result.violations else "") + ".")
    return {"id": rid, "state": result.state, "exit_code": result.exit_code, "stdout": result.stdout, "stderr": result.stderr, "seconds": result.seconds, "violations": result.violations,
            "workspace": str(workspace)}


def runs(con: sqlite3.Connection, limit: int = 50) -> list[dict]:
    return [{**dict(r), "command": json.loads(r["command"]), "limits": json.loads(r["limits"]), "violations": json.loads(r["violations"])}
            for r in con.execute("SELECT * FROM sandbox_runs ORDER BY id DESC LIMIT ?", (limit,))]


def forbid_unless_available() -> None:
    if not sandbox.available():
        raise Forbidden(sandbox.status()["reason"])
