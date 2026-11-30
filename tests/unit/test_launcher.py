"""The launcher (scripts/echo.py) and the two files that start it, Echo.command and Echo.bat: the parts that differ between macOS and Windows.

Run from the repository root:  python -m unittest discover -s tests/unit -v
"""
import http.server
import importlib.util
import os
import socket
import stat
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "echo.py"
spec = importlib.util.spec_from_file_location("echo_launcher", SCRIPT)
launcher = importlib.util.module_from_spec(spec)
spec.loader.exec_module(launcher)


class Paths(unittest.TestCase):
    def test_the_private_python_lives_in_a_different_place_on_windows(self):
        self.assertEqual(launcher.venv_python(windows=True), launcher.VENV / "Scripts" / "python.exe")
        self.assertEqual(launcher.venv_python(windows=False), launcher.VENV / "bin" / "python")


class EntryPoints(unittest.TestCase):
    """One file to double-click on each system, both starting the same launcher."""

    def test_there_is_one_to_double_click_on_each_system(self):
        self.assertTrue((ROOT / "Echo.command").exists())
        self.assertTrue((ROOT / "Echo.bat").exists())

    def test_the_old_wrappers_are_gone(self):
        leftovers = [p.name for p in (ROOT / "scripts").iterdir() if p.suffix == ".cmd" or p.stem in ("start", "setup", "set-password")]
        self.assertEqual(leftovers, [])

    def test_the_windows_file_has_windows_line_endings_and_plain_ascii(self):
        raw = (ROOT / "Echo.bat").read_bytes()
        self.assertIn(b"\r\n", raw)
        self.assertNotIn(b"\n", raw.replace(b"\r\n", b""))
        raw.decode("ascii")                      # cmd.exe reads a batch file in the console's own code page, so anything else can turn into other characters

    def test_the_mac_file_has_unix_line_endings_and_a_shebang(self):
        raw = (ROOT / "Echo.command").read_bytes()
        self.assertNotIn(b"\r", raw)
        self.assertTrue(raw.startswith(b"#!/usr/bin/env bash\n"))

    @unittest.skipIf(sys.platform == "win32", "Windows has no executable bit; git keeps the one made on the Mac")
    def test_the_mac_file_can_be_run(self):
        self.assertTrue((ROOT / "Echo.command").stat().st_mode & stat.S_IXUSR)

    def test_both_pass_every_argument_on_to_the_launcher(self):
        self.assertIn('scripts/echo.py" "$@"', (ROOT / "Echo.command").read_text(encoding="utf-8"))
        self.assertIn('scripts\\echo.py" %*', (ROOT / "Echo.bat").read_text(encoding="ascii"))

    def test_both_ask_for_python_3_11_before_trying_it(self):
        for name in ("Echo.command", "Echo.bat"):
            self.assertIn("(3, 11)", (ROOT / name).read_text(encoding="utf-8"), name)


class Addresses(unittest.TestCase):
    def test_only_this_computer_counts_as_local(self):
        for host in ("127.0.0.1", "127.1.2.3", "localhost", "::1"):
            self.assertTrue(launcher.is_local(host), host)
        for host in ("100.120.85.107", "0.0.0.0", "172.16.198.53", "macbook-pro.example.ts.net"):
            self.assertFalse(launcher.is_local(host), host)

    def test_a_browser_is_never_sent_to_an_address_it_cannot_open(self):
        self.assertEqual(launcher.address("127.0.0.1", 8770), "http://127.0.0.1:8770")
        self.assertEqual(launcher.address("0.0.0.0", 8770), "http://127.0.0.1:8770")
        self.assertEqual(launcher.address("100.120.85.107", 8770), "http://100.120.85.107:8770")
        self.assertEqual(launcher.address("::", 8770), "http://[::1]:8770")


class Settings(unittest.TestCase):
    def test_env_file_lines_are_read_and_comments_ignored(self):
        text = "# a comment\n\nECHO_HOST=tailscale\nECHO_PORT = '9000'\nnot a setting\n"
        self.assertEqual(launcher.parse_env(text), {"ECHO_HOST": "tailscale", "ECHO_PORT": "9000"})

    def test_a_real_environment_variable_wins_over_the_file(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            (Path(folder) / ".env").write_text("ECHO_PORT=9000\nECHO_HOST=tailscale\n", encoding="utf-8")
            with mock.patch.object(launcher, "ROOT", Path(folder)), mock.patch.dict(os.environ, {"ECHO_PORT": "8123"}):
                os.environ.pop("ECHO_HOST", None)
                launcher.load_env()
                self.assertEqual((os.environ["ECHO_PORT"], os.environ["ECHO_HOST"]), ("8123", "tailscale"))
                os.environ.pop("ECHO_HOST", None)

    def test_an_env_file_saved_by_windows_notepad_is_read(self):
        """Notepad can save UTF-8 with a marker in front, and a Windows editor can use CRLF line endings."""
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            (Path(folder) / ".env").write_bytes(b"\xef\xbb\xbfECHO_HOST=tailscale\r\nECHO_PORT=9000\r\n")
            with mock.patch.object(launcher, "ROOT", Path(folder)), mock.patch.dict(os.environ, {}):
                os.environ.pop("ECHO_HOST", None)
                os.environ.pop("ECHO_PORT", None)
                launcher.load_env()
                self.assertEqual((os.environ["ECHO_HOST"], os.environ["ECHO_PORT"]), ("tailscale", "9000"))


class Tailscale(unittest.TestCase):
    def ask(self, returncode, stdout, stderr=""):
        done = subprocess.CompletedProcess([], returncode, stdout, stderr)
        with mock.patch.object(launcher.shutil, "which", return_value="/usr/bin/tailscale"), mock.patch.object(launcher.subprocess, "run", return_value=done):
            return launcher.tailscale_address()

    def test_the_first_address_tailscale_gives_is_used(self):
        self.assertEqual(self.ask(0, "100.120.85.107\n"), "100.120.85.107")

    def test_a_tailscale_failure_is_reported_with_its_own_words(self):
        with self.assertRaises(SystemExit) as stopped, mock.patch.object(sys, "stderr") as err:
            self.ask(1, "", "Tailscale is stopped.")
        self.assertEqual(stopped.exception.code, 1)
        printed = "".join(call.args[0] for call in err.write.call_args_list)
        self.assertIn("Tailscale said: Tailscale is stopped.", printed)

    def test_a_missing_tailscale_program_is_reported(self):
        with self.assertRaises(SystemExit), mock.patch.object(sys, "stderr") as err, \
             mock.patch.object(launcher.shutil, "which", return_value=None), mock.patch.object(launcher.Path, "exists", return_value=False):
            launcher.tailscale_address()
        self.assertIn("Cannot find the Tailscale program", "".join(call.args[0] for call in err.write.call_args_list))


class Answering(unittest.TestCase):
    """Is Echo itself already listening? Answered by a real local server, so it holds on every system."""

    def serve(self, body: bytes, status: int = 200):
        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(status)
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *_):
                pass

        server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return server.server_address[1]

    def test_echo_is_recognized_by_its_health_answer(self):
        self.assertTrue(launcher.echo_is_running("127.0.0.1", self.serve(b'{"ok": true}')))

    def test_something_else_on_the_port_is_not_echo(self):
        self.assertFalse(launcher.echo_is_running("127.0.0.1", self.serve(b"<html>hello</html>")))
        self.assertFalse(launcher.echo_is_running("127.0.0.1", self.serve(b'["ok"]')))
        self.assertFalse(launcher.echo_is_running("127.0.0.1", self.serve(b'{"ok": true}', status=500)))

    def test_nothing_listening_is_not_echo(self):
        with socket.socket() as taken:
            taken.bind(("127.0.0.1", 0))
            free = taken.getsockname()[1]          # a port the system just handed out and nobody listens on
        self.assertFalse(launcher.echo_is_running("127.0.0.1", free))


if __name__ == "__main__":
    unittest.main()
