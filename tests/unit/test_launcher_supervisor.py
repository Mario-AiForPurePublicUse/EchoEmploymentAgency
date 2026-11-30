"""Keeping Echo running without letting a fault run away: bounded restarts, no restart after a failure to start, clean stops, a port that is taken, packages that changed, and a folder
whose name has spaces and non-ASCII letters. The supervisor is driven with a fake server and a fake clock; one test runs the real launcher and a real server.
"""
import hashlib
import importlib.util
import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.request
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("echo_launcher", ROOT / "scripts" / "echo.py")
launcher = importlib.util.module_from_spec(spec)
spec.loader.exec_module(launcher)


class Clock:
    def __init__(self):
        self.t = 1000.0
        self.slept = []

    def __call__(self):
        return self.t

    def sleep(self, seconds):
        self.slept.append(seconds)
        self.t += seconds


class FakeServer:
    """A server that runs for `ran` seconds, then exits with `code`."""
    def __init__(self, clock, ran, code, on_wait=None):
        self.clock, self.ran, self.code, self.on_wait, self.terminated = clock, ran, code, on_wait, False

    def wait(self, timeout=None):
        if self.on_wait:
            self.on_wait()
        self.clock.t += self.ran
        return self.code

    def poll(self):
        return None

    def terminate(self):
        self.terminated = True

    def kill(self):
        pass


def run_supervisor(script, **kw):
    """script: a list of (ran_seconds, exit_code, answered) for each start. Returns (exit code, clock, starts)."""
    clock, starts = Clock(), []
    steps = iter(script)
    answered = []
    on_wait = kw.pop("on_wait", None)

    def starter(host, port):
        ran, code, ok = next(steps)
        starts.append((ran, code))
        answered.append(ok)
        return FakeServer(clock, ran, code, on_wait if len(starts) == 1 else None)

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp, mock.patch.dict(os.environ, {"ECHO_DB": str(Path(tmp) / "echo.sqlite3")}), \
         mock.patch.object(launcher.signal, "signal", lambda *a: None):
        code = launcher.supervise("127.0.0.1", 8770, False, clock=clock, sleep=clock.sleep, starter=starter, up=lambda s, h, p: answered[-1], **kw)
        marker = launcher.crash_file()
        return code, clock, starts, (json.loads(marker.read_text(encoding="utf-8")) if marker.exists() else None)


class Policy(unittest.TestCase):
    def test_restarts_are_bounded_pauses_grow_and_a_long_healthy_run_resets_the_count(self):
        p = launcher.RestartPolicy()
        self.assertEqual([p.after_exit(100 + i, 5) for i in range(5)], [1.0, 2.0, 5.0, 10.0, 30.0])
        self.assertIsNone(p.after_exit(106, 5))                                                      # the sixth crash inside ten minutes: stop
        p = launcher.RestartPolicy()
        for i in range(5):
            p.after_exit(100 + i, 5)
        self.assertEqual(p.after_exit(200, 3600), 1.0)                                                # it ran for an hour before this one: a fresh start
        p = launcher.RestartPolicy()
        for i in range(5):
            p.after_exit(100 + i, 5)
        self.assertEqual(p.after_exit(100 + 700, 5), 1.0)                                             # the old ones have aged out of the window


class Supervise(unittest.TestCase):
    def test_a_server_that_never_started_is_not_started_again(self):
        code, clock, starts, marker = run_supervisor([(2, 3, False)])
        self.assertEqual((code, len(starts), clock.slept, marker), (3, 1, [], None))                  # its own exit code comes back, no pause, no retry

    def test_a_server_that_stops_after_working_is_started_again_and_a_crash_loop_ends_with_a_marker(self):
        script = [(30, 1, True)] * 6
        code, clock, starts, marker = run_supervisor(script)
        self.assertEqual(len(starts), 6)                                                              # the first start and five restarts, then it gave up
        self.assertEqual(clock.slept, [1.0, 2.0, 5.0, 10.0, 30.0])
        self.assertEqual(code, 0)                                                                      # exits successfully on purpose: a service manager does not restart it
        self.assertEqual((marker["exit_code"], marker["limit"], marker["window_seconds"]), (1, 5, 600.0))

    def test_a_server_that_runs_a_long_time_between_stops_is_restarted_every_time(self):
        script = [(3600, 1, True)] * 3 + [(10, 0, True)]
        code, clock, starts, marker = run_supervisor(script)
        self.assertEqual((code, len(starts), clock.slept, marker), (0, 4, [1.0, 1.0, 1.0], None))     # an exit with 0 is a normal stop and is not restarted

    def test_ctrl_c_ends_it_without_a_restart(self):
        def interrupt():
            raise KeyboardInterrupt

        with mock.patch.object(launcher, "stop", lambda server: 0):
            code, clock, starts, marker = run_supervisor([(5, 1, True)], on_wait=interrupt)
        self.assertEqual((code, len(starts), clock.slept), (0, 1, []))

    @unittest.skipIf(os.name == "nt", "Windows has no SIGTERM to catch")
    def test_a_termination_request_stops_the_server_cleanly_and_the_supervisor_does_not_restart_it(self):
        clock, starts = Clock(), []
        handlers = {}
        server = FakeServer(clock, 5, 1)

        def terminate_now():
            handlers[signal.SIGTERM](signal.SIGTERM, None)                                            # the service manager asks Echo to stop

        server.on_wait = terminate_now
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp, mock.patch.dict(os.environ, {"ECHO_DB": str(Path(tmp) / "echo.sqlite3")}), \
             mock.patch.object(launcher.signal, "signal", lambda n, h: handlers.__setitem__(n, h)):
            code = launcher.supervise("127.0.0.1", 8770, False, clock=clock, sleep=clock.sleep, starter=lambda h, p: starts.append(1) or server, up=lambda s, h, p: True)
        self.assertEqual((code, len(starts), server.terminated, clock.slept), (0, 1, True, []))


class Start(unittest.TestCase):
    def test_a_marker_from_a_crash_loop_stops_a_start_until_it_is_reset(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp, mock.patch.dict(os.environ, {"ECHO_DB": str(Path(tmp) / "echo.sqlite3")}):
            launcher.crash_file().write_text('{"exit_code": 1}', encoding="utf-8")
            with mock.patch.object(launcher, "load_env", lambda: None), mock.patch.object(launcher, "echo_is_running", lambda h, p: False):
                self.assertEqual(launcher.start("127.0.0.1", 18770, False, supervised=True), 0)        # a supervised start exits 0, so a service manager leaves it alone
                self.assertEqual(launcher.start("127.0.0.1", 18770, False), 1)                         # a person at a terminal is told it failed
                self.assertTrue(launcher.crash_file().exists())
                with mock.patch.object(launcher, "port_in_use", lambda h, p: True), mock.patch.object(launcher.sys, "stderr"), self.assertRaises(SystemExit):
                    launcher.start("127.0.0.1", 18770, False, reset_crash_loop=True)                  # reset clears it, and then the next check (here a taken port) runs
                self.assertFalse(launcher.crash_file().exists())

    def test_a_port_that_something_else_uses_is_reported_with_how_to_find_it(self):
        with socket.socket() as taken:
            taken.bind(("127.0.0.1", 0))
            taken.listen(1)
            port = taken.getsockname()[1]
            self.assertTrue(launcher.port_in_use("127.0.0.1", port))
            with mock.patch.object(launcher, "load_env", lambda: None), mock.patch.object(launcher, "echo_is_running", lambda h, p: False), \
                 mock.patch.object(launcher, "crash_file", lambda: Path(tempfile.gettempdir()) / "no-such-crash-file.json"), mock.patch.object(launcher.sys, "stderr") as err, \
                 self.assertRaises(SystemExit):
                launcher.start("127.0.0.1", port, False)
            said = "".join(c.args[0] for c in err.write.call_args_list)
            self.assertIn(f"Port {port}", said)
            self.assertIn("lsof" if os.name != "nt" else "netstat", said)                                  # and how to find what has it
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            free = probe.getsockname()[1]
        self.assertFalse(launcher.port_in_use("127.0.0.1", free))


class Packages(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.venv = Path(self.tmp.name) / ".venv"
        py = self.venv / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
        py.parent.mkdir(parents=True)
        py.write_text("", encoding="utf-8")
        self.patches = [mock.patch.object(launcher, "VENV", self.venv), mock.patch.object(launcher, "STAMP", self.venv / ".requirements.sha256"), mock.patch.object(launcher, "WINDOWS", os.name == "nt")]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self.tmp.cleanup()

    def pip(self, ok=True, importable=True):
        def fake(command, **kw):
            if "pip" in command:
                return subprocess.CompletedProcess(command, 0 if ok else 1, "", "" if ok else "ERROR: no network")
            return subprocess.CompletedProcess(command, 0 if importable else 1, b"", b"")
        return mock.patch.object(launcher.subprocess, "run", side_effect=fake)

    def test_nothing_runs_when_the_packages_have_not_changed(self):
        launcher.STAMP.write_text(launcher.requirements_hash(), encoding="utf-8")
        with self.pip() as run:
            launcher.ensure_environment()
        run.assert_not_called()

    def test_a_changed_list_updates_the_environment_and_records_it(self):
        launcher.STAMP.write_text("old", encoding="utf-8")
        with self.pip() as run:
            launcher.ensure_environment()
        self.assertTrue(any("pip" in c.args[0] for c in run.call_args_list))
        self.assertEqual(launcher.STAMP.read_text(encoding="utf-8"), launcher.requirements_hash())

    def test_when_the_update_cannot_be_done_echo_still_starts_if_it_can_run_and_says_what_is_missing(self):
        launcher.STAMP.write_text("old", encoding="utf-8")
        with self.pip(ok=False, importable=True), mock.patch.object(launcher.sys, "stderr") as err:
            launcher.ensure_environment()
        self.assertIn("could not be updated", "".join(c.args[0] for c in err.write.call_args_list))
        self.assertEqual(launcher.STAMP.read_text(encoding="utf-8"), "old")                           # not recorded as done
        with self.pip(ok=False, importable=False), mock.patch.object(launcher.sys, "stderr") as err, self.assertRaises(SystemExit) as e:
            launcher.ensure_environment()
        self.assertEqual(e.exception.code, 1)
        self.assertIn("pip said: ERROR: no network", "".join(c.args[0] for c in err.write.call_args_list))


class RealLauncher(unittest.TestCase):
    """The real launcher and a real server, in a folder whose name has spaces and letters outside ASCII, with a database made there."""

    def make_home(self, tmp: Path) -> Path:
        home = tmp / "Echo é ü 日本 “home”" / "Echo Employment Agency"
        (home / "scripts").mkdir(parents=True)
        shutil.copy(ROOT / "scripts" / "echo.py", home / "scripts" / "echo.py")
        shutil.copytree(ROOT / "backend", home / "backend", ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        shutil.copytree(ROOT / "frontend", home / "frontend")
        shutil.copytree(ROOT / "face-engine" / "web", home / "face-engine" / "web")           # Echo serves the Face Engine's browser files from here, so an install without them does not start
        (home / "docs").mkdir()
        shutil.copy(ROOT / "docs" / "changelog.json", home / "docs" / "changelog.json")
        subprocess.run([sys.executable, "-m", "venv", "--without-pip", str(home / ".venv")], check=True, capture_output=True)
        (home / ".venv" / ".requirements.sha256").write_text(hashlib.sha256((home / "backend" / "requirements.txt").read_bytes()).hexdigest(), encoding="utf-8")
        return home

    def env(self, home: Path) -> dict:
        site = [p for p in (ROOT / ".venv" / "lib").glob("python*/site-packages")] + [ROOT / ".venv" / "Lib" / "site-packages"]
        extra = os.pathsep.join(str(p) for p in site if p.exists())
        return {**os.environ, "PYTHONPATH": extra, "PYTHONUTF8": "1", "ECHO_WORKER": "0", "ECHO_SAMPLE": "0", "ECHO_BACKUP_DIR": str(home / "data" / "backups"),
                **{k: "" for k in ("ECHO_DB", "ECHO_HOST", "ECHO_PORT")}}

    def test_health_and_a_supervised_start_work_and_stop_cleanly_in_a_folder_with_spaces_and_unicode(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            home = self.make_home(Path(tmp))
            env = self.env(home)
            python = str(home / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python"))
            script = str(home / "scripts" / "echo.py")
            health = subprocess.run([python, script, "health"], cwd=tmp, env=env, capture_output=True, text=True, encoding="utf-8")
            self.assertIn("OK    Database: Readable and consistent.", health.stdout, health.stderr[-500:])      # it made its database inside the odd folder
            self.assertTrue((home / "data" / "echo.sqlite3").exists())
            with socket.socket() as s:
                s.bind(("127.0.0.1", 0))
                port = s.getsockname()[1]
            server = subprocess.Popen([python, script, "start", "--port", str(port), "--supervise"], cwd=tmp, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8")
            try:
                for _ in range(200):
                    try:
                        if json.load(urllib.request.urlopen(f"http://127.0.0.1:{port}/api/health", timeout=1)).get("ok"):
                            break
                    except OSError:
                        time.sleep(0.1)
                else:
                    server.kill()
                    self.fail("the server did not answer: " + server.communicate()[0][-800:])
                again = subprocess.run([python, script, "start", "--port", str(port)], cwd=tmp, env=env, capture_output=True, text=True, encoding="utf-8", stdin=subprocess.DEVNULL)
                self.assertIn("already running", again.stdout)                                           # a second start does not start a second server
                if os.name != "nt":
                    server.send_signal(signal.SIGTERM)                                                  # what a service manager sends
                    out = server.communicate(timeout=20)[0]
                    self.assertEqual(server.returncode, 0, out[-800:])
                    with self.assertRaises(OSError):
                        urllib.request.urlopen(f"http://127.0.0.1:{port}/api/health", timeout=1)        # nothing is left listening
                    self.assertNotIn("Starting it again", out)
            finally:
                if server.poll() is None:
                    server.kill()
                    server.communicate()


if __name__ == "__main__":
    unittest.main()
