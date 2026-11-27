"""What the agents have used, by agent, by day and by week."""
import sqlite3
from datetime import date, datetime, timedelta, timezone

from app.services import agent_service


def summary(con: sqlite3.Connection) -> dict:
    today = datetime.now(timezone.utc).date()
    agents = [dict(r) for r in con.execute(
        "SELECT p.id, p.name, p.title, p.model_id, COUNT(u.id) AS runs, "
        "COALESCE(SUM(u.input_tokens),0) AS input_tokens, COALESCE(SUM(u.output_tokens),0) AS output_tokens "
        "FROM people p LEFT JOIN usage_runs u ON u.agent_id = p.id WHERE p.kind='agent' "
        "GROUP BY p.id ORDER BY CASE p.role WHEN 'manager' THEN 0 ELSE 1 END, p.name")]

    first_day = today - timedelta(days=13)
    by_day = {r["day"]: dict(r) for r in con.execute(
        "SELECT substr(at,1,10) AS day, COUNT(*) AS runs, SUM(input_tokens + output_tokens) AS tokens FROM usage_runs "
        "WHERE substr(at,1,10) >= ? GROUP BY day", (first_day.isoformat(),))}
    daily = [{"day": (d := (first_day + timedelta(days=i)).isoformat()), "runs": by_day.get(d, {}).get("runs", 0),
              "tokens": by_day.get(d, {}).get("tokens", 0) or 0} for i in range(14)]

    this_monday = today - timedelta(days=today.weekday())
    first_week = this_monday - timedelta(weeks=7)
    by_week = {r["week_of"]: dict(r) for r in con.execute(
        "SELECT date(substr(at,1,10), '-6 days', 'weekday 1') AS week_of, COUNT(*) AS runs, SUM(input_tokens + output_tokens) AS tokens "
        "FROM usage_runs WHERE substr(at,1,10) >= ? GROUP BY week_of", (first_week.isoformat(),))}
    weekly = [{"week_of": (w := (first_week + timedelta(weeks=i)).isoformat()), "runs": by_week.get(w, {}).get("runs", 0),
               "tokens": by_week.get(w, {}).get("tokens", 0) or 0} for i in range(8)]

    return {
        "sample": bool(con.execute("SELECT 1 FROM usage_runs WHERE sample=1 LIMIT 1").fetchone()),
        "totals": {"runs": sum(a["runs"] for a in agents), "input_tokens": sum(a["input_tokens"] for a in agents),
                   "output_tokens": sum(a["output_tokens"] for a in agents), "runs_14d": sum(d["runs"] for d in daily)},
        "agents": agents, "daily": daily, "weekly": weekly, "models": agent_service.list_models(con),
    }
