"""Paths and fixed settings. Everything here works the same on macOS and Windows."""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]            # the repository root
DATA_DIR = ROOT / "data"


def _database_file() -> Path:
    """ECHO_DB may be relative. It is read from the repository root, so the launcher, the server and the account commands always open the same file."""
    given = os.environ.get("ECHO_DB")
    if not given:
        return DATA_DIR / "echo.sqlite3"
    path = Path(given)
    return path if path.is_absolute() else ROOT / path


DB_PATH = _database_file()
FRONTEND_DIR = ROOT / "frontend"
FACE_WEB_DIR = ROOT / "face-engine" / "web"
CHANGELOG_PATH = ROOT / "docs" / "changelog.json"

SCHEMA_VERSION = 5      # raised whenever the tables change in a way an older database cannot follow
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


APP_VERSION_FALLBACK = "0.0.0"
API_COMPAT = "1"           # raised only when an existing endpoint changes in a way an older screen or device cannot follow


def is_https(scheme: str, client: str, forwarded_proto: str) -> bool:
    """Is the browser talking to Echo over HTTPS? Directly, or through Tailscale Serve (which terminates TLS and connects from this same computer with X-Forwarded-Proto: https).
    The forwarded header is believed only from the local computer, so a client on the network cannot claim it. ECHO_HTTPS=1 says it is always so, which makes the cookie Secure."""
    return scheme == "https" or os.environ.get("ECHO_HTTPS") == "1" or (client in ("127.0.0.1", "::1") and forwarded_proto.lower() == "https")


def allowed_origins() -> list[str]:
    """Web addresses, besides the server's own, that may open a WebSocket or send a state-changing request with the sign-in cookie: ECHO_ALLOWED_ORIGINS, comma separated, for example
    https://echo.example.ts.net when Tailscale Serve gives the server an https name."""
    return [o.strip().rstrip("/") for o in (os.environ.get("ECHO_ALLOWED_ORIGINS") or "").split(",") if o.strip()]


def sandbox_executables() -> list[str]:
    """The programs a sandboxed command may run, as full paths, separated by the platform's path separator. Empty unless the owner sets ECHO_SANDBOX_EXECUTABLES."""
    return [p for p in (os.environ.get("ECHO_SANDBOX_EXECUTABLES") or "").split(os.pathsep) if p.strip()]


def workspace_root() -> Path:
    """Where task workspaces are made. Outside the folders the web server serves, and not shared between tasks."""
    given = os.environ.get("ECHO_WORKSPACES")
    return Path(given) if given else DB_PATH.parent / "workspaces"


def activation_enabled() -> bool:
    """Whether an employee may be moved to Active. Off in this release: no model is connected, so nothing may be activated. ECHO_ALLOW_ACTIVATION=1 turns it on for tests."""
    return os.environ.get("ECHO_ALLOW_ACTIVATION", "0") == "1"


def backup_dir() -> Path:
    given = os.environ.get("ECHO_BACKUP_DIR")
    if not given:
        return DATA_DIR / "backups"
    path = Path(given)
    return path if path.is_absolute() else ROOT / path


def backup_hours() -> int:
    """How often the worker takes a backup. 0 turns scheduled backups off."""
    try:
        return max(0, int(os.environ.get("ECHO_BACKUP_HOURS", "24")))
    except ValueError:
        return 24


def backup_keep() -> int:
    try:
        return max(1, int(os.environ.get("ECHO_BACKUP_KEEP", "14")))
    except ValueError:
        return 14
