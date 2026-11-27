"""Paths and fixed settings. Everything here works the same on macOS and Windows."""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]            # the repository root
DATA_DIR = ROOT / "data"
DB_PATH = Path(os.environ.get("ECHO_DB") or DATA_DIR / "echo.sqlite3")
FRONTEND_DIR = ROOT / "frontend"
CHANGELOG_PATH = ROOT / "docs" / "changelog.json"

SCHEMA_VERSION = 2      # raised whenever the tables change in a way an older database cannot follow
MANAGER = "claude-krish"
OWNER = "krish"


def sample_content() -> bool:
    """A new database starts with a little sample content unless ECHO_SAMPLE=0."""
    return os.environ.get("ECHO_SAMPLE", "1") != "0"
