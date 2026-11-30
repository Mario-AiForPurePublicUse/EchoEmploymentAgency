#!/usr/bin/env python3
"""Starts and looks after Echo Employment Agency. The same file runs on macOS and on Windows.

  (no command)                        the same as: start --open
  setup                               make the private Python environment (.venv) and install what it needs
  start [--host H] [--port P] [--open] [--supervise] [--reset-crash-loop]
                                      start it. H is 127.0.0.1 (this computer only, the default),
                                      tailscale (this computer's Tailscale address only), or any address.
                                      --open also opens it in the browser once it answers.
                                      --supervise keeps it running: if it stops after it was working it is started again, with growing
                                      pauses, at most 5 times in 10 minutes. A failure to start at all is not retried. After giving up it
                                      leaves data/crash-loop.json and will not start again until --reset-crash-loop. For startup tasks.
  set-password [login]                set or change one account's password
  accounts                            list the accounts and whether each has a password
  backup                              make a checked copy of the database (data/backups)
  health                              run the health checks
  check-backup [file]                 restore a backup to a temporary file and compare it with the live database
  restore <file> <new file>           write a verified backup to a new file; it never overwrites one

Double-click Echo.command (Mac) or Echo.bat (Windows) in the repository folder; both call this file.
Settings may also come from ECHO_HOST and ECHO_PORT, in the environment or in a .env file.
"""
import argparse
import getpass
import hashlib
import http.client
import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import time
import urllib.request
import webbrowser
from pathlib import Path

if sys.version_info < (3, 11):
    sys.exit(f"Echo Employment Agency needs Python 3.11 or newer. This is Python {sys.version_info.major}.{sys.version_info.minor}.")

ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "backend"
VENV = ROOT / ".venv"
WINDOWS = os.name == "nt"
DEFAULT_PORT = 8770
OWNER_LOGIN = "krish"            # the account every new database starts with (OWNER in backend/app/core/config.py)
NOBODY_CAN_SIGN_IN = 3           # the exit status of `app.cli has-passwords` when no account has a password yet
SECONDS_TO_FIRST_ANSWER = 30
SECONDS_TO_STOP = 10
TAILSCALE_PROGRAMS = [
    "/Applications/Tailscale.app/Contents/MacOS/Tailscale",
    r"C:\Program Files\Tailscale\tailscale.exe",
    r"C:\Program Files (x86)\Tailscale\tailscale.exe",
]
# A system-wide proxy (common on office Windows PCs) must never sit between this program and its own server.
DIRECT = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def venv_python(windows: bool = WINDOWS) -> Path:
    """The one place the two systems differ for good: a virtual environment keeps its Python in Scripts\\ on Windows and in bin/ elsewhere."""
    return VENV / "Scripts" / "python.exe" if windows else VENV / "bin" / "python"


def is_local(host: str) -> bool:
    """True for an address that only this computer can reach."""
    return host in ("localhost", "::1") or host.startswith("127.")


def address(host: str, port: int) -> str:
    """The web address of a listening host. 0.0.0.0 and :: mean every address, which a browser cannot open, so this computer's own is used."""
    host = {"0.0.0.0": "127.0.0.1", "::": "::1"}.get(host, host)
    return f"http://[{host}]:{port}" if ":" in host else f"http://{host}:{port}"


def parse_env(text: str) -> dict[str, str]:
    """Lines like ECHO_HOST=tailscale. Blank lines and # comments are ignored."""
    settings = {}
    for line in text.splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            settings[key.strip()] = value.strip().strip("'\"")
    return settings


def load_env() -> None:
    path = ROOT / ".env"
    if path.exists():
        # utf-8-sig: Windows Notepad saves UTF-8 files with a marker at the start, which would otherwise become part of the first name
        for key, value in parse_env(path.read_text(encoding="utf-8-sig")).items():
            os.environ.setdefault(key, value)       # a real environment variable wins over the file


def fail(message: str, code: int = 1) -> None:
    print(message, file=sys.stderr)
    sys.exit(code)


def child_environment() -> dict[str, str]:
    return {**os.environ, "PYTHONUTF8": "1"}          # so text and passwords mean the same thing on every system


def run(command: list, **kwargs) -> None:
    result = subprocess.run([str(c) for c in command], **kwargs)
    if result.returncode != 0:
        sys.exit(result.returncode)


STAMP = VENV / ".requirements.sha256"


def requirements_hash() -> str:
    return hashlib.sha256((BACKEND / "requirements.txt").read_bytes()).hexdigest()


def setup() -> None:
    print("Making the private Python environment in .venv ...")
    run([sys.executable, "-m", "venv", VENV])
    run([venv_python(), "-m", "pip", "install", "-q", "-r", BACKEND / "requirements.txt"])
    STAMP.write_text(requirements_hash(), encoding="utf-8")
    print("Ready.")


def ensure_environment() -> None:
    """Make the private Python environment if there is none, and bring it up to date when the list of packages changed since it was made (for example after an update
    that needs a new package). If the update cannot be done (no network) and the environment still runs Echo, Echo starts anyway and says what is missing."""
    if not venv_python().exists():
        setup()
        return
    if STAMP.exists() and STAMP.read_text(encoding="utf-8").strip() == requirements_hash():
        return
    print("Echo's list of Python packages changed. Updating the private environment ...")
    result = subprocess.run([str(venv_python()), "-m", "pip", "install", "-q", "-r", str(BACKEND / "requirements.txt")], capture_output=True, text=True)
    if result.returncode == 0:
        STAMP.write_text(requirements_hash(), encoding="utf-8")
        return
    runs = subprocess.run([str(venv_python()), "-c", "import fastapi, uvicorn"], capture_output=True).returncode == 0
    detail = (result.stderr or result.stdout).strip().splitlines()[-1:] or ["no message"]
    if not runs:
        fail(f"Echo's packages could not be updated and the environment cannot run Echo. pip said: {detail[0]}\nWith the network on, run the launcher with setup.")
    print(f"WARNING: the packages could not be updated, so something new may not work until they are (pip said: {detail[0]}). Echo is starting with what is installed.", file=sys.stderr)


def app_cli(*args: str, stdin: bytes | None = None) -> int:
    """Run a command of the app's own command line (backend/app/cli.py). Returns its exit status."""
    ensure_environment()
    return subprocess.run([str(venv_python()), "-m", "app.cli", *args], cwd=BACKEND, input=stdin, env=child_environment()).returncode


def tailscale_address() -> str:
    program = shutil.which("tailscale") or next((p for p in TAILSCALE_PROGRAMS if Path(p).exists()), None)
    if program is None:
        fail("Cannot find the Tailscale program. Is Tailscale installed on this computer?")
    result = subprocess.run([program, "ip", "-4"], capture_output=True, text=True)
    found = result.stdout.split()[0] if result.stdout.split() else ""
    if result.returncode != 0 or not found:
        fail(f"Cannot find this computer's Tailscale address. Tailscale said: {(result.stderr or result.stdout).strip() or 'nothing'}")
    return found


def echo_is_running(host: str, port: int) -> bool:
    """True when Echo itself answers at that address. Anything else on the port, or nothing, is False."""
    try:
        with DIRECT.open(f"{address(host, port)}/api/health", timeout=2) as reply:
            body = json.load(reply)
    except (OSError, http.client.HTTPException, ValueError):
        return False
    return isinstance(body, dict) and body.get("ok") is True


def wait_until_up(server: subprocess.Popen, host: str, port: int) -> bool:
    deadline = time.monotonic() + SECONDS_TO_FIRST_ANSWER
    while server.poll() is None and time.monotonic() < deadline:
        if echo_is_running(host, port):
            return True
        time.sleep(0.25)
    return False


def stop(server: subprocess.Popen) -> int:
    """Ctrl+C reaches the server as well, since it shares the terminal. Give it time to close its database and its background worker."""
    try:
        server.wait(timeout=SECONDS_TO_STOP)
        return 0
    except (subprocess.TimeoutExpired, KeyboardInterrupt):
        print(f"The server was still running after Ctrl+C, so it is being ended now.", file=sys.stderr)
        server.kill()
        server.wait()
        return 1


def port_in_use(host: str, port: int) -> bool:
    """Can nothing bind this address now? Tried by binding it, which is what the server will do."""
    family = socket.AF_INET6 if ":" in host else socket.AF_INET
    with socket.socket(family, socket.SOCK_STREAM) as s:
        if WINDOWS and hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            s.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)     # on Windows SO_REUSEADDR would let two programs share a port
        elif not WINDOWS:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            s.bind(("::1" if host == "::" else host, port))
        except OSError:
            return True
    return False


def who_has_port(port: int) -> str:
    return f"netstat -ano | findstr :{port}" if WINDOWS else f"lsof -nP -iTCP:{port} -sTCP:LISTEN"


def crash_file() -> Path:
    """Beside the database (ECHO_DB, relative to this folder, or data/), so the server's health check and the launcher read the same file. Read at call time: .env may set ECHO_DB."""
    given = os.environ.get("ECHO_DB")
    db = (Path(given) if Path(given).is_absolute() else ROOT / given) if given else ROOT / "data" / "echo.sqlite3"
    return db.with_name("crash-loop.json")


class RestartPolicy:
    """How often a server that stopped after working may be started again: at most `limit` times in `window` seconds, with growing pauses. Time is passed in, so this is testable."""

    def __init__(self, limit: int = 5, window: float = 600.0, healthy: float = 60.0, delays: tuple = (1, 2, 5, 10, 30)):
        self.limit, self.window, self.healthy, self.delays, self.exits = limit, window, healthy, delays, []

    def after_exit(self, now: float, ran_for: float) -> float | None:
        """How long to wait before starting again, or None to stop trying."""
        if ran_for >= self.healthy:
            self.exits = []                                  # it ran properly for a good while: what happened before no longer counts
        self.exits = [t for t in self.exits if now - t < self.window] + [now]
        if len(self.exits) > self.limit:
            return None
        return float(self.delays[min(len(self.exits) - 1, len(self.delays) - 1)])


def start_server(host: str, port: int) -> subprocess.Popen:
    return subprocess.Popen([str(venv_python()), "-m", "uvicorn", "app.main:app", "--app-dir", str(BACKEND), "--host", host, "--port", str(port)], cwd=ROOT, env=child_environment())


def serve(host: str, port: int, open_browser: bool) -> int:
    server = start_server(host, port)
    try:
        if open_browser:
            if wait_until_up(server, host, port):
                webbrowser.open(address(host, port))
            elif server.poll() is None:
                print(f"Echo has not answered at {address(host, port)} after {SECONDS_TO_FIRST_ANSWER} seconds, so the browser was not opened.", file=sys.stderr)
        return server.wait()
    except KeyboardInterrupt:
        return stop(server)


def supervise(host: str, port: int, open_browser: bool, policy: RestartPolicy | None = None, sleep=time.sleep, clock=time.monotonic, starter=start_server, up=wait_until_up) -> int:
    """Keep Echo running without letting a fault run away. A server that stops after it was answering is started again, after a pause that grows, a bounded number of times; a
    server that never answered (a refused database, a missing package, a port taken) is not started again, because starting again changes nothing. A request to stop (Ctrl+C, or
    the service manager's termination) ends it cleanly and ends the supervisor. After giving up it writes data/crash-loop.json and exits with 0, so a service manager that restarts
    on failure does not start the loop again; the next start refuses until the owner has looked and passes --reset-crash-loop."""
    policy = policy or RestartPolicy()
    stopping = []
    server = None

    def terminate(*_):
        stopping.append(True)
        if server is not None and server.poll() is None:
            server.terminate()                               # uvicorn finishes the requests in progress, closes the database and the worker, then exits

    if hasattr(signal, "SIGTERM"):
        signal.signal(signal.SIGTERM, terminate)
    first = True
    while True:
        started = clock()
        server = starter(host, port)
        try:
            answered = up(server, host, port)
            if answered and first and open_browser:
                webbrowser.open(address(host, port))
            first = False
            code = server.wait()
        except KeyboardInterrupt:
            return stop(server)
        if stopping or (answered and code == 0):          # asked to stop, or it was stopped properly by someone: that is not a crash
            return 0
        ran = clock() - started
        if not answered:
            print(f"Echo did not start (exit code {code}). The message above says why. It is not started again automatically: a failure at start-up does not fix itself.", file=sys.stderr)
            return code or 1
        pause = policy.after_exit(clock(), ran)
        if pause is None:
            crash_file().parent.mkdir(parents=True, exist_ok=True)
            crash_file().write_text(json.dumps({"gave_up_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "exit_code": code, "limit": policy.limit, "window_seconds": policy.window}), encoding="utf-8")
            print(f"Echo stopped {policy.limit + 1} times within {int(policy.window // 60)} minutes (last exit code {code}), so it is not being started again. Look at the messages above, fix what "
                  f"they say, then start it with --reset-crash-loop.", file=sys.stderr)
            return 0
        print(f"Echo stopped (exit code {code}) after {int(ran)} seconds. Starting it again in {int(pause)} seconds. Press Ctrl+C to stop.", file=sys.stderr)
        sleep(pause)


def choose_password(login: str) -> int:
    first = getpass.getpass("New password (10 characters or more): ")
    second = getpass.getpass("Type it again: ")
    if first != second:
        fail("The two passwords do not match. Nothing was changed.")
    return app_cli("set-password", login, stdin=first.encode("utf-8"))


def set_password(login: str | None) -> int:
    if not login:
        app_cli("accounts")
        login = input("Which account? Type its name from the list above: ").strip()
    return choose_password(login)


def start(host: str | None, port: int | None, open_browser: bool, supervised: bool = False, reset_crash_loop: bool = False) -> int:
    load_env()
    host = host or os.environ.get("ECHO_HOST") or "127.0.0.1"
    port = port or int(os.environ.get("ECHO_PORT") or DEFAULT_PORT)
    if host == "tailscale":
        host = tailscale_address()
    if reset_crash_loop:
        crash_file().unlink(missing_ok=True)
    elif crash_file().exists():
        print(f"Echo stopped itself after repeated crashes ({crash_file().read_text(encoding='utf-8')}). Look at its log, fix what it says, then start it with --reset-crash-loop.", file=sys.stderr)
        return 0 if supervised else 1
    if echo_is_running(host, port):
        print(f"Echo is already running at {address(host, port)}.")
        if open_browser:
            webbrowser.open(address(host, port))
        return 0
    if port_in_use(host, port):
        fail(f"Port {port} at {host} is used by another program, so Echo cannot start there. Find it with:  {who_has_port(port)}\nStop that program, or start Echo on another port with --port.")
    ensure_environment()
    status = app_cli("has-passwords")
    if status not in (0, NOBODY_CAN_SIGN_IN):
        return status                                  # the app said why on its own error output
    somebody_can_sign_in = status == 0
    if not somebody_can_sign_in and sys.stdin.isatty():
        print(f"Nobody can sign in yet. Choose a password for {OWNER_LOGIN}.")
        code = choose_password(OWNER_LOGIN)
        if code != 0:
            return code
        somebody_can_sign_in = True
    if not somebody_can_sign_in and not is_local(host):
        fail(f"Not starting. {host} can be reached from other devices, and no one has a password yet. Run the launcher with set-password first.")
    if not somebody_can_sign_in:
        print("Nobody can sign in yet. Run the launcher with set-password to give an account a password.")
    print(f"Echo Employment Agency is starting at {address(host, port)}   (press Ctrl+C to stop)")
    return supervise(host, port, open_browser) if supervised else serve(host, port, open_browser)


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="echo", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("setup")
    start_parser = commands.add_parser("start")
    start_parser.add_argument("--host")
    start_parser.add_argument("--port", type=int)
    start_parser.add_argument("--open", action="store_true", dest="open_browser")
    start_parser.add_argument("--supervise", action="store_true")
    start_parser.add_argument("--reset-crash-loop", action="store_true")
    password_parser = commands.add_parser("set-password")
    password_parser.add_argument("login", nargs="?")
    commands.add_parser("accounts")
    for name in ("backup", "health", "check-backup", "restore"):
        commands.add_parser(name).add_argument("rest", nargs="*")
    args = parser.parse_args(argv or ["start", "--open"])
    if args.command == "setup":
        setup()
        return 0
    if args.command == "start":
        return start(args.host, args.port, args.open_browser, args.supervise, args.reset_crash_loop)
    if args.command == "set-password":
        return set_password(args.login)
    if args.command in ("backup", "health", "check-backup", "restore"):
        return app_cli(args.command, *args.rest)
    return app_cli("accounts")


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
