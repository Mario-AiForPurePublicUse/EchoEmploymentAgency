"""Usage: how much work each agent has done, so it is clear which one uses the most.

Each run of a model for an agent is one row: which agent, which model, what the work was for, and the tokens
read and written. The intelligence layer writes a row after every run. With no model connected there are no rows,
and the screen says so. Tokens are the measure for now. A local model on the NAS would add its own measures later.
"""
import sqlite3
from datetime import datetime, timedelta, timezone

from app.core.errors import Invalid
from app.core.util import now

PERIODS = (7, 30)


def record(con: sqlite3.Connection, person_id: str, model_id: str, kind: str, input_tokens: int, output_tokens: int, at: str | None = None) -> None:
    if input_tokens < 0 or output_tokens < 0:
        raise Invalid("Token counts cannot be negative.")
    con.execute("INSERT INTO usage(at,person_id,model_id,kind,input_tokens,output_tokens) VALUES(?,?,?,?,?,?)", (at or now(), person_id, model_id, kind, input_tokens, output_tokens))


def summary(con: sqlite3.Connection, days: int) -> dict:
    """Every agent with its usage over the last `days` days, the heaviest first, and the total for each day."""
    if days not in PERIODS:
        raise Invalid(f"Choose {' or '.join(str(p) for p in PERIODS)} days.")
    since = now(-days * 24 * 60)
    rows = {r["person_id"]: r for r in con.execute(
        """SELECT person_id, COUNT(*) runs, SUM(input_tokens) tin, SUM(output_tokens) tout, MAX(at) last_at
           FROM usage WHERE at>=? GROUP BY person_id""", (since,))}
    agents = []
    for p in con.execute("SELECT p.id, p.name, p.job_title, p.model_id, m.label model_label FROM people p LEFT JOIN models m ON m.id=p.model_id WHERE p.kind='agent' AND p.origin='internal'"):
        r = rows.get(p["id"])
        agents.append({"id": p["id"], "name": p["name"], "job_title": p["job_title"], "model_id": p["model_id"], "model_label": p["model_label"],
                       "runs": r["runs"] if r else 0, "input": r["tin"] if r else 0, "output": r["tout"] if r else 0,
                       "total": (r["tin"] + r["tout"]) if r else 0, "last_at": r["last_at"] if r else None})
    whole = sum(a["total"] for a in agents)
    for a in agents:
        a["share"] = round(100 * a["total"] / whole) if whole else 0
    agents.sort(key=lambda a: (-a["total"], a["name"]))
    per_day = {r["day"]: r["tokens"] for r in con.execute("SELECT substr(at,1,10) day, SUM(input_tokens+output_tokens) tokens FROM usage WHERE at>=? GROUP BY day", (since,))}
    today = datetime.now(timezone.utc).date()
    daily = [{"day": str(today - timedelta(days=n)), "tokens": per_day.get(str(today - timedelta(days=n)), 0)} for n in range(days - 1, -1, -1)]
    return {"days": days, "agents": agents, "daily": daily, "totals": {"runs": sum(a["runs"] for a in agents), "tokens": whole}}
