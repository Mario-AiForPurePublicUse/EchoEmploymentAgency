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
