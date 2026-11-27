"""The launcher in scripts/echo.py: the parts that differ between macOS and Windows.

Run from the repository root:  python -m unittest discover -s tests/unit -v
"""
import importlib.util
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "echo.py"
spec = importlib.util.spec_from_file_location("echo_launcher", SCRIPT)
launcher = importlib.util.module_from_spec(spec)
spec.loader.exec_module(launcher)


class Paths(unittest.TestCase):
    def test_the_private_python_lives_in_a_different_place_on_windows(self):
        self.assertEqual(launcher.venv_python(windows=True), launcher.VENV / "Scripts" / "python.exe")
        self.assertEqual(launcher.venv_python(windows=False), launcher.VENV / "bin" / "python")

    def test_wrappers_exist_for_both_systems(self):
        scripts = SCRIPT.parent
        for name in ("start", "setup", "set-password"):
            self.assertTrue((scripts / f"{name}.sh").exists(), name)
            self.assertTrue((scripts / f"{name}.cmd").exists(), name)

    def test_windows_wrappers_have_windows_line_endings(self):
        for wrapper in SCRIPT.parent.glob("*.cmd"):
            raw = wrapper.read_bytes()
            self.assertIn(b"\r\n", raw, wrapper.name)
            self.assertNotIn(b"\n", raw.replace(b"\r\n", b""), wrapper.name)


class Addresses(unittest.TestCase):
    def test_only_this_computer_counts_as_local(self):
        for host in ("127.0.0.1", "127.1.2.3", "localhost", "::1"):
            self.assertTrue(launcher.is_local(host), host)
        for host in ("100.120.85.107", "0.0.0.0", "172.16.198.53", "macbook-pro.example.ts.net"):
            self.assertFalse(launcher.is_local(host), host)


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


if __name__ == "__main__":
    unittest.main()
