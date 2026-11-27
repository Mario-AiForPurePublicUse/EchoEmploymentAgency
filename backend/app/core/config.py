"""Paths and fixed settings. Everything here works the same on macOS and Windows."""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]            # the repository root
DATA_DIR = ROOT / "data"
DB_PATH = Path(os.environ.get("ECHO_DB") or DATA_DIR / "echo.sqlite3")
FRONTEND_DIR = ROOT / "frontend"
CHANGELOG_PATH = ROOT / "docs" / "changelog.json"

SCHEMA_VERSION = 3      # raised whenever the tables change in a way an older database cannot follow
MANAGER = "claude-krish"
OWNER = "krish"


def sample_content() -> bool:
    """A new database starts with a little sample content unless ECHO_SAMPLE=0."""
    return os.environ.get("ECHO_SAMPLE", "1") != "0"


# --- the linked assistant and the support mailbox: all configurable, none of it hardcoded to one machine ----
SUPPORT_ADDRESS_DEFAULT = "support@aiforpurepublicuse.ai"


def support_address() -> str:
    """The one mailbox that customer support may use. The connector refuses to run against any other."""
    return (os.environ.get("ECHO_SUPPORT_ADDRESS") or SUPPORT_ADDRESS_DEFAULT).strip().lower()


def public_url() -> str:
    """The address an assistant should use to reach this server, for example http://100.x.x.x:8770 on the tailnet. Empty means use the address the page was opened on."""
    return (os.environ.get("ECHO_PUBLIC_URL") or "").strip().rstrip("/")


def worker_enabled() -> bool:
    return os.environ.get("ECHO_WORKER", "1") != "0"


def worker_seconds() -> int:
    try:
        return max(5, int(os.environ.get("ECHO_WORKER_SECONDS", "60")))
    except ValueError:
        return 60


def transcript_days() -> int:
    """How long a consented transcript is kept after its meeting ends. Summaries, decisions and tasks are kept; only the words are removed."""
    try:
        return max(1, int(os.environ.get("ECHO_TRANSCRIPT_DAYS", "30")))
    except ValueError:
        return 30
