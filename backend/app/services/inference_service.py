"""Calling a model for an employee. Every worker goes through `invoke`, so the checks cannot be skipped.

The employee must be Active (a draft, a suspended or a retired employee cannot invoke inference), must have a provider and a model, and must be inside its daily
token limit. Each employee gets a session of its own on the adapter, so employees that share one runtime never see each other's conversation. The tokens used are
recorded for the Usage screen. A provider that is not connected refuses with its stage and code instead of answering.
"""
import sqlite3

from app.core.errors import Failure
from app.intelligence import providers
from app.services import employee_service, job_service, usage_service

_sessions: dict[tuple[str, str], str] = {}        # (provider kind, employee) -> that employee's session on the adapter


def invoke(con: sqlite3.Connection, employee_id: str, prompt: str, *, request_id: str = "") -> providers.Result:
    employee_service.require_working(con, employee_id)
    e = employee_service.get(con, employee_id)
    if not e["provider"] or not e["model_id"]:
        raise Failure("inference", "not_configured", f"{e['name']} has no provider or no model, so there is nothing to ask.", 409)
    job_service.check_budget(con, employee_id)
    adapter = providers.get_adapter(e["provider"])
    key = (e["provider"], employee_id)
    if key not in _sessions:
        _sessions[key] = adapter.open_session(employee_id)
    result = adapter.generate(_sessions[key], prompt, request_id=request_id)
    usage_service.record(con, employee_id, e["model_id"], "message", result.input_tokens, result.output_tokens)
    return result
