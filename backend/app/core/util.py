from datetime import datetime, timedelta, timezone


def now(offset_minutes: float = 0) -> str:
    """UTC time as 2026-11-27T15:04:05Z, optionally shifted. The only clock the app reads."""
    t = datetime.now(timezone.utc) + timedelta(minutes=offset_minutes)
    return t.strftime("%Y-%m-%dT%H:%M:%SZ")
