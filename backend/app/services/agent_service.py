"""People (Krish and the agents) and the models the agents run on."""
import sqlite3

from app.core.errors import Conflict, Invalid, NotFound

ORDER = "CASE role WHEN 'owner' THEN 0 WHEN 'manager' THEN 1 ELSE 2 END, name"


def person(row: sqlite3.Row) -> dict:
    return dict(row)


def list_people(con: sqlite3.Connection) -> list[dict]:
    return [person(r) for r in con.execute(f"SELECT * FROM people ORDER BY {ORDER}")]


def get_person(con: sqlite3.Connection, pid: str) -> dict:
    row = con.execute("SELECT * FROM people WHERE id=?", (pid,)).fetchone()
    if row is None:
        raise NotFound(f"There is no one called {pid}.")
    return person(row)


def list_models(con: sqlite3.Connection) -> list[dict]:
    rows = con.execute(
        "SELECT m.*, (SELECT COUNT(*) FROM people p WHERE p.model_id = m.id) AS agents FROM models m ORDER BY m.provider, m.label")
    return [dict(r) for r in rows]


def add_model(con: sqlite3.Connection, model_id: str, label: str, provider: str, note: str) -> dict:
    if con.execute("SELECT 1 FROM models WHERE id=?", (model_id,)).fetchone():
        raise Conflict(f"{model_id} is already in the list.")
    con.execute("INSERT INTO models(id,label,provider,note) VALUES(?,?,?,?)", (model_id, label or model_id, provider, note))
    return next(m for m in list_models(con) if m["id"] == model_id)


def delete_model(con: sqlite3.Connection, model_id: str) -> None:
    if con.execute("SELECT 1 FROM models WHERE id=?", (model_id,)).fetchone() is None:
        raise NotFound(f"{model_id} is not in the list.")
    users = [r["name"] for r in con.execute("SELECT name FROM people WHERE model_id=?", (model_id,))]
    if users:
        raise Conflict(f"{model_id} is in use by {', '.join(users)}. Give them another model first.")
    con.execute("DELETE FROM models WHERE id=?", (model_id,))


def assign_models(con: sqlite3.Connection, assignments: dict[str, str]) -> list[dict]:
    """Set the model each named agent runs on. Everything is checked first, then saved together."""
    for agent_id, model_id in assignments.items():
        p = con.execute("SELECT kind, name FROM people WHERE id=?", (agent_id,)).fetchone()
        if p is None:
            raise NotFound(f"There is no agent called {agent_id}.")
        if p["kind"] != "agent":
            raise Invalid(f"{p['name']} is a person, not an agent, so there is no model to set.")
        if con.execute("SELECT 1 FROM models WHERE id=?", (model_id,)).fetchone() is None:
            raise Invalid(f"{model_id} is not in the model list. Add it first.")
    for agent_id, model_id in assignments.items():
        con.execute("UPDATE people SET model_id=? WHERE id=?", (model_id, agent_id))
    return list_people(con)
