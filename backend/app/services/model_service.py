"""The models an agent can run on, and which one each agent uses (its "brain")."""
import sqlite3

from app.core import policy
from app.core.errors import Conflict, Invalid, NotFound
from app.services import activity_service


def _registry_ok(con: sqlite3.Connection, model_id: str) -> bool:
    """A local model can be chosen only when the model registry has approved it (and has not since quarantined or retired it)."""
    row = con.execute("SELECT state FROM model_registry WHERE id=?", (model_id,)).fetchone()
    return bool(row) and row["state"] in policy.SCHEDULABLE_MODEL_STATES


def list_models(con: sqlite3.Connection) -> list[dict]:
    rows = con.execute("SELECT m.*, (SELECT COUNT(*) FROM people p WHERE p.model_id = m.id) AS agents FROM models m ORDER BY m.provider, m.label")
    return [{**dict(r), "selectable": r["provider"] in policy.SELECTABLE_PROVIDERS or _registry_ok(con, r["id"])} for r in rows]


def check_selectable(con: sqlite3.Connection, model_id: str) -> None:
    """A model must be in the list and either from a provider that can be chosen for an agent, or a local model the model registry approved."""
    row = con.execute("SELECT label, provider FROM models WHERE id=?", (model_id,)).fetchone()
    if row is None:
        raise Invalid(f"{model_id} is not in the model list. Add it first.")
    if row["provider"] not in policy.SELECTABLE_PROVIDERS and not _registry_ok(con, model_id):
        raise Invalid(f"{row['label']} cannot be chosen yet. For now only Claude models can be given to an agent; local models on the NAS will be added later, once the model registry has approved them.")


def add_model(con: sqlite3.Connection, model_id: str, label: str, provider: str, note: str, actor: str) -> dict:
    if con.execute("SELECT 1 FROM models WHERE id=?", (model_id,)).fetchone():
        raise Conflict(f"{model_id} is already in the list.")
    con.execute("INSERT INTO models(id,label,provider,note) VALUES(?,?,?,?)", (model_id, label or model_id, provider, note))
    activity_service.record(con, actor, "model_added", "model", model_id, f"Added the model {label or model_id} to the list.")
    return next(m for m in list_models(con) if m["id"] == model_id)


def delete_model(con: sqlite3.Connection, model_id: str, actor: str) -> None:
    if con.execute("SELECT 1 FROM models WHERE id=?", (model_id,)).fetchone() is None:
        raise NotFound(f"{model_id} is not in the list.")
    users = [r["name"] for r in con.execute("SELECT name FROM people WHERE model_id=?", (model_id,))]
    if users:
        raise Conflict(f"{model_id} is in use by {', '.join(users)}. Give them another model first.")
    con.execute("DELETE FROM models WHERE id=?", (model_id,))
    activity_service.record(con, actor, "model_removed", "model", model_id, f"Removed the model {model_id} from the list.")


def assign_models(con: sqlite3.Connection, assignments: dict[str, str], actor: str) -> None:
    """Set the model each named agent runs on. Everything is checked first, then saved together."""
    for agent_id, model_id in assignments.items():
        p = con.execute("SELECT kind, name FROM people WHERE id=?", (agent_id,)).fetchone()
        if p is None:
            raise NotFound(f"There is no agent called {agent_id}.")
        if p["kind"] != "agent":
            raise Invalid(f"{p['name']} is a person, not an AI agent, so there is no model to set.")
        check_selectable(con, model_id)
    for agent_id, model_id in assignments.items():
        before = con.execute("SELECT name, model_id FROM people WHERE id=?", (agent_id,)).fetchone()
        if before["model_id"] != model_id:
            con.execute("UPDATE people SET model_id=? WHERE id=?", (model_id, agent_id))
            activity_service.record(con, actor, "model_changed", "person", agent_id, f"{before['name']} now runs on {model_id} (it was {before['model_id']}).")
