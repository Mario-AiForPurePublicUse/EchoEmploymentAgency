#!/usr/bin/env python3
"""Starts and looks after Echo Employment Agency. The same file runs on macOS and on Windows.

  (no command)                        the same as: start --open
  setup                               make the private Python environment (.venv) and install what it needs
  start [--host H] [--port P] [--open]
                                      start it. H is 127.0.0.1 (this computer only, the default),
                                      tailscale (this computer's Tailscale address only), or any address.
                                      --open also opens it in the browser once it answers.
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
import http.client
import json
import os
import shutil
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


def setup() -> None:
    print("Making the private Python environment in .venv ...")
    run([sys.executable, "-m", "venv", VENV])
    run([venv_python(), "-m", "pip", "install", "-q", "-r", BACKEND / "requirements.txt"])
    print("Ready.")


def ensure_environment() -> None:
    if not venv_python().exists():
        setup()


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


def serve(host: str, port: int, open_browser: bool) -> int:
    server = subprocess.Popen([str(venv_python()), "-m", "uvicorn", "app.main:app", "--app-dir", str(BACKEND), "--host", host, "--port", str(port)],
                              cwd=ROOT, env=child_environment())
    try:
        if open_browser:
            if wait_until_up(server, host, port):
                webbrowser.open(address(host, port))
            elif server.poll() is None:
                print(f"Echo has not answered at {address(host, port)} after {SECONDS_TO_FIRST_ANSWER} seconds, so the browser was not opened.", file=sys.stderr)
        return server.wait()
    except KeyboardInterrupt:
        return stop(server)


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


def start(host: str | None, port: int | None, open_browser: bool) -> int:
    load_env()
    host = host or os.environ.get("ECHO_HOST") or "127.0.0.1"
    port = port or int(os.environ.get("ECHO_PORT") or DEFAULT_PORT)
    if host == "tailscale":
        host = tailscale_address()
    if echo_is_running(host, port):
        print(f"Echo is already running at {address(host, port)}.")
        if open_browser:
            webbrowser.open(address(host, port))
        return 0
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
    return serve(host, port, open_browser)


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="echo", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("setup")
    start_parser = commands.add_parser("start")
    start_parser.add_argument("--host")
    start_parser.add_argument("--port", type=int)
    start_parser.add_argument("--open", action="store_true", dest="open_browser")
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
        return start(args.host, args.port, args.open_browser)
    if args.command == "set-password":
        return set_password(args.login)
    if args.command in ("backup", "health", "check-backup", "restore"):
        return app_cli(args.command, *args.rest)
    return app_cli("accounts")


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
