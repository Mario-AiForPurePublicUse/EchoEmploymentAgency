#!/usr/bin/env python3
"""Starts and looks after Echo Employment Agency. It works the same on macOS and on Windows.

  setup                               make the private Python environment (.venv) and install what it needs
  start [--host H] [--port P]         start it. H is 127.0.0.1 (this computer only, the default),
                                      tailscale (this computer's Tailscale address only), or any address
  set-password [login]                set or change one account's password
  accounts                            list the accounts and whether each has a password

The wrappers start.sh / start.cmd, setup.sh / setup.cmd and set-password.sh / set-password.cmd call this.
Settings may also come from ECHO_HOST and ECHO_PORT, in the environment or in a .env file.
"""
import argparse
import getpass
import os
import shutil
import subprocess
import sys
from pathlib import Path

if sys.version_info < (3, 11):
    sys.exit(f"Echo Employment Agency needs Python 3.11 or newer. This is Python {sys.version_info.major}.{sys.version_info.minor}.")

ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "backend"
VENV = ROOT / ".venv"
WINDOWS = os.name == "nt"
DEFAULT_PORT = 8770
TAILSCALE_PROGRAMS = [
    "/Applications/Tailscale.app/Contents/MacOS/Tailscale",
    r"C:\Program Files\Tailscale\tailscale.exe",
    r"C:\Program Files (x86)\Tailscale\tailscale.exe",
]


def venv_python(windows: bool = WINDOWS) -> Path:
    return VENV / "Scripts" / "python.exe" if windows else VENV / "bin" / "python"


def is_local(host: str) -> bool:
    """True for an address that only this computer can reach."""
    return host in ("localhost", "::1") or host.startswith("127.")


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
        for key, value in parse_env(path.read_text(encoding="utf-8")).items():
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
    address = result.stdout.split()[0] if result.stdout.split() else ""
    if result.returncode != 0 or not address:
        fail(f"Cannot find this computer's Tailscale address. Tailscale said: {(result.stderr or result.stdout).strip() or 'nothing'}")
    return address


def script(name: str) -> str:
    return f"scripts\\{name}.cmd" if WINDOWS else f"scripts/{name}.sh"


def start(host: str | None, port: int | None) -> None:
    load_env()
    host = host or os.environ.get("ECHO_HOST") or "127.0.0.1"
    port = port or int(os.environ.get("ECHO_PORT") or DEFAULT_PORT)
    if host == "tailscale":
        host = tailscale_address()
    ensure_environment()
    somebody_can_sign_in = app_cli("has-passwords") == 0
    if not somebody_can_sign_in and not is_local(host):
        fail(f"Not starting. {host} can be reached from other devices, and no one has a password yet. Run {script('set-password')} first.")
    if not somebody_can_sign_in:
        print(f"Nobody can sign in yet. Run {script('set-password')} to give an account a password.")
    print(f"Echo Employment Agency is starting at http://{host}:{port}   (press Ctrl+C to stop)")
    try:
        code = subprocess.run([str(venv_python()), "-m", "uvicorn", "app.main:app", "--app-dir", str(BACKEND), "--host", host, "--port", str(port)],
                              cwd=ROOT, env=child_environment()).returncode
    except KeyboardInterrupt:
        code = 0
    sys.exit(code)


def set_password(login: str | None) -> None:
    if not login:
        app_cli("accounts")
        login = input("Which account? Type its name from the list above: ").strip()
    first = getpass.getpass("New password (10 characters or more): ")
    second = getpass.getpass("Type it again: ")
    if first != second:
        fail("The two passwords do not match. Nothing was changed.")
    sys.exit(app_cli("set-password", login, stdin=first.encode("utf-8")))


def main(argv: list[str]) -> None:
    parser = argparse.ArgumentParser(prog="echo", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("setup")
    start_parser = commands.add_parser("start")
    start_parser.add_argument("--host")
    start_parser.add_argument("--port", type=int)
    password_parser = commands.add_parser("set-password")
    password_parser.add_argument("login", nargs="?")
    commands.add_parser("accounts")
    args = parser.parse_args(argv)
    if args.command == "setup":
        setup()
    elif args.command == "start":
        start(args.host, args.port)
    elif args.command == "set-password":
        set_password(args.login)
    elif args.command == "accounts":
        sys.exit(app_cli("accounts"))


if __name__ == "__main__":
    main(sys.argv[1:])
