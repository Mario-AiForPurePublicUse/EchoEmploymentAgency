"""The Home screen: how work stands, what needs Krish, and what just happened."""
import sqlite3

from app import intelligence
from app.services import activity_service, approval_service, autopilot_service, notification_service, task_service, ticket_service


def overview(con: sqlite3.Connection, person_id: str = "") -> dict:
    attention = task_service.needing_attention(con)
    sample = con.execute("SELECT 1 FROM meta WHERE key='sample'").fetchone() is not None       # set when the database started with sample content
    return {
        "counts": task_service.counts(con),
        "attention": {"approvals": approval_service.list_approvals(con, "pending", viewer=person_id or None), **attention},
        "activity": activity_service.recent(con, 12, leave_out=("account",), viewer=person_id or None),
        "manager": intelligence.get_backend().status(),
        "autopilot": autopilot_service.state(con),
        "support": ticket_service.counts(con),
        "sample": sample,
        "notifications": {"unread": notification_service.unread_count(con, person_id) if person_id else 0},
    }
