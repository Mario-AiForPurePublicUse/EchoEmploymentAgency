"""Paths and fixed settings. Everything runs on this machine only."""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]            # the repository root
DATA_DIR = ROOT / "data"
DB_PATH = Path(os.environ.get("ECHO_DB") or DATA_DIR / "echo.sqlite3")
FRONTEND_DIR = ROOT / "frontend"
CHANGELOG_PATH = ROOT / "docs" / "changelog.json"

ME = "krish"            # the one person using the interface. There is no sign-in yet.
MANAGER = "claude-krish"
BOARD = "board"         # id of the Board Room channel
TICKET_PREFIX = "EEA"
MAX_GROUP = 10          # people and agents in one group chat, counting Krish
