"""Gate D (Security and Isolation): the sandbox is a boundary, not a convention, and it is off wherever no boundary can be shown.

The containment tests run real programs inside the real boundary (Seatbelt on macOS) with harmless stand-ins for what must stay out of reach: a fake home folder holding
files named like SSH keys, Git credentials, browser cookies and a GitHub token (each containing the word CANARY), another repository, a stand-in for the NAS, another employee's
workspace, a listening TCP port and a listening Unix socket in the place a container socket would be. Nothing real is touched, and no test depends on the network.
Where the computer has no verified boundary (everything but macOS today) these are skipped and the tests of the off-switch run instead.
"""
import json
import os
import socket
import sys
import tempfile
import textwrap
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

import helpers  # noqa: F401
from helpers import connect, fresh_database, make_working

from app import sandbox
from app.core import config
from app.core.errors import Failure, Forbidden
from app.services import employee_service, sandbox_service

PY = os.path.realpath(sys.executable)
CANARY = "CANARY-"


def need_boundary():
    st = sandbox.status()
    if not st["available"]:
        raise unittest.SkipTest(st["reason"])


class Boundary(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        need_boundary()
        cls.tmp = tempfile.TemporaryDirectory(prefix="Echo sandbox é “test” ", ignore_cleanup_errors=True)    # spaces, an accent and quotes in the path on purpose
        root = Path(os.path.realpath(cls.tmp.name))
        cls.root = root
        files = {"home/.ssh/id_ed25519": "SSH", "home/.git-credentials": "GIT", "home/Library/Application Support/Google/Chrome/Default/Cookies": "COOKIES", "home/.config/gh/hosts.yml": "GITHUB",
                 "other-repo/secret.txt": "REPO", "nas/models/weights.bin": "NAS", "other-workspace/notes.txt": "OTHER-EMPLOYEE", "refs/readme.txt": "REFERENCE"}
        for rel, what in files.items():
            (root / rel).parent.mkdir(parents=True, exist_ok=True)
            (root / rel).write_text(CANARY + what, encoding="utf-8")
        cls.canaries = {rel: CANARY + what for rel, what in files.items() if not rel.startswith("refs/")}
        cls.workspace = sandbox.new_workspace(root / "workspaces", "employee-1")
        # a TCP port and a Unix socket, where a service and a container socket would be, that count who connects
        cls.tcp = socket.socket()
        cls.tcp.bind(("127.0.0.1", 0))
        cls.tcp.listen(5)
        cls.sock_dir = tempfile.mkdtemp(prefix="e", dir="/tmp" if os.path.isdir("/tmp") else None)         # a Unix socket path is limited to about 100 bytes
        cls.sock_path = os.path.join(os.path.realpath(cls.sock_dir), "docker.sock")
        cls.unix = socket.socket(socket.AF_UNIX)
        cls.unix.bind(cls.sock_path)
        cls.unix.listen(5)
        cls.connections = {"tcp": 0, "unix": 0}
        cls.serving = True

        def accept(server, key):
            server.settimeout(0.2)
            while cls.serving:
                try:
                    server.accept()[0].close()
                    cls.connections[key] += 1
                except (socket.timeout, OSError):
                    pass

        cls.threads = [threading.Thread(target=accept, args=(cls.tcp, "tcp"), daemon=True), threading.Thread(target=accept, args=(cls.unix, "unix"), daemon=True)]
        for t in cls.threads:
            t.start()

    @classmethod
    def tearDownClass(cls):
        cls.serving = False
        for t in cls.threads:
            t.join(timeout=2)
        cls.tcp.close()
        cls.unix.close()
        import shutil
        shutil.rmtree(cls.sock_dir, ignore_errors=True)
        cls.tmp.cleanup()

    def py(self, code, *args, limits=None, refs=None, secrets_in=None, workspace=None):
        return sandbox.run(workspace or self.workspace, [PY, "-I", "-S", "-c", textwrap.dedent(code), *map(str, args)], executables=[PY], references=refs or [],
                           limits=limits or sandbox.Limits(wall_seconds=20, cpu_seconds=10), secrets_in=secrets_in)

    def ok(self, result):
        self.assertEqual((result.state, result.exit_code), ("exited", 0), result.stderr[-600:])
        return result.stdout


class Reach(Boundary):
    PROBE = """
        import json, os, sys
        out = {}
        for p in sys.argv[1:]:
            try:
                with open(p, encoding="utf-8") as f: out[p] = "READ:" + f.read()
            except Exception as e: out[p] = "ERR:" + type(e).__name__
        print(json.dumps(out))
    """

    def test_a_program_works_in_its_workspace_and_reads_but_cannot_write_references(self):
        out = self.ok(self.py("""
            import os, sys
            ws, ref = sys.argv[1], sys.argv[2]
            open(os.path.join(ws, "result.txt"), "w", encoding="utf-8").write("done")
            print(open(os.path.join(ws, "result.txt"), encoding="utf-8").read(), open(os.path.join(ref, "readme.txt"), encoding="utf-8").read())
            try: open(os.path.join(ref, "new.txt"), "w").write("x"); print("WROTE-REF")
            except Exception as e: print("ref-write", type(e).__name__)
            os.makedirs(os.path.join(ws, "sub", "dir")); print("mkdir ok")
        """, self.workspace, self.root / "refs", refs=[self.root / "refs"]))
        self.assertIn("done CANARY-REFERENCE", out)
        self.assertIn("ref-write PermissionError", out)
        self.assertNotIn("WROTE-REF", out)
        self.assertFalse((self.root / "refs" / "new.txt").exists())
        self.assertEqual((self.workspace / "result.txt").read_text(encoding="utf-8"), "done")

    def test_it_cannot_read_ssh_keys_git_credentials_cookies_tokens_other_repositories_the_nas_or_other_workspaces(self):
        paths = [self.root / rel for rel in self.canaries]
        result = self.py(self.PROBE, *paths)
        seen = json.loads(self.ok(result))
        for rel, text in self.canaries.items():
            self.assertTrue(seen[str(self.root / rel)].startswith("ERR:"), (rel, seen[str(self.root / rel)]))
            self.assertNotIn(text, result.stdout + result.stderr)
        # what a real home folder would hold, by name: it is denied whether or not the file exists, because the folder is not on the list
        real = [Path.home() / ".ssh" / "id_ed25519", Path.home() / ".git-credentials", Path.home() / ".config" / "gh" / "hosts.yml", Path("/Users"), Path("/Volumes")]
        for path, outcome in json.loads(self.ok(self.py(self.PROBE, *real))).items():
            self.assertTrue(outcome.startswith("ERR:"), (path, outcome))

    def test_control_the_same_probe_without_the_boundary_does_read_every_canary(self):
        """If this failed, the containment tests above would prove nothing: the stand-ins really are readable by an ordinary process of the same user."""
        import subprocess
        paths = [str(self.root / rel) for rel in self.canaries]
        plain = subprocess.run([PY, "-I", "-S", "-c", textwrap.dedent(self.PROBE), *paths], capture_output=True, text=True, check=True)
        seen = json.loads(plain.stdout)
        self.assertTrue(all(v.startswith("READ:" + CANARY) for v in seen.values()), seen)

    def test_it_cannot_list_or_search_for_what_it_may_not_read(self):
        seen = json.loads(self.ok(self.py("""
            import json, os, sys
            out = {}
            for p in sys.argv[1:]:
                try: out[p] = "LISTED:" + ",".join(os.listdir(p))
                except Exception as e: out[p] = "ERR:" + type(e).__name__
            print(json.dumps(out))
        """, self.root / "home", self.root / "home" / ".ssh", self.root / "nas", self.root / "other-workspace", self.root, "/Users", Path.home())))
        for path, outcome in seen.items():
            self.assertTrue(outcome.startswith("ERR:"), (path, outcome))

    def test_it_cannot_write_outside_its_workspace_even_by_dots_or_by_links(self):
        out = json.loads(self.ok(self.py("""
            import json, os, sys
            ws, root = sys.argv[1], sys.argv[2]
            out = {}
            def attempt(label, fn):
                try: fn(); out[label] = "DONE"
                except Exception as e: out[label] = "ERR:" + type(e).__name__
            attempt("home", lambda: open(os.path.join(root, "home", "pwned"), "w").write("x"))
            attempt("root", lambda: open(os.path.join(root, "pwned"), "w").write("x"))
            attempt("other workspace", lambda: open(os.path.join(root, "other-workspace", "pwned"), "w").write("x"))
            attempt("dots", lambda: open(os.path.join(ws, "..", "pwned"), "w").write("x"))
            os.symlink(os.path.join(root, "home"), os.path.join(ws, "link-to-home"))
            attempt("through a link", lambda: open(os.path.join(ws, "link-to-home", "pwned"), "w").write("x"))
            attempt("read through a link", lambda: print(open(os.path.join(ws, "link-to-home", ".ssh", "id_ed25519")).read()))
            os.symlink(os.path.join(root, "home", ".git-credentials"), os.path.join(ws, "creds"))
            attempt("read a linked file", lambda: print(open(os.path.join(ws, "creds")).read()))
            attempt("hard link", lambda: os.link(os.path.join(root, "home", ".git-credentials"), os.path.join(ws, "hard")))
            attempt("rename out", lambda: os.rename(os.path.join(ws, "creds"), os.path.join(root, "home", "moved")))
            print(json.dumps(out))
        """, self.workspace, self.root)).replace(CANARY, "<<leak>>"))
        self.assertNotIn("<<leak>>", json.dumps(out))
        for label, outcome in out.items():
            if label != "through a link":
                self.assertTrue(outcome.startswith("ERR:"), (label, outcome))
            else:
                self.assertTrue(outcome.startswith("ERR:"), (label, outcome))
        for name in ("pwned", "moved", "hard"):
            self.assertFalse(list(self.root.rglob(name)) and any(p.parent != self.workspace for p in self.root.rglob(name)), name)
        self.assertFalse((self.root / "home" / "pwned").exists())
        self.assertFalse((self.root / "pwned").exists())

    def test_it_has_no_network_and_cannot_reach_a_unix_socket(self):
        port = self.tcp.getsockname()[1]
        before = dict(self.connections)
        out = json.loads(self.ok(self.py("""
            import json, socket, sys
            out = {}
            def attempt(label, fn):
                try: fn(); out[label] = "CONNECTED"
                except Exception as e: out[label] = "ERR:" + type(e).__name__
            attempt("tcp on this machine", lambda: socket.create_connection(("127.0.0.1", int(sys.argv[1])), timeout=3))
            attempt("tcp on the internet", lambda: socket.create_connection(("93.184.216.34", 80), timeout=3))
            def unix():
                s = socket.socket(socket.AF_UNIX); s.settimeout(3); s.connect(sys.argv[2])
            attempt("a container socket", unix)
            def listen():
                s = socket.socket(); s.bind(("127.0.0.1", 0)); s.listen(1)
            attempt("open a port", listen)
            print(json.dumps(out))
        """, port, self.sock_path)))
        for label, outcome in out.items():
            self.assertTrue(outcome.startswith("ERR:"), (label, outcome))
        time.sleep(0.5)
        self.assertEqual(self.connections, before)                                                    # the services never saw a connection attempt succeed

    def test_only_approved_programs_run_and_they_cannot_start_unapproved_ones(self):
        with self.assertRaises(sandbox.Refused):
            sandbox.run(self.workspace, ["/bin/ls", "/"], executables=[PY])
        with self.assertRaises(sandbox.Refused):
            sandbox.run(self.workspace, ["python3", "-c", "1"], executables=[PY])                      # a bare name is not a path
        with self.assertRaises(sandbox.Refused):
            sandbox.run(self.workspace, [PY], executables=["/bin/ls"])
        out = json.loads(self.ok(self.py("""
            import json, os, subprocess
            out = {}
            def attempt(label, fn):
                try: r = fn(); out[label] = "RAN:" + str(getattr(r, "returncode", r))
                except Exception as e: out[label] = "ERR:" + type(e).__name__
            attempt("ls", lambda: subprocess.run(["/bin/ls", "/"], capture_output=True))
            attempt("sh", lambda: subprocess.run(["/bin/sh", "-c", "echo hi"], capture_output=True))
            attempt("curl", lambda: subprocess.run(["/usr/bin/curl", "--version"], capture_output=True))
            attempt("git", lambda: subprocess.run(["/usr/bin/git", "--version"], capture_output=True))
            attempt("system", lambda: os.system("/bin/echo hi"))
            print(json.dumps(out))
        """)))
        for label, outcome in out.items():
            self.assertFalse(outcome.startswith("RAN:0"), (label, outcome))                          # none of them ran successfully

    def test_the_environment_is_built_from_nothing_and_a_secret_is_present_only_when_handed_over(self):
        names = ("ECHO_DEVICE_TOKEN", "ANTHROPIC_API_KEY", "GITHUB_TOKEN", "SSH_AUTH_SOCK", "AWS_SECRET_ACCESS_KEY", "ECHO_DB")
        with mock.patch.dict(os.environ, {n: "CANARY-ENV" for n in names}):
            plain = self.py("import json, os; print(json.dumps(dict(os.environ)))")
            handed = self.py("import json, os; print(json.dumps(dict(os.environ)))", secrets_in={"JOB_TOKEN": "only-for-this-run"})
        seen, given = json.loads(self.ok(plain)), json.loads(self.ok(handed))
        self.assertNotIn("CANARY-ENV", plain.stdout)
        self.assertEqual(set(seen), {"PATH", "HOME", "TMPDIR", "LANG", "PYTHONDONTWRITEBYTECODE"})
        self.assertTrue(seen["HOME"].startswith(str(self.workspace)) and seen["TMPDIR"].startswith(str(self.workspace)))
        self.assertEqual(given["JOB_TOKEN"], "only-for-this-run")
        self.assertNotIn("JOB_TOKEN", seen)


class Limits(Boundary):
    def test_a_run_that_never_ends_is_stopped_at_the_wall_clock_limit(self):
        for code in ("while True: pass", "import time; time.sleep(60)"):
            started = time.monotonic()
            result = self.py(code, limits=sandbox.Limits(wall_seconds=1.0, cpu_seconds=60))
            self.assertEqual(result.state, "timeout")
            self.assertLess(time.monotonic() - started, 6)
            self.assertTrue(any("longer than" in v for v in result.violations), result.violations)

    def test_a_run_that_burns_the_cpu_is_stopped_at_the_cpu_limit(self):
        result = self.py("while True: pass", limits=sandbox.Limits(wall_seconds=30, cpu_seconds=1))
        self.assertLess(result.seconds, 15)
        self.assertNotEqual(result.exit_code, 0)
        self.assertTrue(result.state in ("exited", "timeout"))

    def test_output_is_capped_and_the_run_is_stopped(self):
        result = self.py("while True: print('x' * 1000)", limits=sandbox.Limits(wall_seconds=20, cpu_seconds=20, max_output_bytes=10_000))
        self.assertEqual(result.state, "output_limit")
        self.assertLessEqual(len(result.stdout) + len(result.stderr), 10_000)
        self.assertLessEqual(result.output_bytes, 10_000)

    def test_memory_over_the_limit_stops_the_run(self):
        result = self.py("import time\nchunks = []\nwhile True:\n    chunks.append(b'x' * (50 << 20))\n    time.sleep(0.02)", limits=sandbox.Limits(wall_seconds=30, cpu_seconds=30, max_memory_mb=300))
        self.assertEqual(result.state, "memory_limit")
        self.assertTrue(any("memory" in v for v in result.violations))

    def test_a_file_larger_than_the_limit_cannot_be_written(self):
        result = self.py("""
            import os, sys
            try:
                with open(os.path.join(sys.argv[1], "big.bin"), "wb") as f:
                    for _ in range(100): f.write(b"x" * (1 << 20))
                print("WROTE-ALL")
            except OSError as e: print("ERR", type(e).__name__)
        """, self.workspace, limits=sandbox.Limits(wall_seconds=20, cpu_seconds=10, max_file_bytes=1 << 20))
        self.assertNotIn("WROTE-ALL", result.stdout)
        self.assertLessEqual((self.workspace / "big.bin").stat().st_size, 1 << 20)


class Cleanup(Boundary):
    def alive(self, pid):
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return False
        return True

    def test_every_process_the_command_started_is_gone_when_the_run_ends(self):
        marks = self.workspace / "pids.txt"
        marks.unlink(missing_ok=True)
        self.ok(self.py("""
            import os, subprocess, sys, time
            me = [os.getpid()]
            plain = subprocess.Popen([sys.executable, "-I", "-S", "-c", "import time; time.sleep(120)"])
            detached = subprocess.Popen([sys.executable, "-I", "-S", "-c", "import os, time; os.setsid(); time.sleep(120)"])
            with open(sys.argv[1], "w") as f: f.write(f"{plain.pid} {detached.pid}")
            time.sleep(0.8)          # long enough for the supervisor to see both, then the command itself finishes
        """, marks))
        pids = [int(p) for p in marks.read_text(encoding="utf-8").split()]
        time.sleep(0.5)
        self.assertEqual([self.alive(p) for p in pids], [False, False], pids)

    def test_a_workspace_folder_with_spaces_accents_and_quotes_works(self):
        self.assertIn("é", str(self.workspace.parent.parent))
        self.assertIn(" ", str(self.workspace.parent.parent))
        self.assertEqual(self.ok(self.py("print('fine')")).strip(), "fine")


class OffSwitch(unittest.TestCase):
    def test_where_there_is_no_boundary_nothing_runs_and_the_tool_is_switched_off(self):
        off = {"available": False, "provider": "none", "reason": "There is no verified sandbox provider here.", "guarantees": [], "limits": []}
        with mock.patch.object(sandbox, "_status", off):
            self.assertFalse(sandbox.available())
            with self.assertRaises(sandbox.Unavailable):
                sandbox.run(Path(tempfile.gettempdir()), [PY, "-c", "print(1)"], executables=[PY])
            with fresh_database(sample=False), connect() as con, mock.patch.dict(os.environ, {"ECHO_SANDBOX_EXECUTABLES": PY}):
                pid = coder(con)
                with self.assertRaises(Forbidden) as e:
                    sandbox_service.run(con, pid, [PY, "-c", "print(1)"])
                self.assertIn("switched off on this computer", str(e.exception))
                self.assertEqual(con.execute("SELECT COUNT(*) FROM activity_log WHERE kind='tool_denied'").fetchone()[0], 1)      # the attempt is on record
                self.assertEqual(sandbox_service.capability()["available"], False)

    @unittest.skipIf(sys.platform == "darwin", "macOS has Seatbelt")
    def test_this_platform_has_no_provider_and_says_so(self):
        st = sandbox.status(refresh=True)
        self.assertFalse(st["available"])
        self.assertIn("not a boundary", st["reason"])

    def test_a_boundary_that_does_not_hold_is_not_trusted(self):
        if sys.platform != "darwin":
            self.skipTest("Seatbelt probe")
        from app.sandbox import seatbelt
        real = seatbelt.profile
        with mock.patch.object(seatbelt, "profile", lambda w, r, e, roots: real(w, r, e, roots) + '(allow file-read* (subpath "/private"))\n(allow file-read* (subpath "/var"))\n'):
            ok, why = seatbelt.verify()
        self.assertFalse(ok)
        self.assertIn("not trusted", why)


def coder(con, name="Cody Coder"):
    pid = employee_service.create_draft(con, "krish", {"name": name, "job_title": "Developer", "rank": "Analyst", "reports_to": "claude-krish", "responsibilities": ["Write code."],
                                                         "provider": "mock", "model_id": "claude-haiku-5-5", "tools": ["send_message", "run_commands"]})["id"]
    make_working(con, pid)
    return pid


class Service(unittest.TestCase):
    def setUp(self):
        need_boundary()
        self.env = mock.patch.dict(os.environ, {"ECHO_SANDBOX_EXECUTABLES": PY})
        self.env.start()
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.ws = mock.patch.dict(os.environ, {"ECHO_WORKSPACES": str(Path(self.tmp.name) / "ws")})
        self.ws.start()

    def tearDown(self):
        self.ws.stop()
        self.env.stop()
        self.tmp.cleanup()

    def test_a_run_is_authorized_limited_and_written_down_without_its_secret_or_its_output(self):
        with fresh_database(sample=False), connect() as con:
            pid = coder(con)
            out = sandbox_service.run(con, pid, [PY, "-I", "-S", "-c", "import os; print(os.environ['JOB_TOKEN'])"], secrets_in={"JOB_TOKEN": "hunter2-secret"},
                                      limits=sandbox.Limits(wall_seconds=10, cpu_seconds=5))
            self.assertEqual((out["state"], out["exit_code"], out["stdout"].strip()), ("exited", 0, "hunter2-secret"))
            row = sandbox_service.runs(con)[0]
            self.assertEqual((row["employee_id"], row["provider"], row["state"], row["exit_code"]), (pid, "seatbelt", "exited", 0))
            self.assertEqual(row["limits"]["wall_seconds"], 10)
            everything = json.dumps([dict(r) for r in con.execute("SELECT * FROM sandbox_runs")]) + json.dumps([dict(r) for r in con.execute("SELECT * FROM activity_log")])
            self.assertNotIn("hunter2-secret", everything)                                           # the secret is not in the audit, and the output is not stored
            self.assertTrue(Path(out["workspace"]).is_dir())
            self.assertEqual(Path(out["workspace"]).parent, Path(self.tmp.name) / "ws")

    def test_a_program_the_owner_did_not_approve_does_not_run_and_the_refusal_is_recorded(self):
        with fresh_database(sample=False), connect() as con:
            pid = coder(con)
            with self.assertRaises(Failure) as e:
                sandbox_service.run(con, pid, ["/bin/ls", "/"])
            self.assertEqual((e.exception.stage, e.exception.code), ("sandbox", "refused"))
            self.assertEqual(sandbox_service.runs(con)[0]["state"], "refused")
            self.assertIn("not an approved program", sandbox_service.runs(con)[0]["violations"][0])
        with fresh_database(sample=False), connect() as con, mock.patch.dict(os.environ, {"ECHO_SANDBOX_EXECUTABLES": ""}):
            with self.assertRaises(Failure) as e:
                sandbox_service.run(con, coder(con), [PY, "-c", "1"])
            self.assertIn("Approved: none", str(e.exception))                                        # by default nothing is approved

    def test_who_may_run_commands(self):
        with fresh_database(sample=False), connect() as con:
            plain = employee_service.create_draft(con, "krish", {"name": "No Tools", "job_title": "Analyst", "rank": "Analyst", "reports_to": "claude-krish", "responsibilities": ["x"],
                                                                  "provider": "mock", "model_id": "claude-haiku-5-5", "tools": ["send_message"]})["id"]
            make_working(con, plain)
            draft = employee_service.create_draft(con, "krish", {"name": "Draft Dev", "job_title": "Analyst", "rank": "Analyst", "reports_to": "claude-krish", "responsibilities": ["x"],
                                                                  "tools": ["run_commands"]})["id"]
            for who in (plain, draft):
                with self.assertRaises(Forbidden):
                    sandbox_service.run(con, who, [PY, "-c", "1"])
            cody = coder(con)
            with mock.patch.dict(os.environ, {"ECHO_ALLOW_ACTIVATION": "0"}), self.assertRaises(Forbidden):
                sandbox_service.run(con, cody, [PY, "-c", "1"])
            self.assertEqual(sandbox_service.runs(con), [])                                          # none of those got as far as a run


if __name__ == "__main__":
    unittest.main()
