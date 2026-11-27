import json

from fastapi import APIRouter

from app.core import config

router = APIRouter()


@router.get("/changelog")
def changelog():
    """The update log shown on the Help screen, read from docs/changelog.json (newest entry first)."""
    try:
        entries = json.loads(config.CHANGELOG_PATH.read_text(encoding="utf-8")).get("entries", [])
    except (OSError, ValueError):
        entries = []
    return {"version": entries[0]["version"] if entries else "", "entries": entries}
