from datetime import datetime, timedelta, timezone


def now(offset_minutes: float = 0) -> str:
    """UTC time as 2026-11-27T15:04:05Z, optionally shifted. The only clock the app reads."""
    t = datetime.now(timezone.utc) + timedelta(minutes=offset_minutes)
    return t.strftime("%Y-%m-%dT%H:%M:%SZ")


def board_id(person_id: str) -> str:
    """Each person has their own private Board Room with the project manager."""
    return f"board:{person_id}"


def task_key(task_id: int) -> str:
    return f"TSK-{task_id:04d}"


def approval_key(approval_id: int) -> str:
    return f"APR-{approval_id:04d}"


def join_names(names: list[str]) -> str:
    """['Ana', 'Bo', 'Cy'] -> 'Ana, Bo and Cy'."""
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


def seconds_since(stamp: str) -> float:
    """How long ago a time written by now() was."""
    then = datetime.strptime(stamp, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    return (datetime.now(timezone.utc) - then).total_seconds()


def ticket_key(ticket_id: int) -> str:
    return f"SUP-{ticket_id:04d}"


def meeting_key(meeting_id: int) -> str:
    return f"MTG-{meeting_id:04d}"
