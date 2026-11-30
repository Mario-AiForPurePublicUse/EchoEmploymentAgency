"""A sandbox for work that runs commands: for future coding employees, and for nothing else.

What is and is not a sandbox. Running a command with its working directory set to a folder, or filtering the command text, is NOT a sandbox: the command can still read the
owner's SSH keys, the browser's cookies, the NAS and other repositories by their full paths, and open any network connection. This module only uses an operating-system
boundary that stops those things whatever the command does, and it only claims that boundary after proving it on this computer (see `status`): a probe tries to read a file
the boundary must hide, and the capability is switched off if the probe can read it. Where there is no such boundary (today: everything except macOS, which has Seatbelt),
`status()["available"]` is False and nothing runs. Docker, bubblewrap, a Windows AppContainer or a virtual machine would each need a provider here, and each is accepted only by
passing the same containment tests (tests/integration/test_sandbox.py).

What a run is allowed, and nothing else:
- run only the programs listed as approved (absolute paths); a program cannot start another one that is not listed;
- read and write inside its own task workspace; read (never write) the reference folders it is given; read the operating system's libraries;
- no network at all: not the Internet, not the local machine, not a Unix socket (so not a container socket either);
- nothing of the person's home folder, other repositories, the NAS, other employees' workspaces, browser sessions, or Git and SSH credentials: those paths are simply not in the
  profile, and the profile denies everything it does not list;
- an environment built from nothing: Echo's own environment variables, tokens and keys are not passed on. A secret reaches a command only if it is handed to `run` for that run;
- limits: wall-clock time, CPU time, total output, size of any file written, memory; the process tree is killed when the run ends, however it ended.

Residual limits, stated so nobody relies on more than is here: memory is watched by polling, so a very fast allocation can exceed the limit briefly before it is killed; a
process that detaches itself from its parent (setsid) and leaves within one polling interval can outlive the run (it keeps the CPU and file limits); the boundary is only as good
as the operating system's, and a kernel flaw in it is out of scope; a command can still use CPU and disk inside the limits and can see the metadata of the folders on the way to
its workspace.
"""
import os
import re
import secrets
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path


@dataclass(frozen=True)
class Limits:
    wall_seconds: float = 30.0
    cpu_seconds: int = 20
    max_output_bytes: int = 256 * 1024
    max_file_bytes: int = 64 * 1024 * 1024
    max_memory_mb: int = 1024

    def as_dict(self) -> dict:
        return {"wall_seconds": self.wall_seconds, "cpu_seconds": self.cpu_seconds, "max_output_bytes": self.max_output_bytes, "max_file_bytes": self.max_file_bytes, "max_memory_mb": self.max_memory_mb}


@dataclass
class Result:
    state: str                       # exited | timeout | output_limit | memory_limit
    exit_code: int | None
    stdout: str
    stderr: str
    output_bytes: int
    seconds: float
    violations: list[str] = field(default_factory=list)


class Unavailable(Exception):
    """There is no verified boundary on this computer, so nothing runs."""


class Refused(Exception):
    """The request itself is not allowed (an unapproved program, a workspace that is not a folder, ...). Nothing was started."""


_status: dict | None = None


def status(refresh: bool = False) -> dict:
    """Is there an effective boundary here? Decided by trying it, once per process. {"available", "provider", "reason", "guarantees", "limits"}."""
    global _status
    if _status is None or refresh:
        _status = _probe()
    return _status


def _probe() -> dict:
    out = {"available": False, "provider": "none", "reason": "", "guarantees": [], "limits": []}
    if sys.platform != "darwin":
        out["reason"] = (f"There is no verified sandbox provider for {sys.platform}. Running commands is disabled here: a working directory or a command filter is not a boundary. "
                         "A container or virtual machine provider must pass tests/integration/test_sandbox.py before this can be enabled.")
        return out
    from app.sandbox import seatbelt
    ok, why = seatbelt.verify()
    out.update({"provider": "seatbelt", "available": ok, "reason": "" if ok else why})
    if ok:
        out["guarantees"] = ["only approved programs run", "files only inside the task workspace and read-only references", "no network, no Unix sockets", "empty environment, secrets only if handed over",
                             "wall time, CPU time, output size, file size and memory limits", "the process tree is killed when the run ends"]
        out["limits"] = ["memory is watched by polling", "a process that detaches within one polling interval can outlive the run", "folder metadata on the path to the workspace is visible",
                         "macOS Seatbelt is the operating system's boundary: its own flaws are out of scope"]
    return out


def available() -> bool:
    return status()["available"]


def _runtime_roots(exe: Path) -> list[Path]:
    """What a program needs to be able to read to start: for a framework Python the framework version folder, otherwise the folder tree the program lives in (a Python
    in a prefix needs its lib folder next to bin)."""
    s = str(exe)
    m = re.match(r"^(.*\.framework/Versions/[^/]+)/", s)
    if m:
        return [Path(m.group(1))]
    return [exe.parent.parent] if exe.parent.name == "bin" and str(exe.parent.parent) not in ("/", "/usr") else [exe]


def _tree(pid: int) -> tuple[set[int], int]:
    """pid and everything below it, from the process table, and the memory they hold together in KB."""
    rows = subprocess.run(["ps", "-axo", "pid=,ppid=,rss="], capture_output=True, text=True).stdout.split("\n")
    kids: dict[int, list[int]] = {}
    rss: dict[int, int] = {}
    for line in rows:
        parts = line.split()
        if len(parts) == 3:
            p, pp, r = map(int, parts)
            kids.setdefault(pp, []).append(p)
            rss[p] = r
    seen, todo = set(), [pid]
    while todo:
        p = todo.pop()
        if p not in seen:
            seen.add(p)
            todo.extend(kids.get(p, []))
    return seen, sum(rss.get(p, 0) for p in seen)


def run(workspace: Path, argv: list[str], *, executables: list[str], references: list[Path] = (), limits: Limits = Limits(), secrets_in: dict[str, str] | None = None) -> Result:
    """Run argv inside the boundary, with its working directory and its only writable area at `workspace`. Raises Unavailable when there is no boundary and Refused for a
    request that is not allowed. Whatever the command does, the result says how it ended: exited, or which limit stopped it."""
    st = status()
    if not st["available"]:
        raise Unavailable(st["reason"])
    from app.sandbox import seatbelt
    if not argv or not os.path.isabs(argv[0]):
        raise Refused("The program must be given by its full path.")
    exe = Path(os.path.realpath(argv[0]))
    approved = {os.path.realpath(e) for e in executables}
    if str(exe) not in approved:
        raise Refused(f"{argv[0]} is not an approved program. Approved: {', '.join(sorted(approved)) or 'none'}.")
    work = Path(os.path.realpath(workspace))
    if not work.is_dir():
        raise Refused(f"The workspace {workspace} is not a folder.")
    refs = []
    for r in references:
        real = Path(os.path.realpath(r))
        if not real.is_dir():
            raise Refused(f"The reference {r} is not a folder.")
        if work == real or real in work.parents or work in real.parents:
            raise Refused("A reference folder cannot contain, or be inside, the workspace.")
        refs.append(real)
    home, tmp = work / "home", work / "tmp"
    home.mkdir(exist_ok=True)
    tmp.mkdir(exist_ok=True)
    env = {"PATH": "/usr/bin:/bin", "HOME": str(home), "TMPDIR": str(tmp), "LANG": "en_US.UTF-8", "PYTHONDONTWRITEBYTECODE": "1", **(secrets_in or {})}
    roots = [p for e in approved for p in _runtime_roots(Path(e))]
    profile = seatbelt.profile(work, refs, [Path(e) for e in approved], roots)
    guard = Path(tempfile.mkdtemp(prefix="echo-sbx-"))             # the profile lives where the command can neither read nor change it
    pfile = guard / "profile.sb"
    pfile.write_text(profile, encoding="utf-8")
    cpu, size = limits.cpu_seconds, limits.max_file_bytes
    import resource                                            # not on Windows; only reached where a boundary exists

    def confine() -> None:
        resource.setrlimit(resource.RLIMIT_CPU, (cpu, cpu))
        resource.setrlimit(resource.RLIMIT_FSIZE, (size, size))
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
        resource.setrlimit(resource.RLIMIT_NOFILE, (256, 256))

    started = time.monotonic()
    proc = subprocess.Popen(["/usr/bin/sandbox-exec", "-f", str(pfile), *argv], cwd=work, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            start_new_session=True, preexec_fn=confine)
    chunks = {"out": [], "err": []}
    total = [0]
    over = threading.Event()

    def drain(stream, key):
        while True:
            data = stream.read1(8192)
            if not data:
                return
            total[0] += len(data)
            if total[0] > limits.max_output_bytes:
                over.set()
                return
            chunks[key].append(data)

    readers = [threading.Thread(target=drain, args=(proc.stdout, "out"), daemon=True), threading.Thread(target=drain, args=(proc.stderr, "err"), daemon=True)]
    for t in readers:
        t.start()
    seen_pids: set[int] = {proc.pid}
    state, violations = "exited", []
    gone_at = None
    while True:
        if proc.poll() is not None:
            gone_at = gone_at or time.monotonic()
            if not any(t.is_alive() for t in readers) or time.monotonic() - gone_at > 0.3:      # the command ended; a child holding the pipes open does not keep the run alive
                break
        if over.is_set():
            state = "output_limit"
            violations.append(f"output went past {limits.max_output_bytes} bytes")
            break
        if time.monotonic() - started > limits.wall_seconds:
            state = "timeout"
            violations.append(f"took longer than {limits.wall_seconds} seconds")
            break
        try:
            tree, kilobytes = _tree(proc.pid)
            seen_pids |= tree
            if kilobytes / 1024 > limits.max_memory_mb:
                state = "memory_limit"
                violations.append(f"used more than {limits.max_memory_mb} MB of memory")
                break
        except (OSError, ValueError):
            pass
        time.sleep(0.05)
    left = [pid for pid in seen_pids if pid != proc.pid and _alive(pid)]
    if left and state == "exited":
        violations.append(f"left {len(left)} process{'es' if len(left) != 1 else ''} running after it ended; they were ended")
    _kill(proc.pid, seen_pids)
    proc.wait()
    for t in readers:
        t.join(timeout=2)
    for stream in (proc.stdout, proc.stderr):
        stream.close()
    shutil.rmtree(guard, ignore_errors=True)
    code = proc.returncode
    if state == "exited" and code is not None and code < 0 and -code == signal.SIGXCPU:
        violations.append(f"used more than {limits.cpu_seconds} seconds of CPU")
    out, err = b"".join(chunks["out"]), b"".join(chunks["err"])
    return Result(state, code, out.decode("utf-8", "replace"), err.decode("utf-8", "replace"), min(total[0], limits.max_output_bytes), round(time.monotonic() - started, 3), violations)


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _kill(leader: int, pids: set[int]) -> None:
    """End the whole process tree: the process group first, then every process that was seen below the command, even one that left the group."""
    try:
        os.killpg(leader, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass
    for pid in pids:
        try:
            os.kill(pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass


def new_workspace(root: Path, label: str) -> Path:
    """A fresh workspace for one task, only its owner can open it. The folder name carries a random part, so one task's workspace cannot be guessed from another's."""
    root.mkdir(parents=True, exist_ok=True)
    clean = re.sub(r"[^a-z0-9-]", "-", label.lower())[:40].strip("-") or "task"
    path = root / f"{clean}-{secrets.token_hex(6)}"
    path.mkdir(mode=0o700)
    return path
