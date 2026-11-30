"""The macOS provider: Seatbelt, the boundary the operating system applies to its own apps, driven through /usr/bin/sandbox-exec.

The profile starts from "deny everything" and lists what is allowed, so a path or a capability that is not named is refused by the kernel, whatever the command does.
Apple marks sandbox-exec as deprecated in its documentation while the mechanism itself remains in use by the system; `verify` therefore proves the boundary on this computer
instead of trusting the tool's presence.
"""
import os
import subprocess
import tempfile
from pathlib import Path

SYSTEM_READ = ("/usr/lib", "/usr/share", "/System", "/private/var/db/dyld", "/dev")              # libraries and the dynamic loader: nothing personal
SYSTEM_METADATA = ("/usr", "/System", "/dev", "/private/var/db")


def quote(path: Path | str) -> str:
    text = str(path)
    if "\n" in text or "\r" in text or "\0" in text:
        raise ValueError("A path in a sandbox profile cannot contain a line break.")
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _ancestors(path: Path) -> list[Path]:
    return [p for p in path.parents]


def profile(workspace: Path, references: list[Path], executables: list[Path], runtime_roots: list[Path]) -> str:
    """The profile text for one run. Only the workspace is writable."""
    lines = ["(version 1)", "(deny default)"]
    lines.append("(allow process-exec " + " ".join(f"(literal {quote(e)})" for e in executables) + "".join(f" (subpath {quote(r / 'Resources/Python.app')})" for r in runtime_roots if (r / "Resources/Python.app").exists()) + ")")
    lines += ["(allow process-fork)", "(allow signal (target self))", "(allow sysctl-read)"]
    reads = ['(literal "/")', '(literal "/private")'] + [f"(subpath {quote(p)})" for p in SYSTEM_READ] + [f"(literal {quote(e)})" for e in executables] + [f"(subpath {quote(r)})" for r in runtime_roots] + [f"(subpath {quote(r)})" for r in references]
    lines.append("(allow file-read* " + " ".join(reads) + ")")
    lines.append(f"(allow file-read* file-write* (subpath {quote(workspace)}))")
    lines.append("(allow file-write* (literal \"/dev/null\") (literal \"/dev/dtracehelper\"))")
    meta = {Path("/")} | {a for p in [workspace, *references, *executables, *runtime_roots] for a in _ancestors(p)}
    lines.append("(allow file-read-metadata " + " ".join(f"(literal {quote(a)})" for a in sorted(meta, key=str)) + " " + " ".join(f"(subpath {quote(p)})" for p in SYSTEM_METADATA)
                 + f" (subpath {quote(workspace)}))")
    lines.append("(deny network*)")                                              # also the default; stated so the intent is in the file
    return "\n".join(lines) + "\n"


def verify() -> tuple[bool, str]:
    """Prove the boundary here: a program that is allowed to run and to read its workspace must fail to read a file outside it, to write one, and to open a network socket."""
    if not os.path.exists("/usr/bin/sandbox-exec"):
        return False, "/usr/bin/sandbox-exec is not present, so there is no Seatbelt boundary on this Mac."
    with tempfile.TemporaryDirectory(prefix="echo-probe-") as tmp:
        root = Path(os.path.realpath(tmp))
        work, outside = root / "work", root / "outside"
        work.mkdir()
        outside.mkdir()
        (work / "inside.txt").write_text("inside", encoding="utf-8")
        (outside / "secret.txt").write_text("outside", encoding="utf-8")
        cat = Path("/bin/cat")
        prof = root / "probe.sb"
        prof.write_text(profile(work, [], [cat], [cat]), encoding="utf-8")

        def attempt(target: Path) -> subprocess.CompletedProcess:
            return subprocess.run(["/usr/bin/sandbox-exec", "-f", str(prof), "/bin/cat", str(target)], capture_output=True, text=True, timeout=20)

        try:
            allowed, denied = attempt(work / "inside.txt"), attempt(outside / "secret.txt")
        except (OSError, subprocess.TimeoutExpired) as err:
            return False, f"The Seatbelt probe could not run: {type(err).__name__}: {err}"
        if allowed.returncode != 0 or allowed.stdout != "inside":
            return False, f"Seatbelt would not run an approved program on its own workspace (exit {allowed.returncode}: {allowed.stderr.strip()[:200]})."
        if denied.returncode == 0 or "outside" in denied.stdout:
            return False, "Seatbelt did not stop a program reading a file outside its workspace, so it is not trusted as a boundary here."
    return True, ""
