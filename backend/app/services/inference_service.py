"""Calling a model for an employee. Every worker goes through `invoke`, so the checks cannot be skipped.

The employee must be Active (a draft, a suspended or a retired employee cannot invoke inference), must have a provider and a model, and must be inside its daily
token limit. Each employee gets a session of its own on the adapter, so employees that share one runtime never see each other's conversation. The tokens used are
recorded for the Usage screen. A provider that is not connected refuses with its stage and code instead of answering.
"""
import sqlite3

from app.core.errors import Failure
from app.intelligence import providers
from app.services import budget_service, employee_service, job_service, usage_service

_sessions: dict[tuple[str, str], str] = {}        # (provider kind, employee) -> that employee's session on the adapter


def invoke(con: sqlite3.Connection, employee_id: str, prompt: str, *, request_id: str = "", max_output_tokens: int = 4096, job_id: int | None = None,
           task_id: int | None = None, product_id: str | None = None) -> providers.Result:
    """Ask the employee's own provider and model, and no other: nothing here, or anywhere, switches an employee to another provider, so a local employee is never quietly sent to a
    paid one. A paid provider is reached only with a price, a budget and a hold on the money (budget_service); a local one needs none."""
    employee_service.require_working(con, employee_id)
    e = employee_service.get(con, employee_id)
    if not e["provider"] or not e["model_id"]:
        raise Failure("inference", "not_configured", f"{e['name']} has no provider or no model, so there is nothing to ask.", 409)
    job_service.check_budget(con, employee_id)
    held = None
    if budget_service.is_paid(e["provider"]):
        held = budget_service.reserve(con, employee_id=employee_id, provider=e["provider"], model=e["model_id"], input_tokens=len(prompt) // 2 + 1,       # high: a token is rarely less than two characters
                                      max_output_tokens=max_output_tokens, job_id=job_id, task_id=task_id, product_id=product_id)
    try:
        adapter = providers.get_adapter(e["provider"])
        key = (e["provider"], employee_id)
        if key not in _sessions:
            _sessions[key] = adapter.open_session(employee_id)
        result = adapter.generate(_sessions[key], prompt, request_id=request_id)
    except Failure as err:
        if held:
            if err.code in providers.NOT_DISPATCHED:
                budget_service.release(con, held["id"], f"{err.stage}/{err.code}: nothing was sent to the provider.")
            else:
                budget_service.settle_unknown(con, held["id"], f"{err.stage}/{err.code}: {err}")
            con.commit()
        raise
    except Exception as err:
        if held:
            budget_service.settle_unknown(con, held["id"], f"{type(err).__name__}: {err}")
            con.commit()
        raise
    if held:
        budget_service.settle(con, held["id"], input_tokens=result.input_tokens, output_tokens=result.output_tokens)
    usage_service.record(con, employee_id, e["model_id"], "message", result.input_tokens, result.output_tokens)
    return result
